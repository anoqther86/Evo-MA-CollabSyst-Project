"""Carry one complete, unexecuted write across an interrupted local audit."""
from copy import deepcopy
from hashlib import sha256

from evo_ma.contracts import canonical_json
from .proposal_audit import AUDIT_VERSION


STATE_KEY = "pending_research_audit"


def _binding(task, context, policy_hash, candidate):
    # Receipt changes, coordinator messages and human updates each invalidate the draft.
    data = [AUDIT_VERSION, policy_hash, task.model_dump(mode="json"),
            context.model_dump(mode="json", exclude={"remaining_budget", "resume_state"}), candidate]
    return sha256(canonical_json(data).encode("utf-8")).hexdigest()


def saved_write(state, task, context, policy_hash):
    ticket = state.get(STATE_KEY)
    if not isinstance(ticket, dict) or context.phase != "work":
        return None
    candidate = ticket.get("candidate")
    if (not isinstance(candidate, dict) or ticket.get("binding") != _binding(task, context, policy_hash, candidate)
            or not isinstance(candidate.get("arguments"), dict) or not isinstance(candidate.get("claims"), list)):
        return None
    return {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": deepcopy(candidate["arguments"])},
            "resume_state": {k: deepcopy(candidate[k]) for k in ("claims", "handoff", "human_decisions")
                             if candidate.get(k) is not None}}


def keep_write(state, task, context, policy_hash, candidate):
    ticket = {"candidate": candidate, "binding": _binding(task, context, policy_hash, candidate)}
    # Preserve existing controller state and only carry whole drafts that fit.
    if len(canonical_json({**state, STATE_KEY: ticket}).encode("utf-8")) <= 7600:
        state[STATE_KEY] = ticket
