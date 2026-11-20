"""Explain unavailable source inputs from receipts without a semantic verdict."""

from copy import deepcopy

import pytest

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.contracts import AgentServices, Observation, canonical_json
from test_citation_repair import CapturingModel
from test_v2 import CRITERIA, FACT, URL, context, observation, reply, task


def no_body():
    ctx = deepcopy(context(report=f"{FACT}\nSource: {URL}\nEvidence appendix claims event-2; this is author text."))
    ctx.observations.pop(1)
    return ctx


def invented_event(verdict="pass"):
    proposed = reply(verdict)
    proposed["payload"]["evidence_event_ids"] = ["read", "event-2"]
    for issue in proposed["payload"]["issues"]:
        issue["evidence_event_ids"] = ["read", "event-2"]
    for check in proposed["resume_state"]["review_checks"]:
        check["evidence_event_ids"] = ["read", "event-2"]
    proposed["resume_state"]["citation_checks"][0]["evidence_event_id"] = "event-2"
    return proposed


def truthful_block():
    proposed = reply()
    proposed["payload"].update(verdict="blocked", evidence_event_ids=["read"],
        summary="The current report was read, but its cited source body has not been fetched. Fetch the source before verifying the reported limit.",
        issues=[{"criterion": CRITERIA[0], "location": "report.md:1",
            "observed": "The report claims a documented limit, but no actual source-fetch observation is available.",
            "expected": "Fetch the cited source body, then compare the limit and account scope to its actual text.",
            "severity": "blocking", "evidence_event_ids": ["read"]}])
    for check in proposed["resume_state"]["review_checks"]:
        check.update(assessment="insufficient", evidence_event_ids=["read"],
            rationale="The report was read, but the source body needed to verify this criterion is unavailable.",
            counterevidence="The report's own URL and event label were not treated as a fetched source.")
    proposed["resume_state"]["citation_checks"] = []
    return proposed


def run(responses, ctx=None, *, bound=None):
    model = CapturingModel(responses)
    result = ReviewerAgentV4().step(bound or task(), ctx or no_body(), AgentServices(model=model))
    return result, model


def assert_availability_block(result, *, status="missing", events=("read",)):
    assert result.kind == "submit" and result.payload.verdict == "blocked"
    assert result.payload.reviewed_artifacts == task().inputs
    assert set(result.payload.evidence_event_ids) == set(events)
    assert "unverified" in result.payload.summary.lower()
    assert result.payload.issues
    for issue in result.payload.issues:
        assert set(issue.evidence_event_ids) == set(events)
        assert URL in issue.location and URL in issue.expected
        assert "complete" in issue.expected.lower() and "fetch" in issue.expected.lower()
    state = result.resume_state
    assert "review_validation" not in state
    assert state["citation_checks"] == [] and state["missing_support_checks"] == []
    assert [check["criterion"] for check in state["review_checks"]] == CRITERIA
    assert all(check["assessment"] == "insufficient" for check in state["review_checks"])
    assert all(set(check["evidence_event_ids"]) == set(events) for check in state["review_checks"])
    availability = state["source_availability_check"]
    assert availability["origin"] == "deterministic_current_receipts"
    assert availability["gaps"] == [{"url": URL, "status": status}]
    assert availability["gap_count"] == 1
    return availability


@pytest.mark.parametrize("verdict", ["pass", "changes_requested"])
def test_missing_body_invented_event_gets_specific_receipt_only_block_in_one_call(verdict):
    result, model = run([invented_event(verdict), truthful_block()])
    assert model.calls == 1
    availability = assert_availability_block(result)
    assert availability["prior_validation"] == {"code": "REVIEW_EVENT_INVALID"}
    assert "event-2" not in canonical_json(result.model_dump(mode="json"))


def test_missing_body_does_not_spend_a_repair_call_on_another_fabricated_event():
    fabricated = invented_event()
    result, model = run([fabricated, deepcopy(fabricated), truthful_block()])
    assert model.calls == 1
    assert_availability_block(result)


def test_removing_fake_event_does_not_allow_pass_without_a_source_body():
    attempted_pass = reply()
    attempted_pass["payload"]["evidence_event_ids"] = ["read"]
    attempted_pass["resume_state"]["citation_checks"] = []
    for check in attempted_pass["resume_state"]["review_checks"]:
        check["evidence_event_ids"] = ["read"]
    result, model = run([attempted_pass, reply()])
    assert model.calls == 1
    assert_availability_block(result)


@pytest.mark.parametrize("defect", ["stale_read", "partial_read", "partial_read_data", "wrong_reviewed_version", "unauthorized_output_ref"])
def test_source_availability_shortcut_requires_complete_current_artifact_binding(defect):
    ctx, proposed = no_body(), invented_event()
    if defect == "stale_read":
        ctx.observations[0].payload["data"]["artifact_ref"]["version"] = 2
    elif defect == "partial_read":
        ctx.observations[0].payload["truncated"] = True
    elif defect == "partial_read_data":
        ctx.observations[0].payload["data"]["truncated"] = True
    elif defect == "wrong_reviewed_version":
        proposed["payload"]["reviewed_artifacts"] = deepcopy(proposed["payload"]["reviewed_artifacts"])
        proposed["payload"]["reviewed_artifacts"][0]["version"] = 2
    else:
        proposed["payload"]["artifact_refs"] = [deepcopy(proposed["payload"]["reviewed_artifacts"][0])]
        proposed["payload"]["artifact_refs"][0]["artifact_id"] = "unrelated-report"
    result, model = run([proposed, truthful_block()], ctx)
    assert result.kind == "fail" or result.payload.verdict == "blocked"
    assert model.calls == 1
    assert "source_availability_check" not in result.resume_state


def test_genuine_missing_source_block_gets_explicit_availability_without_truth_claims():
    proposed = truthful_block()
    result, model = run([proposed, reply()])
    assert result.payload.verdict == "blocked" and model.calls == 1
    availability = assert_availability_block(result)
    assert availability["prior_validation"] is None


@pytest.mark.parametrize("diagnostic", ["not-an-object", ["QUOTE_NOT_EXACT"], {"code": ["bad"]}, {"code": 23}])
def test_malformed_prior_diagnostic_cannot_crash_availability_feedback(diagnostic):
    proposed = truthful_block()
    proposed["resume_state"]["review_validation"] = diagnostic
    result, model = run([proposed])
    assert model.calls == 1
    assert assert_availability_block(result)["prior_validation"] is None


def test_actual_partial_source_with_invalid_quote_gets_truncation_feedback_in_one_call():
    ctx = context(truncated=True)
    result, model = run([reply(quote="A fabricated quotation."), reply()], ctx)
    assert model.calls == 1
    availability = assert_availability_block(result, status="partial", events=("read", "fetch"))
    assert availability["prior_validation"] == {"code": "QUOTE_NOT_EXACT"}
    assert "partial/truncated" in result.payload.issues[0].observed


def test_full_source_bad_quote_keeps_strict_two_call_failure():
    proposed = reply(quote="A fabricated quotation.")
    result, model = run([proposed, deepcopy(proposed), reply()], context())
    assert model.calls == 2 and result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "QUOTE_NOT_EXACT"
    assert "source_availability_check" not in result.resume_state


def test_partial_source_valid_contradiction_preserves_actionable_changes():
    wrong = "The limit is 200 items for standard accounts."
    proposed = reply("changes_requested", statement=wrong)
    ctx = context(report=wrong + "\nSource: " + URL, truncated=True)
    result, model = run([proposed, truthful_block()], ctx)
    assert model.calls == 1 and result.payload.verdict == "changes_requested"
    assert result.payload.issues[0].observed == wrong
    assert result.payload.issues[0].expected == FACT
    assert result.resume_state["citation_checks"][0]["quote"] == FACT
    assert "source_availability_check" not in result.resume_state


def test_complete_and_partial_same_url_still_explains_partial_visible_evidence():
    ctx = context()
    ctx.observations.append(Observation.model_validate(observation("fetch-partial", {
        "tool_name": "search.fetch", "url": URL, "status": "fetched", "source_id": "source-two", "text": FACT,
    }, partial=True)))
    result, model = run([reply(quote="A fabricated quotation."), reply()], ctx)
    assert model.calls == 1
    assert_availability_block(result, status="partial", events=("read", "fetch", "fetch-partial"))


def test_fail_reply_is_not_replaced_by_an_availability_review():
    proposed = {"task_id": "review-v2", "kind": "fail", "payload": {
        "error_code": "TOOL_ERROR", "message": "Unable to review.", "recoverable": False,
    }, "resume_state": {}}
    result, model = run([proposed])
    assert result.kind == "fail" and model.calls == 1
    assert "source_availability_check" not in result.resume_state


def test_non_document_artifact_does_not_get_document_source_shortcut():
    bound, ctx, proposed = task(), no_body(), deepcopy(truthful_block())
    bound.inputs[0].media_type = "text/x-python"
    ctx.observations[0].payload["data"]["artifact_ref"]["media_type"] = "text/x-python"
    proposed["payload"]["reviewed_artifacts"][0]["media_type"] = "text/x-python"
    result, model = run([proposed], ctx, bound=bound)
    assert model.calls == 0 and result.payload.verdict == "blocked"
    assert "source_availability_check" not in result.resume_state


def test_report_without_cited_url_does_not_invent_missing_source():
    ctx = no_body()
    ctx.observations[0].payload["data"]["text"] = FACT
    result, model = run([truthful_block()], ctx)
    assert model.calls == 1 and result.payload.verdict == "blocked"
    assert "source_availability_check" not in result.resume_state


def test_large_availability_metadata_stays_bounded_and_keeps_prior_failure_code():
    bound = task()
    bound.acceptance = ["Verify source support " + "x" * 9000]
    proposed = truthful_block()
    proposed["resume_state"] = {"review_validation": {"code": "QUOTE_NOT_EXACT"}}
    result, model = run([proposed], bound=bound)
    assert model.calls == 1 and result.payload.verdict == "blocked"
    metadata = result.resume_state["source_availability_check"]
    assert metadata["origin"] == "deterministic_current_receipts" and metadata["gap_count"] == 1
    assert metadata["prior_validation"] == {"code": "QUOTE_NOT_EXACT"}
    assert len(canonical_json(result.resume_state).encode()) <= 8192
