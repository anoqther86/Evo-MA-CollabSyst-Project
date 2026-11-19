"""Bounded conservative warnings, current dates and real code/API source anchors."""
from copy import deepcopy
import json

import pytest

from evo_ma.agents.evidence_policy import evidence_policy_fingerprint
from evo_ma.agents.reviewer import ReviewerAgentV3, ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentServices, Observation
from test_citation_repair import CapturingModel
from test_document_hardening import invoke
from test_reviewer_v4_code import fixture as code_fixture
from test_reviewer_v4_missing_support import fixture as gap_fixture
from test_v2 import FACT, URL, context, observation, reply, task


POLICY = TemporalPolicy(as_of="2026-11-19")


@pytest.mark.parametrize("claim,quote", [
    ("Annual inflation decreased to 2 percent in October.", "Annual inflation decreased to 3 percent in October."),
    ("Irrigation requires 10 liters for each garden plot.", "Irrigation requires 5 liters for each garden plot."),
    ("Mercury rotates slowly around its planetary axis.", "Local elections determine representative council membership."),
    ("The service supports concurrent updates.", "The service does not support concurrent updates."),
])
def test_risky_supported_claim_blocks_without_automatic_factual_reversal(claim, quote):
    proposed = reply(statement=claim, quote=quote)
    result, model = invoke(proposed, ctx=context(report=claim + '\n' + URL, body=quote),
                           agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked" and model.calls == 2
    diagnostic = result.resume_state["review_validation"]
    assert diagnostic["code"] == "SEMANTIC_SUPPORT_UNVERIFIED" and diagnostic["check_index"] == 0
    assert diagnostic["details"]["concerns"]
    assert "not proof" in model.prompts[1][-1]["content"]


@pytest.mark.parametrize("claim,quote", [
    ("Annual inflation decreased to 2 percent in October.", "Annual inflation decreased to 2 percent in October."),
    ("Seedlings need 1000 milligrams of the nutrient.", "Seedlings need 1 gram of the nutrient."),
    ("The limit is 20 items only for standard accounts.", "The limit is 20 items only for standard accounts."),
])
def test_supported_general_topics_and_equivalent_units_remain_possible(claim, quote):
    result, model = invoke(reply(statement=claim, quote=quote), ctx=context(report=claim + '\n' + URL, body=quote))
    assert result.payload.verdict == "pass" and model.calls == 1


def test_semantic_guard_is_versioned_and_trusted_startup_setting():
    claim = "The limit is 200 items for standard accounts."
    proposed, ctx = reply(statement=claim), context(report=claim + '\n' + URL)
    for agent in [ReviewerAgentV3(), ReviewerAgentV4(semantic_screen=False, temporal_policy=POLICY)]:
        result, _ = invoke(proposed, ctx=ctx, agent=agent)
        assert result.payload.verdict == "pass"
    proposed["resume_state"].update(semantic_screen=False, evidence_policy_fingerprint="forged")
    result, _ = invoke(proposed, ctx=ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked"
    with pytest.raises(TypeError):
        ReviewerAgentV4(semantic_screen="false")
    with pytest.raises(TypeError):
        ReviewerAgentV4(temporal_policy={"as_of": "2099-01-01"})


def test_unsupported_claim_warning_can_repair_to_better_actual_quote():
    claim = "Annual inflation decreased to 2 percent in October."
    previous = "Annual inflation decreased to 3 percent in September."
    bad, good = reply(statement=claim, quote=previous), reply(statement=claim, quote=claim)
    result, model = invoke(bad, ctx=context(report=claim + '\n' + URL, body=previous + '\n' + claim), repair=good)
    assert result.payload.verdict == "pass" and model.calls == 2
    data = json.loads(model.prompts[1][-1]["content"].split("Diagnostic DATA: ", 1)[1])
    assert data["check_field"] == "citation_checks" and data["check_index"] == 0
    assert result.resume_state["citation_checks"][0]["quote"] == claim


def test_real_contradiction_and_missing_support_findings_are_not_screened_as_support():
    wrong = "The limit is 200 items for standard accounts."
    result, model = invoke(reply("changes_requested", statement=wrong), ctx=context(report=wrong + '\n' + URL))
    assert result.payload.verdict == "changes_requested" and model.calls == 1
    bound, ctx, proposed = gap_fixture()
    result, model = invoke(proposed, bound, ctx)
    assert result.payload.verdict == "changes_requested" and model.calls == 1


@pytest.mark.parametrize("metadata,status", [
    ({"published_at": "2026-11-20"}, "future"),
    ({"published_at": "2026-11-18", "updated_at": "2026-11-20"}, "future"),
    ({"published_at": "19/11/2026"}, "invalid"),
    ({"published_at": "2026-11-19", "updated_at": "2026-11-18"}, "invalid"),
])
def test_source_date_ineligibility_blocks_completed_verdict(metadata, status):
    result, model = invoke(reply(), ctx=context(**metadata), agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked" and model.calls == 2
    diagnostic = result.resume_state["review_validation"]
    assert diagnostic["code"] == "SOURCE_TIME_UNVERIFIED"
    assert diagnostic["details"]["time_check"]["status"] == status


@pytest.mark.parametrize("metadata", [
    {}, {"published_at": "2010-01-01"},
    {"published_at": "2026-11-18", "event_date": "2027-01-01", "retrieved_at": "2026-11-19"},
])
def test_default_policy_keeps_unknown_old_and_future_scheduled_event_distinct(metadata):
    result, model = invoke(reply(), ctx=context(**metadata), agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "pass" and model.calls == 1


@pytest.mark.parametrize("metadata,status", [({}, "unknown"), ({"published_at": "2026-10-01"}, "stale")])
def test_explicit_freshness_cannot_be_overridden_by_model_state(metadata, status):
    agent = ReviewerAgentV4(temporal_policy=TemporalPolicy(as_of="2026-11-19", max_age_days=7))
    proposed = reply()
    proposed["resume_state"]["temporal_policy"] = {"as_of": "2099-01-01", "max_age_days": None}
    result, _ = invoke(proposed, ctx=context(**metadata), agent=agent)
    assert result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["details"]["time_check"]["status"] == status


def test_unrelated_future_source_does_not_block_and_result_binds_trusted_policy():
    ctx = context()
    ctx.observations.append(Observation.model_validate(observation("other", {
        "tool_name": "search.fetch", "url": "https://example.org/unrelated", "text": "Future page.",
        "published_at": "2099-01-01", "status": "fetched"})))
    agent = ReviewerAgentV4(temporal_policy=POLICY)
    proposed = reply()
    proposed["resume_state"]["evidence_policy_fingerprint"] = "forged"
    result, model = invoke(proposed, ctx=ctx, agent=agent)
    assert result.payload.verdict == "pass" and model.calls == 1
    assert result.resume_state["evidence_policy_fingerprint"] == evidence_policy_fingerprint(agent.evidence_policy)
    assert '"as_of":"2026-11-19"' in str(model.prompts)


def test_future_source_cannot_establish_a_negative_factual_finding():
    wrong = "The limit is 200 items for standard accounts."
    result, _ = invoke(reply("changes_requested", statement=wrong),
        ctx=context(report=wrong + '\n' + URL, published_at="2026-11-20"), agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["code"] == "SOURCE_TIME_UNVERIFIED"


def test_temporal_guard_checks_used_source_beyond_bounded_prompt_view():
    ctx = context(published_at="2026-11-20")
    extra = [Observation.model_validate(observation("other-" + str(index), {
        "tool_name": "search.fetch", "url": "https://example.org/other/" + str(index),
        "text": "Additional source body.", "status": "fetched"})) for index in range(17)]
    ctx.observations = [ctx.observations[0], *extra, ctx.observations[1]]
    result, _ = invoke(reply(), ctx=ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked"
    assert result.resume_state["review_validation"]["details"]["time_check"]["source_request_id"] == "fetch-request"


def test_missing_support_cannot_use_ineligible_extra_source_to_establish_absence():
    bound, ctx, proposed = gap_fixture()
    ctx.observations.append(Observation.model_validate(observation("extra", {
        "tool_name": "search.fetch", "url": "https://example.org/extra", "status": "fetched",
        "text": "Other complete documentation.", "published_at": "2026-11-20"})))
    proposed["resume_state"]["missing_support_checks"][0]["examined_source_request_ids"].append("extra-request")
    proposed["payload"]["issues"][0]["evidence_event_ids"].append("extra")
    proposed["payload"]["evidence_event_ids"].append("extra")
    proposed["resume_state"]["review_checks"][-1]["evidence_event_ids"].append("extra")
    result, _ = invoke(proposed, bound, ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == "blocked"
    diagnostic = result.resume_state["review_validation"]
    assert diagnostic["code"] == "SOURCE_TIME_UNVERIFIED" and diagnostic["check_field"] == "missing_support_checks"


def test_policy_fingerprint_addition_never_drops_review_checks_to_fit_state_limit():
    from evo_ma.contracts import canonical_json
    proposed = reply()
    # Source selector normalization adds no field here; fill close to the public
    # bound so the extra trusted fingerprint cannot fit without a truthful fail.
    proposed["resume_state"]["padding"] = ""
    size = len(canonical_json(proposed["resume_state"]).encode())
    proposed["resume_state"]["padding"] = "x" * (8175 - size)
    result, _ = invoke(proposed, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.kind == "fail" and result.payload.error_code == "INVALID_REPLY"
    assert "evidence-policy binding" in result.payload.message
    assert proposed["resume_state"]["review_checks"]


@pytest.mark.parametrize("bad", [False, True])
def test_code_api_supported_facts_share_semantic_risk_screen(bad):
    bound, ctx, proposed = code_fixture()
    quote = "The slicing operation returns 20 items for this input."
    claim = "The slicing operation returns 200 items for this input." if bad else quote
    ctx.observations.append(Observation.model_validate(observation("fetch", {
        "tool_name": "search.fetch", "url": URL, "status": "fetched", "text": quote})))
    proposed["payload"]["evidence_event_ids"].append("fetch")
    proposed["resume_state"]["api_checks"] = [{"claim": claim, "quote": quote, "source_request_id": "fetch-request",
        "code_excerpt": "return items[start:start + size]", "assessment": "supported", "reason": "Compared the API fact with current source evidence."}]
    model = CapturingModel([proposed, deepcopy(proposed)])
    result = ReviewerAgentV4(temporal_policy=POLICY).step(bound, ctx, AgentServices(model=model))
    assert result.payload.verdict == ("blocked" if bad else "pass")
    if bad:
        diagnostic = result.resume_state["review_validation"]
        assert diagnostic["code"] == "CODE_SEMANTIC_SUPPORT_UNVERIFIED" and diagnostic["check_index"] == 0
        assert model.calls == 2


def append_duplicate_dates(ctx, index, second_date):
    original = ctx.observations[index]
    original.payload["data"]["published_at"] = "2026-11-18"
    duplicate = deepcopy(original.model_dump())
    duplicate["payload"]["data"]["published_at"] = second_date
    ctx.observations.append(Observation.model_validate(duplicate))


@pytest.mark.parametrize("second_date", ["2030-01-01", "2026-11-17", "2026-11-18"])
@pytest.mark.parametrize("explicit_request", [True, False])
def test_document_selector_cannot_choose_favorable_duplicate_date_metadata(second_date, explicit_request):
    ctx, proposed = context(), reply()
    append_duplicate_dates(ctx, 1, second_date)
    if explicit_request:
        proposed["resume_state"]["citation_checks"][0]["source_request_id"] = "fetch-request"
    result, _ = invoke(proposed, ctx=ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == ("pass" if second_date == "2026-11-18" else "blocked")
    if second_date != "2026-11-18":
        diagnostic = result.resume_state["review_validation"]
        assert diagnostic["code"] == "SOURCE_TIME_UNVERIFIED"
        assert diagnostic["details"]["time_check"]["status"] == "ambiguous"
    # New date metadata does not alter legacy comparison semantics.
    legacy, _ = invoke(proposed, ctx=ctx, agent=ReviewerAgentV3())
    assert legacy.payload.verdict == "pass"


@pytest.mark.parametrize("second_date", ["2030-01-01", "2026-11-17", "2026-11-18"])
def test_code_api_selector_cannot_choose_favorable_duplicate_date_metadata(second_date):
    bound, ctx, proposed = code_fixture()
    ctx.observations.append(Observation.model_validate(observation("fetch", {
        "tool_name": "search.fetch", "url": URL, "status": "fetched", "text": FACT})))
    append_duplicate_dates(ctx, -1, second_date)
    proposed["payload"]["evidence_event_ids"].append("fetch")
    proposed["resume_state"]["api_checks"] = [{"claim": FACT, "quote": FACT, "source_request_id": "fetch-request",
        "code_excerpt": "return items[start:start + size]", "assessment": "supported", "reason": "Compared the actual documentation."}]
    result, _ = invoke(proposed, bound, ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == ("pass" if second_date == "2026-11-18" else "blocked")
    if second_date != "2026-11-18":
        diagnostic = result.resume_state["review_validation"]
        assert diagnostic["code"] == "CODE_SOURCE_TIME_UNVERIFIED"
        assert diagnostic["details"]["time_check"]["status"] == "ambiguous"


@pytest.mark.parametrize("second_date", ["2030-01-01", "2026-11-17", "2026-11-18"])
def test_missing_support_examined_request_cannot_hide_conflicting_date_metadata(second_date):
    bound, ctx, proposed = gap_fixture()
    ctx.observations.append(Observation.model_validate(observation("extra", {
        "tool_name": "search.fetch", "url": "https://example.org/extra", "status": "fetched", "text": "Other complete documentation."})))
    append_duplicate_dates(ctx, -1, second_date)
    proposed["resume_state"]["missing_support_checks"][0]["examined_source_request_ids"].append("extra-request")
    proposed["payload"]["issues"][0]["evidence_event_ids"].append("extra")
    proposed["payload"]["evidence_event_ids"].append("extra")
    proposed["resume_state"]["review_checks"][-1]["evidence_event_ids"].append("extra")
    result, _ = invoke(proposed, bound, ctx, agent=ReviewerAgentV4(temporal_policy=POLICY))
    assert result.payload.verdict == ("changes_requested" if second_date == "2026-11-18" else "blocked")
    if second_date != "2026-11-18":
        diagnostic = result.resume_state["review_validation"]
        assert diagnostic["check_field"] == "missing_support_checks"
        assert diagnostic["details"]["time_check"]["status"] == "ambiguous"
