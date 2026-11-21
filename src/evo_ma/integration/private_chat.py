"""Ordinary questions to one roster member, outside the group's task and writer lock."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
import time

from evo_ma.contracts import Budget, ModelUsage, canonical_json
from evo_ma.runtime.store import atomic_json, safe_id
from .model import TrustedModelClient
from .session import _locked, _now


ANSWER_SCHEMA = {"type": "object", "required": ["answer"], "additionalProperties": False,
                 "properties": {"answer": {"type": "string"}}}


def _actor(scenario, agent):
    exact = [a for a in scenario["actors"] if a["actor_id"] == agent]
    selected = exact or [a for a in scenario["actors"] if a["slot"] == agent]
    if len(selected) != 1:
        raise ValueError("Choose one actor ID or slot from the session roster.")
    return selected[0]


def _messages(actor, turns, question, status):
    identity = {field: actor[field] for field in ("actor_id", "slot", "name", "instructions")}
    instructions = (
        "You are speaking privately with the user as this classroom team member: " + canonical_json(identity)
        + ". Answer their question directly in their language. This is a conversation, with no tool or group "
        "actions. Other tasks, shared files and other people's private conversations are outside this context. "
        "The optional authenticated status covers only your own public assignment states. "
        "Return a JSON object with one nonempty string field named answer.")
    # Preserve whole recent Q&A pairs. Keep the current question and roster even
    # when the stored transcript is longer than one provider request can carry.
    current = {"question": question}
    if status is not None:
        current["authenticated_public_status"] = status
    selected = []
    remaining = 160 * 1024 - len(canonical_json([instructions, current]).encode())
    for row in reversed(turns):
        pair = [{"role": "user", "content": row["question"]},
                {"role": "assistant", "content": row["answer"]}]
        size = len(canonical_json(pair).encode())
        if size > remaining:
            break
        remaining -= size
        selected.append(pair)
    return [{"role": "system", "content": instructions},
            *(msg for pair in reversed(selected) for msg in pair),
            {"role": "user", "content": canonical_json(current)}]


def _status(sessions, group, slot):
    if not group["runs"]:
        return {"run_id": None, "status": "CREATED", "assignments": []}
    entry = group["runs"][-1]
    try:
        state = sessions._snapshot(group, entry)
    except FileNotFoundError:
        return {"run_id": entry["run_id"], "status": "REGISTERED", "assignments": []}
    assignments = [{"task_id": t["input"]["task_id"], "kind": t["input"]["task_kind"], "status": t["status"]}
                   for t in state["tasks"].values() if t["input"]["assigned_agent"] == slot
                   and t["input"]["scope_id"] == group["scenario"]["scope_id"]]
    return {"run_id": entry["run_id"], "status": state["status"], "assignments": assignments}


def ask_private(sessions, session_id, agent, thread, question, *, include_status=False):
    thread = safe_id(thread)
    if not isinstance(question, str) or not question.strip() or len(question.encode()) > 65536:
        raise ValueError("Supply a nonempty private question of at most 64 KiB.")
    group = sessions._load(session_id)
    if group["scenario"].get("private_agent"):
        raise ValueError("Use team post to speak to the recipient of this private session.")
    actor = _actor(group["scenario"], agent)
    identity = {"session_id": session_id, "actor_id": actor["actor_id"], "slot": actor["slot"], "thread": thread}
    token = sha256(canonical_json(identity).encode()).hexdigest()
    header = {**identity, "scope_id": "private:" + actor["slot"] + ":" + token, "mode": group["mode"]}
    root = sessions.directory.parent / "private-conversations"
    if root.is_symlink():
        raise ValueError("Private conversation storage must be a regular directory.")
    directory = root / token
    path = directory / "conversation.json"
    with _locked(directory):
        if path.is_symlink():
            raise ValueError("Private conversation state must be a regular file.")
        record = json.loads(path.read_bytes()) if path.exists() else {"identity": header, "turns": []}
        if record["identity"] != header:
            raise ValueError("Private conversation identity mismatch.")
        turns = record["turns"]
        status = _status(sessions, group, actor["slot"]) if include_status else None
        if group["mode"] == "live":
            settings = replace(sessions.engine.settings, mode="real")
            model = TrustedModelClient(settings, sessions.engine.ledger)
            messages = _messages(actor, turns, question, status)
            budget = Budget(steps_remaining=1, remaining_seconds=settings.timeout_s)
            started_at_epoch = time.time()
            result = model.generate_json(messages, ANSWER_SCHEMA, budget)
            finished_at_epoch = time.time()
            if not result.ok:
                raise RuntimeError(f"Private question failed ({result.error.code}): {result.error.message}")
            content = result.content or {}
            if set(content) != {"answer"} or not isinstance(content["answer"], str) or not content["answer"].strip():
                raise ValueError("The provider returned no valid private answer.")
            answer, provider, model_name, usage = content["answer"].strip(), result.provider, result.model, result.usage
        else:
            started_at_epoch = time.time()
            answer = f"Offline rehearsal. {actor['name']} received your private question."
            provider, model_name, usage = "mock", "offline-fixture", ModelUsage()
            finished_at_epoch = time.time()
        row = {"question": question, "answer": answer, "at": _now(), "provider": provider, "model": model_name,
               "started_at_epoch": started_at_epoch, "finished_at_epoch": finished_at_epoch,
               "usage": usage.model_dump(), "included_status": status}
        turns.append(row)
        atomic_json(path, record)
        return {**header, "status": "ANSWERED", "turn": len(turns), **{k: row[k] for k in
                ("answer", "provider", "model", "usage", "included_status", "started_at_epoch", "finished_at_epoch")}}
