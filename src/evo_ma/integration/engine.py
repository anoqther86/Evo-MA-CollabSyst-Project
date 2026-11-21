"""Connect the session CLI, bounded dispatcher, model and team-owned modules."""
from __future__ import annotations

import hashlib
import json
import time
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.contracts import TERMINAL_STATUSES, ArtifactRef, ExperienceProposal, Message, TaskInput, canonical_json
from evo_ma.providers import MockModelClient
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry
from evo_ma.runtime.store import StateStore
from .child_progress import add_child_progress
from .coordinator import ModelCoordinator, ModelPersona
from .gateway import PhaseToolGateway
from .model import TrustedModelClient
from .planning_memory import LESSON_KEY, finish_lessons, pending_learning
from .role_process import FixedRoleBackend
from .team import TeamBackend, build_team_registry


def _identity(run_id, value):
    return hashlib.sha256(canonical_json([run_id, value]).encode()).hexdigest()


def _publication(store, source_run_id, ref, scope):
    source = store.load(source_run_id)
    root = source["tasks"][source["root_task_id"]]
    key = f"{ref['artifact_id']}:{ref['version']}"
    manifest = source["artifacts"].get(key)
    if (source["status"] != "DONE" or root["input"]["scope_id"] != scope
            or ref not in root["artifact_refs"] or not manifest or manifest["ref"] != ref
            or scope not in manifest["scopes"] or manifest.get("artifact_io") != "gateway"):
        raise ValueError("Only the exact delivered artifact from this group may be opened")
    return deepcopy(manifest)


def _prompt_message(message):
    # Keep requester messages, free text and final findings. The full action
    # transcript remains available through team export and the source snapshot.
    if message.sender in {"human", "system"} or not message.message_id.startswith("history-"):
        return True
    _, _, body = message.content.partition("] ")
    try:
        past = json.loads(body)
    except ValueError:
        return True
    return not (isinstance(past, dict) and past.get("kind") in
                {"plan", "delegate", "accept", "tool", "ask_human"} and "payload" in past)


def _assignment_key(role, goal, acceptance, refs, dependencies):
    # Compare concrete work, ignoring local plan labels and order of criteria/references.
    return (role, " ".join(goal.split()), tuple(sorted(" ".join(x.split()) for x in acceptance)),
            tuple(sorted(canonical_json(ref) for ref in refs)), tuple(sorted(dependencies)))


class TeamDispatcher(Dispatcher):
    """Each team run retains the common workflow and its own accounting boundary."""
    team_session = True

    def _initial_inputs(self, scope):
        seed = self.seed
        self.state.update(scenario=seed["scenario"], imported_artifacts=seed["prior"],
                          team_options=seed["options"], creation_digest=seed["digest"],
                          message_provenance={}, model_mode=self.mode)
        if isinstance(self.sandbox, FixedRoleBackend):
            self.state["role_launcher_sha256"] = self.sandbox.deployment_id
        if getattr(self.tools, "publication_target", None) is not None:
            self.state["git_target_sha256"] = self.tools.publication_target.binding_hash()
        self.state["messages"] = [Message.model_validate(m).model_dump() for m in seed["messages"]]
        if any(m["scope_id"] != scope for m in self.state["messages"]):
            raise ValueError("Group history includes an unrelated scope")
        refs = []
        for previous in seed["prior"]:
            ref = ArtifactRef.model_validate(previous["ref"]).model_dump()
            manifest = _publication(self.store, previous["source_run_id"], ref, scope)
            self.tools.inspect(ref, scope)
            self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = manifest
            refs.append(ref)
        return refs

    def _save(self):
        # First snapshot must include the attribution of the initiating post.
        if self.state.get("messages") and self.state.get("revision") == 0:
            first = self.state["messages"][-1]
            self.state["message_provenance"][first["message_id"]] = self.state["team_options"]["provenance"]
        super()._save()
        if pending_learning(self.state):
            finish_lessons(self)
            super()._save()

    def _context(self, task):
        ctx = super()._context(task)
        inp = TaskInput.model_validate(task["input"])
        profile = self.state["scenario"]
        actor = next(a for a in profile["actors"] if a["slot"] == inp.assigned_agent)
        # Private/shared scopes do not inherit the original group's transcript.
        ctx.scenario = {**profile, **actor}
        if profile.get("private_agent"):
            ctx.scenario["scope_id"] = inp.scope_id
            ctx.scenario["participants"] = list(self.state["scopes"][inp.scope_id])
            ctx.scenario["actors"] = [
                {key: value for key, value in member.items() if key != "instructions" or member["slot"] == inp.assigned_agent}
                for member in profile["actors"]
            ]
            ctx.scenario["instructions"] += (
                " This is a private conversation. Answer the requester directly within your expertise."
                " To involve someone outside this conversation, propose a delegate action with"
                " only the specific goal and inputs for human approval.")
        if inp.assigned_agent == "coordinator":
            ctx.scenario["open_children"] = self._open_children(task)
            if self.state["team_options"].get("learn_memory") is True:
                ctx.scenario["learn_memory"] = True
        ctx.messages = [m for m in ctx.messages if _prompt_message(m)]
        ctx.memories = self.tools.memory_for(inp.assigned_agent, inp.scope_id).retrieve(inp.goal, 3)
        return ctx

    def _say(self, task, content, provenance, message_id=None):
        inp = task["input"]
        message = Message(message_id=message_id or "msg-" + uuid4().hex, scope_id=inp["scope_id"],
                          sender=inp["assigned_agent"], content=content)
        self.state["messages"].append(message.model_dump())
        self.state["message_provenance"][message.message_id] = provenance

    def _unchanged_failed_assignments(self, parent, kind, payload):
        # Reoffers modify a still-open invitation. This guard concerns creation
        # of a new child after a previous direct assignment has actually failed.
        if kind == "delegate" and not payload.get("existing_child_task_id"):
            proposed = {_assignment_key(payload["target_agent"], payload["goal"], payload["acceptance"],
                                        payload["input_refs"], [])}
        elif kind == "plan":
            proposed = {_assignment_key(item["proposed_agent"], item["goal"], item["acceptance"],
                                        item["input_refs"], [dep["task_id"] for dep in item["depends_on"]])
                        for item in payload["items"] if all(dep.get("task_id") for dep in item["depends_on"])}
            # Items awaiting a newly proposed local dependency have a new
            # prerequisite. Its own assignment is checked independently.
        else:
            return []
        matches = []
        for obs in reversed(parent["observations"]):
            # An authenticated clarification lets the same role try again under
            # newly communicated conditions. The next failure starts a new check.
            if obs["type"] == "human" and obs["status"] == "success" and obs["payload"].get("answer"):
                break
            if obs["type"] != "child" or obs["status"] != "error":
                continue
            child_id = obs["payload"]["task_id"]
            if child_id not in parent["children"]:
                continue
            child = self.state["tasks"][child_id]
            inp = child["input"]
            if inp["scope_id"] != parent["input"]["scope_id"] or inp["task_kind"] != "work":
                continue
            key = _assignment_key(inp["assigned_agent"], inp["goal"], inp["acceptance"], inp["inputs"],
                                  child["dependencies"])
            if key in proposed and child["status"] in {"FAILED", "BLOCKED", "TIMED_OUT"}:
                matches.append(child_id)
        return sorted(set(matches))

    def _model_failure(self, task):
        failure = getattr(self.sandbox, "last_model_failure", None)
        if not failure or not self.state["events"]:
            return None
        step = self.state["events"][-1]
        if (step["type"] == "role_step" and step["task_id"] == task["input"]["task_id"]
                and step["data"]["execution_id"] == failure["execution_id"]):
            return failure
        return None

    def _schedule_model_retry(self, task, failure, feedback):
        if self.mode != "real" or not failure["recoverable"] or task.get("model_retry_used"):
            return False
        code = failure["error_code"]
        coordinator = task["input"]["assigned_agent"] == "coordinator"
        cause = feedback.get("cause")
        if code != "MODEL_ERROR" and not (code == "TIMEOUT" and coordinator and cause == "timeout"):
            return False
        if task["step_seq"] >= self.state["budget"]["max_steps"] or time.time() >= self.state["deadline_epoch"]:
            return False
        retry = {"code": code, "failure_context": feedback,
                 "message": "Retry the interrupted decision with one concise JSON action."}
        if cause == "timeout":
            retry.update(retry_cause="model_request_timeout",
                         message="The model request for this decision timed out. Check the remaining budget, "
                                 "assigned versions and receipts. Choose one small verifiable next action; "
                                 "reuse completed work and export a useful checkpoint before attempting "
                                 "a large revision. Preserve existing invitations and approvals.")
        elif coordinator and cause == "output_truncated":
            retry["retry_cause"] = "hkgai_output_truncated"

        task["model_retry_used"] = True
        task["status"] = "READY"
        event = self._event("model_retry_scheduled", task["input"]["task_id"],
                            task["input"]["scope_id"], reason=failure["message"], error_code=code,
                            failure_context=feedback)
        self._observation(task, event, "error", "error", retry, [event])
        return True

    def _finish(self, task, status, reason=None):
        if self.mode == "real" and status == "TIMED_OUT":
            # A worker finishing the final step may observe its lease expiring
            # before the scheduling loop gets to check the same absolute deadline.
            deadline = self.state.get("deadline_epoch")
            run_expired = reason == "Global deadline includes human waiting" or (
                deadline is not None and time.time() >= deadline)
            source = "run_deadline" if run_expired else "role_step_deadline"
            task["failure_context"] = {"source": source, "error_code": "TIMEOUT"}
        super()._finish(task, status, reason)

    def _observation(self, task, request_id, typ, status, payload, evidence=None):
        if typ == "child" and status in {"error", "declined"}:
            child = self.state["tasks"].get(payload.get("task_id"))
            if child and child["input"]["scope_id"] == task["input"]["scope_id"]:
                key = "decline_model_failure" if status == "declined" else "failure_context"
                if child.get(key):
                    payload = {**payload, "failure_context": child[key]}
        payload = add_child_progress(self.state, task, typ, status, payload)
        super()._observation(task, request_id, typ, status, payload, evidence)

    def _open_children(self, parent):
        opened = []
        for child_id in parent["children"]:
            child = self.state["tasks"][child_id]
            if child["status"] not in TERMINAL_STATUSES:
                opened.append({"task_id": child_id, "status": child["status"],
                               "declined": child["status"] == "OFFERED" and child["offer_answered"]})
        return opened

    def _defer_submission(self, task, reply, opened):
        # Discard the proposed delivery. Only a fresh decision can submit after
        # the children have actually closed and their observations are available.
        declined = [c["task_id"] for c in opened if c["declined"]]
        task["resume_state"] = reply["resume_state"]
        event = self._event("coordinator_submit_deferred", task["input"]["task_id"], task["input"]["scope_id"],
                            open_child_ids=[c["task_id"] for c in opened], declined_child_ids=declined)
        self._observation(task, event, "error", "error",
                          {"code": "DEPENDENCY_FAILED", "message": "The proposed answer was not delivered. "
                           "Check the final child receipts and report any unmet requirements."}, [event])
        if declined:
            # Finalizing instead of reoffering ends negotiation on declined
            # invitations only. Preserve accepted work and pending human replies.
            for child_id in declined:
                self._finish(self.state["tasks"][child_id], "BLOCKED",
                             "DEPENDENCY_FAILED: invitation declined and not reoffered before finalization")
            while self._reconcile():
                pass
            opened = self._open_children(task)
        task["wait_for"] = [c["task_id"] for c in opened]
        if opened:
            task["status"] = "WAITING_CHILD"
        elif any(self.state["tasks"][c]["status"] == "DONE" for c in task["children"]):
            task["status"] = "READY"
        else:
            self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: declined work has no completed child delivery")

    def _apply(self, task, reply):
        kind, payload = reply["kind"], reply["payload"]
        lesson = reply["resume_state"].pop(LESSON_KEY, None)
        if task["input"]["assigned_agent"] == "coordinator" and kind == "submit":
            opened = self._open_children(task)
            if opened:
                self._defer_submission(task, reply, opened)
                return
        if task["input"]["assigned_agent"] == "coordinator" and kind in {"plan", "delegate"}:
            failed = self._unchanged_failed_assignments(task, kind, payload)
            if failed:
                again = any(o["type"] == "error" and o["payload"].get("unchanged_failed_children") == failed
                            for o in task["observations"])
                warning = {"code": "DEPENDENCY_FAILED", "unchanged_failed_children": failed,
                           "message": "These assignments already failed. No new children were created. Change the "
                           "scope, role, input version or prerequisite, obtain a relevant clarification, or report "
                           "what is blocked. A new local key alone does not change the work."}
                event = self._event("repeated_assignment_rejected", task["input"]["task_id"], task["input"]["scope_id"],
                                    proposed_kind=kind, failed_child_ids=failed)
                self._observation(task, event, "error", "error", warning, [event])
                task["resume_state"] = reply["resume_state"]
                task["status"] = "READY"
                if again:
                    self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: coordinator repeated unchanged failed work")
                return
        if self.mode == "real" and kind == "decline":
            task.pop("decline_model_failure", None)
            decline_cause = self._model_failure(task)
            if decline_cause:
                task["decline_model_failure"] = decline_cause
        if self.mode == "real" and kind == "fail":
            transport = self._model_failure(task)
            code = payload["error_code"]
            feedback = {"source": "role_report", "error_code": code}
            if transport and code in {"MODEL_ERROR", transport["error_code"]}:
                feedback = transport
            if self._schedule_model_retry(task, payload, feedback):
                return
            task["failure_context"] = feedback
        super()._apply(task, reply)
        if kind == "submit" and task["input"]["assigned_agent"] == "coordinator":
            task.pop("planning_lesson_candidate", None)
            if (lesson is not None and self.state["team_options"].get("learn_memory") is True
                    and task["status"] in {"DONE", "WAITING_REVIEW"}):
                task["planning_lesson_candidate"] = lesson
        # Public actions are part of the conversation; hidden step state is not.
        if kind == "tool":
            payload = {"tool_name": payload["tool_name"]}
        self._say(task, canonical_json({"kind": kind, "payload": payload}), "agent")

    def _needs_review(self, task, payload):
        refs = payload["artifact_refs"]
        if not refs or task["input"]["assigned_agent"] == "reviewer" or not super()._needs_review(task, payload):
            return False
        if not task["children"] or task["review_task_id"]:
            return True
        # A child completing text work cannot approve the parent's own files.
        # Reuse a completed formal verdict only on the same complete version set
        # and criteria, in this scope. Preserve the original review on rework.
        versions = {canonical_json(ref) for ref in refs}
        criteria = set(task["input"]["acceptance"])
        for review in self.state["tasks"].values():
            if not review["review_of"] or review["status"] != "DONE":
                continue
            checked = review["input"]
            if (checked["scope_id"] == task["input"]["scope_id"]
                    and criteria.issubset(checked["acceptance"])
                    and {canonical_json(ref) for ref in checked["inputs"]} == versions):
                return False
        return True

    def _record_human_message(self, task, request, reply, event_id):
        ctx = self._context(task)
        inp = TaskInput.model_validate(task["input"])
        content = reply.answer or f"{reply.decision}: {request['payload']['question']}"
        # Project the authenticated answer to the group and into B's requirement
        # bridge. Keep it attached to the question and identify proxy rehearsals.
        annotated = f"[{reply.provenance}] {request['payload']['question']} — {content}"
        updated, amended = apply_human_update(
            inp, ctx, message_id=reply.reply_id, content=annotated,
            expected_fingerprint=requirement_fingerprint(inp, ctx),
            acceptance=[*inp.acceptance, content] if reply.answer else None)
        task["input"] = updated.model_dump()
        self.state["messages"].append(amended.messages[-1].model_dump())
        self.state["message_provenance"][reply.reply_id] = reply.provenance
        record = amended.observations[-1].model_dump()
        record["evidence_event_ids"] = [event_id]
        task["observations"].append(record)
        if reply.answer and "learn_memory" not in self.state["team_options"]:
            bound = self.tools.memory_for(inp.assigned_agent, inp.scope_id, task_id=inp.task_id,
                                          evidence_event_ids=[event_id], read_only=False)
            entry = bound.add_verified(ExperienceProposal(trigger=inp.goal,
                lesson=f"Requester clarified '{request['payload']['question']}': {reply.answer}",
                evidence_event_ids=[event_id]))
            self._event("memory_formed", inp.task_id, inp.scope_id, memory_id=entry.memory_id,
                        source_event_id=event_id, provenance=reply.provenance)

    def _process_tool(self, request):
        task = self.state["tasks"][request["task_id"]]
        self.tools.bind_task(TaskInput.model_validate(task["input"]), context=self._context(task))
        if request["payload"]["tool_name"] == "git.publish":
            self.tools.claim_publication = self._claim_publication
            if request["status"] == "RUNNING":
                for record in self.state["actions"].values():
                    if record.get("publish_request") == request["request_id"]:
                        record["status"] = "UNKNOWN"
        super()._process_tool(request)

    def _claim_publication(self, request, action_ref):
        if action_ref is None:
            matches = [key for key, r in self.state["actions"].items() if r["status"] == "APPROVED"
                       and r["action"]["kind"] == "publish" and r["action"]["task_id"] == request.task_id
                       and r["action"]["scope_id"] == request.scope_id]
            if len(matches) != 1:
                raise PermissionError("Choose exactly one approved publication")
            action_ref = matches[0]
        record = self.state["actions"].get(action_ref)
        if not record or record["status"] != "APPROVED":
            raise PermissionError("Publication is not pending human-approved execution")
        action = record["action"]
        if (action["kind"] != "publish" or action["run_id"] != request.run_id
                or action["task_id"] != request.task_id or action["scope_id"] != request.scope_id):
            raise PermissionError("Publication belongs to another assignment")
        approval = self.state["requests"][record["approval_request"]]
        reply = approval.get("answer") or {}
        if (approval["status"] != "ANSWERED" or reply.get("decision") != "approve"
                or reply.get("provenance") != "human" or reply.get("action_hash") != action["action_hash"]):
            raise PermissionError("Publication lacks a matching human approval")
        record.update(status="PUBLISHING", publish_request=request.request_id)
        self._save()
        return action

    def _after_tool(self, task, request, result):
        name = request["payload"]["tool_name"]
        if name == "git.prepare" and result.ok:
            action = self.tools.prepared_publications.pop(request["request_id"])
            self.state["actions"][action.action_ref] = {"action": action.model_dump(mode="json"), "status": "PREPARED"}
            self._ask(task, {"question_type": "approval", "question": "Publish the displayed diff to this Git target?",
                             "options": ["approve", "deny"], "action_ref": action.action_ref})
            self.state["actions"][action.action_ref]["approval_request"] = task["pending_request_id"]
        elif name == "git.publish":
            for record in self.state["actions"].values():
                if record.get("publish_request") == request["request_id"]:
                    record["status"] = "VERIFIED" if result.ok and result.data.get("status") == "VERIFIED" else "UNKNOWN"

    def _public(self, scope_id=None):
        view = super()._public(scope_id)
        actors = {a["slot"]: a["actor_id"] for a in self.state["scenario"]["actors"]}
        for task in view["tasks"]:
            task["canonical_agent"] = task["agent"]
            task["agent"] = actors[task["agent"]]
            task["inputs"] = self.state["tasks"][task["task_id"]]["input"]["inputs"]
        view["imported_artifacts"] = (self.state["imported_artifacts"]
                                      if view["scope_id"] == self.state["scenario"]["scope_id"] else [])
        return view


class TeamEngine:
    def __init__(self, settings, *, code_runner=None, publication_target=None):
        self.settings = settings
        self.code_runner = code_runner
        self.publication_target = publication_target
        self.store = StateStore(settings.data_dir)
        # Keep one usage history across data directories and team sessions.
        self.ledger = Path.home() / ".local/state/evo_ma/feng-phase2-model-calls.json"

    def _dispatcher(self, scenario, mode, options):
        if mode not in {"offline", "live"}:
            raise ValueError("Unknown team mode")
        real = mode == "live"
        gateway = PhaseToolGateway(self.settings.data_dir, network=real and options.get("web_search", True),
                                   code_runner=self.code_runner if real else None,
                                   publication_target=self.publication_target if real else None)
        model = (TrustedModelClient(replace(self.settings, mode="real"), self.ledger)
                 if real else MockModelClient([]))
        registry = build_team_registry(ModelCoordinator(), ModelPersona(), actors=scenario["actors"])
        if options.get("scripts"):
            if real:
                raise ValueError("Live sessions cannot inject scripted actors")
            fixed = default_registry(options["scripts"])
            for slot in options["scripts"]:
                registry.register(slot, fixed.resolve(slot), replace=True)
        transport = "real" if real else "mock"
        backend = (FixedRoleBackend(self.settings.team_role_launcher, model, gateway)
                   if real and self.settings.team_role_launcher is not None
                   else TeamBackend(registry, model, gateway, mode=transport))
        return TeamDispatcher(self.settings.data_dir, registry=registry, tools=gateway, sandbox=backend, mode=transport)

    def create(self, *, run_id, goal, scenario, messages, prior_artifacts, mode, options):
        options = {"provenance": "human", **options}
        if options["provenance"] not in {"human", "proxy-rehearsal"}:
            raise ValueError("Unknown requester provenance")
        seed = dict(scenario=scenario, messages=messages, prior=prior_artifacts, options=options)
        seed["digest"] = _identity(run_id, [seed, goal, mode])
        try:
            existing = self.store.load(run_id)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if existing.get("creation_digest") != seed["digest"]:
                raise ValueError("Run ID already belongs to another post")
            return
        runtime = self._dispatcher(scenario, mode, options)
        runtime.seed = seed
        case = {"goal": goal, "scope_id": scenario["scope_id"], "mode": runtime.mode,
                "acceptance": options.get("acceptance", []), "review": options.get("review",False),
                "budget": options.get("budget", {})}
        if "private_agent" in scenario:
            recipient = scenario["private_agent"]
            if scenario["scope_id"] != f"private:{recipient}:{scenario['session_id']}":
                raise ValueError("Private scope must match the selected role and session")
            case.update(assigned_agent=recipient, participants=["human", recipient])
        runtime.create_run(case, run_id)

    def snapshot(self, run_id):
        return self.store.load(run_id)

    def _for_run(self, run_id):
        state = self.snapshot(run_id)
        runtime = self._dispatcher(state["scenario"], "live" if state["mode"] == "real" else "offline",
                                   state["team_options"])
        if state.get("role_launcher_sha256") != getattr(runtime.sandbox, "deployment_id", None):
            raise ValueError("Resume requires the same role launcher used to start this run.")
        target = getattr(runtime.tools, "publication_target", None)
        if state.get("git_target_sha256") != (target.binding_hash() if target is not None else None):
            raise ValueError("Resume requires the original Git publication target")
        return runtime

    def advance(self, run_id):
        return self._for_run(run_id).advance(run_id)

    def finish_learning(self, run_id):
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            if pending_learning(state):
                runtime = self._for_run(run_id)
                runtime.state = state
                runtime._save()

    def reply(self, run_id, *, request_id, answer=None, decision=None, action_hash=None, provenance="human"):
        return self._for_run(run_id).enqueue_reply(run_id, request_id, answer=answer, decision=decision,
                                                   action_hash=action_hash, provenance=provenance)

    def artifact(self, source_run_id, ref, scope_id):
        ref = ArtifactRef.model_validate(ref).model_dump()
        _publication(self.store, source_run_id, ref, scope_id)
        return PhaseToolGateway(self.settings.data_dir).inspect(ref, scope_id)
