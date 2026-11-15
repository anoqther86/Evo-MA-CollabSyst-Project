"""Human events establish requirements, never implementation or execution facts."""
from copy import deepcopy
import json
import pytest

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from test_reviewer_v4_code import fixture, invoke, finding_reply


def amend(task, ctx, *, applied):
    return apply_human_update(task, ctx, message_id="page-limit-update",
        content="Keep the page-size maximum, but also return an unlimited page when asked.",
        expected_fingerprint=requirement_fingerprint(task, ctx),
        **({"goal": task.goal + " Retain the current maximum."} if applied else {}))


def acknowledgement():
    return [{"message_id": "page-limit-update", "disposition": "applied",
        "rationale": "The controller retained the maximum in current requirements.",
        "effect": "Review the current code against the unchanged size limit."}]


def test_pending_conflict_reaches_control_tail_and_can_ask_before_auto_test():
    task, ctx, _ = fixture(tests=False)
    task, ctx = amend(task, ctx, applied=False)
    ask = {"task_id": task.task_id, "kind": "ask_human", "payload": {"question_type": "clarification",
        "question": "Should the maximum apply to every page or is an unlimited mode allowed?", "options": []}}
    result, model, _ = invoke([ask], task=task, ctx=ctx)
    assert result.kind == "ask_human" and model.calls == 1
    tail = json.loads(model.prompts[0][-1]["content"].split("trusted_operational_state=", 1)[1])
    request = tail["human_requirements"]["requests"][0]
    assert request["message_id"] == "page-limit-update" and "unlimited" in request["content"]
    assert not request["controller_applied"]


def test_actual_human_event_can_explain_code_issue_without_code_events_rejection():
    task, ctx, good = fixture()
    task, ctx = amend(task, ctx, applied=True)
    ctx.observations[1].payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, ctx)
    proposed = finding_reply(task, good)
    proposed["resume_state"]["human_decisions"] = acknowledgement()
    event = ctx.observations[-1].evidence_event_ids[0]
    proposed["payload"]["evidence_event_ids"].append(event)
    proposed["payload"]["issues"][0]["evidence_event_ids"].append(event)
    proposed["resume_state"]["review_checks"][0]["evidence_event_ids"].append(event)
    result, model, _ = invoke([proposed], task=task, ctx=ctx)
    assert result.payload.verdict == "changes_requested" and model.calls == 1


def test_human_event_cannot_replace_code_read_or_actual_test_evidence():
    task, ctx, good = fixture()
    task, ctx = amend(task, ctx, applied=True)
    ctx.observations[1].payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, ctx)
    proposed = finding_reply(task, good)
    proposed["resume_state"]["human_decisions"] = acknowledgement()
    event = ctx.observations[-1].evidence_event_ids[0]
    proposed["payload"]["evidence_event_ids"].append(event)
    proposed["resume_state"]["code_findings"][0]["read_event_id"] = event
    result, model, _ = invoke([proposed, deepcopy(proposed)], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "CODE_FINDING"
    proposed = deepcopy(good)
    proposed["resume_state"]["human_decisions"] = acknowledgement()
    proposed["resume_state"]["review_checks"][1]["evidence_event_ids"] = [event]
    result, _, _ = invoke([proposed, deepcopy(proposed)], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked"


def test_current_human_ack_is_required_even_when_code_and_tests_are_complete():
    task, ctx, good = fixture()
    task, ctx = amend(task, ctx, applied=True)
    ctx.observations[1].payload["data"]["requirements_fingerprint"] = requirement_fingerprint(task, ctx)
    result, model, _ = invoke([good, deepcopy(good)], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "CODE_HUMAN_DECISION"


def test_document_review_also_has_prominent_control_and_completion_gate():
    task, ctx, good = fixture(media="text/markdown")
    task, ctx = amend(task, ctx, applied=True)
    good["payload"].update(verdict="blocked", summary="Further document verification is required.", evidence_event_ids=["read"])
    result, model, _ = invoke([good, deepcopy(good)], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "HUMAN_DECISION_REQUIRED"
    tail = json.loads(model.prompts[0][-1]["content"].split("trusted_operational_state=", 1)[1])
    assert tail["human_requirements"]["requests"][0]["message_id"] == "page-limit-update"
    good["resume_state"]["human_decisions"] = acknowledgement()
    result, model, _ = invoke([good], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 1
    assert result.resume_state.get("review_validation", {}).get("code") != "HUMAN_DECISION_REQUIRED"


def test_ignored_update_block_can_repair_to_actual_clarification_once():
    task, ctx, good = fixture()
    task, ctx = amend(task, ctx, applied=False)
    good["payload"].update(verdict="blocked", summary="Current work is blocked.")
    ask = {"task_id": task.task_id, "kind": "ask_human", "payload": {"question_type": "clarification",
        "question": "Does the maximum still apply or is a distinct unrestricted mode required?", "options": []}}
    result, model, _ = invoke([good, ask], task=task, ctx=ctx)
    assert result.kind == "ask_human" and model.calls == 2


@pytest.mark.parametrize("media", ["text/x-python", "text/markdown"])
def test_human_repair_has_exact_message_ids_and_schema_without_logging_rejected_text(media):
    task, ctx, bad = fixture(media=media)
    task, ctx = amend(task, ctx, applied=False)
    bad["payload"].update(verdict="blocked", summary="Requirement clarification is needed.")
    bad["resume_state"]["human_decisions"] = [{**acknowledgement()[0], "message_id": "rejected-secret-id"}]
    ask = {"task_id": task.task_id, "kind": "ask_human", "payload": {"question_type": "clarification",
        "question": "Should the maximum remain binding, or should a separate unlimited mode exist?", "options": []}}
    result, model, logs = invoke([bad, ask], task=task, ctx=ctx)
    assert result.kind == "ask_human" and model.calls == 2
    sent = str(model.prompts[1])
    assert "page-limit-update" in sent and "exact_row_fields" in sent and "allowed_dispositions" in sent
    assert "UNKNOWN_ID" in sent and "500" in sent
    failures = [entry for entry in logs if entry["event"] == "reviewer_validation_failure"]
    assert failures[0]["reason"] == "UNKNOWN_ID" and failures[0]["row_index"] == 0
    assert "rejected-secret-id" not in str(logs)
