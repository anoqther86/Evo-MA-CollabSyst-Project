"""Trusted role registration, separate from task text and generated content."""

from __future__ import annotations

from typing import Any

from evo_ma.agents.base import Agent, ScriptedAgent
from evo_ma.agents.coordinator import CoordinatorAgent
from evo_ma.contracts import ROLES


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, Agent] = {}

    def register(self, role: str, agent: Agent, *, replace: bool = False) -> None:
        if role not in ROLES:
            raise ValueError(f"Unknown role: {role}")
        if not isinstance(agent, Agent):
            raise TypeError("Registered agent must expose step(task, context, services).")
        if role in self._agents and not replace:
            raise ValueError(f"Role already registered: {role}")
        self._agents[role] = agent

    def resolve(self, role: str) -> Agent:
        try:
            return self._agents[role]
        except KeyError as exc:
            raise ValueError(f"Role not registered: {role}") from exc

    def roles(self) -> tuple[str, ...]:
        return tuple(role for role in ROLES if role in self._agents)


def minimal_replies(role: str) -> list[dict[str, Any]]:
    if role == "reviewer":
        return [{
            "kind": "submit",
            "payload": {
                "result_type": "review",
                "summary": "Mock reviewer has not performed a real artifact check.",
                "artifact_refs": [],
                "evidence_event_ids": [],
                "verdict": "blocked",
                "reviewed_artifacts": "$INPUTS",
                "issues": [{
                    "criterion": "independent verification",
                    "location": "mock",
                    "expected": "Real evidence-backed checks by the Reviewer implementation.",
                    "observed": "Only a first-stage deterministic fixture is installed.",
                    "severity": "error",
                    "evidence_event_ids": [],
                }],
            },
        }]
    result_type = {"coordinator": "answer", "researcher": "research", "coder": "code"}[role]
    return [{
        "kind": "submit",
        "payload": {
            "result_type": result_type,
            "summary": f"Mock {role} handoff; no search, code execution or real model call occurred.",
            "artifact_refs": "$INPUTS",
            "evidence_event_ids": [],
        },
    }]


def default_registry(
    scripts: dict[str, list[dict[str, Any]] | dict[str, Any]] | None = None,
) -> AgentRegistry:
    scripts = scripts or {}
    if set(scripts) - set(ROLES):
        raise ValueError("Mock scripts contain an unknown role.")
    registry = AgentRegistry()
    for role in ROLES:
        script = scripts.get(role)
        offer_reply = None
        if isinstance(script, dict):
            if set(script) - {"replies", "offer_reply"} or "replies" not in script:
                raise ValueError("Role script settings require replies and optionally offer_reply.")
            offer_reply = script.get("offer_reply")
            script = script["replies"]
        if script is not None and not isinstance(script, list):
            raise ValueError("Role replies must be a JSON array.")
        if role == "coordinator":
            agent: Agent = CoordinatorAgent(script, offer_reply=offer_reply)
        else:
            agent = ScriptedAgent(role, script if script is not None else minimal_replies(role), offer_reply=offer_reply)
        registry.register(role, agent)
    return registry
