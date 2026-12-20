"""Ordinary questions to one roster member, outside the group's task and writer lock."""
from __future__ import annotations

from hashlib import sha256
import json
import time
from uuid import uuid4

from evo_ma.contracts import AgentContext, Budget, ModelUsage, RoleExecutionRequest, TaskInput, canonical_json
from evo_ma.runtime.store import atomic_json, safe_id
from .session import _locked, _now
from .gateway import PhaseToolGateway
from .member_changes import can_edit, change_snapshot, enqueue_change, local_edit, work_evidence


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
        + ". Answer their question directly in plain English. This is a conversation, with no tool or group "
        "actions. Other tasks, shared files and other people's private conversations are outside this context. "
        "The optional authenticated status and work-order evidence cover your own group assignments. "
        "For a request to change work without an authorized_public_amendment, explain how to submit the "
        "exact public amendment with --work-change, --run-id and --work-order. "
        "Answer using the JSON fields specified for this turn.")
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


def _turn(sessions, group, actor, scope, messages, action, *, offline_decision=None, offline_operation=None,
          timeout_s=None):
    slot = actor["slot"]
    if group["mode"] == "offline":
        return {"answer": f"Offline rehearsal. {actor['name']} received your private question.",
                "decision": offline_decision, "provider": "mock", "model": "offline-fixture",
                "operation": offline_operation, "single_local_edit": offline_operation not in {None, "other"},
                "implementation": "offline-fixture", "usage": ModelUsage().model_dump()}
    engine = sessions.engine
    if engine.settings.team_role_launcher is None:
        raise ValueError("Live member conversations require the team's configured private worker launcher.")
    runtime = engine._dispatcher(group["scenario"], "live", {"source_mode": group.get("source_mode", "local_only")})
    token = uuid4().hex
    task = TaskInput(run_id="dm-" + token, task_id="turn-" + token, scope_id=scope,
                     assigned_agent=slot, goal="Respond to the requester's private message.")
    context = AgentContext(scenario={"session_id": group["scenario"]["session_id"], "slot": slot,
        "actor_id": actor["actor_id"], "scope_id": scope, "actors": [actor], "participants": [slot],
        "instructions": actor["instructions"], "source_mode": group.get("source_mode", "local_only"),
        "member_dialogue": {"action": action, "messages": messages}},
        remaining_budget=Budget(steps_remaining=1, remaining_seconds=(
            engine.settings.timeout_s if timeout_s is None else min(timeout_s, engine.settings.timeout_s))))
    result = runtime.sandbox.run_role(RoleExecutionRequest(execution_id="dm-" + token, task=task, context=context,
                                                            mode="real"))
    if not result.ok:
        raise RuntimeError(f"Private role step failed ({result.error.code}): {result.error.message}")
    return {"answer": result.reply.payload.summary, **result.reply.resume_state,
            "provider": engine.settings.provider, "model": engine.settings.model, "implementation": result.implementation,
            "usage": result.usage.model_dump()}


def ask_private(sessions, session_id, agent, thread, question, *, include_status=False,
                run_id=None, work_order=None, work_change=None):
    thread = safe_id(thread)
    if not isinstance(question, str) or not question.strip() or len(question.encode()) > 65536:
        raise ValueError("Supply a nonempty private question of at most 64 KiB.")
    if group := sessions._classroom(session_id):
        from argparse import Namespace
        from .native_cli import private
        return private(group.team, Namespace(agent=agent, thread=thread, message=question, message_file=None,
                       include_status=include_status or work_order is not None, work_order=work_order,
                       work_change=work_change, run_id=run_id))
    group = sessions._load(session_id)
    sessions.check_deployment(group)
    if group["scenario"].get("private_agent"):
        raise ValueError("Use team post to speak to the recipient of this private session.")
    actor = _actor(group["scenario"], agent)
    if bool(run_id) != bool(work_order) or (work_change is not None and not work_order):
        raise ValueError("Select a run and its member's work order together for an assignment discussion.")
    if work_change is not None and (not work_change.strip() or len(work_change.encode()) > 4096):
        raise ValueError("Supply 1..4096 bytes of amendment text authorized for the group.")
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
        binding, evidence = None, None
        if work_order:
            state, target, binding = change_snapshot(sessions, group, actor, run_id, work_order,
                                                       active=work_change is not None)
            evidence = work_evidence(state, target, PhaseToolGateway(sessions.engine.settings.data_dir))
        messages = _messages(actor, turns, question, status)
        if evidence is not None:
            data = json.loads(messages[-1]["content"])
            data["assigned_work_order"] = evidence
            if work_change is not None:
                data["authorized_public_amendment"] = work_change
            messages[-1]["content"] = canonical_json(data)
        started_at_epoch = time.time()
        action = "answer" if work_change is None else "classify"
        if action == "classify":
            messages[0]["content"] += (" Also return decision=direct only for an unambiguous local, reversible "
                "presentation edit within your assignment. For scope, facts, tests, approvals, other roles, "
                "dependencies or uncertainty return escalate. The controller will queue authorized work. "
                "Classify the requested operation by meaning in the user's language. Set single_local_edit=true "
                "only when that operation describes the entire request and the identified change applies to the "
                "deliverable YOU are assigned to author. Mark all other cases as other or escalate. "
                "Explain your judgment; never claim the change has already happened.")
        fixture_operation = local_edit(work_change) if work_change else None
        turn = _turn(sessions, group, actor, header["scope_id"], messages, action, offline_operation=fixture_operation,
                     offline_decision="direct" if fixture_operation not in {None, "other"} else "escalate")
        change = None
        if work_change is not None:
            decision = turn["decision"]
            if not can_edit(target, work_change, turn):
                leader = _actor(group["scenario"], "coordinator")
                prompt = [{"role": "system", "content": "As team leader, decide before any change is made. "
                    "Return decision=approve or decline and answer with a short reason. Preserve required review, "
                    "requester sign-off and permissions. Assess feasibility, conflicts and the scope of this "
                    "member's assignment. Decline incompatible requests. Your assigned role: " + leader["instructions"]},
                    {"role": "user", "content": canonical_json({"project_goal": state["tasks"][state["root_task_id"]]["input"]["goal"],
                        "project_criteria": state["tasks"][state["root_task_id"]]["input"]["acceptance"],
                        "member": actor["actor_id"], "work_order": evidence, "public_request": work_change})}]
                leader_scope = "private:coordinator:" + sha256(canonical_json([session_id, run_id, work_order]).encode()).hexdigest()
                verdict = _turn(sessions, group, leader, leader_scope, prompt, "decide",
                                offline_decision="decline")
                decision = verdict["decision"]
            else:
                verdict = None
            change = enqueue_change(sessions, group, actor, run_id, work_order, work_change, binding, decision, verdict,
                                    operation=turn.get("operation"))
        finished_at_epoch = time.time()
        row = {"question": question, "at": _now(), **{k: turn[k] for k in ("answer", "provider", "model", "implementation", "usage")},
               "started_at_epoch": started_at_epoch, "finished_at_epoch": finished_at_epoch,
               "included_status": status, "change": change}
        turns.append(row)
        atomic_json(path, record)
        return {**header, "status": "ANSWERED", "turn": len(turns), **{k: row[k] for k in
                ("answer", "provider", "model", "usage", "implementation", "change", "included_status", "started_at_epoch", "finished_at_epoch")}}
