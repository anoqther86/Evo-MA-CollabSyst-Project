"""Ordered, idempotent requester instructions for an already-running group assignment."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import time

from evo_ma.contracts import HumanReply, Message, TaskInput, TERMINAL_STATUSES, canonical_json
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.store import atomic_json, safe_id
from .supplied import pinned_read, receipt_digest, sources


@contextmanager
def update_lock(store, run_id):
    directory = store.run_dir(run_id)
    with (directory / "updates.lock").open("a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield directory / "updates.json"


def _items(path):
    return json.loads(path.read_bytes())["items"] if path.exists() else []


def has_pending(state, path):
    return any(item["update_id"] not in state.get("applied_updates", []) for item in _items(path))


def requester_is_in_share(snapshot, scope):
    return bool(scope and scope.startswith("share:") and "human" in snapshot.get("scopes", {}).get(scope, []))


def enqueue_answer(store, run_id, scope, request_id, *, answer, decision, action_hash, provenance):
    """One admitted answer per bound request, through the existing human-reply inbox."""
    with update_lock(store, run_id):
        state = store.load(run_id)
        request = state["requests"].get(request_id)
        if not request or request["type"] != "human":
            raise ValueError("Request is not pending in this group")
        if scope == state["scenario"]["scope_id"] and requester_is_in_share(state, request["scope_id"]):
            scope = request["scope_id"]
        if request["scope_id"] != scope:
            raise ValueError("Request is not pending in this group")
        previous = request.get("answer")
        reply_id = previous["reply_id"] if previous else "answer-" + safe_id(request_id)
        reply = HumanReply(reply_id=reply_id, run_id=run_id, request_id=request_id, scope_id=scope,
                           answer=answer, decision=decision, action_hash=action_hash, provenance=provenance)
        path = store.inbox_dir(run_id) / (safe_id(reply_id) + ".json")
        queued = previous or (json.loads(path.read_bytes()) if path.exists() else None)
        data = reply.model_dump(mode="json")
        if queued is not None:
            if data != queued:
                raise ValueError("A different answer was already submitted for this request.")
            if not previous and reply_id in state["consumed_replies"]:
                raise ValueError("This reply was rejected during admission to the task.")
        else:
            Dispatcher._validate_human(reply, state)
            store.put_reply(data)
        return {"mode": state["mode"], "run_id": run_id, "request_id": request_id, "reply_id": reply_id,
                "status": "APPLIED" if previous else "QUEUED"}


def enqueue(sessions, session_id, run_id, message, *, update_id=None, provenance="human"):
    if not isinstance(message, str) or not message.strip() or len(message.encode()) > 65536:
        raise ValueError("Expected a nonempty requester update of at most 64 KiB.")
    if provenance not in {"human", "proxy-rehearsal"}:
        raise ValueError("Unknown update provenance.")
    session = sessions._load(session_id)
    if not session["runs"] or session["runs"][-1]["run_id"] != run_id:
        raise ValueError("The specified run is not this group's current assignment.")
    update_id = safe_id(update_id if update_id is not None else hashlib.sha256(
        canonical_json([run_id, provenance, message]).encode()).hexdigest()[:24])
    item = {"update_id": update_id, "run_id": run_id, "scope_id": session["scenario"]["scope_id"],
            "content": message, "provenance": provenance}
    with update_lock(sessions.engine.store, run_id) as path:
        state = sessions._snapshot(session, session["runs"][-1])
        items = _items(path)
        previous = next((row for row in items if row["update_id"] == update_id), None)
        if previous and previous != item:
            raise ValueError("This update ID already identifies different content or provenance.")
        if not previous:
            root = state["tasks"][state["root_task_id"]]
            if (state["status"] in TERMINAL_STATUSES or root["status"] in TERMINAL_STATUSES
                    or time.time() >= state["deadline_epoch"]):
                raise ValueError("This assignment is already closed.")
            atomic_json(path, {"items": [*items, item]})
        return {"run_id": run_id, "update_id": update_id,
                "status": "APPLIED" if update_id in state.get("applied_updates", []) else "QUEUED"}


def apply_updates(dispatcher, path):
    state = dispatcher.state
    pending = [row for row in _items(path) if row["update_id"] not in state.get("applied_updates", [])]
    for row in pending:
        root = state["tasks"][state["root_task_id"]]
        scope = root["input"]["scope_id"]
        if row["run_id"] != state["run_id"] or row["scope_id"] != scope:
            raise ValueError("Update does not belong to this assignment and group.")
        if row["content"] not in root["input"]["acceptance"]:
            root["input"]["acceptance"].append(row["content"])
        message = Message(message_id="update-" + row["update_id"], scope_id=scope,
                          sender="human", content=row["content"])
        state["messages"].append(message.model_dump())
        state["message_provenance"][message.message_id] = row["provenance"]
        event = dispatcher._event("human_update_applied", root["input"]["task_id"], scope,
                                  update_id=row["update_id"], message_id=message.message_id,
                                  provenance=row["provenance"])
        distribute_amendment(dispatcher, root, scope, row, message, event)
        state.setdefault("applied_updates", []).append(row["update_id"])
    return bool(pending)


def distribute_amendment(dispatcher, root, scope, row, message, event, *, already_observed=None):
    state = dispatcher.state
    ref, source = None, None
    if state["team_options"].get("source_mode") == "local_only":
        ref = dispatcher._register_input(scope, f"requester-updates/{row['update_id']}.txt", row["content"],
                                        "requester-update")
        state["supplied_refs"].append(ref)
        state.setdefault("update_sources", []).append(ref)
        source_task = TaskInput(run_id=state["run_id"], task_id="requester-updates", scope_id=scope,
                                assigned_agent="researcher", inputs=[ref], goal=root["input"]["goal"])
        read = pinned_read(dispatcher.tools, source_task, ref).model_dump(mode="json")
        source = next(ob for ob in sources(source_task, [read], source_task.goal)
                      if ob["payload"]["data"]["material_ref"] == ref)
        dispatcher._register_source_events(source_task, [source])
    # A prior pass cannot approve the amended assignment. Re-open that review on the
    # same pinned submission; the reviewer decides whether the author must change it.
    for review in list(state["tasks"].values()):
        if (review["input"]["scope_id"] == scope and review["status"] == "DONE"
                and review.get("review_of") and (review.get("formal_review") or {}).get("verdict") == "pass"):
            author = state["tasks"][review["review_of"]]
            if author["review_task_id"] == review["input"]["task_id"] and author["status"] == "DONE":
                author.update(status="WAITING_REVIEW", notified=False, finished_at=None)
                review.update(status="READY", notified=False, finished_at=None)
                review.pop("formal_review", None)
                dispatcher._event("review_reopened_after_update", review["input"]["task_id"], scope,
                                  update_id=row["update_id"], reviewed_artifacts=review["input"]["inputs"])
    for task in state["tasks"].values():
        inp = task["input"]
        if inp["scope_id"] != scope or task["status"] in TERMINAL_STATUSES:
            continue
        # The immutable request and receipt remain in the run audit. An earlier
        # execution or submission cannot establish acceptance under the new instruction.
        task["observations"] = [ob for ob in task["observations"] if not (
            ob["type"] == "tool" and (ob["payload"].get("data") or {}).get("tool_name")
            in {"code.run", "code.test"})]
        if inp["task_kind"] == "review":
            task["resume_state"] = {}
            if source:
                task["observations"].append(source)
                task.setdefault("delivered_source_receipts", []).append(receipt_digest(source))
        elif ref and inp["assigned_agent"] in {"coordinator", "coder", "researcher"}:
            inp["inputs"].append(ref)
            if inp["assigned_agent"] == "researcher":
                author = TaskInput.model_validate(inp)
                read = pinned_read(dispatcher.tools, author, ref).model_dump(mode="json")
                task["observations"].append(read)
                dispatcher._register_source_events(author, [read])
        request = state["requests"].get(task.get("pending_request_id"))
        if request and request["type"] == "tool" and request["status"] == "PENDING":
            request["status"] = "CANCELLED"
            task.update(pending_request_id=None, status="READY")
        if task is already_observed:
            continue
        dispatcher._observation(task, event, "human", "success", {"kind": "requirements_update",
            "message_id": message.message_id, "requirements_applied": task is root,
            "effective_goal": inp["goal"], "effective_acceptance": list(inp["acceptance"]),
            "provenance": row["provenance"]}, [event])
