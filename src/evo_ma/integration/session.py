"""Durable group membership and ordered assignments over authoritative run snapshots."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from evo_ma.contracts import Message, ROLES, TERMINAL_STATUSES, canonical_json
from evo_ma.runtime.store import atomic_json, safe_id
from .case_options import validate_options
from .group_updates import requester_is_in_share
from .public_files import describe, public_name
from .requester_delivery import check_transition, delivery_review, review_messages


class SessionBusyError(RuntimeError):
    """Another team process already holds the group's writer lock."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _provenance(value):
    if value not in {"human", "proxy-rehearsal"}:
        raise ValueError("Requester provenance must be human or proxy-rehearsal")
    return value


def _visible_artifact(ref, snapshot, scope):
    if not isinstance(ref, dict):
        return False
    record = snapshot["artifacts"].get(f"{ref.get('artifact_id')}:{ref.get('version')}")
    return bool(record and record["ref"] == ref and scope in record["scopes"])


def _public_content(message):
    """Project saved agent tool announcements without copying workspace arguments."""
    if message["sender"] in {"system", "human"}:
        return message["content"]
    try:
        action = json.loads(message["content"])
    except ValueError:
        return message["content"]
    if isinstance(action, dict) and action.get("kind") == "tool":
        payload = action.get("payload", {})
        if isinstance(payload, dict) and "arguments" in payload:
            return canonical_json({"kind":"tool", "payload":{"tool_name":payload.get("tool_name")}})
    return message["content"]


def _public_evidence(snapshot, scope, actor_by_task):
    """Allowlist controller metadata. Workspace bytes, tool arguments and memory text stay private."""
    memory, receipts, tool_events = [], [], {}
    for event in snapshot.get("events", []):
        task_id = event["task_id"]
        if event["scope_id"] != scope or task_id not in actor_by_task:
            continue
        data = event["data"]
        metadata = {"event_id":event["event_id"], "task_id":task_id, "actor_id":actor_by_task[task_id]}
        if event["type"] == "memory_formed":
            memory.append({**metadata, "operation":"formed", "memory_ids":[data["memory_id"]],
                           "source_event_id":data.get("source_event_id"), "provenance":data.get("provenance")})
        elif event["type"] == "role_step" and data.get("retrieved_memory_ids"):
            memory.append({**metadata, "operation":"retrieved", "memory_ids":data["retrieved_memory_ids"]})
            if data.get("model_memory_ids"):
                memory.append({**metadata, "operation":"presented_to_model", "memory_ids":data["model_memory_ids"]})
        elif event["type"] == "tool_receipt":
            tool_events[(task_id, data["request_id"])] = event["event_id"]
    for request in snapshot["requests"].values():
        task_id = request["task_id"]
        if request["type"] != "tool" or request["scope_id"] != scope or task_id not in actor_by_task:
            continue
        request_id = request["request_id"]
        tool_name = request["payload"]["tool_name"]
        receipt = request.get("result") or {}
        verified = (request["status"] == "DONE" and receipt.get("request_id") == request_id
                    and (task_id, request_id) in tool_events)
        row = {"request_id":request_id, "task_id":task_id, "actor_id":actor_by_task[task_id],
               "tool_name":tool_name, "status":request["status"],
               "event_id":tool_events.get((task_id, request_id)), "ok":None, "artifact_refs":[]}
        if verified:
            row.update(ok=receipt["ok"], elapsed_ms=receipt.get("elapsed_ms"),
                       truncated=receipt.get("truncated"), error_code=(receipt.get("error") or {}).get("code"))
            if receipt["ok"]:
                refs = receipt.get("artifact_refs", [])
                row["artifact_refs"] = [r for r in refs if _visible_artifact(r, snapshot, scope)]
                opened = receipt.get("data", {}).get("artifact_ref")
                if tool_name in {"files.read", "artifacts.import"} and _visible_artifact(opened, snapshot, scope):
                    row["opened_artifact"] = opened
        receipts.append(row)
    return memory, receipts


@contextmanager
def _locked(directory: Path, *, wait=False):
    if directory.is_symlink():
        raise ValueError("Session directory cannot be a symbolic link")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / "writer.lock").open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SessionBusyError("Another team command owns the session; retry after it completes") from exc
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class Sessions:
    """One active assignment per group. Session and run IDs have different lifetimes."""

    def __init__(self, data_dir, engine):
        self.directory = Path(data_dir) / "sessions"
        self.engine = engine
        self._classrooms = {}

    def _classroom(self, session_id):
        if session_id not in self._classrooms:
            with self._path(session_id).open(encoding="utf-8") as handle:
                native = json.load(handle).get("runtime") == "prompt-native"
            if native:
                from .native_api import ClassroomSession
                self._classrooms[session_id] = ClassroomSession(self, session_id)
            else:
                self._classrooms[session_id] = None
        return self._classrooms[session_id]

    def _path(self, session_id):
        directory = self.directory / safe_id(session_id)
        if directory.is_symlink():
            raise ValueError("Session directory cannot be a symbolic link")
        return directory / "session.json"

    def _load(self, session_id):
        with self._path(session_id).open(encoding="utf-8") as handle:
            state = json.load(handle)
        if state["scenario"]["session_id"] != session_id or state["version"] != 1:
            raise ValueError("Inconsistent session file")
        return state

    def check_deployment(self, state):
        if state.get("runtime") == "prompt-native":
            self._classroom(state["session_id"]).team.space(state)
            return
        if expected := state.get("role_launcher_sha256"):
            from .role_process import verified_role_launcher
            if verified_role_launcher(self.engine.settings.team_role_launcher) != expected:
                raise ValueError("Use the original team's verified launcher to retain the members' private workspaces.")

    def create(self, scenario, mode, *, source_mode=None, private_agent=None, require_delivery_approval=None,
               role_launcher_digest=None, task_queue=None, task_count=None, session_seconds=None,
               max_revisions=2, max_clarifications=2, max_recoveries=None, leader_id=None):
        native = (scenario.get("runtime") == "prompt-native"
                  or any("slot" not in member for member in scenario["actors"])
                  or (mode == "live" and (scenario.get("profile") != "equipment" or "source_sha256" in scenario)))
        if source_mode is None:
            source_mode = "local_only" if native else "web"
        if mode not in {"offline", "live"} or source_mode not in {"local_only", "web"}:
            raise ValueError("Unknown team mode or source mode")
        if native and max_recoveries is not None and max_recoveries != max_revisions:
            raise ValueError("Use max_revisions for the instructor team's bounded revision loops")
        if leader_id is not None and not native:
            raise ValueError("Pass an instructor roster to clarify the leader by actor ID")
        if task_queue is not None and (not isinstance(task_queue, (list, tuple)) or
                any(not isinstance(goal, str) or not goal.strip() for goal in task_queue)):
            raise ValueError("Provide an ordered collection of nonempty task prompts")
        queue = [goal.strip() for goal in (task_queue or [])]
        if task_count is None and queue:
            task_count = len(queue)
        if task_count is not None and (type(task_count) is not int or task_count < 1 or
                                       (queue and len(queue) != task_count)):
            raise ValueError("Task count must be positive and match the supplied packet")
        if not native and session_seconds is None and task_count is not None:
            session_seconds = 600
        if session_seconds is not None and (type(session_seconds) is not int or session_seconds <= 0):
            raise ValueError("Session seconds must be a positive integer")
        if max_recoveries is None:
            max_recoveries = max_revisions
        if any(type(n) is not int or n < 0 for n in (max_revisions, max_clarifications, max_recoveries)):
            raise ValueError("Round limits must be nonnegative integers")
        if private_agent and (task_count or session_seconds):
            raise ValueError("A presentation task schedule needs a group session")
        session_id = scenario["session_id"]
        if scenario["scope_id"] != "group:" + session_id or "private_agent" in scenario:
            raise ValueError("Session ID and group scope must match")
        if native:
            if private_agent is not None:
                raise ValueError("Create the group first, then use ask_private with the instructor actor ID")
            if require_delivery_approval is False:
                raise ValueError("Instructor teams require an explicit signature or continue-unsigned decision")
            if role_launcher_digest is not None:
                raise ValueError("Set team_role_launcher to the verified instructor deployment instead of passing a legacy digest")
            from .native_api import ClassroomSession
            group = ClassroomSession(self, session_id)
            view = group.create(scenario, mode, queue, task_count, session_seconds, source_mode,
                                max_revisions, max_clarifications, leader_id)
            self._classrooms[session_id] = group
            return view
        if private_agent is not None:
            if private_agent not in ROLES or not any(a["slot"] == private_agent for a in scenario["actors"]):
                raise ValueError("Select a registered role for a private conversation")
            scenario = {**scenario, "scope_id": f"private:{private_agent}:{session_id}", "private_agent": private_agent}
        path = self._path(session_id)
        with _locked(path.parent):
            if path.exists():
                raise ValueError("Session already exists")
            state = {"version":1, "scenario":scenario, "mode":mode, "source_mode":source_mode,
                     "created_at":_now(), "runs":[]}
            if not private_agent:
                state["workflow_policy"] = {"max_revisions":max_revisions, "max_clarifications":max_clarifications,
                                            "max_recoveries":max_recoveries,
                                            "task_count":task_count, "session_seconds":session_seconds}
            if queue:
                state["task_queue"] = queue
            if role_launcher_digest:
                state["role_launcher_sha256"] = role_launcher_digest
            if mode == "live" and not private_agent:
                state["learn_from_outcomes"] = True
            if task_count or require_delivery_approval or (require_delivery_approval is None and mode == "live" and not private_agent):
                state["require_delivery_approval"] = True
            atomic_json(path, state)
        return {"session_id":session_id, "mode":mode, "source_mode":source_mode, "status":"CREATED", "scenario":scenario,
                "workflow_policy":state.get("workflow_policy", {})}

    def _snapshot(self, state, entry):
        from .requirement_sheet import original_goal
        snapshot = self.engine.snapshot(entry["run_id"])
        scope = state["scenario"]["scope_id"]
        root = snapshot["tasks"][snapshot["root_task_id"]]["input"]
        if (snapshot["run_id"] != entry["run_id"] or root["scope_id"] != scope
                or original_goal(snapshot) != entry["goal"] or snapshot.get("scenario") != state["scenario"]
                or snapshot.get("mode") != {"live":"real", "offline":"mock"}[state["mode"]]):
            raise ValueError("Stored run does not belong to this session assignment")
        return snapshot

    def _project_run(self, state, entry):
        scope = state["scenario"]["scope_id"]
        actors = {a["slot"]:a["actor_id"] for a in state["scenario"]["actors"]}
        run_id = entry["run_id"]
        result = {"run_id":run_id, "goal":entry["goal"], "provenance":entry["provenance"],
                  "assigned_at":entry["assigned_at"], "status":"REGISTERED", "messages":[],
                  "tasks":[], "artifacts":[], "pending_requests":[], "execution_time_s":None,
                  "grading":"ungraded", "imported_artifacts":[], "memory_events":[], "tool_receipts":[]}
        try:
            snapshot = self._snapshot(state, entry)
        except FileNotFoundError:
            return result
        result.update({key:snapshot.get(key) for key in ("status","started_at","finished_at","execution_time_s","grading")})
        result["assignment_id"] = entry.get("assignment_id", run_id)
        result["task_number"] = entry.get("task_number")
        result["revision_round"] = entry.get("revision_round", 0)
        from .assignment_sequence import continuation_counts
        result.update(continuation_counts(state, entry))
        if snapshot.get("revision_workflow"):
            from .assignment_sequence import public_revision
            result["revision_workflow"] = public_revision(snapshot["revision_workflow"], snapshot, scope)
        result["review_check_ins"] = [
            {"event":e["type"], "at":e["timestamp"], "task_id":e["task_id"], **e["data"]}
            for e in snapshot.get("events", []) if e["scope_id"] == scope
            and e["type"] in {"leader_review_check_in", "review_escalated"}
        ]
        result["real_isolation_verified"] = snapshot.get("real_isolation_verified", False)
        result["audit_gaps"] = snapshot.get("audit_gaps", 0)
        result["applied_updates"] = list(snapshot.get("applied_updates", []))
        if scope == snapshot["scenario"]["scope_id"] and snapshot.get("requirement_sheet"):
            from .requirement_sheet import current
            result["requirement_sheet"] = current(snapshot["requirement_sheet"])
            from .requester_answers import response_context
            if answers := response_context(snapshot, scope):
                result["requester_responses"] = answers
        slot_by_task = {}
        staged = {}
        for task in snapshot["tasks"].values():
            data = task["input"]
            if data["scope_id"] != scope:
                continue
            slot = data["assigned_agent"]
            slot_by_task[data["task_id"]] = slot
            refs = task.get("artifact_refs", [])
            result["tasks"].append({
                "task_id":data["task_id"], "parent_task_id":data["parent_task_id"],
                "task_kind":data["task_kind"], "actor_id":actors[slot], "slot":slot, "goal":data["goal"],
                "acceptance":data.get("acceptance", []), "status":task["status"],
                **({"requirement_version":task["requirement_version"]} if "requirement_version" in task else {}),
                "summary":task.get("summary"), "error":task.get("error"), "inputs":data.get("inputs", []),
                "artifact_refs":refs,
                **({"work_order":task["work_order"]} if task.get("work_order") else {}),
                **({"dependencies":[key for key in task["dependencies"]
                                    if snapshot["tasks"].get(key, {}).get("input", {}).get("scope_id") == scope]}
                   if task.get("dependencies") else {}),
                **({"formal_review": task["formal_review"]} if "formal_review" in task else {}),
            })
            if task["status"] == "DONE" and data["task_id"] == snapshot["root_task_id"]:
                for ref in refs:
                    key = f"{ref['artifact_id']}:{ref['version']}"
                    manifest = snapshot["artifacts"].get(key)
                    if (manifest and manifest["ref"] == ref and scope in manifest["scopes"]
                            and manifest.get("artifact_io") != "requester"):
                        staged[key] = {"source_run_id":run_id, "ref":ref}
        result["artifacts"] = list(staged.values())
        if state.get("require_delivery_approval") and result["status"] not in TERMINAL_STATUSES:
            from .reviewed_delivery import stage
            if reviewed := stage(snapshot, scope):
                reviewed["documents"] = describe(reviewed["documents"], snapshot, scope)
                result["reviewed_stage"] = reviewed
        if state.get("require_delivery_approval") and result["status"] == "DONE":
            result["delivery_review"] = delivery_review(state["scenario"]["session_id"], entry,
                snapshot["tasks"][snapshot["root_task_id"]], snapshot["artifacts"], result["artifacts"])
            result["delivery_review"]["documents"] = describe(result["delivery_review"]["documents"], snapshot, scope)
            if workflow := result.get("revision_workflow"):
                result["delivery_review"]["file_reviews"] = workflow["latest_decisions"]
        result["imported_artifacts"] = [item for item in snapshot.get("imported_artifacts", [])
                                        if _visible_artifact(item["ref"], snapshot, scope)]
        actor_by_task = {key:actors[slot] for key, slot in slot_by_task.items()}
        result["memory_events"], result["tool_receipts"] = _public_evidence(snapshot, scope, actor_by_task)
        for message in snapshot["messages"]:
            if message["scope_id"] != scope or message["message_id"].startswith("history-"):
                continue
            slot = message["sender"]
            # IDs generated by the Dispatcher are local to a run. Prefix a
            # stable digest when these messages become inputs to another run.
            identifier = hashlib.sha256((run_id + "\0" + message["message_id"]).encode()).hexdigest()
            result["messages"].append({
                "message_id":"history-" + identifier, "source_message_id":message["message_id"],
                "run_id":run_id, "scope_id":scope, "slot":slot, "actor_id":actors.get(slot, slot),
                "content":_public_content(message),
                "provenance":message.get("provenance") or snapshot.get("message_provenance", {}).get(message["message_id"])
                             or (entry["provenance"] if slot == "human" and message["content"] == entry["goal"] else slot),
            })
        if review := result.get("delivery_review"):
            result["messages"].extend(review_messages(review, scope, actors["coordinator"]))
        if reviewed := result.get("reviewed_stage"):
            for item in reviewed["documents"]:
                ref = item["ref"]
                key = f"stage-{run_id}-{item['review_task_id']}-{ref['artifact_id']}-{ref['version']}"
                row = item["file_review"]
                label = "requested edits" if row.get("review_scope") == "requested_edits" else "file"
                notice = (f"Interim file available: {item['name']} ({item['download_name']}). Independent {label} "
                          f"review: {row['verdict']}. {row['reason']} {row.get('reservation', '')}").strip()
                if item.get("pending_owner_handoff"):
                    notice += " Commissioned owner handoff pending: " + ", ".join(item["pending_owner_handoff"]) + "."
                result["messages"].append({"message_id":"history-"+key, "source_message_id":key, "run_id":run_id,
                    "scope_id":scope,"slot":"coordinator","actor_id":actors["coordinator"],
                    "content":notice, "provenance":"delivery-workflow"})
        for request in snapshot["requests"].values():
            request_scope = request["scope_id"]
            approved_share = requester_is_in_share(snapshot, request_scope)
            if request["type"] == "human" and request["status"] == "PENDING" and (request_scope == scope or approved_share):
                item = {k:request.get(k) for k in ("request_id","task_id","payload","deadline_epoch")}
                item["actor_id"] = actors[snapshot["tasks"][request["task_id"]]["input"]["assigned_agent"]]
                if approved_share:
                    item["scope_id"] = request_scope
                ref = request["payload"].get("action_ref")
                if ref:
                    item["prepared_action"] = snapshot["actions"][ref]["action"]
                if getattr(self.engine, "store", None):
                    from .question_dialogue import status_for
                    item.update(status_for(self.engine.store, run_id, item["request_id"]))
                result["pending_requests"].append(item)
        if entry.get("deferred_revision"):
            result["deferred_revision"] = entry["deferred_revision"]
            for item in entry.get("deferred_feedback", []):
                result["messages"].append({"message_id":"history-"+item["receipt_id"],
                    "source_message_id":item["receipt_id"], "run_id":run_id,"scope_id":scope,
                    "slot":"human","actor_id":"human","provenance":"human","content":item["feedback"],
                    "intended_recipients":item["intended_recipients"],"assignment_only":item["assignment_id"],
                    "delivery_id":item["delivery_id"], "dispatch_status":item["dispatch_status"]})
        if state.get("require_delivery_approval") and result["status"] in TERMINAL_STATUSES and not result.get("delivery_review"):
            from .assignment_sequence import checkpoint
            result["current_result"] = checkpoint(entry, snapshot, scope)
            partial = result["current_result"]
            partial["documents"] = describe(partial["documents"], snapshot, scope)
            if (receipt := entry.get("interim_receipt")) and receipt["delivery_id"] == partial["delivery_id"]:
                partial["requester_receipt"] = receipt
            if source := entry.get("requester_revision") or entry.get("requester_replan"):
                partial["previous_delivery"] = {k:source[k] for k in ("source_run_id", "delivery_id")}
            unresolved = list(partial["unresolved"])
            unresolved.extend(row["reason"] for row in partial["latest_decisions"] if row["verdict"] != "pass")
            notice = "The assignment stopped. Inspect the available work and outstanding checks."
            if partial["documents"]:
                notice += " You can acknowledge receipt or request a revision of a displayed file."
                notice += " Available versions: " + ", ".join(
                    f"{d['download_name']} ({d.get('submission_state', d['review_verdict'])})" for d in partial["documents"]) + "."
            else:
                notice += " Request the missing work by rejecting with specific feedback."
            if unresolved:
                notice += " " + " ".join(dict.fromkeys(unresolved))[:2000]
            key = "checkpoint-" + partial["delivery_id"]
            result["messages"].append({"message_id":"history-"+key, "source_message_id":key, "run_id":run_id,
                "scope_id":scope, "slot":"coordinator", "actor_id":actors["coordinator"],
                "content":notice, "provenance":"delivery-workflow"})
            if partial["status"] == "ACCEPTED_CURRENT":
                key += "-decision"
                result["messages"].append({"message_id":"history-"+key, "source_message_id":key, "run_id":run_id,
                    "scope_id":scope, "slot":"human", "actor_id":"human",
                    "content":"I accept this interim result with outstanding items.", "provenance":"human"})
            elif partial["status"] in {"CHANGES_REQUESTED", "REJECTED"}:
                key += "-decision"
                reason = (entry.get("delivery_decision") or {}).get("feedback", "")
                result["messages"].append({"message_id":"history-"+key, "source_message_id":key, "run_id":run_id,
                    "scope_id":scope, "slot":"human","actor_id":"human", "provenance":"human",
                    "content":("I decline this interim result. " + reason).strip()})
        if authorization := entry.get("progression_decision"):
            result["progression_decision"] = authorization
            packet = result.get("current_result") or result.get("delivery_review")
            if packet and authorization["delivery_id"] == packet["delivery_id"]:
                if packet.get("status") == "AWAITING_HUMAN":
                    packet.update(status="UNSIGNED", question=None)
                key = "progression-" + packet["delivery_id"]
                result["messages"].append({"message_id":"history-"+key, "source_message_id":key, "run_id":run_id,
                    "scope_id":scope, "slot":"human", "actor_id":"human", "provenance":"human",
                    "content":"I authorize moving on while leaving this result unsigned. " + authorization["feedback"]})
        from .team_clock import project
        project(state, entry, snapshot, result, getattr(self.engine, "store", None))
        return result

    def export(self, session_id):
        if group := self._classroom(session_id):
            return group.status(history=True)
        state = self._load(session_id)
        return {"version":1, "session_id":session_id, "mode":state["mode"], "source_mode":state.get("source_mode", "web"), "scenario":state["scenario"],
                "created_at":state["created_at"],
                "runs":[self._project_run(state, r) for r in state["runs"]]}

    def artifact(self, session_id, artifact_id, version):
        if group := self._classroom(session_id):
            return group.artifact(artifact_id, version)
        exported = self.export(session_id)
        matches = [item for run in exported["runs"] for item in run["artifacts"]
                   if run["status"] == "DONE" and item["ref"]["artifact_id"] == artifact_id
                   and item["ref"]["version"] == version]
        if not matches:
            state = self._load(session_id)
            for entry, projected in zip(state["runs"], exported["runs"]):
                packet = projected.get("current_result") or projected.get("reviewed_stage") or {}
                for item in packet.get("documents", []):
                    ref = item["ref"]
                    if ref["artifact_id"] == artifact_id and ref["version"] == version:
                        files = self._checkpoint_file(state, entry, ref)
                        return {"ref":ref, "files":files, "download_names":{n:public_name(n, ref)["download_name"] for n in files},
                                "status":"interim_result"}
            raise ValueError("Artifact version has no completed delivery in this group")
        if len({item["ref"]["sha256"] for item in matches}) != 1:
            raise ValueError("Conflicting artifact versions in group history")
        record = matches[0]
        files = self.engine.artifact(record["source_run_id"], record["ref"], exported["scenario"]["scope_id"])
        return {"ref":record["ref"], "files":files,
                "download_names":{n:public_name(n, record["ref"])["download_name"] for n in files}}

    def _checkpoint_file(self, state, entry, ref):
        from .assignment_sequence import checkpoint
        from .gateway import PhaseToolGateway
        from .reviewed_delivery import reviewed_documents
        scope = state["scenario"]["scope_id"]
        snapshot = self._snapshot(state, entry)
        if snapshot["status"] in TERMINAL_STATUSES and snapshot["status"] != "DONE":
            documents = checkpoint(entry, snapshot, scope)["documents"]
        elif snapshot["status"] == "DONE":
            documents = [{"ref":r} for r in snapshot["tasks"][snapshot["root_task_id"]].get("artifact_refs", [])
                         if _visible_artifact(r, snapshot, scope)]
        else:
            documents = reviewed_documents(snapshot, scope)
        if not any(item["ref"] == ref for item in documents):
            raise ValueError("Artifact not submitted for this group's interim result")
        return PhaseToolGateway(self.engine.settings.data_dir).inspect(ref, scope)

    def status(self, session_id):
        if group := self._classroom(session_id):
            return group.status()
        state = self._load(session_id)
        if not state["runs"]:
            return {"session_id":session_id, "mode":state["mode"], "source_mode":state.get("source_mode", "web"),
                    "status":"CREATED", "pending_requests":[], "workflow_policy":state.get("workflow_policy", {})}
        return self._status(state)

    def _status(self, state):
        return {"session_id":state["scenario"]["session_id"], "mode":state["mode"], "source_mode":state.get("source_mode", "web"),
                **self._project_run(state, state["runs"][-1])}

    def _prior(self, state, entry):
        messages = []
        artifacts = {}
        for previous in state["runs"]:
            if previous["run_id"] == entry["run_id"]:
                break
            projected = self._project_run(state, previous)
            if projected["status"] not in TERMINAL_STATUSES:
                raise ValueError("An earlier assignment is still active")
            for m in projected["messages"]:
                if "assignment_only" in m and m["assignment_only"] != entry.get("assignment_id",entry["run_id"]):
                    continue
                content = f"[{m['actor_id']}; {m['provenance']}] {m['content']}"
                messages.append(Message(message_id=m["message_id"], sender=m["slot"],
                                        scope_id=m["scope_id"], content=content).model_dump(mode="json"))
            # A request in an earlier transcript is not proof that its artifact exists.
            # Use the same scope-checked root deliveries as the actual input handoff.
            deliveries = projected["artifacts"] if projected["status"] == "DONE" else []
            review = projected.get("delivery_review") or projected.get("current_result")
            if review and review["status"] == "ACCEPTED_CURRENT" and projected.get("current_result"):
                deliveries = [{"ref":item["ref"], "source_run_id":previous["run_id"],
                               "accepted_current":review["delivery_id"]} for item in review["documents"]]
            if review and review["status"] not in {"APPROVED", "ACCEPTED_CURRENT"} and entry.get("revision_of") != previous["run_id"]:
                deliveries = []
            unsigned = [r for r in entry.get("unsigned_inputs",[]) if r["source_run_id"]==previous["run_id"]]
            deliveries = [*deliveries,*unsigned]
            versions = [f"{row['ref']['artifact_id']}@v{row['ref']['version']}" for row in deliveries[:3]]
            if len(deliveries) > len(versions):
                versions.append("…")
            detail = " (" + ", ".join(versions) + ")" if versions else ""
            status = f"Prior run {projected['run_id']} ended {projected['status']}."
            noun = "artifact" if len(deliveries) == 1 else "artifacts"
            outcome = f"{status} This group received {len(deliveries)} {noun}{detail}."
            if review:
                outcome += f" Requester delivery review: {review['status']}."
            if unsigned:
                outcome += " The attached unsigned starting versions require verification for this new assignment."
            messages.append(Message(message_id="history-outcome-" + projected["run_id"], sender="system",
                                    scope_id=state["scenario"]["scope_id"], content=outcome).model_dump(mode="json"))
            for record in deliveries:
                ref = record["ref"]
                key = (ref["artifact_id"], ref["version"], ref["sha256"])
                artifacts.setdefault(key, record)
        return messages, list(artifacts.values())

    def _advance(self, state, entry):
        try:
            snapshot = self._snapshot(state, entry)
        except FileNotFoundError:
            messages, refs = self._prior(state, entry)
            self.engine.create(run_id=entry["run_id"], goal=entry["goal"], scenario=state["scenario"],
                               messages=messages, prior_artifacts=refs, mode=state["mode"],
                               options={**entry["options"], "source_mode":state.get("source_mode", "web"),
                                        "provenance":entry["provenance"],
                                        **({"retry_candidate_runs":entry["retry_candidate_runs"]}
                                           if entry.get("retry_candidate_runs") else {}),
                                        **({"continued_member_edits":entry["continued_member_edits"]}
                                           if entry.get("continued_member_edits") else {}),
                                        **{key:entry[key] for key in ("requester_revision","requester_replan","clock_plan")
                                           if key in entry},
                                        **({"max_clarifications":state["workflow_policy"]["max_clarifications"]}
                                           if state.get("workflow_policy") else {})})
        else:
            if snapshot["status"] in TERMINAL_STATUSES:
                from .planning_memory import pending_learning
                if pending_learning(snapshot):
                    self.engine.finish_learning(entry["run_id"])
                return self._status(state)
        self.engine.advance(entry["run_id"])
        return self._status(state)

    def post(self, session_id, goal, *, run_id=None, options=None, provenance="human", revision_of=None):
        if not isinstance(goal,str) or not goal.strip():
            raise ValueError("The group assignment cannot be empty")
        if group := self._classroom(session_id):
            if revision_of is not None:
                raise ValueError("Use Sessions.review_delivery with revise, feedback and target_ref")
            _provenance(provenance)
            return group.start(goal=goal, run_id=run_id, options=options)
        run_id = safe_id(run_id or "team-" + uuid4().hex)
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            self.check_deployment(state)
            entry = self._register(state, path, goal, run_id, options, provenance, revision_of)
            return self._advance(state, entry)

    def _register(self, state, path, goal, run_id, options, provenance, revision_of):
        from .assignment_sequence import assignment_position, continuation_counts
        from .team_clock import allocate
        session_id = state["scenario"]["session_id"]
        number, root_id, round_number = assignment_position(state, revision_of)
        policy = state.get("workflow_policy", {})
        if policy.get("task_count") and number > policy["task_count"]:
            raise ValueError("The scheduled tasks are complete")
        if state.get("task_queue") and goal.strip() != state["task_queue"][number - 1]:
            raise ValueError("The posted goal must match the current task in the packet")
        options = {} if options is None else options
        if state.get("learn_from_outcomes"):
            options = {"learn_memory": True, **options}
        if state["runs"]:
            previous = self._status(state)
            if previous["status"] not in TERMINAL_STATUSES:
                raise ValueError("Finish the active assignment with reply/resume before posting the next")
            if state.get("require_delivery_approval"):
                check_transition(previous, previous.get("delivery_review") or previous.get("current_result"), goal, revision_of)
        continued = []
        if revision_of is not None:
            if not state.get("require_delivery_approval") or not state["runs"]:
                raise ValueError("No reviewed assignment is available for revision")
            prior = state["runs"][-1]
            decision = prior.get("delivery_decision") or {}
            kind = "requester_revision" if decision.get("status") == "CHANGES_REQUESTED" else "recovery"
            limit = policy.get("max_revisions", 2)
            if kind == "recovery":
                limit = policy.get("max_recoveries", limit)
            if continuation_counts(state, prior)[kind + "_round"] >= limit:
                label = "revision" if kind == "requester_revision" else "recovery"
                raise ValueError(f"This assignment reached its {label} limit. Inspect the current result.")
            explicit_acceptance = options.get("acceptance", [])
            options = {**prior["options"], **options}
            from .revision_work import continued_edits
            snapshot = self._snapshot(state, prior)
            root = snapshot["tasks"][snapshot["root_task_id"]]["input"]
            baseline = explicit_acceptance if snapshot.get("requirement_sheet") else options.get("acceptance", [])
            options["acceptance"] = list(dict.fromkeys([*baseline, *root.get("acceptance", [])]))
            continued = continued_edits(snapshot, root["scope_id"])
            feedback = (prior.get("delivery_decision") or {}).get("feedback")
            if feedback and feedback not in options.get("acceptance", []):
                options["acceptance"] = [*options.get("acceptance", []), feedback]
        source_mode = state.get("source_mode", "web")
        private_agent = state["scenario"].get("private_agent")
        validate_options(state["mode"], options, source_mode, root_agent=private_agent or "coordinator")
        direct_recipient = "reviewer" if "report" in options else options.get("author")
        if private_agent and (options.get("review") or direct_recipient not in (None, private_agent)):
            raise ValueError("A private conversation requires an approved delegation to share work with another role")
        if "source_run_id" in options:
            original = next((r for r in state["runs"] if r["run_id"] == options["source_run_id"]), None)
            if (original is None or self._project_run(state, original)["status"] != "DONE"
                    or original["goal"] != goal.strip()
                    or any(original["options"].get(key, default) != options.get(key, default)
                           for key, default in (("materials", {}), ("acceptance", [])))):
                raise ValueError("The source run must be completed in this team with the same goal, criteria and materials")
        entry = {"run_id":run_id, "goal":goal.strip(), "provenance":_provenance(provenance),
                 "assigned_at":_now(), "options":options, "task_number":number,
                 "assignment_id":root_id or run_id, "revision_round":round_number}
        if revision_of is not None:
            entry["revision_of"] = revision_of
            entry["continuation_kind"] = kind
            if decision.get("status") == "CHANGES_REQUESTED":
                # A missing deliverable has no file to amend. Resume Leader planning
                # with the feedback and the normal verified recovery inputs.
                route = "requester_replan" if decision.get("route") == "replan" else "requester_revision"
                entry[route] = {"source_run_id":prior["run_id"], "delivery_id":decision["delivery_id"],
                    "feedback":decision["feedback"], "max_review_rounds":max(1, policy.get("max_revisions", 2))}
                if "target" in decision:
                    entry[route]["target"] = decision["target"]
            elif prior.get("requester_revision"):
                entry["requester_revision"] = prior["requester_revision"]
            ancestors = {item["run_id"]: item for item in state["runs"]}
            chain = []
            current = prior
            while current and current["run_id"] not in chain:
                chain.append(current["run_id"])
                current = ancestors.get(current.get("revision_of"))
            entry["retry_candidate_runs"] = chain
            if continued:
                entry["continued_member_edits"] = continued
        if revision_of and prior.get("unsigned_inputs"):
            entry["unsigned_inputs"] = prior["unsigned_inputs"]
        elif not revision_of and state["runs"] and state["runs"][-1].get("progression_decision"):
            from .starting_point import select_inputs
            if selected := select_inputs(state, goal, self._project_run, self._snapshot):
                entry["unsigned_inputs"] = selected
        allocate(state, entry, self._snapshot)
        # Coordinate run-id reservations between groups. The group lock
        # remains held; release the short global lock before any model work.
        with _locked(self.directory / ".run-claims"):
            claims = self.directory / ".run-claims" / (run_id + ".json")
            if claims.exists():
                owner = json.loads(claims.read_text(encoding="utf-8"))
                if owner != {"session_id":session_id, "goal":entry["goal"]} or any(
                    r["run_id"] == run_id for r in state["runs"]
                ):
                    raise ValueError("Run ID has already been assigned")
            else:
                try:
                    self.engine.snapshot(run_id)
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError("Run ID already exists")
                atomic_json(claims, {"session_id":session_id, "goal":entry["goal"]})
            state["runs"].append(entry)
            atomic_json(path, state)
        return entry

    def start(self, session_id, *, options=None):
        if group := self._classroom(session_id):
            return group.start(options=options)
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            self.check_deployment(state)
            if not state.get("task_queue"):
                raise ValueError("Load a task packet first or post the current goal")
            if state["runs"]:
                return self._advance(state, state["runs"][-1])
            entry = self._register(state, path, state["task_queue"][0], "team-" + uuid4().hex,
                                   options, "human", None)
            return self._advance(state, entry)

    def git_release(self, session_id, run_id, decision, *, action_hash=None, provenance="human"):
        group = self._classroom(session_id)
        if group is None or provenance != "human":
            raise ValueError("A native Git release requires an explicit human decision.")
        return group.team.git_release(run_id, decision, action_hash)

    def review_delivery(self, session_id, run_id, delivery_id, decision, *, feedback=None, provenance="human", target_ref=None):
        if group := self._classroom(session_id):
            if provenance != "human":
                raise ValueError("Delivery acceptance requires an explicit requester decision")
            if target_ref is not None and decision not in {"revise", "reject"}:
                raise ValueError("Select a target file only when requesting a revision")
            return group.team.review_delivery(run_id, delivery_id, decision, feedback or "", target_ref)
        from .assignment_sequence import assignment_position, continuation_counts
        from .team_clock import TimeBudgetExhausted
        if provenance != "human" or decision not in {"approve", "revise", "accept-current", "acknowledge", "continue-unsigned", "reject"}:
            raise ValueError("Delivery acceptance requires an explicit requester decision")
        feedback = (feedback or "").strip()
        rejected = decision == "reject"
        if rejected and feedback:
            decision = "revise"
        if target_ref is not None and decision != "revise":
            raise ValueError("Select a target file only when requesting a revision")
        if len(feedback.encode()) > 4096 or (decision == "revise" and not feedback):
            raise ValueError("Provide a short explanation of the requested revision")
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            self.check_deployment(state)
            entry = next((r for r in state["runs"] if r["run_id"] == run_id), None)
            if entry is None:
                raise ValueError("Choose the group's current assignment for delivery review")
            statuses = {"approve":"APPROVED", "revise":"CHANGES_REQUESTED", "reject":"REJECTED", "accept-current":"ACCEPTED_CURRENT",
                        "acknowledge":"RECEIVED_INTERIM"}
            statuses["continue-unsigned"] = "CONTINUED_UNSIGNED"
            saved = {"delivery_id":delivery_id, "status":statuses[decision], "feedback":feedback, "provenance":"human"}
            if rejected:
                saved["requester_decision"] = "reject"
            if target_ref is not None:
                saved["target_selector"] = target_ref
            prior = entry.get("delivery_decision")
            progression = entry.get("progression_decision")
            if progression:
                if decision == "continue-unsigned" and all(progression.get(k) == v for k, v in saved.items()):
                    return self._decision_result(state, entry, progression)
                if not prior or not all(prior.get(k) == v for k, v in saved.items()):
                    raise ValueError("This assignment was closed unsigned by the requester.")
            if prior and all(prior.get(key) == value for key, value in saved.items()):
                # A client can retry after losing the response. A registered successor is resumed once.
                return self._decision_result(state, entry, prior)
            if entry is not state["runs"][-1]:
                raise ValueError("Choose the group's current assignment for delivery review")
            projected = self._project_run(state, entry)
            review = projected.get("delivery_review")
            partial = projected.get("current_result")
            selected = review or partial
            if not selected or selected["delivery_id"] != delivery_id:
                raise ValueError("No matching complete delivery or current result is available")
            if decision == "acknowledge":
                if not partial or not partial["documents"] or prior:
                    raise ValueError("Choose a displayed interim result awaiting a requester decision")
                if receipt := entry.get("interim_receipt"):
                    return {**receipt,"run_id":run_id}
                for item in partial["documents"]:
                    self._checkpoint_file(state, entry, item["ref"])
                saved.update(received_at=_now(), documents=[item["ref"] for item in partial["documents"]])
                entry["interim_receipt"] = saved
                atomic_json(path, state)
                return {**saved,"run_id":run_id}
            if prior and prior["status"] == "REJECTED" and decision == "revise":
                entry["rejected_delivery"] = dict(prior)
            elif prior and not (decision == "continue-unsigned" and prior["status"] == "REJECTED"):
                raise ValueError("A different decision was already recorded for this delivery")
            if decision == "reject":
                saved["decided_at"] = _now()
                entry["delivery_decision"] = saved
                atomic_json(path, state)
                return self._decision_result(state, entry, saved)
            if decision == "approve" and (partial or review["status"] == "INCOMPLETE"):
                raise ValueError("No matching complete delivery is available to approve")
            if decision == "approve" and entry.get("deferred_revision"):
                raise ValueError("Outstanding requested changes remain. Use accept-current to accept this version.")
            if decision == "revise" and not partial and review["status"] == "INCOMPLETE" and not rejected:
                raise ValueError("Retry the incomplete assignment or explicitly accept its current result")
            from .requester_rework import interim_target, named_edit_target
            names = list(dict.fromkeys(d["name"] for d in selected["documents"]))
            if (decision == "revise" and (partial or review["status"] == "INCOMPLETE") and target_ref is None
                    and not named_edit_target(feedback, names, single=True)):
                saved["route"] = "replan"
            elif decision == "revise" and (partial or target_ref is not None):
                scope = state["scenario"]["scope_id"]
                if target_ref:
                    aliases = [d["target_selector"] for d in selected["documents"] if d["download_name"] == target_ref]
                    if len(aliases) > 1:
                        raise ValueError("This download name is ambiguous. Use the exact ID@VERSION selector.")
                    if aliases:
                        target_ref = aliases[0]
                target = interim_target(self._snapshot(state, entry), selected["documents"], scope, feedback, target_ref)
                if partial:
                    self._checkpoint_file(state, entry, target)
                else:
                    self.engine.artifact(run_id, target, scope)
                saved["target"] = target
            if decision == "accept-current" and not (partial or entry.get("deferred_revision")):
                raise ValueError("Accept-current applies to an incomplete or limited result")
            if decision not in {"revise", "continue-unsigned"}:
                for item in selected["documents"]:
                    if partial:
                        self._checkpoint_file(state, entry, item["ref"])
                    else:
                        self.engine.artifact(run_id, item["ref"], state["scenario"]["scope_id"])
            number = entry.get("task_number") or assignment_position(state, run_id)[0]
            policy = state.get("workflow_policy", {})
            queue = state.get("task_queue", [])
            saved["decided_at"] = _now()
            if decision == "approve":
                saved["signed_documents"] = [{k:doc[k] for k in ("name","ref","download_name","target_selector")}
                                             for doc in selected["documents"]]
            if decision == "revise":
                limit = policy.get("max_revisions", 2)
                if continuation_counts(state, entry)["requester_revision_round"] >= limit:
                    return self._defer_revision(path, state, entry, saved, selected, "revision_limit")
                next_goal, ancestor, options = entry["goal"], run_id, None
            elif number < len(queue):
                # Runtime settings can be shared. Source files, acceptance, and author choices are task-specific.
                options = {k:v for k,v in entry["options"].items() if k in
                           ("scripts","budget","on_stall","learn_memory","web_search")}
                next_goal, ancestor = queue[number], None
            else:
                next_goal = None
            if decision == "continue-unsigned":
                entry["progression_decision"] = saved
            else:
                entry["delivery_decision"] = saved
            if next_goal is not None:
                child_id = "team-" + uuid4().hex
                saved["followup_run_id"] = child_id
                try:
                    self._register(state, path, next_goal, child_id, options, "human", ancestor)
                except TimeBudgetExhausted as exc:
                    saved.pop("followup_run_id")
                    if decision == "revise":
                        if prior:
                            entry["delivery_decision"] = prior
                        else:
                            entry.pop("delivery_decision")
                        return self._defer_revision(path, state, entry, saved, selected, str(exc))
                    saved["stopped_reason"] = str(exc)
            if "followup_run_id" not in saved:
                atomic_json(path, state)
            return self._decision_result(state, entry, saved)

    def _decision_result(self, state, entry, saved):
        answer = {**saved, "run_id":entry["run_id"]}
        if saved["status"] == "REJECTED":
            return {**answer, "next_action":"await_requester_instruction"}
        if saved.get("followup_run_id") == state["runs"][-1]["run_id"]:
            answer["current_assignment"] = self._advance(state, state["runs"][-1])
        elif not saved.get("followup_run_id"):
            total = state.get("workflow_policy", {}).get("task_count")
            number = entry.get("task_number")
            answer["next_action"] = ("session_finished" if saved.get("stopped_reason") or
                                     total and number and number >= total else "await_next_task")
        return answer

    def _defer_revision(self, path, state, entry, saved, selected, reason):
        # Preserve the attempted handoff even though there is no time/round left to execute it.
        from .requester_rework import named_edit_target
        scope = state["scenario"]["scope_id"]
        leader = state["scenario"].get("private_agent") or "coordinator"
        recipients = [leader]
        files = []
        documents = selected["documents"]
        if saved.get("target"):
            documents = [d for d in documents if d["ref"] == saved["target"]]
        elif saved.get("route") == "replan":
            documents = []
        else:
            name = named_edit_target(saved["feedback"], [d["name"] for d in documents])
            if name:
                documents = [d for d in documents if d["name"] == name]
        snapshot = self._snapshot(state, entry)
        slots = {actor["slot"] for actor in state["scenario"]["actors"]}
        for doc in documents:
            ref = doc["ref"]
            manifest = snapshot.get("artifacts",{}).get(f"{ref['artifact_id']}:{ref['version']}",{})
            if manifest.get("ref") != ref or scope not in manifest.get("scopes", []):
                continue
            owner = manifest.get("owner_agent")
            files.append({"name":doc["name"],"ref":ref,"owner":owner, **public_name(doc["name"], ref),
                          **({"submission_state":doc["submission_state"]} if "submission_state" in doc else {})})
            if owner in slots and owner not in recipients and not state["scenario"].get("private_agent"):
                recipients.append(owner)
        data = {"assignment_id":entry.get("assignment_id",entry["run_id"]), "run_id":entry["run_id"],
                "delivery_id":saved["delivery_id"],"feedback":saved["feedback"],"targets":files,
                "intended_recipients":recipients,"dispatch_status":"deferred","reason":reason}
        identity = [entry["run_id"], saved["delivery_id"], saved["feedback"], [d["ref"] for d in files]]
        digest = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
        key = "deferred-feedback-" + digest
        history = entry.setdefault("deferred_feedback", [])
        receipt = next((r for r in history if r["receipt_id"] == key),None)
        if receipt is None:
            receipt = {**data,"receipt_id":key,"received_at":_now()}
            history.append(receipt)
            entry["deferred_revision"] = receipt
            atomic_json(path,state)
        projected = self._project_run(state, entry)
        return {"status":"LIMIT_REACHED", **receipt,
                "current_result":projected.get("delivery_review") or projected["current_result"],
                "latest_decisions":projected.get("revision_workflow", {}).get("latest_decisions", []),
                "next_action":"Inspect the available result. Choose continue-unsigned to move on without signing, "
                              "or accept-current to accept outstanding items."}

    def resume(self, session_id):
        if group := self._classroom(session_id):
            return group.team.resume()
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            self.check_deployment(state)
            if not state["runs"]:
                raise ValueError("No assignment to resume")
            return self._advance(state, state["runs"][-1])

    def finish_expired(self, session_id, expected_run_id):
        """Only finalize the exact observed assignment after its immutable session deadline."""
        if group := self._classroom(session_id):
            return group.status()
        import time
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            if not state["runs"] or state["runs"][-1]["run_id"] != expected_run_id:
                return self.status(session_id)
            entry = state["runs"][-1]
            snapshot = self._snapshot(state, entry)
            deadline = entry.get("clock_plan", {}).get("session_deadline")
            if (deadline is None or time.time() < deadline or time.time() < snapshot["deadline_epoch"]
                    or snapshot["status"] in TERMINAL_STATUSES):
                return self._status(state)
            self.check_deployment(state)
            return self._advance(state, entry)

    def update(self, session_id, run_id, message, *, update_id=None, provenance="human"):
        if group := self._classroom(session_id):
            _provenance(provenance)
            return group.team.update(run_id, message, update_id)
        from .group_updates import enqueue
        return enqueue(self, session_id, run_id, message, update_id=update_id, provenance=provenance)

    def reply(self, session_id, request_id, *, run_id=None, answer=None, decision=None, action_hash=None,
              provenance="human", explain=None, confirm_answer=None):
        if group := self._classroom(session_id):
            _provenance(provenance)
            if run_id is not None and group.status().get("run_id") != run_id:
                raise ValueError("This group has no matching current assignment")
            if any(value is not None for value in (action_hash, decision, confirm_answer)):
                raise ValueError("Use Sessions.reply with answer or explain for this instructor question")
            return group.team.reply(request_id, answer, explain)
        from .question_dialogue import respond
        state = self._load(session_id)
        if not state["runs"] or (run_id is not None and state["runs"][-1]["run_id"] != run_id):
            raise ValueError("This group has no matching current assignment")
        entry = state["runs"][-1]
        self._snapshot(state, entry)
        receipt = respond(self, state, entry, request_id, answer=answer, explain=explain, confirm_answer=confirm_answer,
                          decision=decision, action_hash=action_hash, provenance=_provenance(provenance))
        if (confirm_answer is None or receipt["status"] != "QUEUED") and receipt["status"] != "DEFERRED":
            return receipt
        # Admit the reply immediately. If another scheduler owns the group, let it finish
        # this turn before resuming the same assignment. Never start an unrelated task.
        with _locked(self._path(session_id).parent, wait=True):
            state = self._load(session_id)
            if state["runs"][-1]["run_id"] == entry["run_id"]:
                self.check_deployment(state)
                receipt["current_assignment"] = self._advance(state, state["runs"][-1])
                if confirm_answer is not None:
                    answered = self._snapshot(state, state["runs"][-1])["requests"][request_id]
                    if answered.get("answer"):
                        receipt["status"] = "APPLIED"
        return receipt
