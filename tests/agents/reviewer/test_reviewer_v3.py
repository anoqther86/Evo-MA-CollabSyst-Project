"""v3 concise feedback inherits v2 validation, without an evaluator oracle."""

from copy import deepcopy

import pytest

from evo_ma.agents.reviewer import ReviewerAgent, ReviewerAgentV2, ReviewerAgentV3
from evo_ma.contracts import AgentServices, MemoryEntry
from test_citation_repair import CapturingModel
from test_v2 import FACT, URL, context, reply, task


def invoke(responses, ctx=None, bound=None):
    model = CapturingModel(responses)
    logs = []
    result = ReviewerAgentV3().step(bound or task(), ctx or context(),
        AgentServices(model=model, log=lambda event, data: logs.append({"event": event, **data})))
    return result, model, logs


def test_prompt_reduces_repetition_and_requests_actionable_reported_memory_usage():
    prompt = ReviewerAgentV3.system_prompt
    assert len(prompt) < len(ReviewerAgentV2.system_prompt)
    assert "concrete replacement/addition/removal" in prompt
    assert "applied_memory_ids" in prompt and "one\nor two sentences" in prompt
    assert ReviewerAgent.prompt_version == "reviewer-v1"
    assert ReviewerAgentV2.prompt_version == "reviewer-v2-citation-repair2"


def test_supported_document_passes_and_keeps_machine_evidence_separate():
    response = reply()
    response["resume_state"]["applied_memory_ids"] = []
    result, model, _ = invoke([response])
    assert result.payload.verdict == "pass" and model.calls == 1
    assert result.resume_state["review_checks"] and result.resume_state["citation_checks"]
    assert result.resume_state["applied_memory_ids"] == []


def test_distinct_actionable_issues_survive_but_exact_duplicates_merge():
    statement = "The limit is 200 items for standard accounts."
    response = reply("changes_requested", statement=statement)
    original = response["payload"]["issues"][0]
    original["expected"] = "Replace 200 with 20; retain the standard-account qualification."
    second = {**original, "location": "report.md:5", "observed": "The same 200-item claim is repeated."}
    duplicate = {**original, "evidence_event_ids": ["fetch", "read"]}
    response["payload"]["issues"] = [original, duplicate, second]
    result, _, _ = invoke([response], context(report=statement + "\n" + URL))
    assert result.payload.verdict == "changes_requested"
    assert len(result.payload.issues) == 2
    assert result.payload.issues[0].expected == original["expected"]
    assert result.payload.issues[0].evidence_event_ids == ["read", "fetch"]
    assert len(response["payload"]["issues"]) == 3  # No mutation of model data.


@pytest.mark.parametrize("field,value", [("quote", "A nonexistent quotation."),
    ("source_url", "https://example.org/forged"), ("evidence_event_id", "fetch-request")])
def test_invalid_citation_keeps_strict_guard_and_one_repair(field, value):
    bad = reply()
    bad["resume_state"]["citation_checks"][0][field] = value
    result, model, logs = invoke([bad, reply()])
    assert result.payload.verdict == "pass" and model.calls == 2
    assert any(event["event"] == "reviewer_validation_failure" for event in logs)
    assert all(event.get("prompt_version") == "reviewer-v3-check-repair1" for event in logs)


def test_wrong_event_never_silently_changes_and_exhausted_repair_blocks():
    bad = reply()
    bad["payload"]["evidence_event_ids"] = ["read", "fetch-request"]
    result, model, _ = invoke([bad, deepcopy(bad), reply()])
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "REVIEW_EVENT_INVALID"
    assert bad["payload"]["evidence_event_ids"][-1] == "fetch-request"


@pytest.mark.parametrize("defect", ["source_missing", "read_missing", "read_partial", "source_partial", "stale_read"])
def test_missing_complete_current_evidence_cannot_pass(defect):
    ctx = context()
    response = reply()
    if defect == "source_missing":
        ctx.observations.pop()
        response["payload"]["evidence_event_ids"] = ["read"]
        for check in response["resume_state"]["review_checks"]:
            check["evidence_event_ids"] = ["read"]
    elif defect == "read_missing":
        ctx.observations.pop(0)
    elif defect == "read_partial":
        ctx.observations[0].payload["data"]["truncated"] = True
    elif defect == "source_partial":
        ctx.observations[1].payload["truncated"] = True
    else:
        ctx.observations[0].payload["data"]["artifact_ref"]["sha256"] = "b" * 64
    result, _, _ = invoke([response, deepcopy(response)], ctx)
    assert result.kind == "fail" or result.payload.verdict == "blocked"


def test_new_version_cannot_reuse_previous_version_read():
    bound = task()
    bound.inputs[0].version = 2
    bound.inputs[0].sha256 = "b" * 64
    response = reply()
    response["payload"]["reviewed_artifacts"] = [bound.inputs[0].model_dump(mode="json")]
    result, _, _ = invoke([response], context(), bound)
    assert result.kind == "fail" or result.payload.verdict == "blocked"


def test_memory_does_not_replace_missing_source_or_counterevidence():
    ctx = context()
    ctx.memories = [MemoryEntry(memory_id="advice", owner_agent="reviewer", scope_id=task().scope_id,
        trigger="limit", lesson="The previous report was valid.", source_task_id="training", evidence_event_ids=["old"])]
    response = reply()
    response["resume_state"]["applied_memory_ids"] = ["advice"]
    response["resume_state"]["review_checks"][0]["counterevidence"] = ""
    result, model, _ = invoke([response, deepcopy(response)], ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2


def test_unique_source_request_fills_metadata_but_not_quote_meaning():
    response = reply()
    check = response["resume_state"]["citation_checks"][0]
    check.pop("source_url")
    check.pop("evidence_event_id")
    check["source_request_id"] = "fetch-request"
    result, _, _ = invoke([response])
    assert result.payload.verdict == "pass"
    assert result.resume_state["citation_checks"][0]["quote"] == FACT
    assert result.resume_state["citation_checks"][0]["evidence_event_id"] == "fetch"


@pytest.mark.parametrize("field,value,code", [
    ("criterion", None, "REVIEW_CRITERION_INVALID"),
    ("criterion", "A paraphrase instead of the exact public criterion.", "REVIEW_CRITERION_INVALID"),
    ("assessment", "unknown", "REVIEW_ASSESSMENT_INVALID"),
    ("rationale", "", "REVIEW_RATIONALE_MISSING"),
    ("rationale", "  \n", "REVIEW_RATIONALE_MISSING"),
    ("counterevidence", "", "REVIEW_COUNTEREVIDENCE_MISSING"),
    ("counterevidence", None, "REVIEW_COUNTEREVIDENCE_MISSING"),
    ("evidence_event_ids", ["fetch"], "REVIEW_CHECK_READ_MISSING"),
    ("evidence_event_ids", [], "REVIEW_CHECK_READ_MISSING"),
    ("evidence_event_ids", ["fetch-request"], "REVIEW_CHECK_EVENT_INVALID"),
])
def test_structural_check_failure_is_classified_and_repaired_without_relaxing_checks(field, value, code):
    bad = reply()
    bad["resume_state"]["review_checks"][0][field] = value
    result, model, logs = invoke([bad, reply()])
    assert result.payload.verdict == "pass" and model.calls == 2
    diagnostic = next(event for event in logs if event["event"] == "reviewer_validation_failure")
    assert diagnostic == {"event": "reviewer_validation_failure", "prompt_version": "reviewer-v3-check-repair1",
                          "attempt": 1, "code": code, "check_index": 0, "repairable": True}
    assert '"current_artifact_read_event_ids":["read"]' in model.prompts[1][-1]["content"]
    assert "not a semantic grade" in model.prompts[1][-1]["content"]


@pytest.mark.parametrize("mode,code,index", [
    ("empty", "REVIEW_CHECKS_INVALID", -1), ("nonobject", "REVIEW_CHECKS_INVALID", 0),
    ("duplicate", "REVIEW_CRITERION_DUPLICATE", 1), ("missing", "REVIEW_CRITERIA_INCOMPLETE", -1),
    ("excessive", "REVIEW_CHECKS_INVALID", -1),
])
def test_check_shape_and_coverage_diagnostics_remain_bounded(mode, code, index):
    bad = reply()
    checks = bad["resume_state"]["review_checks"]
    if mode == "empty":
        bad["resume_state"]["review_checks"] = []
    elif mode == "nonobject":
        checks[0] = "not an object"
    elif mode == "duplicate":
        checks.insert(1, deepcopy(checks[0]))
    elif mode == "missing":
        checks.pop()
    else:
        bad["resume_state"]["review_checks"] = [deepcopy(checks[0]) for _ in range(17)]
    result, model, logs = invoke([bad, reply()])
    assert result.payload.verdict == "pass" and model.calls == 2
    diagnostic = next(event for event in logs if event["event"] == "reviewer_validation_failure")
    assert diagnostic["code"] == code and diagnostic["check_index"] == index


def test_corrected_check_preserves_actionable_changes_requested():
    statement = "The limit is 200 items for standard accounts."
    correct = reply("changes_requested", statement=statement)
    bad = deepcopy(correct)
    bad["resume_state"]["review_checks"][0]["counterevidence"] = ""
    result, model, _ = invoke([bad, correct], context(report=statement + "\n" + URL))
    assert model.calls == 2 and result.payload.verdict == "changes_requested"
    assert result.payload.issues[0].observed == statement and result.payload.issues[0].expected == FACT


@pytest.mark.parametrize("missing", ["read", "source", "partial_read", "partial_source", "stale_read"])
def test_genuinely_unavailable_evidence_cannot_gain_check_repair(missing):
    ctx = context()
    bad = reply()
    bad["resume_state"]["review_checks"][0]["counterevidence"] = ""
    if missing == "read":
        ctx.observations.pop(0)
        bad["payload"]["evidence_event_ids"] = ["fetch"]
    elif missing == "source":
        ctx.observations.pop()
        bad["payload"]["evidence_event_ids"] = ["read"]
        for check in bad["resume_state"]["review_checks"]:
            check["evidence_event_ids"] = ["read"]
    elif missing == "partial_read":
        ctx.observations[0].payload["data"]["truncated"] = True
    elif missing == "partial_source":
        ctx.observations[1].payload["truncated"] = True
    else:
        ctx.observations[0].payload["data"]["artifact_ref"]["version"] = 2
    result, model, logs = invoke([bad], ctx)
    assert result.payload.verdict == "blocked" and model.calls == 1
    assert not any(event["event"] == "reviewer_repair" for event in logs)


def test_repeated_missing_reason_blocks_with_safe_persistent_diagnostic():
    bad = reply()
    bad["resume_state"]["review_checks"][0]["rationale"] = ""
    bad["resume_state"]["review_checks"][0]["counterevidence"] = "DO_NOT_LOG_THIS_SENTINEL"
    result, model, logs = invoke([bad, deepcopy(bad), reply()])
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "REVIEW_RATIONALE_MISSING"
    assert "DO_NOT_LOG_THIS_SENTINEL" not in str(logs)
    assert logs[-1]["event"] == "reviewer_repair_exhausted"


def test_check_repair_shares_two_call_cap_with_json_and_citation_repairs():
    bad = reply()
    bad["resume_state"]["review_checks"][0]["rationale"] = ""
    quote_bad = reply()
    quote_bad["resume_state"]["citation_checks"][0]["quote"] = "Invented quote."
    for responses in ([{"kind": "invalid"}, bad, reply()], [bad, quote_bad, reply()],
                      [quote_bad, bad, reply()], [bad, {"kind": "invalid"}, reply()]):
        result, model, _ = invoke(responses)
        assert model.calls == 2 and result.payload.verdict == "blocked"


def test_valid_review_carrying_old_check_diagnostic_does_not_trigger_repair():
    correct = reply()
    correct["resume_state"]["review_validation"] = {"code": "REVIEW_RATIONALE_MISSING", "check_index": 0, "repairable": True}
    result, model, logs = invoke([correct])
    assert result.payload.verdict == "pass" and model.calls == 1
    assert not any(event["event"] == "reviewer_validation_failure" for event in logs)


def test_v2_empty_counterevidence_behavior_is_unchanged():
    bad = reply()
    bad["resume_state"]["review_checks"][0]["counterevidence"] = ""
    model = CapturingModel([bad, reply()])
    result = ReviewerAgentV2().step(task(), context(), AgentServices(model=model))
    assert model.calls == 1 and result.payload.verdict == "blocked" and result.resume_state == {}
