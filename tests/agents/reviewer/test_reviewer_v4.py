"""Changing prompt order cannot bypass current independent review evidence."""

from copy import deepcopy

import pytest

from evo_ma.agents.reviewer import ReviewerAgentV3, ReviewerAgentV4
from evo_ma.contracts import AgentServices, MemoryEntry, canonical_json
from test_citation_repair import CapturingModel
from test_v2 import FACT, context, reply, task


def invoke(responses, ctx=None, *, enabled=True, agent=None):
    model = CapturingModel(responses)
    result = (agent or ReviewerAgentV4(cache_layout=enabled)).step(task(), ctx or context(), AgentServices(model=model))
    return result, model


@pytest.mark.parametrize("enabled", [True, False])
def test_complete_evidence_can_pass_and_bad_quote_keeps_two_call_bound(enabled):
    result, model = invoke([reply()], enabled=enabled)
    assert result.payload.verdict == "pass" and model.calls == 1
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Not in the source."
    result, model = invoke([bad, deepcopy(bad), reply()], enabled=enabled)
    assert result.payload.verdict == "blocked" and model.calls == 2


@pytest.mark.parametrize("defect", ["source_missing", "source_partial", "changed_source", "stale_artifact"])
def test_no_cached_verdict_can_override_new_or_missing_evidence(defect):
    ctx = context()
    if defect == "source_missing":
        ctx.observations.pop()
    elif defect == "source_partial":
        ctx.observations[1].payload["truncated"] = True
    elif defect == "changed_source":
        ctx.observations[1].payload["data"]["text"] = "The new limit is 999 items."
    else:
        ctx.observations[0].payload["data"]["artifact_ref"]["version"] = 2
    result, model = invoke([reply(), reply()], ctx)
    assert result.kind == "fail" or result.payload.verdict == "blocked"
    assert model.calls <= 2
    if defect == "changed_source":
        assert "The new limit is 999 items." in canonical_json(model.prompts[0])


def test_same_role_different_control_state_has_fixed_prefix():
    first, one = invoke([reply()])
    ctx = context()
    ctx.resume_state = {"previous_verdict": "pass", "cache_layout": False}
    ctx.remaining_budget.steps_remaining = 2
    second, two = invoke([reply()], ctx)
    assert first.payload.verdict == second.payload.verdict == "pass"
    assert one.prompts[0][:6] == two.prompts[0][:6]
    assert one.prompts[0][-2] != two.prompts[0][-2]
    assert all(FACT not in message["content"] for message in one.prompts[0] if message["role"] == "system")


def test_reused_instance_does_not_retain_memories_or_source_bodies():
    agent = ReviewerAgentV4()
    ctx = context()
    ctx.memories = [MemoryEntry(memory_id="advice", owner_agent="reviewer", scope_id=task().scope_id,
        trigger="check", lesson="unique prior advice", source_task_id="old", evidence_event_ids=["event-old"])]
    _, first = invoke([reply()], ctx, agent=agent)
    _, second = invoke([reply()], agent=agent)
    assert "unique prior advice" in canonical_json(first.prompts)
    assert "unique prior advice" not in canonical_json(second.prompts)
    assert ReviewerAgentV3.prompt_version == "reviewer-v3-check-repair1"


def test_wrong_scope_memory_is_refused_before_model_access():
    ctx = context()
    ctx.memories = [MemoryEntry(memory_id="bad", owner_agent="reviewer", scope_id="other",
        trigger="check", lesson="secret", source_task_id="old", evidence_event_ids=["event-old"])]
    result, model = invoke([reply()], ctx)
    assert result.kind == "fail" and result.payload.error_code == "PERMISSION_DENIED"
    assert model.calls == 0


@pytest.mark.parametrize("value", ["on", 1, None])
def test_cache_control_is_typed_trusted_startup_only(value):
    with pytest.raises(TypeError):
        ReviewerAgentV4(cache_layout=value)
