"""Minimal Coordinator fixture; model-driven planning belongs to the next phase."""

from __future__ import annotations

from typing import Any

from evo_ma.agents.base import ScriptedAgent


class CoordinatorAgent(ScriptedAgent):
    """Finite mock plan and synthesis, replaceable through the role registry."""

    def __init__(
        self,
        replies: list[dict[str, Any]] | None = None,
        offer_reply: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(
            "coordinator",
            replies if replies is not None else [
                {
                    "kind": "plan",
                    "payload": {
                        "items": [
                            {
                                "local_key": "research",
                                "proposed_agent": "researcher",
                                "goal": "Return a labelled mock research summary.",
                                "input_refs": [],
                                "acceptance": ["The output explicitly identifies mock evidence."],
                                "depends_on": [],
                            },
                            {
                                "local_key": "code",
                                "proposed_agent": "coder",
                                "goal": "Return a labelled mock code handoff.",
                                "input_refs": [],
                                "acceptance": ["No generated code is executed."],
                                "depends_on": [{"local_key": "research"}],
                            },
                        ],
                        "updates": [],
                        "wait_for": [{"local_key": "research"}, {"local_key": "code"}],
                    },
                },
                {
                    "kind": "submit",
                    "payload": {
                        "result_type": "answer",
                        "summary": "Mock collaboration fixture completed; this is not an evaluated task score.",
                        "artifact_refs": "$OBSERVATION_ARTIFACTS",
                        "evidence_event_ids": [],
                    },
                },
            ],
            offer_reply=offer_reply,
        )
