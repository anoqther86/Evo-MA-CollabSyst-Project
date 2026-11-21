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
from evo_ma.agents.local_materials import validate_source_mode
from evo_ma.agents.reviewer.code_review import CODE_MEDIA, evidence as code_evidence
from evo_ma.contracts import AgentContext, ArtifactRef, ExperienceProposal, Message, TaskInput, TERMINAL_STATUSES, canonical_json
from evo_ma.providers import MockModelClient
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry
from evo_ma.runtime.store import StateStore
from .child_progress import add_child_progress
from .coordinator import ModelCoordinator, ModelPersona
from .gateway import PhaseToolGateway
from .group_updates import apply_updates, distribute_amendment, enqueue_answer, has_pending, update_lock
from .model import TrustedModelClient
from .supplied import pinned_read, prior_sources, receipt_digest, sources
from .planning_memory import LESSON_KEY, finish_lessons, pending_learning
from .role_process import FixedRoleBackend
from .team import TeamBackend, build_team_registry


def _identity(run_id, value):
    return hashlib.sha256(canonical_json([run_id, value]).encode()).hexdigest()


def _rejected_hashes(task):
    return {ref["sha256"] for row in task["observations"] if row["type"] == "review"
            and row["payload"].get("verdict") == "changes_requested"
            for ref in row["payload"].get("reviewed_artifacts", [])}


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
        opts = seed["options"]
        self.state["supplied_refs"] = []
        for name, text in opts.get("materials", {}).items():
            ref = self._register_input(scope, name, text, "source")
            self.state["supplied_refs"].append(ref)
        if "report" in opts:
            candidate = opts["report"]
            return [self._register_input(scope, candidate["name"], candidate["text"], "report")]
        if opts.get("author") == "researcher":
            return list(self.state["supplied_refs"])
        refs.extend(self.state["supplied_refs"])
        return refs

    def _register_input(self, scope, name, text, kind):
        ref = self.tools.supplied_file(self.state["run_id"], scope, name, text, kind)
        self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = {
            "ref": ref, "scopes": [scope], "owner_agent": "human", "source_task_id": None,
            "mode": self.mode, "artifact_io": "requester", "filename": name}
        return ref

    def _register_source_events(self, task, rows):
        recorded = {event["event_id"] for event in self.state["events"]}
        for row in rows:
            for event in row["evidence_event_ids"]:
                if event not in recorded:
                    self._event("bound_input_receipt", task.task_id, task.scope_id,
                                request_id=row["request_id"], receipt_sha256=receipt_digest(row))
                    self.state["events"][-1]["event_id"] = event
                    recorded.add(event)

    def _assignment_inputs(self, role, scope, inputs):
        if (role in {"researcher", "coder"} and self.state["team_options"].get("source_mode") == "local_only"
                and scope == self.state["scenario"]["scope_id"]):
            if role == "researcher" and any(ref in self.state["supplied_refs"] for ref in inputs):
                return [*inputs, *(ref for ref in self.state.get("update_sources", []) if ref not in inputs)]
            return [*inputs, *(ref for ref in self.state["supplied_refs"] if ref not in inputs)]
        return inputs

    def _new_task(self, role, goal, scope, parent, inputs, acceptance, kind="work", dependencies=None):
        opts = self.state["team_options"]
        scoped = opts.get("source_mode") == "local_only" and scope == self.state["scenario"]["scope_id"]
        candidate = scoped and kind == "goal" and "report" in opts
        inputs = self._assignment_inputs(role, scope, inputs)
        task = super()._new_task(role, goal, scope, parent, inputs, acceptance,
                                "review" if candidate else kind, dependencies)
        if not scoped:
            return task
        inp = TaskInput.model_validate(task["input"])
        if role == "researcher":
            original = (self.state["tasks"][self.state["root_task_id"]]["input"]["goal"]
                        if self.state.get("root_task_id") else goal)
            task["supplied_assignment"] = original
            reads = [pinned_read(self.tools, inp, ref).model_dump(mode="json")
                     for ref in inputs if ref in self.state["supplied_refs"]]
            task["observations"].extend(reads)
            self._register_source_events(inp, sources(inp, reads, original))
        if candidate:
            if opts.get("source_run_id"):
                packet = prior_sources(self.store, self.tools, opts["source_run_id"], scope, goal, opts)
            else:
                packet = self._requester_sources(inp, goal)
            self._prepare_review(task, goal, acceptance, packet)
        return task

    def _requester_sources(self, inp, goal):
        refs = self.state["supplied_refs"]
        source = TaskInput(run_id=inp.run_id, scope_id=inp.scope_id, task_id="requester-sources",
                           assigned_agent="researcher", goal=goal, inputs=refs)
        return sources(source, [pinned_read(self.tools, source, ref) for ref in refs], goal)

    def _prepare_review(self, task, goal, acceptance, packet):
        task["input"].update(goal=goal, acceptance=acceptance)
        inp = TaskInput.model_validate(task["input"])
        # Starting (or re-opening) a formal review always reads exactly the
        # candidate versions again; previous report text and verdict are stale.
        task["resume_state"] = {}
        task.pop("formal_review", None)
        task["observations"] = [row for row in task["observations"] if row["type"] == "human"]
        task["delivered_source_receipts"] = [receipt_digest(row) for row in packet]
        reads = [pinned_read(self.tools, inp, ref.model_dump()).model_dump(mode="json") for ref in inp.inputs]
        task["observations"].extend([*packet, *reads])
        self._register_source_events(inp, [*packet, *reads])

    def _submit(self, task, payload):
        if (self.state["team_options"].get("author") == "researcher"
                and task["input"]["task_id"] == self.state["root_task_id"]):
            outputs = payload["artifact_refs"]
            if payload.get("result_type") != "research" or not outputs:
                raise ValueError("A Researcher report requires its newly exported, versioned document.")
            if {ref["sha256"] for ref in outputs} <= _rejected_hashes(task):
                raise ValueError("The formal Reviewer requested changes to these exact report bytes.")
            for ref in outputs:
                manifest = self.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
                if (manifest.get("ref") != ref or manifest.get("artifact_io") != "gateway"
                        or manifest.get("owner_agent") != "researcher"
                        or manifest.get("source_task_id") != task["input"]["task_id"]
                        or any(row["ref"] == ref for row in self.state["imported_artifacts"])
                        or ref["media_type"] not in {"text/plain", "text/markdown"}):
                    raise ValueError("A Researcher report must be exported by this author in this run.")
        if task["input"]["assigned_agent"] == "coder" and payload.get("artifact_refs"):
            if {ref["sha256"] for ref in payload["artifact_refs"]} <= _rejected_hashes(task):
                raise ValueError("The Reviewer requested changes to these exact code bytes.")
        if task["input"]["task_kind"] == "review" and payload.get("reviewed_artifacts") != task["input"]["inputs"]:
            raise ValueError("Formal review must name every exact assigned artifact version.")
        super()._submit(task, payload)
        if task["input"]["task_kind"] == "review":
            task["formal_review"] = {field: deepcopy(payload[field]) for field in
                                     ("verdict", "summary", "reviewed_artifacts", "issues", "evidence_event_ids")}
        if (task["status"] == "WAITING_REVIEW" and task.get("review_task_id")
                and task["input"]["assigned_agent"] in {"researcher", "coder"}
                and task["input"]["scope_id"] == self.state["scenario"]["scope_id"]
                and self.state["team_options"].get("source_mode") == "local_only"):
            inp = TaskInput.model_validate(task["input"])
            original = task.get("supplied_assignment", inp.goal)
            goal, criteria = inp.goal, list(inp.acceptance)
            if inp.assigned_agent == "researcher":
                packet = sources(inp, task["observations"], original)
            else:
                root_goal = self.state["tasks"][self.state["root_task_id"]]["input"]["goal"]
                packet = self._requester_sources(inp, root_goal)
                if self.state["team_options"].get("code_acceptance"):
                    goal = "Independently assess this submitted executable version against the release requirements."
                    criteria = self.state["team_options"]["code_acceptance"]
            review = self.state["tasks"][task["review_task_id"]]
            self._prepare_review(review, goal, criteria, packet)

    def _save(self):
        # First snapshot must include the attribution of the initiating post.
        if self.state.get("messages") and self.state.get("revision") == 0:
            first = self.state["messages"][-1]
            self.state["message_provenance"][first["message_id"]] = self.state["team_options"]["provenance"]
        super()._save()
        if pending_learning(self.state):
            finish_lessons(self)
            super()._save()

    def _reconcile(self):
        with update_lock(self.store, self.state["run_id"]) as path:
            answered = self._receive_answers()
            if apply_updates(self, path) or answered:
                self._save()
                return True
        return self._reconcile_children()

    def _reconcile_children(self):
        waiting = [t for t in self.state["tasks"].values() if t["status"] == "WAITING_CHILD"
                   and t["input"]["assigned_agent"] == "coordinator"]
        changed = super()._reconcile()
        if not self.state["team_options"].get("require_reviewed_code"):
            return changed
        tasks = self.state["tasks"]
        # Let an independently progressing author finish QA before scheduling it again after a sibling fails.
        for parent in waiting:
            if parent["status"] != "READY":
                continue
            active = [key for key in parent["wait_for"] if tasks[key]["status"] not in TERMINAL_STATUSES]
            if active and not any(tasks[key]["status"] == "OFFERED" and tasks[key]["offer_answered"] for key in active):
                parent.update(status="WAITING_CHILD", wait_for=active)
                changed = True
        scope = self.state["scenario"]["scope_id"]
        if not any(actor["slot"] == "researcher" and actor.get("implementation", "researcher") == "researcher"
                   for actor in self.state["scenario"]["actors"]):
            return changed
        for author in tasks.values():
            brief = author["input"]
            if (brief["assigned_agent"] != "researcher" or brief["scope_id"] != scope or author["status"] != "DONE"
                    or not author["resume_state"].get("handoff")):
                continue
            approval = tasks.get(author.get("review_task_id"), {}).get("formal_review", {})
            passed = approval.get("verdict") == "pass" and approval.get("reviewed_artifacts") == author["artifact_refs"]
            internal = {((o["payload"].get("data") or {}).get("validated_proposal_audit") or {}).get("report_sha256")
                        for o in author["observations"] if o["type"] == "tool" and o["payload"].get("ok")
                        and (o["payload"].get("data") or {}).get("tool_name") == "files.write"}
            if not passed and not (self.state["team_options"].get("code_review_only") and not author.get("review_task_id")
                                   and all(r["sha256"] in internal for r in author["artifact_refs"])):
                continue
            for coder in tasks.values():
                target = coder["input"]
                if (target["assigned_agent"] != "coder" or target["scope_id"] != scope or coder["status"] != "READY"
                        or target["parent_task_id"] != brief["parent_task_id"]):
                    continue
                seen = {canonical_json((o["payload"].get("data") or {}).get("artifact_ref")) for o in coder["observations"]
                        if o["payload"].get("ok") and (o["payload"].get("data") or {}).get("tool_name") == "files.read"}
                for ref in author["artifact_refs"]:
                    if ref["media_type"] not in {"text/plain", "text/markdown"} or canonical_json(ref) in seen:
                        continue
                    self._check_refs([ref], scope)
                    if ref not in target["inputs"]:
                        target["inputs"].append(ref)
                    inp = TaskInput.model_validate(target)
                    row = pinned_read(self.tools, inp, ref).model_dump(mode="json")
                    coder["observations"].append(row)
                    self._register_source_events(inp, [row])
                    changed = True
        return changed

    def _context(self, task):
        ctx = super()._context(task)
        inp = TaskInput.model_validate(task["input"])
        profile = self.state["scenario"]
        actor = next(a for a in profile["actors"] if a["slot"] == inp.assigned_agent)
        # Private/shared scopes do not inherit the original group's transcript.
        ctx.scenario = {**profile, **actor, "formal_review_enabled": self.state["review"],
                        "require_reviewed_code": self.state["team_options"].get("require_reviewed_code", False)}
        if (self.state["team_options"].get("code_acceptance") and inp.scope_id == profile["scope_id"]):
            ctx.scenario["code_acceptance"] = self.state["team_options"]["code_acceptance"]
        ctx.scenario["input_filenames"] = {ref.artifact_id: name for ref in inp.inputs
            if (name := self.state["artifacts"].get(f"{ref.artifact_id}:{ref.version}", {}).get("filename"))}
        for key in ("supplied_assignment", "delivered_source_receipts"):
            if key in task:
                ctx.scenario[key] = task[key]
        ctx.scenario["source_mode"] = self.state["team_options"].get("source_mode", "web")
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
            members = self.state["scopes"][inp.scope_id]
            ctx.scenario["team_tool_access"] = {row["slot"]: self.tools.catalog(row["slot"])
                                                for row in profile["actors"] if row["slot"] in members}
            ctx.scenario["open_children"] = self._open_children(task)
            if self.state["team_options"].get("learn_memory") is True:
                ctx.scenario["learn_memory"] = True
        ctx.messages = [m for m in ctx.messages if _prompt_message(m)]
        if self.state["team_options"].get("source_mode") == "local_only" and inp.assigned_agent in {"researcher", "reviewer"}:
            # The current assignment is already in TaskInput. Include later
            # requester changes, without treating a previous run's verdict as input.
            posted = next((m for m in self.state["messages"] if m["sender"] == "human"
                           and not m["message_id"].startswith("history-")), {})
            ctx.messages = [m for m in ctx.messages if m.message_id != posted.get("message_id")
                            and not m.message_id.startswith("history-")]
            if inp.assigned_agent == "researcher":
                rejected = _rejected_hashes(task)
                for obs in ctx.observations:
                    data = obs.payload.get("data", {})
                    if data.get("tool_name") == "files.write" and data.get("sha256") in rejected:
                        # Preserve the original audit on disk. A returned version
                        # no longer authorizes automatic export of unchanged bytes.
                        obs.payload = {**obs.payload, "data": {k: v for k, v in data.items()
                                       if k != "validated_proposal_audit"}}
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
        scope = parent["input"]["scope_id"]
        if kind == "delegate" and not payload.get("existing_child_task_id"):
            refs = self._assignment_inputs(payload["target_agent"], scope, payload["input_refs"])
            proposed = {_assignment_key(payload["target_agent"], payload["goal"], payload["acceptance"],
                                        refs, [])}
        elif kind == "plan":
            proposed = {_assignment_key(item["proposed_agent"], item["goal"], item["acceptance"],
                                        self._assignment_inputs(item["proposed_agent"], scope, item["input_refs"]),
                                        [dep["task_id"] for dep in item["depends_on"]])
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

    def _verified_release(self, scope, refs):
        delivered = {canonical_json(r) for r in refs}
        if len({r["artifact_id"] for r in refs}) != len(delivered):
            return False
        required = {canonical_json(r) for r in refs if r["media_type"] in CODE_MEDIA}
        if not required:
            return False
        approved = set()
        for review in self.state["tasks"].values():
            payload = review.get("formal_review") or {}
            if (review["status"] != "DONE" or not review.get("review_of") or payload.get("verdict") != "pass"
                    or review["input"]["scope_id"] != scope or review["input"]["assigned_agent"] != "reviewer"):
                continue
            author = self.state["tasks"][review["review_of"]]
            versions = review["input"]["inputs"]
            reviewed_code = {canonical_json(r) for r in versions if r["media_type"] in CODE_MEDIA}
            if (not reviewed_code or not all(canonical_json(r) in delivered for r in versions)
                    or author["input"]["assigned_agent"] != "coder" or author["input"]["scope_id"] != scope
                    or author["review_task_id"] != review["input"]["task_id"]
                    or author["status"] != "DONE" or author["artifact_refs"] != versions
                    or versions != payload["reviewed_artifacts"]):
                continue
            evidence = code_evidence(TaskInput.model_validate(review["input"]),
                                     AgentContext(observations=review["observations"]), snapshot_tests=True)
            if (evidence["passed"] == evidence["code_expected"] and not evidence["failed"]
                    and set(payload["evidence_event_ids"]).intersection(evidence["tests"])):
                approved.update(reviewed_code)
        return required == approved

    def _pending_answers(self):
        consumed = set(self.state["consumed_replies"])
        return any(path.stem not in consumed for path in self.store.inbox_dir(self.state["run_id"]).glob("*.json"))

    def _receive_answers(self):
        if not self._pending_answers():
            return []
        start = len(self.state["events"])
        self._consume_inbox()
        return [event for event in self.state["events"][start:] if event["type"] == "human_reply"]

    def _supersede_if_updated(self, task, path, kind, result=None):
        answered = self._receive_answers()
        updated = apply_updates(self, path)
        if not updated and not answered:
            return False
        scope = task["input"]["scope_id"]
        clarifications = [e for e in answered if e["scope_id"] == scope and e["data"]["decision"] is None]
        group_action = bool(clarifications) or (updated and scope == self.state["scenario"]["scope_id"])
        if group_action:
            if result:
                self._event("role_step", task["input"]["task_id"], task["input"]["scope_id"],
                            execution_id=result.execution_id, usage=result.usage.model_dump(),
                            elapsed_ms=result.elapsed_ms, superseded=True,
                            error_code=result.error.code if result.error else None)
            self._event("in_flight_action_superseded", task["input"]["task_id"], scope, kind=kind,
                        **({"update_id":self.state["applied_updates"][-1]} if updated else {}),
                        **({"reply_request_ids":[e["data"]["request_id"] for e in clarifications]} if clarifications else {}))
            task["status"] = "READY" if task["accepted"] else "OFFERED"
        self._save()
        return group_action

    def _supersedes_role_receipt(self, task, result):
        run_id = self.state["run_id"]
        if not has_pending(self.state, self.store.run_dir(run_id) / "updates.json") and not self._pending_answers():
            return False
        with update_lock(self.store, run_id) as path:
            return self._supersede_if_updated(task, path, result.reply.kind if result.ok else "failed_step", result)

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
        coordinator_retry = coordinator and (code, cause) in {
            ("TIMEOUT", "timeout"), ("BUDGET_EXCEEDED", "output_truncated")}
        if code != "MODEL_ERROR" and not coordinator_retry:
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
            # Submission already owns the update lock. Only advance child dependencies here.
            while self._reconcile_children():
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
        # Admission and committing a terminal decision share this short lock.
        # No model or execution-service call occurs while it is held.
        with update_lock(self.store, self.state["run_id"]) as path:
            if self._supersede_if_updated(task, path, reply["kind"]):
                return
            self._apply_team_action(task, reply)
            if task["input"]["task_id"] == self.state["root_task_id"] and task["finished_at"] is not None:
                self._save()

    def _apply_team_action(self, task, reply):
        kind, payload = reply["kind"], reply["payload"]
        opts = self.state["team_options"]
        lesson = reply["resume_state"].pop(LESSON_KEY, None)
        if task["input"]["assigned_agent"] == "coordinator" and kind == "submit":
            opened = self._open_children(task)
            if opened:
                self._defer_submission(task, reply, opened)
                if opts.get("require_reviewed_code") and task["status"] == "WAITING_CHILD":
                    self._event("delivery_waits_for_children", task["input"]["task_id"], task["input"]["scope_id"],
                                active_children=task["wait_for"])
                return
        if kind == "submit" and opts.get("require_reviewed_code") and task["input"]["assigned_agent"] == "coder":
            refs = [r for r in payload["artifact_refs"] if r["media_type"] in CODE_MEDIA]
            records = [self.state["artifacts"].get(f"{r['artifact_id']}:{r['version']}", {}) for r in refs]
            if any(row.get("artifact_io") != "gateway" or row.get("source_task_id") != task["input"]["task_id"]
                   for row in records):
                event = self._event("code_export_missing", task["input"]["task_id"], task["input"]["scope_id"])
                self._observation(task, event, "error", "error", {"code": "MISSING_CODE_EXPORT",
                    "message": "Stage the exact candidate bytes in your workspace using files.write, export the file, "
                               "and test the exported version before submitting it for formal QA."}, [event])
                task["status"] = "READY"
                return
            if refs and opts.get("run_entry"):
                attempts = [r for r in self.state["requests"].values() if r["type"] == "tool"
                            and r["task_id"] == task["input"]["task_id"] and r["payload"]["tool_name"] == "code.run"
                            and r["payload"]["arguments"].get("entry") == opts["run_entry"]
                            and (r.get("result") or {}).get("data", {}).get("artifact_refs") == payload["artifact_refs"]]
                if not attempts:
                    super()._apply(task, {"kind": "tool", "resume_state": reply["resume_state"],
                        "payload": {"tool_name": "code.run",
                                    "arguments": {"entry": opts["run_entry"], "artifact_refs": payload["artifact_refs"]}}})
                    self._event("release_entry_requested", task["input"]["task_id"], task["input"]["scope_id"],
                                request_id=task["pending_request_id"])
                    return
                result = attempts[-1]["result"]
                if not result.get("ok") or result.get("truncated") or result["data"].get("exit_code") != 0:
                    self._finish(task, "BLOCKED", "The requested entry point did not run successfully on this candidate.")
                    return
        if (kind == "submit" and self.state["review"] and task["input"]["assigned_agent"] == "coordinator"
                and task["input"]["task_id"] == self.state["root_task_id"]
                and (opts.get("require_reviewed_code") or (self.tools.code_runner is not None
                     and any(r["media_type"] in CODE_MEDIA for r in payload["artifact_refs"])))
                and not self._verified_release(task["input"]["scope_id"], payload["artifact_refs"])):
            event = self._event("release_evidence_missing", task["input"]["task_id"], task["input"]["scope_id"])
            self._observation(task, event, "error", "error", {"code": "MISSING_REVIEWED_CODE",
                "message": "Release incomplete. Assign the candidate to Coder for execution, tests and submission. "
                           "The framework routes that version to formal QA and returns issues to Coder. "
                           "Deliver the exact accepted Coder export after a passing independent test. "
                           "If the prerequisite is unavailable, report the task blocked."}, [event])
            task["status"] = "READY"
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
                    reasons = [self.state["tasks"][key] for key in failed]
                    detail = " ".join(f"{row['input']['assigned_agent']}: {row.get('error') or row['status']}"
                                      for row in reasons)[:500]
                    if not self._ask_on_stall(task, detail):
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
        if (kind == "fail" and payload["error_code"] in {"DEPENDENCY_FAILED", "NOT_FOUND"}
                and self._ask_on_stall(task, payload["message"])):
            return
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

    def _ask_on_stall(self, task, reason):
        if (self.state["team_options"].get("on_stall") != "ask" or task["input"]["assigned_agent"] != "coordinator"
                or task["input"]["task_id"] != self.state["root_task_id"] or task.get("stall_help_requested")
                or task["step_seq"] >= self.state["budget"]["max_steps"]):
            return False
        question = (f"Work on “{task['input']['goal'][:140]}” needs your input. The team reported: {reason[:500]}. "
                    "What additional information, corrected input, or change of scope should the team use?")
        self._ask(task, {"question_type": "clarification", "question": question, "options": []})
        task["stall_help_requested"] = True
        self._event("human_help_requested", task["input"]["task_id"], task["input"]["scope_id"],
                    request_id=task["pending_request_id"], reason=reason[:500])
        return True

    def _needs_review(self, task, payload):
        if self.state["team_options"].get("code_review_only") and task["input"]["assigned_agent"] != "coder":
            return False
        refs = payload["artifact_refs"]
        if not refs or task["input"]["assigned_agent"] == "reviewer" or not super()._needs_review(task, payload):
            return False
        if (not task["children"] or task["review_task_id"]
                or self.state["team_options"].get("require_reviewed_code") and task["input"]["assigned_agent"] == "coder"):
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
            verdict = review.get("formal_review") or {}
            if (verdict.get("verdict") == "pass" and verdict.get("reviewed_artifacts") == checked["inputs"]
                    and checked["scope_id"] == task["input"]["scope_id"]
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
        if reply.answer and inp.scope_id == self.state["scenario"]["scope_id"]:
            root = self.state["tasks"][self.state["root_task_id"]]
            if root is not task and annotated not in root["input"]["acceptance"]:
                root["input"]["acceptance"].append(annotated)
            distribute_amendment(self, root, inp.scope_id,
                {"update_id": reply.reply_id, "content": annotated, "provenance": reply.provenance},
                amended.messages[-1], event_id, already_observed=task)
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
        response = request.get("result") or {}
        agent = task["input"]["assigned_agent"]
        tool = request["payload"]["tool_name"]
        guarded_write = (self.state["team_options"].get("source_mode") == "local_only" and
                         agent == "researcher" and tool == "files.write")
        coder_binding = agent == "coder" and tool in {"artifacts.import", "files.read", "code.run", "code.test"}
        if response.get("ok") is not False or not (guarded_write or coder_binding):
            return
        completed = [self.state["requests"][ob["request_id"]] for ob in task["observations"]
                     if ob["type"] == "tool" and ob["request_id"] in self.state["requests"]]
        if len(completed) < 2:
            return
        previous = completed[-2]
        first = previous.get("result") or {}
        if (first.get("ok") is False and first.get("error") == response.get("error")
                and previous["payload"] == request["payload"]):
            reason = response["error"]["message"]
            if coder_binding:
                correction = ("Use the current available_refs alias or the complete exact ArtifactRef from this "
                              "task. Match filename, media type and version. For a fresh copy, import into '.' "
                              "or read and stage the exact bytes before exporting.")
                if not any(o["type"] == "error" and o["payload"].get("repeated_tool") == request["payload"]
                           for o in task["observations"]):
                    event = self._event("tool_recovery", task["input"]["task_id"], task["input"]["scope_id"])
                    self._observation(task, event, "error", "error", {"message": correction,
                                      "repeated_tool": request["payload"]}, [event])
                else:
                    self._finish(task, "BLOCKED", f"{tool} still failed after binding feedback. {reason}")
            else:
                self._finish(task, "BLOCKED", "Repeated identical report write failed twice. " + reason)
            self._save()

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
        source_mode = validate_source_mode(options.get("source_mode", "web"))
        registry = build_team_registry(ModelCoordinator(), ModelPersona(), actors=scenario["actors"], source_mode=source_mode)
        if options.get("author") or options.get("report"):
            required = "researcher" if options.get("author") else "reviewer"
            if any(a["slot"] == required and a.get("implementation", required) != required for a in scenario["actors"]):
                raise ValueError(f"This profile does not assign the professional {required} to the selected slot.")
        runner = self.code_runner if real else None
        if runner is None and self.settings.code_runner_socket is not None:
            from .code_runner import VerifiedCodeRunner
            runner = VerifiedCodeRunner.connect(self.settings.code_runner_socket)
        gateway = PhaseToolGateway(self.settings.data_dir, code_runner=runner,
            network=real and source_mode == "web" and options.get("web_search", True),
            publication_target=self.publication_target if real else None,
            local_policy_hash=getattr(registry.resolve("researcher"), "evidence_policy_hash", None)
            if source_mode == "local_only" else None)
        model = (TrustedModelClient(replace(self.settings, mode="real"), self.ledger)
                 if real else MockModelClient([]))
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
                "assigned_agent": "reviewer" if options.get("report") else options.get("author", "coordinator"),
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
        state = self.snapshot(run_id)
        if not state.get("scenario"):
            raise ValueError("A team assignment is required.")
        return enqueue_answer(self.store, run_id, state["scenario"]["scope_id"], request_id, answer=answer,
                              decision=decision, action_hash=action_hash, provenance=provenance)

    def artifact(self, source_run_id, ref, scope_id):
        ref = ArtifactRef.model_validate(ref).model_dump()
        _publication(self.store, source_run_id, ref, scope_id)
        return PhaseToolGateway(self.settings.data_dir).inspect(ref, scope_id)
