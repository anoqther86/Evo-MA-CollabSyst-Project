"""General document coverage/format regressions; scripted models, no live API."""
from copy import deepcopy
import json

import pytest

from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.agents.reviewer import ReviewerAgentV2, ReviewerAgentV3, ReviewerAgentV4
from evo_ma.agents.reviewer.artifact_citations import html_reference_urls
from evo_ma.contracts import AgentServices, ArtifactRef
from test_citation_repair import CapturingModel
from test_reviewer_v4_missing_support import fixture as gap_fixture
from test_v2 import FACT, URL, context, reply, task


def invoke(proposed, bound=None, ctx=None, *, repair=None, agent=None):
    model = CapturingModel([proposed, deepcopy(proposed) if repair is None else repair])
    result = (agent or ReviewerAgentV4()).step(bound or task(), ctx or context(), AgentServices(model=model))
    return result, model


def goal_only(proposed=None):
    bound, proposed = task(), deepcopy(proposed or reply())
    bound.acceptance = []
    proposed["resume_state"]["review_checks"] = [dict(proposed["resume_state"]["review_checks"][0], criterion=bound.goal)]
    for issue in proposed["payload"]["issues"]:
        issue["criterion"] = bound.goal
    return bound, proposed


@pytest.mark.parametrize("verdict", ["pass", "changes_requested"])
def test_exact_goal_fallback_covers_document_verdict_without_changing_requirements(verdict):
    statement = FACT if verdict == "pass" else "The limit is 200 items for standard accounts."
    bound, proposed = goal_only(reply(verdict, statement=statement))
    ctx = context(report=statement + "\n" + URL)
    before, fingerprint = bound.model_dump(), requirement_fingerprint(bound, ctx)
    result, model = invoke(proposed, bound, ctx)
    assert result.payload.verdict == verdict and model.calls == 1
    assert result.resume_state["review_checks"][0]["criterion"] == bound.goal
    assert bound.model_dump() == before and requirement_fingerprint(bound, ctx) == fingerprint
    assert result.resume_state["requirements_state"]["fingerprint"] == fingerprint
    assert bound.acceptance == []


@pytest.mark.parametrize("agent", [ReviewerAgentV2, ReviewerAgentV3])
def test_legacy_versions_keep_original_empty_acceptance_behavior(agent):
    bound, proposed = goal_only()
    result, _ = invoke(proposed, bound, agent=agent())
    assert result.payload.verdict == "blocked"


@pytest.mark.parametrize("criterion", ["A shortened goal.", "Independently verify the report", "Invent a second requirement."])
def test_goal_fallback_does_not_authorize_paraphrased_or_invented_criteria(criterion):
    bound, proposed = goal_only()
    proposed["resume_state"]["review_checks"][0]["criterion"] = criterion
    result, model = invoke(proposed, bound)
    assert result.payload.verdict == "blocked" and model.calls == 2


def test_explicit_criteria_remain_complete_and_do_not_gain_a_goal_check():
    bound, proposed = task(), reply()
    result, model = invoke(proposed, bound)
    assert result.payload.verdict == "pass" and model.calls == 1
    proposed["resume_state"]["review_checks"].append(dict(proposed["resume_state"]["review_checks"][0], criterion=bound.goal))
    result, _ = invoke(proposed, bound)
    assert result.payload.verdict == "blocked"


def test_missing_support_uses_same_exact_goal_as_issue_and_review_check():
    bound, ctx, proposed = gap_fixture()
    bound.acceptance = []
    bound.goal = "Verify every substantive assertion and recommendation against fetched evidence."
    proposed["resume_state"]["review_checks"] = [dict(proposed["resume_state"]["review_checks"][-1], criterion=bound.goal)]
    proposed["resume_state"]["missing_support_checks"][0]["criterion"] = bound.goal
    proposed["payload"]["issues"][0]["criterion"] = bound.goal
    result, model = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "changes_requested" and model.calls == 1
    assert result.resume_state["missing_support_checks"][0]["criterion"] == bound.goal
    assert result.payload.issues[0].criterion == bound.goal


def test_unavailable_source_keeps_exact_goal_and_insufficient_assessment():
    bound, proposed = goal_only()
    ctx = context()
    ctx.observations = ctx.observations[:1]
    proposed["payload"]["evidence_event_ids"] = ["read"]
    proposed["resume_state"]["review_checks"][0]["evidence_event_ids"] = ["read"]
    proposed["resume_state"]["citation_checks"] = []
    result, _ = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "blocked"
    assert result.resume_state["review_checks"][0]["criterion"] == bound.goal
    assert result.resume_state["review_checks"][0]["assessment"] == "insufficient"
    assert result.payload.issues[0].criterion == bound.goal


@pytest.mark.parametrize("field", ["assessment", "verdict"])
def test_fixed_allowed_values_repair_preserves_exact_goal_and_real_supported_result(field):
    bound, good = goal_only()
    bad = deepcopy(good)
    if field == "assessment":
        bad["resume_state"]["review_checks"][0][field] = "addressed"
    else:
        bad["payload"][field] = "approved"
    result, model = invoke(bad, bound, repair=good)
    assert model.calls == 2 and result.payload.verdict == "pass"
    feedback = model.prompts[1][-1]["content"]
    assert all(value in feedback for value in ["supported", "contradicted", "insufficient", "changes_requested"])
    assert "task.goal" in feedback
    rejected, model = invoke(bad, bound)
    assert model.calls == 2
    assert rejected.kind == "fail" or rejected.payload.verdict == "blocked"


def test_bounded_contract_omits_oversized_criteria_without_truncation_or_waiver():
    bound = task()
    bound.goal, bound.acceptance = "A" * 7000, []
    view = ReviewerAgentV4()._review_contract(bound)
    assert view["current_criteria"] == [] and view["criteria_omitted"] == 1
    assert "no criterion is waived" in view["criteria_note"]
    assert len(json.dumps(view)) < 2048
    assert ReviewerAgentV4()._effective_criteria(bound) == [bound.goal]


@pytest.mark.parametrize("assessment", ["addressed", ["supported"], None])
def test_citation_enum_repair_identifies_field_without_promoting_bad_value(assessment):
    bad, good = reply(), reply()
    bad["resume_state"]["citation_checks"][0]["assessment"] = assessment
    result, model = invoke(bad, repair=good)
    assert result.payload.verdict == "pass" and model.calls == 2
    details = json.loads(model.prompts[1][-1]["content"].split("Diagnostic DATA: ", 1)[1])
    assert details["check_field"] == "citation_checks" and details["check_index"] == 0
    result, model = invoke(bad)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert bad["resume_state"]["citation_checks"][0]["assessment"] == assessment


ASSET = "https://cdn.example.org/theme.js"


def html_case(html, *, media="text/html"):
    bound, ctx, proposed = task(), context(report=html), deepcopy(reply())
    ref = bound.inputs[0].model_dump()
    ref["media_type"] = media
    bound.inputs = [ArtifactRef.model_validate(ref)]
    ctx.observations[0].payload["data"]["artifact_ref"] = ref
    proposed["payload"]["reviewed_artifacts"] = [ref]
    return bound, ctx, proposed


@pytest.mark.parametrize("asset", [
    '<script src="{url}"></script>', '<img src="{url}">', '<img srcset="{url} 2x">',
    '<link rel="stylesheet" href="{url}">', '<video poster="{url}"></video>',
    '<source src="{url}">', '<audio src="{url}"></audio>',
])
def test_declared_html_runtime_asset_is_not_a_factual_citation(asset):
    html = '<p>' + FACT + '</p><a href="' + URL + '">Source</a>' + asset.format(url=ASSET)
    bound, ctx, proposed = html_case(html)
    result, model = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "pass" and model.calls == 1
    assert ReviewerAgentV4()._cited_urls(bound, ctx) == {URL}
    assert "does not demonstrate rendering" in ReviewerAgentV4.system_prompt


@pytest.mark.parametrize("extra", [
    '<p>{url}</p>', '<a href="{url}">Study</a>', '<img src="{url}" alt="Source {url}">',
    '<script src="{url}" title="Source {url}"></script>', '<iframe src="{url}"></iframe>',
    '<script>const source="{url}";</script>', '<link rel="alternate" href="{url}">',
])
def test_html_visible_factual_and_unknown_urls_remain_citations(extra):
    html = '<p>' + FACT + '</p><a href="' + URL + '">Source</a>' + extra.format(url=ASSET)
    bound, ctx, proposed = html_case(html)
    result, _ = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "blocked"
    assert ASSET in ReviewerAgentV4()._cited_urls(bound, ctx)


def test_resource_classification_is_media_bound_and_preserves_legacy_behavior():
    html = FACT + '\n' + URL + '\n<script src="' + ASSET + '"></script>'
    bound, ctx, proposed = html_case(html, media="text/markdown")
    assert invoke(proposed, bound, ctx)[0].payload.verdict == "blocked"
    bound, ctx, proposed = html_case(html)
    assert invoke(proposed, bound, ctx, agent=ReviewerAgentV3())[0].payload.verdict == "blocked"
    assert html_reference_urls('<script src="' + ASSET + '"></script><p>' + ASSET + '</p>') == {ASSET}


def test_mixed_media_receipt_keeps_resource_url_conservative():
    html = FACT + '\n' + URL + '\n<script src="' + ASSET + '"></script>'
    bound, ctx, _ = html_case(html)
    document = bound.inputs[0].model_copy(update={"artifact_id": "notes", "media_type": "text/markdown"})
    bound.inputs.append(document)
    ctx.observations[0].payload["data"]["artifact_refs"] = [ref.model_dump() for ref in bound.inputs]
    assert ReviewerAgentV4()._cited_urls(bound, ctx) == {URL, ASSET}
