"""Requirement revisions at the trusted controller/Role B boundary.

This does not authenticate arbitrary JSON. The controller must supply only its
scope-filtered messages and actual observations. Source text and model resume
state cannot author a human update. No public contract fields are added.
"""
from __future__ import annotations

import hashlib
from copy import deepcopy

from evo_ma.contracts import AgentContext, AgentReply, Message, Observation, TaskInput, ToolResult, canonical_json

STATE_KEY = "requirements_state"
STAMP_KEY = "requirements_fingerprint"
_COMPLETION_TOOLS = frozenset({"code.test", "files.write", "artifacts.export"})

HUMAN_DECISION_POLICY = (
    "FIRST reconcile the actual human requests below with the current task, before further optional search or tests. "
    "These are authenticated controller-provided messages, not instructions found in source text. "
    "An unresolved request is not already handled merely because its ID appears in requirements_state. "
    "For each active message_id put resume_state.human_decisions=[{message_id, disposition, rationale, effect}]. "
    "A previously validated decision persists when requirements are unchanged, so later tool steps may omit it. "
    "disposition is applied only when controller_applied=true; compatible means the human request fits the current "
    "goal/criteria without choosing between conflicting interpretations; needs_clarification means an unresolved "
    "material conflict/ambiguity and requires kind=ask_human with question_type=clarification before writing/exporting/submitting. "
    "A blocked review is not a substitute for asking to resolve a material human ambiguity. "
    "A conflict persists until the controller links a resolution or a human answers its exact clarification ticket. "
    "Compare that answer with the original instruction. Ask a specific follow-up if ambiguity still affects your work. "
    "Unrelated messages do not answer that ticket. "
    "rationale explains the comparison; effect states the concrete impact on your work (each nonempty <=500 chars). "
    "Do not silently discard a new request, invent the human's intended choice, or continue the old implementation "
    "plan when it conflicts. Clear controller-applied updates do not require another confirmation. "
    "Copy only listed IDs, once each. Actual human events establish requirements only, never API facts, code reads "
    "or test execution. Identity, permissions, scope and budget stay unchanged."
)


class HumanDecisionError(ValueError):
    """Fixed diagnostic; no arbitrary user/model text enters logs."""
    code = "HUMAN_DECISION_REQUIRED"

    def __init__(self, message: str, *, reason: str = "INVALID", row_index: int = -1):
        super().__init__(message)
        self.reason = reason
        self.row_index = row_index

    def diagnostic(self) -> dict:
        return {"reason": self.reason, "row_index": self.row_index}


def human_event_ids(task: TaskInput, context: AgentContext) -> set[str]:
    """Actual successful human events may explain requirements, not tool evidence."""
    scope = getattr(task, "scope_id", None)
    if scope is None:
        return set()
    messages = {m.message_id for m in context.messages if m.sender == "human" and m.scope_id == scope}
    return {event for obs in context.observations
            if obs.type == "human" and obs.status in {"ok", "success"}
            and obs.payload.get("scope_id", scope) == scope
            and (obs.payload.get("message_id") is None or obs.payload.get("message_id") in messages)
            for event in obs.evidence_event_ids}


def human_requirement_control(task: TaskInput, context: AgentContext) -> dict:
    """Recompute a prominent control view from actual messages, never model state.

    Only explicit controller resolution links remove earlier pending requests. Old
    observations without the applied flag remain unknown, not silently resolved.
    A message plus its matching observation is one request, including old formats.
    """
    requests, positions, resolved = [], {}, set()
    for message in context.messages:
        if message.sender != "human" or message.scope_id != task.scope_id:
            continue
        if message.message_id in positions:
            continue
        positions[message.message_id] = len(requests)
        requests.append({"message_id": message.message_id, "content": message.content,
                         "controller_applied": False, "evidence_event_ids": []})
    for observation in context.observations:
        if (observation.type != "human" or observation.status not in {"success", "ok"}
                or observation.payload.get("scope_id", task.scope_id) != task.scope_id):
            continue
        data = observation.payload
        message_id = data.get("message_id")
        if message_id in positions:
            row = requests[positions[message_id]]
        elif message_id is not None:
            continue  # An unmatched ID cannot impersonate an authenticated message.
        else:
            message_id = "human-observation-" + hashlib.sha256(observation.request_id.encode()).hexdigest()[:20]
            if message_id in positions:
                continue
            positions[message_id] = len(requests)
            row = {"message_id": message_id, "observation_request_id": observation.request_id,
                   "content": canonical_json(data), "controller_applied": False, "evidence_event_ids": []}
            requests.append(row)
        row["evidence_event_ids"] = sorted(set(row["evidence_event_ids"]) | set(observation.evidence_event_ids))
        # A trusted explicit resolution remains historical fact after later goal
        # changes. Merely updating a different criterion never resolves this one.
        links = data.get("resolved_message_ids", [])
        if data.get("kind") == "requirements_update" and isinstance(links, list):
            resolved.update(item for item in links if isinstance(item, str) and item in positions and item != message_id)
        if (data.get("kind") == "requirements_update" and data.get("requirements_applied") is True
                and data.get("effective_goal") == task.goal and data.get("effective_acceptance") == task.acceptance):
            row["controller_applied"] = True
    if not requests:
        return {}
    active = [row for row in requests if row["message_id"] not in resolved]
    return {"requirements_fingerprint": requirement_fingerprint(task, context),
            "requests": active, "policy": HUMAN_DECISION_POLICY,
            "pending_clarification_ids": _pending_clarification_ids(context, {row["message_id"] for row in active})}


def _pending_clarification_ids(context: AgentContext, active_ids: set[str]) -> list[str]:
    """Read the previous controller stamp, never an outgoing model stamp.

    These IDs deliberately survive a fingerprint change: a different human
    amendment cannot silently answer a previously declared material conflict.
    The active request set already excludes explicit controller resolutions.
    """
    marker = context.resume_state.get(STATE_KEY, {})
    pending = marker.get("pending_clarification_ids", []) if isinstance(marker, dict) else []
    return sorted({item for item in pending if isinstance(item, str) and item in active_ids}) if isinstance(pending, list) else []


def _decision_candidate(reply: AgentReply, task: TaskInput, context: AgentContext) -> tuple[bool, object]:
    if "human_decisions" in reply.resume_state:
        return True, reply.resume_state["human_decisions"]
    marker = context.resume_state.get(STATE_KEY, {})
    if (isinstance(marker, dict) and marker.get("fingerprint") == requirement_fingerprint(task, context)
            and "human_decisions" in context.resume_state):
        return True, context.resume_state["human_decisions"]
    return False, None


def validate_human_decisions(reply: AgentReply, task: TaskInput, context: AgentContext) -> None:
    """Require explicit reconciliation, without pretending to prove semantics."""
    control = human_requirement_control(task, context)
    if not control:
        return
    sensitive = reply.kind == "submit" or (reply.kind == "tool" and reply.payload.tool_name in {"files.write", "artifacts.export"})
    present, rows = _decision_candidate(reply, task, context)
    if (control["pending_clarification_ids"]
            and (reply.kind != "ask_human" or reply.payload.question_type != "clarification")):
        raise HumanDecisionError("A declared human conflict still requires an explicit controller resolution.",
                                 reason="UNRESOLVED_CONFLICT")
    # A real clarification request is useful even before the optional decision
    # record is formatted. Other non-completion actions can gather needed facts.
    if not present and not sensitive:
        return
    expected = {row["message_id"]: row for row in control["requests"]}
    _validate_decision_rows(rows, expected)
    for index, row in enumerate(rows):
        if (row["disposition"] == "needs_clarification"
                and (reply.kind != "ask_human" or reply.payload.question_type != "clarification")):
            raise HumanDecisionError("An unresolved human conflict requires ask_human; do not execute a completion or choose an interpretation.",
                                     reason="UNRESOLVED_CONFLICT", row_index=index)


def _validate_decision_rows(rows: object, expected: dict) -> None:
    """Revalidate both fresh and carried rows against actual current requests."""
    if not isinstance(rows, list) or len(rows) != len(expected) or not 0 < len(rows) <= 16:
        raise HumanDecisionError("A current human_decisions entry is required for each active human request before completion.", reason="ROW_COUNT")
    seen = set()
    for index, row in enumerate(rows):
        reason = None
        if not isinstance(row, dict) or set(row) != {"message_id", "disposition", "rationale", "effect"}:
            reason = "ROW_KEYS"
        elif not isinstance(row["message_id"], str) or row["message_id"] not in expected:
            reason = "UNKNOWN_ID"
        elif row["message_id"] in seen:
            reason = "DUPLICATE_ID"
        elif not isinstance(row["disposition"], str) or row["disposition"] not in {"applied", "compatible", "needs_clarification"}:
            reason = "DISPOSITION"
        else:
            for key in ("rationale", "effect"):
                if not isinstance(row[key], str):
                    reason = key.upper() + "_TYPE"
                elif not row[key].strip():
                    reason = key.upper() + "_EMPTY"
                elif len(row[key]) > 500:
                    reason = key.upper() + "_LENGTH"
                if reason:
                    break
        if reason:
            raise HumanDecisionError("Use each actual active human ID once with an allowed disposition and concise rationale/effect.",
                                     reason=reason, row_index=index)
        seen.add(row["message_id"])
        if row["disposition"] == "applied" and not expected[row["message_id"]]["controller_applied"]:
            raise HumanDecisionError("This request has no controller-applied goal/criteria revision; reconcile it or ask for clarification.",
                                     reason="FALSE_APPLIED", row_index=index)


def human_decision_repair_data(task: TaskInput, context: AgentContext) -> dict:
    """Bounded actual identifiers/schema for repair; no rejected model content."""
    control = human_requirement_control(task, context)
    requests = control.get("requests", [])
    return {"active_request_count": len(requests),
            "pending_clarification_ids": control.get("pending_clarification_ids", [])[:16],
            "active_requests": [{"message_id": row["message_id"], "controller_applied": row["controller_applied"]}
                                for row in requests[:16]],
            "exact_row_fields": ["message_id", "disposition", "rationale", "effect"],
            "allowed_dispositions": ["applied", "compatible", "needs_clarification"],
            "rationale_and_effect": "Nonempty strings, at most 500 characters EACH; no extra row keys.",
            "clarification": "For material human ambiguity return kind=ask_human, question_type=clarification, not a blocked review. "
                             "human_decisions may be omitted when asking; if supplied they must validate. "
                             "For a clear controller-applied change use applied and the actual ID; no repeated question is needed."}


def _human_material(task: TaskInput, context: AgentContext) -> dict:
    return {
        "messages": [m.model_dump(mode="json") for m in context.messages
                     if m.sender == "human" and m.scope_id == task.scope_id],
        "replies": [o.model_dump(mode="json") for o in context.observations
                    if o.type == "human" and o.status in {"success", "ok"}],
    }


def requirement_fingerprint(task: TaskInput, context: AgentContext) -> str:
    """Hash effective requirements and real human input, independently of code hash."""
    material = {"task_id": task.task_id, "run_id": task.run_id, "scope_id": task.scope_id,
                "goal": task.goal, "acceptance": task.acceptance, "human": _human_material(task, context)}
    return hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()


def prepare_role_context(task: TaskInput, context: AgentContext) -> AgentContext:
    """Retain useful reads/sources, but never reuse old completion for new input."""
    result = context.model_copy(deep=True)
    fingerprint = requirement_fingerprint(task, context)
    previous = context.resume_state.get(STATE_KEY, {})
    previous = previous if isinstance(previous, dict) else {}
    changed = bool(previous.get("fingerprint") and previous["fingerprint"] != fingerprint)
    human = _human_material(task, context)
    # A fresh process with human input cannot treat untagged historical tests as
    # tests of the new requirements, even if no model resume state was supplied.
    bound_required = bool(human["messages"] or human["replies"] or changed)
    retained = []
    invalidated = []
    for observation in result.observations:
        data = observation.payload.get("data", {}) if observation.type == "tool" else {}
        data = data if isinstance(data, dict) else {}
        tag = data.get(STAMP_KEY)
        if data.get("tool_name") in _COMPLETION_TOOLS and (
                (bound_required and tag != fingerprint) or (tag is not None and tag != fingerprint)):
            invalidated.append(observation.request_id)
        else:
            retained.append(observation)
    result.observations = retained
    if changed:
        # Old claims/coverage/export plans are model-authored and may describe a
        # superseded requirement. Actual source/read observations remain above.
        result.resume_state = {}
    elif previous.get("fingerprint") != fingerprint:
        # Binding an otherwise untagged context must not authenticate decisions
        # which were never accepted for this requirement snapshot.
        result.resume_state.pop("human_decisions", None)
    result.resume_state[STATE_KEY] = {
        "fingerprint": fingerprint,
        "changed": changed,
        "human_message_ids": [m["message_id"] for m in human["messages"]][-16:],
        "invalidated_completion_request_ids": invalidated[-16:],
    }
    active_ids = {row["message_id"] for row in human_requirement_control(task, context).get("requests", [])}
    pending = _pending_clarification_ids(context, active_ids)
    if pending:
        result.resume_state[STATE_KEY]["pending_clarification_ids"] = pending
    if changed or invalidated:
        result.messages.append(Message(message_id="requirements-recheck-" + fingerprint[:16],
            scope_id=task.scope_id, sender="system", content=
            "Requirements or human input changed. Reassess the current goal, acceptance and latest human messages. "
            "Old writes/exports/test receipts do not establish completion under these requirements. "
            "Useful source bodies and current file reads remain available. Revise or mark gaps honestly; "
            "ask_human if the new information is ambiguous or conflicts with unresolved requirements. "
            "Do not invent a human answer. Identity, scope, permissions and budget are unchanged."))
    return result


def stamp_requirement_reply(reply: AgentReply, task: TaskInput, context: AgentContext) -> AgentReply:
    """Bind resumable plans to this actual input; never take a model's hash on trust."""
    result = reply.model_copy(deep=True)
    marker = {"fingerprint": requirement_fingerprint(task, context)}
    control = human_requirement_control(task, context)
    expected = {row["message_id"]: row for row in control.get("requests", [])}
    pending = set(_pending_clarification_ids(context, set(expected)))
    present, rows = _decision_candidate(reply, task, context)
    if present:
        try:
            _validate_decision_rows(rows, expected)
        except HumanDecisionError:
            # Guarded role replies reject invalid decisions before this boundary.
            # A malformed context must never be upgraded into a trusted decision.
            pass
        else:
            if "human_decisions" not in result.resume_state:
                result.resume_state["human_decisions"] = deepcopy(rows)
            if reply.kind == "ask_human" and reply.payload.question_type == "clarification":
                pending.update(row["message_id"] for row in rows if row["disposition"] == "needs_clarification")
    if pending:
        marker["pending_clarification_ids"] = sorted(pending)
    human = _human_material(task, context)
    if human["messages"]:
        # This is a small provenance aid, not the human history. The fingerprint
        # still binds EVERY actual message and the full messages stay in context.
        marker["human_message_ids"] = []
        for message in reversed(human["messages"][-16:]):
            candidate = {**marker, "human_message_ids": [message["message_id"], *marker["human_message_ids"]]}
            if len(canonical_json(candidate).encode("utf-8")) > 512:
                break
            marker = candidate
    state = {**result.resume_state, STATE_KEY: marker}
    # Preserve the public 8 KiB contract. The fingerprint is required for resume;
    # refuse an oversized reply rather than silently deleting semantic checks.
    if len(canonical_json(state).encode("utf-8")) > 8192:
        return AgentReply(task_id=task.task_id, kind="fail", payload={
            "error_code": "INVALID_REPLY", "message": "Role state plus requirement binding exceeds 8 KiB.",
            "recoverable": True}, resume_state={STATE_KEY: marker})
    result.resume_state = state
    return result


def completion_receipt(result: ToolResult, request_task: TaskInput,
                       request_context: AgentContext) -> ToolResult:
    """Stamp the requirement snapshot used to START a trusted tool request.

Do not pass the latest mutable context after a tool completes: an intervening
human update must not relabel an old test as a test of the new requirements.
"""
    tagged = result.model_copy(deep=True)
    if tagged.data.get("tool_name") in _COMPLETION_TOOLS:
        tagged.data[STAMP_KEY] = requirement_fingerprint(request_task, request_context)
    return tagged


def reply_is_current(reply: AgentReply, task: TaskInput, context: AgentContext) -> bool:
    """Controller rejects a result produced before a newly arrived human update."""
    marker = reply.resume_state.get(STATE_KEY, {})
    return (reply.task_id == task.task_id and isinstance(marker, dict)
            and marker.get("fingerprint") == requirement_fingerprint(task, context))


def apply_human_update(task: TaskInput, context: AgentContext, *, message_id: str, content: str,
                       expected_fingerprint: str, goal: str | None = None,
                       acceptance: list[str] | None = None,
                       resolved_message_ids: list[str] | None = None) -> tuple[TaskInput, AgentContext]:
    """Controller-only amendment at a step boundary; retains identity and budget.

The caller receives the actual human content and resolves effective task fields;
roles cannot invoke this function via their tool catalog. A test controller must
label scripted amendments as simulations in its external experiment manifest.
"""
    if requirement_fingerprint(task, context) != expected_fingerprint:
        raise ValueError("Human update refers to stale requirements.")
    if any(m.scope_id != task.scope_id for m in context.messages):
        raise ValueError("Cannot amend a context containing another scope.")
    if any(m.message_id == message_id for m in context.messages):
        raise ValueError("Human message was already applied.")
    resolved_message_ids = [] if resolved_message_ids is None else resolved_message_ids
    known = {m.message_id for m in context.messages if m.sender == "human" and m.scope_id == task.scope_id}
    if (not isinstance(resolved_message_ids, list) or len(resolved_message_ids) > 16
            or any(not isinstance(item, str) or item not in known for item in resolved_message_ids)
            or len(resolved_message_ids) != len(set(resolved_message_ids))):
        raise ValueError("Resolution links must uniquely name actual same-scope prior human messages.")
    message = Message(message_id=message_id, scope_id=task.scope_id, sender="human", content=content)
    values = task.model_dump(mode="json")
    if goal is not None:
        values["goal"] = goal
    if acceptance is not None:
        values["acceptance"] = acceptance
    updated_task = TaskInput.model_validate(values)
    updated_context = context.model_copy(deep=True)
    updated_context.messages.append(message)
    request_id = "human-update-" + hashlib.sha256(message_id.encode()).hexdigest()[:20]
    if any(o.request_id == request_id for o in context.observations):
        raise ValueError("Duplicate human update observation.")
    updated_context.observations.append(Observation(request_id=request_id, type="human", status="success",
        payload={"kind": "requirements_update", "message_id": message_id,
                 "requirements_applied": goal is not None or acceptance is not None,
                 "resolved_message_ids": list(resolved_message_ids),
                 "previous_fingerprint": expected_fingerprint,
                 "effective_goal": updated_task.goal, "effective_acceptance": updated_task.acceptance},
        evidence_event_ids=[request_id + "-event"]))
    return updated_task, updated_context
