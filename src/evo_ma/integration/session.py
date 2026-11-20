"""Durable group membership and ordered assignments over authoritative run snapshots."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from evo_ma.contracts import Message, TERMINAL_STATUSES
from evo_ma.runtime.store import atomic_json, safe_id


def _now():
    return datetime.now(timezone.utc).isoformat()


def _provenance(value):
    if value not in {"human", "proxy-rehearsal"}:
        raise ValueError("Requester provenance must be human or proxy-rehearsal")
    return value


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

    def create(self, scenario, mode):
        session_id = scenario["session_id"]
        if mode not in {"offline","live"}:
            raise ValueError("Unknown team mode")
        path = self._path(session_id)
        with _locked(path.parent):
            if path.exists():
                raise ValueError("Session already exists")
            state = {"version":1, "scenario":scenario, "mode":mode, "created_at":_now(), "runs":[]}
            atomic_json(path, state)
        return {"session_id":session_id, "mode":mode, "status":"CREATED", "scenario":scenario}

    def _snapshot(self, state, entry):
        snapshot = self.engine.snapshot(entry["run_id"])
        scope = state["scenario"]["scope_id"]
        root = snapshot["tasks"][snapshot["root_task_id"]]["input"]
        if (snapshot["run_id"] != entry["run_id"] or root["scope_id"] != scope
                or root["goal"] != entry["goal"] or snapshot.get("scenario") != state["scenario"]):
            raise ValueError("Stored run does not belong to this session assignment")
        return snapshot

    def _project_run(self, state, entry):
        scope = state["scenario"]["scope_id"]
        actors = {a["slot"]:a["actor_id"] for a in state["scenario"]["actors"]}
        run_id = entry["run_id"]
        result = {"run_id":run_id, "goal":entry["goal"], "provenance":entry["provenance"],
                  "assigned_at":entry["assigned_at"], "status":"REGISTERED", "messages":[],
                  "tasks":[], "artifacts":[], "pending_requests":[], "execution_time_s":None,
                  "grading":"ungraded"}
        try:
            snapshot = self._snapshot(state, entry)
        except FileNotFoundError:
            return result
        result.update({key:snapshot.get(key) for key in ("status","started_at","finished_at","execution_time_s","grading")})
        result["real_isolation_verified"] = snapshot.get("real_isolation_verified", False)
        result["audit_gaps"] = snapshot.get("audit_gaps", 0)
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
            })
            if task["status"] == "DONE" and data["task_id"] == snapshot["root_task_id"]:
                for ref in refs:
                    key = f"{ref['artifact_id']}:{ref['version']}"
                    manifest = snapshot["artifacts"].get(key)
                    if manifest and manifest["ref"] == ref and scope in manifest["scopes"]:
                        staged[key] = {"source_run_id":run_id, "ref":ref}
        result["artifacts"] = list(staged.values())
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
                "content":message["content"],
                "provenance":message.get("provenance") or snapshot.get("message_provenance", {}).get(message["message_id"])
                             or (entry["provenance"] if slot == "human" and message["content"] == entry["goal"] else slot),
            })
        for request in snapshot["requests"].values():
            if request["type"] == "human" and request["status"] == "PENDING" and request["scope_id"] == scope:
                item = {k:request.get(k) for k in ("request_id","task_id","payload","deadline_epoch")}
                item["actor_id"] = actors[slot_by_task[request["task_id"]]]
                ref = request["payload"].get("action_ref")
                if ref:
                    item["prepared_action"] = snapshot["actions"][ref]["action"]
                result["pending_requests"].append(item)
        return result

    def export(self, session_id):
        state = self._load(session_id)
        return {"version":1, "session_id":session_id, "mode":state["mode"], "scenario":state["scenario"],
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
            return {"session_id":session_id, "mode":state["mode"], "status":"CREATED", "pending_requests":[]}
        return self._status(state)

    def _status(self, state):
        return {"session_id":state["scenario"]["session_id"], "mode":state["mode"],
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
            if projected["status"] == "DONE":
                for record in projected["artifacts"]:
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
                               options={**entry["options"], "provenance":entry["provenance"]})
        else:
            if snapshot["status"] in TERMINAL_STATUSES:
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
            options = dict(options or {})
            if state["mode"] == "live" and set(options) - {"acceptance","review","budget"}:
                raise ValueError("Live assignments only accept acceptance, review and budget settings")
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

    def reply(self, session_id, request_id, *, answer=None, decision=None, action_hash=None, provenance="human"):
        path = self._path(session_id)
        with _locked(path.parent):
            state = self._load(session_id)
            if not state["runs"]:
                raise ValueError("No active assignment")
            current = self._status(state)
            if request_id not in {r["request_id"] for r in current["pending_requests"]}:
                raise ValueError("Request is not pending in this group")
            provenance = _provenance(provenance)
            if provenance == "proxy-rehearsal" and decision == "approve":
                raise ValueError("A rehearsal proxy can clarify requirements; an approval requires a human")
            return self.engine.reply(current["run_id"], request_id=request_id, answer=answer,
                                     decision=decision, action_hash=action_hash, provenance=provenance)
