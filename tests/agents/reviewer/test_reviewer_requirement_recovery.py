"""Reviewer continuations preserve accepted human decisions through real preflight paths."""
from copy import deepcopy

import pytest

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint, stamp_requirement_reply
from evo_ma.contracts import AgentReply
from test_reviewer_v4_code import fixture, invoke


def revised_fixture(*, tests=True, media="text/x-python"):
    task, context, good = fixture(tests=tests, media=media)
    task, context = apply_human_update(task, context, message_id="bounds", content="Retain the page-size bound.",
        expected_fingerprint=requirement_fingerprint(task, context), goal=task.goal + " Retain the page-size bound.")
    row = {"message_id": "bounds", "disposition": "applied", "rationale": "The controller retained the current bound.",
        "effect": "Review the source and current tests against that bound."}
    prior = AgentReply(task_id=task.task_id, kind="tool", payload={"tool_name": "search.query", "arguments": {}},
        resume_state={"human_decisions": [row]})
    context.resume_state = stamp_requirement_reply(prior, task, context).resume_state
    for observation in context.observations:
        if observation.payload.get("data", {}).get("tool_name") == "code.test":
            observation.payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, context)
    return task, context, good, row


def test_code_preflight_test_keeps_ack_then_review_passes_without_repeating_ack_or_test():
    task, context, good, row = revised_fixture(tests=False)
    output, model, _ = invoke([], task=task, ctx=context)
    assert output.kind == "tool" and output.payload.tool_name == "code.test" and model.calls == 0
    assert output.resume_state["human_decisions"] == [row]
    _, tested, _ = fixture()
    receipt = tested.observations[-1].model_copy(deep=True)
    receipt.payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, context)
    context.observations.append(receipt)
    context.resume_state = deepcopy(output.resume_state)
    result, model, _ = invoke([good], task=task, ctx=context)
    assert result.kind == "submit" and result.payload.verdict == "pass" and model.calls == 1
    assert result.resume_state["human_decisions"] == [row]


@pytest.mark.parametrize("media", ["text/x-python", "text/markdown"])
def test_both_review_modes_reuse_current_ack_without_bypassing_other_review_guards(media):
    task, context, good, row = revised_fixture(media=media)
    if media == "text/markdown":
        # A document with no checked sources remains blocked after human recovery.
        good["payload"].update(verdict="blocked", summary="Document source verification is still required.", evidence_event_ids=["read"])
    output, model, _ = invoke([good], task=task, ctx=context)
    assert output.payload.verdict == ("pass" if media == "text/x-python" else "blocked")
    assert model.calls == 1 and output.resume_state["human_decisions"] == [row]
    assert output.resume_state.get("review_validation", {}).get("code") not in {"HUMAN_DECISION_REQUIRED", "CODE_HUMAN_DECISION"}


def test_declared_conflict_on_applied_update_reaches_model_before_automatic_test():
    task, context, _, row = revised_fixture(tests=False)
    row["disposition"] = "needs_clarification"
    ask = AgentReply(task_id=task.task_id, kind="ask_human", payload={"question_type": "clarification",
        "question": "Should every request retain the maximum?", "options": []}, resume_state={"human_decisions": [row]})
    context.resume_state = stamp_requirement_reply(ask, task, context).resume_state
    proposal = ask.model_dump(mode="json")
    proposal["resume_state"] = {}
    output, model, _ = invoke([proposal], task=task, ctx=context)
    assert output.kind == "ask_human" and model.calls == 1
    assert output.resume_state["requirements_state"]["pending_clarification_ids"] == ["bounds"]


def test_new_unrelated_update_needs_current_decision_despite_prior_ack():
    task, context, good, _ = revised_fixture()
    task, context = apply_human_update(task, context, message_id="format", content="Explain the boundary tests.",
        expected_fingerprint=requirement_fingerprint(task, context), goal=task.goal + " Explain the boundary tests.")
    for observation in context.observations:
        if observation.payload.get("data", {}).get("tool_name") == "code.test":
            observation.payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, context)
    output, model, _ = invoke([good, deepcopy(good)], task=task, ctx=context)
    assert output.payload.verdict == "blocked" and model.calls == 2
    assert output.resume_state["review_validation"]["code"] == "CODE_HUMAN_DECISION"
