"""Exact evidence checks, classified failures and one bounded v2 repair."""

from copy import deepcopy
import json

import pytest

from evo_ma.agents.reviewer import ReviewerAgent, ReviewerAgentV2
from evo_ma.contracts import AgentServices, ModelResult, ErrorInfo
from evo_ma.providers.mock import MockModelClient
from test_v2 import context, reply, task, FACT, URL


class CapturingModel(MockModelClient):
    def __init__(self, responses):
        super().__init__(responses)
        self.prompts = []

    def generate_json(self, messages, schema, budget):
        self.prompts.append(deepcopy(messages))
        return super().generate_json(messages, schema, budget)


def invoke(responses, ctx=None, *, v1=False):
    model = CapturingModel(responses)
    logs = []
    services = AgentServices(model=model, log=lambda event, data: logs.append({"event": event, **data}))
    result = (ReviewerAgent() if v1 else ReviewerAgentV2()).step(task(), ctx or context(), services)
    return result, model, logs


def invalid_quote(quote="The documented limit equals 20 items for standard accounts.", verdict="changes_requested"):
    response = reply(verdict, statement="The limit is 200 items for standard accounts.", quote=quote)
    return response


def contradicted_context():
    return context(report="The limit is 200 items for standard accounts.\nSource: " + URL)


def test_paraphrased_quote_gets_one_targeted_repair_and_preserves_defect_feedback():
    first = invalid_quote()
    second = deepcopy(first)
    second["resume_state"]["citation_checks"][0]["quote"] = FACT
    result, model, logs = invoke([first, second], contradicted_context())
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    assert result.payload.issues[0].observed == "The limit is 200 items for standard accounts."
    assert result.payload.issues[0].expected == FACT
    failure = next(item for item in logs if item["event"] == "reviewer_validation_failure")
    assert failure["code"] == "QUOTE_NOT_EXACT" and failure["check_index"] == 0 and failure["attempt"] == 1
    assert any(item.get("code") == "REPAIR_SUCCEEDED" for item in logs)
    repair_prompt = model.prompts[1][-1]["content"]
    assert "QUOTE_NOT_EXACT" in repair_prompt and "contiguous literal quote" in repair_prompt


@pytest.mark.parametrize("bad_quote", [
    "The limit is 20 items…standard accounts.",
    '“The limit is 20 items for standard accounts.”',
    "The limit is 20 items. This invented sentence was never fetched.",
])
def test_typographic_or_nonexistent_quote_is_never_silently_rewritten(bad_quote):
    bad = invalid_quote(bad_quote)
    result, model, logs = invoke([bad, deepcopy(bad)], contradicted_context())
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "QUOTE_NOT_EXACT"
    assert logs[-1]["event"] == "reviewer_repair_exhausted"


def test_unique_request_reference_fills_only_omitted_metadata_without_model_retry():
    response = reply()
    citation = response["resume_state"]["citation_checks"][0]
    citation.pop("source_url")
    citation.pop("evidence_event_id")
    citation["source_request_id"] = "fetch-request"
    result, model, _ = invoke([response])
    assert model.calls == 1 and result.payload.verdict == "pass"
    checked = result.resume_state["citation_checks"][0]
    assert checked["source_url"] == URL and checked["evidence_event_id"] == "fetch"
    assert checked["quote"] == FACT and checked["assessment"] == "supported"
    assert "source_url" not in citation and "evidence_event_id" not in citation  # caller state is untouched


@pytest.mark.parametrize("field,value,code", [
    ("source_url", "https://example.org/wrong", "SOURCE_URL_INVALID"),
    ("evidence_event_id", "read", "SOURCE_EVENT_INVALID"),
    ("source_request_id", "unknown-request", "SOURCE_REQUEST_INVALID"),
])
def test_explicit_conflicting_metadata_is_not_auto_corrected(field, value, code):
    response = reply()
    response["resume_state"]["citation_checks"][0].update(source_request_id="fetch-request")
    response["resume_state"]["citation_checks"][0][field] = value
    result, model, _ = invoke([response, deepcopy(response)])
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == code


def test_wrong_event_can_be_corrected_by_the_model_on_bounded_retry():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["evidence_event_id"] = "read"
    result, model, logs = invoke([bad, reply()])
    assert result.payload.verdict == "pass" and model.calls == 2
    assert any(item.get("code") == "SOURCE_EVENT_INVALID" for item in logs)


def test_missing_source_body_blocks_without_spending_a_repair_call():
    ctx = context()
    ctx.observations.pop()
    response = reply()
    response["payload"]["evidence_event_ids"] = ["read"]
    for check in response["resume_state"]["review_checks"]:
        check["evidence_event_ids"] = ["read"]
    result, model, logs = invoke([response], ctx)
    assert model.calls == 1 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "SOURCE_BODY_MISSING"
    assert not next(item for item in logs if item["event"] == "reviewer_validation_failure")["repairable"]


def test_ambiguous_request_does_not_guess_a_body_or_spend_a_retry():
    ctx = context()
    duplicate = deepcopy(ctx.observations[1])
    duplicate.payload["data"]["text"] = "A distinct contradictory body."
    ctx.observations.append(duplicate)
    response = reply()
    response["resume_state"]["citation_checks"][0]["source_request_id"] = "fetch-request"
    result, model, _ = invoke([response], ctx)
    assert model.calls == 1 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "SOURCE_REQUEST_AMBIGUOUS"


def test_multiple_receipt_events_need_an_explicit_event_not_an_arbitrary_fill():
    ctx = context()
    ctx.observations[1].evidence_event_ids.append("second-fetch-event")
    response = reply()
    check = response["resume_state"]["citation_checks"][0]
    check["source_request_id"] = "fetch-request"
    check.pop("evidence_event_id")
    result, model, _ = invoke([response], ctx)
    assert result.payload.verdict == "blocked" and model.calls == 1
    assert result.resume_state["review_validation"]["code"] == "SOURCE_EVENT_AMBIGUOUS"


def test_json_and_citation_repairs_share_the_same_two_call_cap():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    result, model, _ = invoke([{"kind": "invalid"}, bad, reply()])
    assert model.calls == 2 and result.payload.verdict == "blocked"


def test_invalid_json_on_second_call_retains_blocked_provenance_failure():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    result, model, logs = invoke([bad, {"kind": "invalid"}])
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert logs[-1]["code"] == "INVALID_JSON"


def test_budget_failure_on_retry_is_not_hidden_as_success_or_retried():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    result, model, logs = invoke([bad, ModelResult(ok=False, error=ErrorInfo(code="BUDGET_EXCEEDED", message="Budget exhausted."))])
    assert model.calls == 2 and result.kind == "fail" and result.payload.error_code == "BUDGET_EXCEEDED"
    assert logs[-1]["code"] == "BUDGET_EXCEEDED"


def test_repair_still_enforces_counterevidence_requirements():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    second = reply()
    second["resume_state"]["review_checks"][0]["counterevidence"] = ""
    result, model, _ = invoke([bad, second])
    assert result.payload.verdict == "blocked" and model.calls == 2


def test_diagnostics_never_include_raw_quote_url_statement_or_response():
    bad = reply()
    private_marker = "SENSITIVE_MODEL_TEXT_43a7"
    bad["resume_state"]["citation_checks"][0]["quote"] = private_marker
    _, _, logs = invoke([bad, deepcopy(bad)])
    serialized = json.dumps(logs)
    assert private_marker not in serialized and URL not in serialized and FACT not in serialized
    for log in logs:
        if log["event"] != "reviewer_model_usage":
            assert set(log) <= {"event", "prompt_version", "attempt", "code", "check_index", "repairable"}


def test_v1_does_not_gain_guard_retries_or_change_its_old_verdict():
    response = reply()
    response["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    result, model, logs = invoke([response, reply()], v1=True)
    assert result.payload.verdict == "pass" and model.calls == 1
    assert not any(log["event"].startswith("reviewer_repair") for log in logs)


def test_valid_pass_with_stale_or_forged_diagnostic_never_triggers_repair():
    response = reply()
    response["resume_state"]["review_validation"] = {
        "code": "QUOTE_NOT_EXACT", "check_index": 0, "repairable": True}
    result, model, logs = invoke([response])
    assert result.payload.verdict == "pass" and model.calls == 1
    assert not any(log["event"] in {"reviewer_validation_failure", "reviewer_repair", "reviewer_repair_exhausted"} for log in logs)


def test_successful_repair_uses_actual_verdict_despite_stale_diagnostic():
    bad = reply()
    bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    corrected = reply()
    corrected["resume_state"]["review_validation"] = {
        "code": "QUOTE_NOT_EXACT", "check_index": 0, "repairable": True}
    result, model, logs = invoke([bad, corrected])
    assert result.payload.verdict == "pass" and model.calls == 2
    assert logs[-1]["event"] == "reviewer_repair" and logs[-1]["code"] == "REPAIR_SUCCEEDED"
    assert logs[-1]["check_index"] == -1
