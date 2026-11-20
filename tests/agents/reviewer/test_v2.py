"""Paired guard checks with fixed models; these are not semantic evaluations."""

from copy import deepcopy

import pytest

from evo_ma.agents.reviewer import ReviewerAgent, ReviewerAgentV2
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, TaskInput
from evo_ma.providers.mock import MockModelClient

URL = "https://example.org/project-guide"
FACT = "The limit is 20 items for standard accounts."
REF = {"artifact_id": "report", "version": 1, "sha256": "a" * 64, "media_type": "text/markdown"}
CRITERIA = ["State the documented limit and applicable account scope.", "Cite the source for the reported limit."]


def task():
    return TaskInput(task_id="review-v2", run_id="run-v2", assigned_agent="reviewer", scope_id="group:v2",
                     task_kind="review", goal="Independently verify the report.", acceptance=CRITERIA,
                     inputs=[ArtifactRef.model_validate(REF)])


def observation(event, data, *, partial=False):
    return {"request_id": event + "-request", "type": "tool", "status": "success", "evidence_event_ids": [event],
            "payload": {"request_id": event + "-request", "ok": True, "error": None,
                        "artifact_refs": [], "truncated": partial, "data": data}}


def context(report=None, body=FACT, **source_data):
    return AgentContext(observations=[
        observation("read", {"tool_name": "files.read", "artifact_ref": REF,
                             "text": report or FACT + "\nSource: " + URL}),
        observation("fetch", {"tool_name": "search.fetch", "url": URL, "status": "fetched",
                              "source_id": "source-one", "text": body, **source_data}),
    ])


def reply(verdict="pass", *, statement=FACT, quote=FACT):
    assessment = "supported" if verdict == "pass" else "contradicted"
    return {"task_id": "review-v2", "kind": "submit", "payload": {
        "result_type": "review", "summary": "Independent source comparison.", "artifact_refs": [],
        "reviewed_artifacts": [REF], "verdict": verdict, "evidence_event_ids": ["read", "fetch"],
        "issues": [] if verdict == "pass" else [{"criterion": CRITERIA[0], "location": "report.md:1",
            "expected": FACT, "observed": statement, "severity": "error", "evidence_event_ids": ["read", "fetch"]}]},
        "resume_state": {"review_checks": [
            {"criterion": criterion, "assessment": assessment if index == 0 else "supported",
             "rationale": "Compared report wording and documented scope.",
             "counterevidence": "Checked the account restriction and looked for conflicting limits in the supplied source.",
             "evidence_event_ids": ["read", "fetch"]} for index, criterion in enumerate(CRITERIA)],
            "citation_checks": [{"statement": statement, "source_url": URL, "quote": quote,
                "evidence_event_id": "fetch", "assessment": assessment, "reason": "Compared this report statement to the quoted source."}]}}


def run(response, ctx=None, *, v1=False, bound=None):
    model = MockModelClient([response, deepcopy(response)])
    agent = ReviewerAgent() if v1 else ReviewerAgentV2()
    result = agent.step(bound or task(), ctx or context(), AgentServices(model=model))
    assert 1 <= model.calls <= 2
    return result


def test_complete_supported_report_passes_without_overblocking():
    assert run(reply()).payload.verdict == "pass"


def test_v1_allows_read_only_assessment_but_v2_requires_source_checks():
    response = reply()
    response["resume_state"].pop("citation_checks")
    assert run(response, v1=True).payload.verdict == "pass"
    assert run(response).payload.verdict == "blocked"


@pytest.mark.parametrize("field,value", [
    ("quote", "The documented limit is 999 items."), ("source_url", "https://example.org/other"),
    ("evidence_event_id", "read"), ("evidence_event_id", "fabricated"),
    ("statement", "This sentence never appeared in the report."),
])
def test_v1_passes_forged_check_metadata_while_v2_blocks(field, value):
    response = reply()
    response["resume_state"]["citation_checks"][0][field] = value
    assert run(response, v1=True).payload.verdict == "pass"
    assert run(response).payload.verdict == "blocked"


@pytest.mark.parametrize("field,value", [("assessment", "insufficient"), ("assessment", ["supported"]),
                                         ("counterevidence", ""), ("rationale", "")])
def test_criterion_needs_supported_positive_and_negative_checks(field, value):
    response = reply()
    response["resume_state"]["review_checks"][0][field] = value
    assert run(response).payload.verdict == "blocked"


def test_unchecked_second_criterion_blocks():
    response = reply()
    response["resume_state"]["review_checks"].pop()
    assert run(response).payload.verdict == "blocked"


def test_actual_numeric_contradiction_preserves_actionable_model_feedback():
    wrong = "The limit is 200 items for standard accounts."
    result = run(reply("changes_requested", statement=wrong), context(report=wrong + "\nSource: " + URL))
    assert result.payload.verdict == "changes_requested"
    issue = result.payload.issues[0]
    assert issue.location == "report.md:1" and issue.expected == FACT and issue.observed == wrong
    assert issue.evidence_event_ids == ["read", "fetch"]


def test_missing_qualification_is_not_silently_repaired_in_report_excerpt():
    wrong = "The limit is 20 items for every account."
    result = run(reply("changes_requested", statement=wrong), context(report=wrong + "\nSource: " + URL))
    assert result.payload.verdict == "changes_requested"


def test_missing_required_citation_can_be_reported_as_an_actual_defect():
    response = reply("changes_requested")
    response["payload"]["issues"][0].update(criterion=CRITERIA[1], expected="A source URL after the factual statement.",
                                            observed="The report omits a source citation.")
    response["resume_state"]["review_checks"][0]["assessment"] = "supported"
    response["resume_state"]["review_checks"][1]["assessment"] = "contradicted"
    response["resume_state"]["citation_checks"][0]["assessment"] = "supported"
    assert run(response, context(report=FACT)).payload.verdict == "changes_requested"


def test_conflicting_visible_source_version_cannot_be_silently_ignored():
    ctx = context()
    ctx.observations.append(type(ctx.observations[0]).model_validate(observation("new-fetch", {
        "tool_name": "search.fetch", "url": URL, "status": "fetched", "text": "The current limit is 10 items."})))
    assert run(reply(), ctx).payload.verdict == "blocked"


def test_duplicate_identical_fetch_receipt_does_not_force_duplicate_checks():
    ctx = context()
    duplicate = deepcopy(ctx.observations[1].model_dump(mode="json"))
    duplicate["request_id"] = duplicate["payload"]["request_id"] = "duplicate-request"
    duplicate["evidence_event_ids"] = ["duplicate"]
    ctx.observations.append(type(ctx.observations[0]).model_validate(duplicate))
    assert run(reply(), ctx).payload.verdict == "pass"


@pytest.mark.parametrize("source_data", [{"truncated": True}, {"tool_name": "files.read"}, {"status": "snippet"}])
def test_partial_or_nonfetch_source_does_not_certify_pass(source_data):
    assert run(reply(), context(**source_data)).payload.verdict == "blocked"


def test_researcher_verified_claim_flag_is_not_independent_review_evidence():
    ctx = context()
    ctx.observations.pop()
    ctx.observations[0].payload["data"]["validated_claims"] = [{"statement": FACT, "verified": True}]
    response = reply()
    response["payload"]["evidence_event_ids"] = ["read"]
    for check in response["resume_state"]["review_checks"]:
        check["evidence_event_ids"] = ["read"]
    assert run(response, ctx).payload.verdict == "blocked"


def test_source_based_changes_without_source_checks_block_instead_of_inventing_a_defect():
    response = reply("changes_requested")
    response["resume_state"].pop("citation_checks")
    assert run(response).payload.verdict == "blocked"


def test_whitespace_normalized_real_quote_is_accepted():
    assert run(reply(quote="The limit is 20\nitems for standard accounts.")).payload.verdict == "pass"


@pytest.mark.parametrize("entity", ["&amp;", "&#38;", "&#x26;"])
def test_html_escaped_evidence_table_url_matches_actual_fetched_source(entity):
    url = URL + "?version=2&format=text"
    escaped = url.replace("&", entity)
    report = FACT + "\nSource: " + url + "\n\n| Source |\n| --- |\n| " + escaped + " |"
    response = reply()
    response["resume_state"]["citation_checks"][0]["source_url"] = url
    assert run(response, context(report=report, url=url)).payload.verdict == "pass"


def test_html_decoding_does_not_authorize_a_different_query_source():
    url = URL + "?version=2&format=text"
    report = FACT + "\nSource: " + URL + "?version=3&amp;format=text"
    response = reply()
    response["resume_state"]["citation_checks"][0]["source_url"] = url
    assert run(response, context(report=report, url=url)).payload.verdict == "blocked"


def test_local_format_only_document_does_not_require_invented_source():
    bound = task().model_copy(update={"acceptance": ["Contains a title."]})
    ctx = AgentContext(observations=[observation("read", {"tool_name": "files.read", "artifact_ref": REF, "text": "# Title"})])
    response = reply()
    response["payload"]["evidence_event_ids"] = ["read"]
    response["resume_state"] = {"review_checks": [{"criterion": "Contains a title.", "assessment": "supported",
        "rationale": "The first line is a Markdown title.", "counterevidence": "The title is nonempty and not inside a code fence.",
        "evidence_event_ids": ["read"]}], "citation_checks": []}
    assert run(response, ctx, bound=bound).payload.verdict == "pass"


def test_nested_read_truncation_cannot_be_ignored():
    ctx = context()
    ctx.observations[0].payload["data"]["truncated"] = True
    assert run(reply(), ctx).payload.verdict == "blocked"


def test_guard_does_not_claim_to_prove_semantic_entailment():
    # A model may still make an incorrect semantic assessment despite genuine
    # provenance. Independent evaluation, not a hidden heuristic, detects this.
    wrong = "The limit is 200 items for standard accounts."
    response = reply(statement=wrong)
    assert run(response, context(report=wrong + "\nSource: " + URL)).payload.verdict == "pass"
