"""Bounded public-contract repair exposes field types, never rejected inputs."""

from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from evo_ma.agents.reviewer import ReviewerAgent, ReviewerAgentV2, ReviewerAgentV3, ReviewerAgentV4
from evo_ma.contracts import AgentServices, canonical_json
from test_citation_repair import CapturingModel
from test_reviewer_v4_missing_support import UNSUPPORTED, fixture
from test_v2 import FACT, context, reply, task


LEGACY_FEEDBACK = (
    "The previous response failed the public JSON contract. Return a complete valid AgentReply "
    "with the bound task_id and phase. One repair attempt remains."
)
SECRET = "rejected-secret-sentinel-DoNotEcho"


def invoke(responses, *, bound=None, ctx=None, agent=None):
    model, logs = CapturingModel(responses), []
    services = AgentServices(model=model, log=lambda event, data: logs.append({"event": event, **data}))
    result = (agent or ReviewerAgentV4()).step(bound or task(), ctx or context(), services)
    return result, model, logs


def invalid_summary(good=None):
    bad = deepcopy(good or reply())
    bad["payload"]["summary"] = {"rejected_value": SECRET}
    return bad


def diagnostic(model):
    feedback = model.prompts[1][-1]["content"]
    assert model.prompts[1][-1]["role"] == "user"
    return feedback, json.loads(feedback.split("Diagnostic DATA: ", 1)[1])


@pytest.mark.parametrize("cache_layout", [True, False])
def test_invalid_contract_can_repair_to_supported_pass_in_two_calls(cache_layout):
    result, model, logs = invoke([invalid_summary(), reply()], agent=ReviewerAgentV4(cache_layout=cache_layout))
    assert model.calls == 2 and result.payload.verdict == "pass"
    assert result.resume_state["citation_checks"][0]["quote"] == FACT
    feedback, data = diagnostic(model)
    assert "8192 UTF-8 bytes" in feedback and "not a semantic grade" in feedback
    assert {"field": ["summary"], "type": "string_type"} in data["contract_errors"]
    assert data["actual_identifiers"] == {"current_read_event_ids": ["read"], "sources": [
        {"source_request_id": "fetch-request", "evidence_event_ids": ["fetch"], "partial": False}]}
    assert any(item["event"] == "reviewer_contract_failure" for item in logs)
    assert SECRET not in canonical_json(model.prompts) and SECRET not in canonical_json(logs)


@pytest.mark.parametrize("defect", ["invalid_field_type", "oversized_resume_state"])
def test_invalid_contract_can_repair_to_valid_missing_support_in_two_calls(defect):
    bound, ctx, good = fixture()
    bad = invalid_summary(good) if defect == "invalid_field_type" else deepcopy(good)
    if defect == "oversized_resume_state":
        bad["resume_state"]["discard_me"] = SECRET + "x" * 9000
    result, model, logs = invoke([bad, good], bound=bound, ctx=ctx)
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    assert result.resume_state["missing_support_checks"][0]["statement"] == UNSUPPORTED
    assert result.resume_state["citation_checks"][0]["quote"] == FACT
    assert result.payload.issues[0].expected == good["payload"]["issues"][0]["expected"]
    assert SECRET not in canonical_json(model.prompts) and SECRET not in canonical_json(logs)
    if defect == "oversized_resume_state":
        _, data = diagnostic(model)
        assert {"field": ["resume_state"], "type": "value_error"} in data["contract_errors"]


@pytest.mark.parametrize("second_failure", ["contract", "quote", "gap_report"])
def test_json_and_evidence_repairs_share_the_same_two_call_limit(second_failure):
    bound, ctx, good = fixture()
    bad = deepcopy(good)
    if second_failure == "contract":
        bad = invalid_summary(good)
    elif second_failure == "quote":
        bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote not in the actual body."
    else:
        bad["resume_state"]["missing_support_checks"][0]["read_event_id"] = "fetch"
    result, model, _ = invoke([invalid_summary(good), bad, good], bound=bound, ctx=ctx)
    assert model.calls == 2
    assert result.kind == "fail" or result.payload.verdict == "blocked"
    if second_failure == "quote":
        assert result.resume_state["review_validation"]["code"] == "QUOTE_NOT_EXACT"
    elif second_failure == "gap_report":
        assert result.resume_state["review_validation"]["code"] == "SUPPORT_GAP_REPORT"


@pytest.mark.parametrize("placement", ["top_level_key", "payload_key", "invalid_value"])
def test_rejected_secret_field_names_and_values_are_not_echoed(placement):
    bad = deepcopy(reply())
    if placement == "top_level_key":
        bad[SECRET] = "arbitrary rejected contents"
    elif placement == "payload_key":
        bad["payload"][SECRET] = "arbitrary rejected contents"
    else:
        bad["payload"]["summary"] = {"value": SECRET}
    result, model, logs = invoke([bad, reply()])
    assert result.payload.verdict == "pass" and model.calls == 2
    feedback, data = diagnostic(model)
    assert SECRET not in feedback and SECRET not in canonical_json(logs)
    assert "arbitrary rejected contents" not in feedback
    if placement != "invalid_value":
        assert any("<unknown_field>" in item["field"] for item in data["contract_errors"])


def test_validation_error_context_and_exception_message_are_not_echoed():
    captured = []
    services = AgentServices(model=CapturingModel([]), log=lambda event, data: captured.append({"event": event, **data}))
    error = ValidationError.from_exception_data("untrusted-title-" + SECRET, [{
        "type": "value_error", "loc": ("summary",), "input": SECRET,
        "ctx": {"error": ValueError(SECRET)},
    }])
    for failure in [error, ValueError(SECRET), TypeError(SECRET)]:
        feedback = ReviewerAgentV4()._json_repair_feedback(failure, task(), context(), services)
        assert SECRET not in feedback
    assert SECRET not in canonical_json(captured)


@pytest.mark.parametrize("agent", [ReviewerAgent, ReviewerAgentV2, ReviewerAgentV3])
def test_base_and_older_versions_keep_exact_original_contract_feedback(agent):
    result, model, logs = invoke([invalid_summary(), reply()], agent=agent())
    assert model.calls == 2 and result.payload.verdict == "pass"
    assert model.prompts[1][-1] == {"role": "user", "content": LEGACY_FEEDBACK}
    assert not any(item["event"] == "reviewer_contract_failure" for item in logs)


@pytest.mark.parametrize("defect", ["wrong_read_selector", "absent_report_statement"])
def test_gap_report_feedback_distinguishes_read_binding_from_absent_statement(defect):
    bound, ctx, good = fixture()
    bad = deepcopy(good)
    gap = bad["resume_state"]["missing_support_checks"][0]
    if defect == "wrong_read_selector":
        gap["read_event_id"] = "fetch-request"
    else:
        gap["statement"] = "This alleged unsupported assertion was never written in the report."
    result, model, _ = invoke([bad, good], bound=bound, ctx=ctx)
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    _, data = diagnostic(model)
    assert data["code"] == "SUPPORT_GAP_REPORT"
    assert data["details"]["current_read_event_ids"] == ["read"]
    assert data["details"]["read_event_id"] == gap["read_event_id"]
    assert data["details"]["statement_found_in_current_report"] is (defect == "wrong_read_selector")
    assert data["details"]["statement_preview"] == gap["statement"]
