"""Public role protocol and deterministic, resumable development agent."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from evo_ma.contracts import Agent, AgentContext, AgentReply, AgentServices, TaskInput, validate_reply


class ScriptedAgent:
    """A fixture-driven role, not a trained or autonomous model implementation.

    The cursor lives in resume_state, so one role instance can serve independent
    tasks and a newly constructed instance can resume after a restart. Templates
    are JSON data only. Placeholders replace whole values, never evaluate code.
    """

    def __init__(
        self,
        role: str,
        replies: list[dict[str, Any]],
        offer_reply: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> None:
        if role not in {"coordinator", "researcher", "coder", "reviewer"}:
            raise ValueError("Unknown role.")
        self.role = role
        self._replies = deepcopy(replies)
        self._offer_reply = deepcopy(offer_reply)

    @staticmethod
    def _expand(value: Any, task: TaskInput, context: AgentContext) -> Any:
        if isinstance(value, str):
            if value in {"$TASK_ID", "TASK_ID"}:
                return task.task_id
            if value == "$FIRST_INPUT" and task.inputs:
                return task.inputs[0].model_dump(mode="json")
            if value == "$INPUTS":
                return [item.model_dump(mode="json") for item in task.inputs]
            if value == "$OBSERVATION_ARTIFACTS":
                refs: list[dict[str, Any]] = []
                for observation in context.observations:
                    payload = observation.payload
                    for ref in payload.get("artifact_refs", []):
                        if ref not in refs:
                            refs.append(deepcopy(ref))
                return refs
            if value == "$LAST_CHILD_TASK_ID":
                for observation in reversed(context.observations):
                    child = observation.payload.get("task_id") or observation.payload.get("child_task_id")
                    if child:
                        return child
                raise ValueError("No child task ID is available in observations.")
            return value
        if isinstance(value, list):
            return [ScriptedAgent._expand(item, task, context) for item in value]
        if isinstance(value, dict):
            return {key: ScriptedAgent._expand(item, task, context) for key, item in value.items()}
        return value

    def step(self, task: TaskInput, context: AgentContext, services: AgentServices) -> AgentReply:
        del services
        if task.assigned_agent != self.role:
            raise ValueError("Agent role does not match the trusted task assignment.")
        state = deepcopy(context.resume_state)
        cursor = state.get("_cursor", 0)
        if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
            raise ValueError("Invalid mock resume cursor.")
        if context.phase == "offer":
            offer_cursor = state.get("_offer_cursor", 0)
            if isinstance(offer_cursor, bool) or not isinstance(offer_cursor, int) or offer_cursor < 0:
                raise ValueError("Invalid mock invitation cursor.")
            offer = self._offer_reply
            if isinstance(offer, list):
                offer = offer[offer_cursor] if offer_cursor < len(offer) else None
            raw = deepcopy(offer or {"kind": "accept", "payload": {"reason": "mock fixture"}})
            state["_offer_cursor"] = offer_cursor + 1
        elif cursor < len(self._replies):
            raw = deepcopy(self._replies[cursor])
            state["_cursor"] = cursor + 1
        else:
            raw = {
                "kind": "fail",
                "payload": {
                    "error_code": "INVALID_REPLY",
                    "message": "Mock reply script exhausted; no success is inferred.",
                    "recoverable": False,
                },
            }
        raw = self._expand(raw, task, context)
        state.update(raw.pop("resume_state", {}))
        if context.phase == "offer":
            state["_offer_cursor"] = offer_cursor + 1
            state["_cursor"] = cursor
        elif cursor < len(self._replies):
            state["_cursor"] = cursor + 1
        raw.setdefault("schema_version", "1")
        raw.setdefault("task_id", task.task_id)
        raw["resume_state"] = state
        return validate_reply(AgentReply.model_validate(raw), task, context)
