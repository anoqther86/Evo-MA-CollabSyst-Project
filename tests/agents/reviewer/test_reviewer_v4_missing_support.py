"""V4 absence-of-support findings must stay distinct from factual contradictions."""

from copy import deepcopy

import pytest

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.contracts import AgentServices, ArtifactRef
from test_citation_repair import CapturingModel
from test_v2 import CRITERIA, FACT, REF, URL, context, observation, reply, task


EVIDENCE_CRITERION = "Every substantive assertion and recommendation must be supported by fetched evidence."
UNSUPPORTED = "Prefer FastMap for concurrent access and greater scalability."
REPORT = FACT + "\nSource: " + URL + "\n" + UNSUPPORTED


def fixture():
    bound = task()
    bound.acceptance.append(EVIDENCE_CRITERION)
    ctx = context(report=REPORT)
    proposed = reply()
    proposed["payload"].update(verdict="changes_requested", summary="The documented limit is supported; the added recommendation lacks support in the examined source.")
    proposed["payload"]["issues"] = [{"criterion": EVIDENCE_CRITERION, "location": "report.md:3",
        "observed": UNSUPPORTED + " Its claimed concurrency and scalability benefits are not established by the fetched source.",
        "expected": "Remove this optional recommendation, or add fetched evidence for its properties and applicability.",
        "severity": "error", "evidence_event_ids": ["read", "fetch"]}]
    proposed["resume_state"]["review_checks"].append({"criterion": EVIDENCE_CRITERION, "assessment": "contradicted",
        "rationale": "The evidence requirement is violated by the unsubstantiated additional recommendation; its factual truth is not established.",
        "counterevidence": "Read the complete current report and fetched source; the source establishes the item limit but does not establish the alternative's claimed properties.",
        "evidence_event_ids": ["read", "fetch"]})
    proposed["resume_state"]["missing_support_checks"] = [{"criterion": EVIDENCE_CRITERION,
        "statement": UNSUPPORTED, "read_event_id": "read", "examined_source_request_ids": ["fetch-request"],
        "assessment": "insufficient", "reason": "The examined source documents the item limit, but does not establish this alternative's concurrency or scalability benefits; absence of support is not proof that the recommendation is false."}]
    return bound, ctx, proposed


def invoke(proposed, bound=None, ctx=None, *, repair=None, enabled=True):
    model = CapturingModel([proposed, deepcopy(proposed) if repair is None else repair])
    result = ReviewerAgentV4(cache_layout=enabled).step(bound or task(), ctx or context(), AgentServices(model=model))
    return result, model


def assert_rejected(result):
    assert result.kind == "fail" or (result.kind == "submit" and result.payload.verdict == "blocked")


@pytest.mark.parametrize("enabled", [True, False])
def test_complete_unsupported_recommendation_yields_specific_revision_feedback(enabled):
    bound, ctx, proposed = fixture()
    before = deepcopy(proposed)
    result, model = invoke(proposed, bound, ctx, enabled=enabled)
    assert result.kind == "submit" and result.payload.verdict == "changes_requested" and model.calls == 1
    assert result.payload.issues[0].criterion == EVIDENCE_CRITERION
    assert UNSUPPORTED in result.payload.issues[0].observed
    assert result.payload.issues[0].expected == proposed["payload"]["issues"][0]["expected"]
    assert set(result.payload.issues[0].evidence_event_ids) == {"read", "fetch"}
    assert result.resume_state["missing_support_checks"][0]["assessment"] == "insufficient"
    assert result.resume_state["citation_checks"][0]["quote"] == FACT
    assert proposed == before


def test_empty_quote_repairs_to_explicit_missing_support_in_at_most_two_calls():
    bound, ctx, good = fixture()
    bad = deepcopy(good)
    bad["resume_state"].pop("missing_support_checks")
    bad["resume_state"]["citation_checks"].append({"statement": UNSUPPORTED, "source_request_id": "fetch-request",
        "quote": "", "assessment": "insufficient", "reason": "No supporting passage was found."})
    result, model = invoke(bad, bound, ctx, repair=good)
    assert result.kind == "submit" and result.payload.verdict == "changes_requested" and model.calls == 2
    assert result.resume_state["missing_support_checks"]
    assert bad["resume_state"]["citation_checks"][-1]["quote"] == ""


def test_empty_quote_is_not_silently_promoted_to_a_missing_support_record():
    bound, ctx, bad = fixture()
    bad["resume_state"].pop("missing_support_checks")
    bad["resume_state"]["citation_checks"].append({"statement": UNSUPPORTED, "source_request_id": "fetch-request",
        "quote": "", "assessment": "insufficient", "reason": "No supporting passage was found."})
    result, model = invoke(bad, bound, ctx)
    assert_rejected(result)
    assert model.calls == 2


def test_gap_issue_wrong_event_uses_existing_bounded_event_repair():
    bound, ctx, good = fixture()
    bad = deepcopy(good)
    bad["payload"]["issues"][0]["evidence_event_ids"] = ["read", "fetch-request"]
    result, model = invoke(bad, bound, ctx, repair=good)
    assert result.payload.verdict == "changes_requested" and model.calls == 2
    assert "REVIEW_EVENT_INVALID" in model.prompts[1][-1]["content"]
    assert result.payload.issues[0].evidence_event_ids == ["read", "fetch"]


def test_gap_feedback_identifies_the_actual_binding_failure():
    bound, ctx, good = fixture()
    bad = deepcopy(good)
    bad["payload"]["issues"][0]["observed"] = "The recommendation is unsupported."
    result, model = invoke(bad, bound, ctx, repair=good)
    assert result.payload.verdict == "changes_requested" and model.calls == 2
    feedback = model.prompts[1][-1]["content"]
    assert '"statement_in_observed":false' in feedback
    assert UNSUPPORTED in feedback
    assert '"payload_events_complete":true' in feedback


def test_missing_support_can_never_be_used_for_a_pass():
    bound, ctx, proposed = fixture()
    proposed["payload"].update(verdict="pass", issues=[])
    for check in proposed["resume_state"]["review_checks"]:
        check["assessment"] = "supported"
    result, model = invoke(proposed, bound, ctx)
    assert_rejected(result)
    assert model.calls <= 2


@pytest.mark.parametrize("field,value", [("assessment", "supported"), ("assessment", "contradicted"),
    ("criterion", "A nonpublic criterion"), ("statement", "A sentence absent from the current report."),
    ("read_event_id", "read-request"), ("read_event_id", "fetch"),
    ("examined_source_request_ids", ["fetch"]), ("examined_source_request_ids", ["invented"]),
    ("examined_source_request_ids", []), ("reason", "")])
def test_missing_support_metadata_cannot_bypass_provenance_or_assessment(field, value):
    bound, ctx, proposed = fixture()
    proposed["resume_state"]["missing_support_checks"][0][field] = value
    result, model = invoke(proposed, bound, ctx)
    assert_rejected(result)
    assert model.calls <= 2


@pytest.mark.parametrize("defect", ["missing_read", "stale_read", "read_partial", "source_missing", "source_partial", "source_malformed_partial"])
def test_current_complete_artifact_and_complete_examined_sources_are_required(defect):
    bound, ctx, proposed = fixture()
    if defect == "missing_read":
        ctx.observations.pop(0)
    elif defect == "stale_read":
        ctx.observations[0].payload["data"]["artifact_ref"]["version"] = 2
    elif defect == "read_partial":
        ctx.observations[0].payload["data"]["truncated"] = True
    elif defect == "source_missing":
        ctx.observations.pop(1)
    elif defect == "source_partial":
        ctx.observations[1].payload["truncated"] = True
    else:
        ctx.observations[1].payload["data"]["truncated"] = "false"
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)


@pytest.mark.parametrize("defect", ["observed_missing_statement", "no_current_read", "no_examined_source", "criterion_no_examined_source", "unsupported_criterion"])
def test_matching_actionable_issue_must_explain_the_same_evidence_requirement_defect(defect):
    bound, ctx, proposed = fixture()
    issue = proposed["payload"]["issues"][0]
    if defect == "observed_missing_statement":
        issue["observed"] = "An unrelated issue."
    elif defect == "no_current_read":
        issue["evidence_event_ids"] = ["fetch"]
    elif defect == "no_examined_source":
        issue["evidence_event_ids"] = ["read"]
    elif defect == "criterion_no_examined_source":
        proposed["resume_state"]["review_checks"][-1]["evidence_event_ids"] = ["read"]
    else:
        issue["criterion"] = CRITERIA[0]
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)


def test_exact_statement_must_be_in_the_artifact_bound_to_its_read_event():
    bound, ctx, proposed = fixture()
    other = ArtifactRef(artifact_id="other-report", version=1, sha256="b" * 64, media_type="text/markdown")
    bound.inputs.append(other)
    ctx.observations.append(type(ctx.observations[0]).model_validate(observation("read-other", {
        "tool_name": "files.read", "artifact_ref": other.model_dump(mode="json"), "text": "This other document has no recommendation."})))
    proposed["payload"]["reviewed_artifacts"] = [item.model_dump(mode="json") for item in bound.inputs]
    proposed["payload"]["evidence_event_ids"].append("read-other")
    proposed["resume_state"]["missing_support_checks"][0]["read_event_id"] = "read-other"
    proposed["payload"]["issues"][0]["evidence_event_ids"] = ["read-other", "fetch"]
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)


def test_all_distinct_visible_bodies_of_cited_url_must_be_examined():
    bound, ctx, proposed = fixture()
    ctx.observations.append(type(ctx.observations[1]).model_validate(observation("fetch-other", {
        "tool_name": "search.fetch", "url": URL, "status": "fetched", "source_id": "source-other",
        "text": FACT + " Additional supplied content must also be checked."})))
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)
    proposed["resume_state"]["missing_support_checks"][0]["examined_source_request_ids"].append("fetch-other-request")
    proposed["payload"]["issues"][0]["evidence_event_ids"].append("fetch-other")
    proposed["payload"]["evidence_event_ids"].append("fetch-other")
    proposed["resume_state"]["review_checks"][-1]["evidence_event_ids"].append("fetch-other")
    result, _ = invoke(proposed, bound, ctx)
    assert result.kind == "submit" and result.payload.verdict == "changes_requested"


def test_ambiguous_source_request_cannot_select_one_convenient_body():
    bound, ctx, proposed = fixture()
    duplicate = ctx.observations[1].model_copy(deep=True)
    duplicate.evidence_event_ids = ["fetch-other"]
    duplicate.payload["data"]["text"] = "A different body bound to the same request ID."
    ctx.observations.append(duplicate)
    proposed["payload"]["evidence_event_ids"].append("fetch-other")
    proposed["payload"]["issues"][0]["evidence_event_ids"].append("fetch-other")
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)


@pytest.mark.parametrize("field,value", [("quote", ""), ("quote", "Not in the source."),
    ("source_url", "https://example.org/forged"), ("evidence_event_id", "read")])
def test_ordinary_citation_exactness_is_not_weakened_by_a_valid_support_gap(field, value):
    bound, ctx, proposed = fixture()
    proposed["resume_state"]["citation_checks"][0][field] = value
    result, _ = invoke(proposed, bound, ctx)
    assert_rejected(result)


def test_good_report_and_genuine_contradiction_without_gaps_remain_unchanged():
    result, model = invoke(reply())
    assert result.payload.verdict == "pass" and model.calls == 1
    false_statement = "The limit is 200 items for standard accounts."
    result, model = invoke(reply("changes_requested", statement=false_statement), ctx=context(report=false_statement + "\n" + URL))
    assert result.payload.verdict == "changes_requested" and model.calls == 1
    assert result.payload.issues[0].expected == FACT


def test_real_contradiction_and_missing_support_keep_separate_findings():
    bound, ctx, proposed = fixture()
    false_statement = "The limit is 200 items for standard accounts."
    ctx.observations[0].payload["data"]["text"] = false_statement + "\nSource: " + URL + "\n" + UNSUPPORTED
    proposed["resume_state"]["review_checks"][0]["assessment"] = "contradicted"
    proposed["resume_state"]["review_checks"][0]["rationale"] = "The report says 200 while the fetched source says 20."
    proposed["resume_state"]["citation_checks"][0].update(statement=false_statement, assessment="contradicted")
    proposed["payload"]["issues"].append({"criterion": CRITERIA[0], "location": "report.md:1", "observed": false_statement,
        "expected": FACT, "severity": "error", "evidence_event_ids": ["read", "fetch"]})
    result, model = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "changes_requested" and model.calls == 1
    assert len(result.payload.issues) == 2
    assert result.resume_state["citation_checks"][0]["assessment"] == "contradicted"
    assert result.resume_state["missing_support_checks"][0]["assessment"] == "insufficient"


@pytest.mark.parametrize("kind", ["tool", "fail", "pass", "blocked"])
def test_model_authored_or_stale_gap_diagnostic_never_triggers_an_unneeded_repair(kind):
    if kind == "tool":
        proposed = {"task_id": task().task_id, "kind": "tool",
            "payload": {"tool_name": "files.read", "arguments": {"path": "report.md"}}, "resume_state": {}}
    elif kind == "fail":
        proposed = {"task_id": task().task_id, "kind": "fail",
            "payload": {"error_code": "TOOL_ERROR", "message": "The role reports a retrieval failure.", "recoverable": True}, "resume_state": {}}
    else:
        proposed = reply()
        proposed["payload"]["verdict"] = kind
    proposed["resume_state"]["review_validation"] = {"code": "SUPPORT_GAP_ISSUE", "check_index": 0, "repairable": True}
    model = CapturingModel([proposed, reply()])
    result = ReviewerAgentV4().step(task(), context(), AgentServices(model=model, tool_catalog=["files.read"]))
    assert model.calls == 1
    if kind in {"tool", "fail"}:
        assert result.kind == kind
    else:
        assert result.payload.verdict == kind
