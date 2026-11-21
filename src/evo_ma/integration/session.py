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
def _locked(directory: Path):
    if directory.is_symlink():
        raise ValueError("Session directory cannot be a symbolic link")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / "writer.lock").open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another team command owns the session; retry after it completes") from exc
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class Sessions:
    """One active assignment per group. Session and run IDs have different lifetimes."""

    def __init__(self, data_dir, engine):
        self.directory = Path(data_dir) / "sessions"
        self.engine = engine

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

    def create(self, scenario, mode, *, source_mode="web", private_agent=None):
        session_id = scenario["session_id"]
        if scenario["scope_id"] != "group:" + session_id or "private_agent" in scenario:
            raise ValueError("Session ID and group scope must match")
        if private_agent is not None:
            if private_agent not in ROLES or not any(a["slot"] == private_agent for a in scenario["actors"]):
                raise ValueError("Select a registered role for a private conversation")
            scenario = {**scenario, "scope_id": f"private:{private_agent}:{session_id}", "private_agent": private_agent}
        if mode not in {"offline","live"}:
            raise ValueError("Unknown team mode")
        if source_mode not in {"web", "local_only"}:
            raise ValueError("Unknown team source mode")
        path = self._path(session_id)
        with _locked(path.parent):
            if path.exists():
                raise ValueError("Session already exists")
            state = {"version":1, "scenario":scenario, "mode":mode, "source_mode":source_mode,
                     "created_at":_now(), "runs":[]}
            atomic_json(path, state)
        return {"session_id":session_id, "mode":mode, "source_mode":source_mode, "status":"CREATED", "scenario":scenario}

    def _snapshot(self, state, entry):
        snapshot = self.engine.snapshot(entry["run_id"])
        scope = state["scenario"]["scope_id"]
        root = snapshot["tasks"][snapshot["root_task_id"]]["input"]
        if (snapshot["run_id"] != entry["run_id"] or root["scope_id"] != scope
                or root["goal"] != entry["goal"] or snapshot.get("scenario") != state["scenario"]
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
        result["real_isolation_verified"] = snapshot.get("real_isolation_verified", False)
        result["audit_gaps"] = snapshot.get("audit_gaps", 0)
        result["applied_updates"] = list(snapshot.get("applied_updates", []))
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
                "summary":task.get("summary"), "error":task.get("error"), "inputs":data.get("inputs", []),
                "artifact_refs":refs,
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
                result["pending_requests"].append(item)
        return result

    def export(self, session_id):
        state = self._load(session_id)
        return {"version":1, "session_id":session_id, "mode":state["mode"], "source_mode":state.get("source_mode", "web"), "scenario":state["scenario"],
                "created_at":state["created_at"],
                "runs":[self._project_run(state, r) for r in state["runs"]]}

    def artifact(self, session_id, artifact_id, version):
        exported = self.export(session_id)
        matches = [item for run in exported["runs"] for item in run["artifacts"]
                   if run["status"] == "DONE" and item["ref"]["artifact_id"] == artifact_id
                   and item["ref"]["version"] == version]
        if not matches:
            raise ValueError("Artifact version has no completed delivery in this group")
        if len({item["ref"]["sha256"] for item in matches}) != 1:
            raise ValueError("Conflicting artifact versions in group history")
        record = matches[0]
        files = self.engine.artifact(record["source_run_id"], record["ref"], exported["scenario"]["scope_id"])
        return {"ref":record["ref"], "files":files}

    def status(self, session_id):
        state = self._load(session_id)
        if not state["runs"]:
            return {"session_id":session_id, "mode":state["mode"], "source_mode":state.get("source_mode", "web"),
                    "status":"CREATED", "pending_requests":[]}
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
                content = f"[{m['actor_id']}; {m['provenance']}] {m['content']}"
                messages.append(Message(message_id=m["message_id"], sender=m["slot"],
                                        scope_id=m["scope_id"], content=content).model_dump(mode="json"))
            # A request in an earlier transcript is not proof that its artifact exists.
            # Use the same scope-checked root deliveries as the actual input handoff.
            deliveries = projected["artifacts"] if projected["status"] == "DONE" else []
            versions = [f"{row['ref']['artifact_id']}@v{row['ref']['version']}" for row in deliveries[:3]]
            if len(deliveries) > len(versions):
                versions.append("…")
            detail = " (" + ", ".join(versions) + ")" if versions else ""
            status = f"Prior run {projected['run_id']} ended {projected['status']}."
            noun = "artifact" if len(deliveries) == 1 else "artifacts"
            outcome = f"{status} This group received {len(deliveries)} {noun}{detail}."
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
                                        "provenance":entry["provenance"]})
        else:
            if snapshot["status"] in TERMINAL_STATUSES:
                from .planning_memory import pending_learning
                if pending_learning(snapshot):
                    self.engine.finish_learning(entry["run_id"])
                return self._status(state)
        self.engine.advance(entry["run_id"])
        return self._status(state)

    def post(self, session_id, goal, *, run_id=None, options=None, provenance="human"):
        if not isinstance(goal,str) or not goal.strip():
            raise ValueError("The group assignment cannot be empty")
        run_id = safe_id(run_id or "team-" + uuid4().hex)
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            if state["runs"] and self._status(state)["status"] not in TERMINAL_STATUSES:
                raise ValueError("Finish the active assignment with reply/resume before posting the next")
            options = {} if options is None else options
            source_mode = state.get("source_mode", "web")
            private_agent = state["scenario"].get("private_agent")
            validate_options(state["mode"], options, source_mode, root_agent=private_agent or "coordinator")
            direct_recipient = "reviewer" if "report" in options else options.get("author")
            if private_agent and (options.get("review") or direct_recipient not in (None, private_agent)):
                raise ValueError("A private conversation requires an approved delegation to share work with another role")
            slots = {row["slot"]:row.get("implementation", row["slot"]) for row in state["scenario"]["actors"]}
            if options.get("author") and slots.get("researcher") != "researcher":
                raise ValueError("The selected team profile must provide a specialist Researcher")
            if ("report" in options or options.get("author") and options.get("review")) and slots.get("reviewer") != "reviewer":
                raise ValueError("The selected team profile must provide a specialist Reviewer")
            if "source_run_id" in options:
                original = next((r for r in state["runs"] if r["run_id"] == options["source_run_id"]), None)
                if (original is None or self._project_run(state, original)["status"] != "DONE"
                        or original["goal"] != goal.strip()
                        or any(original["options"].get(key, default) != options.get(key, default)
                               for key, default in (("materials", {}), ("acceptance", [])))):
                    raise ValueError("The source run must be completed in this team with the same goal, criteria and materials")
            entry = {"run_id":run_id, "goal":goal.strip(), "provenance":_provenance(provenance),
                     "assigned_at":_now(), "options":options}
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
            return self._advance(state, entry)

    def resume(self, session_id):
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            if not state["runs"]:
                raise ValueError("No assignment to resume")
            return self._advance(state, state["runs"][-1])

    def update(self, session_id, run_id, message, *, update_id=None, provenance="human"):
        from .group_updates import enqueue
        return enqueue(self, session_id, run_id, message, update_id=update_id, provenance=provenance)

    def reply(self, session_id, request_id, *, run_id=None, answer=None, decision=None, action_hash=None, provenance="human"):
        from .group_updates import enqueue_answer
        state = self._load(session_id)
        if not state["runs"] or (run_id is not None and state["runs"][-1]["run_id"] != run_id):
            raise ValueError("This group has no matching current assignment")
        entry = state["runs"][-1]
        self._snapshot(state, entry)
        return enqueue_answer(self.engine.store, entry["run_id"], state["scenario"]["scope_id"], request_id,
                              answer=answer, decision=decision, action_hash=action_hash, provenance=_provenance(provenance))
