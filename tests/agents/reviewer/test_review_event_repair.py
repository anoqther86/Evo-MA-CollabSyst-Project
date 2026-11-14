"""Repair2 covers review/issue event binding without silently changing IDs."""

from copy import deepcopy

import pytest

from evo_ma.contracts import AgentContext
from test_citation_repair import invoke, contradicted_context
from test_v2 import context, reply, FACT


def bad_payload_event():
    response = reply()
    response["payload"]["evidence_event_ids"] = ["read", "fetch-request"]
    return response


def test_payload_request_id_mistake_gets_one_repair_with_real_event_suggestions():
    first = bad_payload_event()
    result, model, logs = invoke([first, reply()])
    assert model.calls == 2 and result.payload.verdict == "pass"
    assert first["payload"]["evidence_event_ids"] == ["read", "fetch-request"]
    failure = next(log for log in logs if log["event"] == "reviewer_validation_failure")
    assert failure["code"] == "REVIEW_EVENT_INVALID" and failure["check_index"] == -1
    prompt = model.prompts[1][-1]["content"]
    assert '"current_artifact_read_event_ids":["read"]' in prompt
    assert '"evidence_event_ids":["fetch"]' in prompt
    assert "payload.evidence_event_ids" in prompt and "a request_id is not an event" in prompt


def test_issue_event_mistake_repairs_to_actionable_changes_requested():
    corrected = reply("changes_requested", statement="The limit is 200 items for standard accounts.")
    bad = deepcopy(corrected)
    bad["payload"]["issues"][0]["evidence_event_ids"] = ["read", "fetch-request"]
    result, model, logs = invoke([bad, corrected], contradicted_context())
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    assert result.payload.issues[0].expected == FACT
    assert result.payload.issues[0].observed == corrected["payload"]["issues"][0]["observed"]
    assert next(log for log in logs if log["event"] == "reviewer_validation_failure")["check_index"] == 0
    assert "payload.issues[0].evidence_event_ids" in model.prompts[1][-1]["content"]
    assert '"previous_check_preview":{}' in model.prompts[1][-1]["content"]


def test_repeated_wrong_event_stays_blocked_without_automatic_id_replacement():
    bad = bad_payload_event()
    result, model, logs = invoke([bad, deepcopy(bad)])
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "REVIEW_EVENT_INVALID"
    assert logs[-1]["event"] == "reviewer_repair_exhausted"


@pytest.mark.parametrize("missing", ["all", "read", "source", "truncated_read", "truncated_source", "stale_read"])
def test_missing_or_incomplete_evidence_does_not_spend_event_repair_call(missing):
    ctx = context()
    if missing == "all":
        ctx = AgentContext()
    elif missing == "read":
        ctx.observations.pop(0)
    elif missing == "source":
        ctx.observations.pop()
    elif missing == "truncated_read":
        ctx.observations[0].payload["data"]["truncated"] = True
    elif missing == "truncated_source":
        ctx.observations[1].payload["truncated"] = True
    else:
        ctx.observations[0].payload["data"]["artifact_ref"]["version"] = 2
    result, model, logs = invoke([bad_payload_event()], ctx)
    assert model.calls == 1 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["repairable"] is False
    assert not any(log["event"] == "reviewer_repair" for log in logs)


def test_wrong_reviewed_version_does_not_gain_event_repair_opportunity():
    bad = bad_payload_event()
    bad["payload"]["reviewed_artifacts"] = [{**bad["payload"]["reviewed_artifacts"][0], "version": 2}]
    result, model, _ = invoke([bad])
    assert model.calls == 1 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["repairable"] is False


def test_json_then_event_error_stops_at_two_calls():
    result, model, _ = invoke([{"kind": "invalid"}, bad_payload_event(), reply()])
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "REVIEW_EVENT_INVALID"


def test_quote_then_event_error_does_not_add_a_third_call():
    first = reply()
    first["resume_state"]["citation_checks"][0]["quote"] = "An invented quotation."
    result, model, logs = invoke([first, bad_payload_event(), reply()])
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert logs[-1]["code"] == "REVIEW_EVENT_INVALID"


def test_corrected_event_cannot_bypass_quote_or_counterevidence_guards():
    bad = bad_payload_event()
    corrected = reply()
    corrected["resume_state"]["citation_checks"][0]["quote"] = "An invented quotation."
    result, model, _ = invoke([bad, corrected])
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "QUOTE_NOT_EXACT"


def test_issue_index_outside_safe_diagnostic_range_is_recorded_as_minus_one():
    corrected = reply("changes_requested", statement="The limit is 200 items for standard accounts.")
    bad = deepcopy(corrected)
    bad["payload"]["issues"] = [deepcopy(corrected["payload"]["issues"][0]) for _ in range(17)]
    bad["payload"]["issues"][16]["evidence_event_ids"] = ["read", "fetch-request"]
    result, model, logs = invoke([bad, corrected], contradicted_context())
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    assert next(log for log in logs if log["event"] == "reviewer_validation_failure")["check_index"] == -1


def test_v1_retains_single_call_invalid_reply_for_unknown_event():
    result, model, logs = invoke([bad_payload_event(), reply()], v1=True)
    assert model.calls == 1 and result.kind == "fail" and result.payload.error_code == "INVALID_REPLY"
    assert not any(log["event"] in {"reviewer_validation_failure", "reviewer_repair"} for log in logs)
