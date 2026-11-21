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
from .coordinator import ModelCoordinator, ModelPersona
from .gateway import PhaseToolGateway
from .model import TrustedModelClient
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

    def _context(self, task):
        ctx = super()._context(task)
        inp = TaskInput.model_validate(task["input"])
        profile = self.state["scenario"]
        actor = next(a for a in profile["actors"] if a["slot"] == inp.assigned_agent)
        # Private/shared scopes do not inherit the original group's transcript.
        ctx.scenario = {**profile, **actor}
        if inp.assigned_agent == "coordinator":
            ctx.scenario["open_children"] = self._open_children(task)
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

    def _schedule_model_retry(self, task, failure):
        if self.mode != "real" or not failure["recoverable"] or task.get("model_retry_used"):
            return False
        code = failure["error_code"]
        coordinator = task["input"]["assigned_agent"] == "coordinator"
        model = getattr(self.sandbox, "model", None)
        retry = {"code": code, "message": "Retry the interrupted decision with one concise JSON action."}
        if code == "TIMEOUT":
            # A worker deadline never yields an AgentReply. A role may itself
            # return fail, so require confirmation from this step's model transport.
            if not coordinator or getattr(model, "last_transport_error", None) != "timeout":
                return False
            if task["step_seq"] >= self.state["budget"]["max_steps"] or time.time() >= self.state["deadline_epoch"]:
                return False
            retry.update(retry_cause="model_request_timeout",
                         message="Your last model decision timed out before it produced an action. "
                                 "Use the current task and receipts to choose one concise next step. "
                                 "Keep existing invitations, completed work and outstanding approvals in view.")
        elif code != "MODEL_ERROR":
            return False
        elif coordinator and getattr(model, "last_output_truncated", False):
            retry["retry_cause"] = "hkgai_output_truncated"

        task["model_retry_used"] = True
        task["status"] = "READY"
        event = self._event("model_retry_scheduled", task["input"]["task_id"],
                            task["input"]["scope_id"], reason=failure["message"], error_code=code)
        self._observation(task, event, "error", "error", retry, [event])
        return True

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
        if kind == "fail" and self._schedule_model_retry(task, payload):
            return
        super()._apply(task, reply)
        # Public actions are part of the conversation; hidden step state is not.
        if kind == "tool":
            payload = {"tool_name": payload["tool_name"]}
        self._say(task, canonical_json({"kind": kind, "payload": payload}), "agent")

    def _needs_review(self, task, payload):
        # Team review checks versioned deliveries. Conversation-only submissions
        # and the final aggregation of previously reviewed children need no duplicate review.
        return (super()._needs_review(task, payload) and bool(payload["artifact_refs"])
                and task["input"]["assigned_agent"] != "reviewer" and not task["children"])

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
        if reply.answer:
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
        super()._process_tool(request)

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
    def __init__(self, settings):
        self.settings = settings
        self.store = StateStore(settings.data_dir)
        # Keep one usage history across data directories and team sessions.
        self.ledger = Path.home() / ".local/state/evo_ma/feng-phase2-model-calls.json"

    def _dispatcher(self, scenario, mode, options):
        if mode not in {"offline", "live"}:
            raise ValueError("Unknown team mode")
        real = mode == "live"
        gateway = PhaseToolGateway(self.settings.data_dir, network=real and options.get("web_search", True))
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
        return TeamDispatcher(self.settings.data_dir, registry=registry, tools=gateway,
                              sandbox=TeamBackend(registry, model, gateway, mode=transport), mode=transport)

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
        runtime.create_run(case, run_id)

    def snapshot(self, run_id):
        return self.store.load(run_id)

    def _for_run(self, run_id):
        state = self.snapshot(run_id)
        return self._dispatcher(state["scenario"], "live" if state["mode"] == "real" else "offline",
                                state["team_options"])

    def advance(self, run_id):
        return self._for_run(run_id).advance(run_id)

    def reply(self, run_id, *, request_id, answer=None, decision=None, action_hash=None, provenance="human"):
        return self._for_run(run_id).enqueue_reply(run_id, request_id, answer=answer, decision=decision,
                                                   action_hash=action_hash, provenance=provenance)

    def artifact(self, source_run_id, ref, scope_id):
        ref = ArtifactRef.model_validate(ref).model_dump()
        _publication(self.store, source_run_id, ref, scope_id)
        return PhaseToolGateway(self.settings.data_dir).inspect(ref, scope_id)
