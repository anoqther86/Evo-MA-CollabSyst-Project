"""Generic temporal evidence boundaries; no current-news answers or network."""
from dataclasses import FrozenInstanceError

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.temporal_evidence import TemporalPolicy, assess_source_time, temporal_context
from evo_ma.contracts import AgentContext, Observation, ToolResult


def context(**metadata):
    receipt = ToolResult(request_id="source-request", ok=True,
        data={"tool_name": "search.fetch", "status": "fetched", "url": "https://example.org/archive",
              "text": "Synthetic historical observation, not a current claim.", **metadata})
    return AgentContext(observations=[Observation(request_id=receipt.request_id, type="tool", status="success",
        payload=receipt.model_dump(mode="json"), evidence_event_ids=["source-event"])])


def assess(policy=None, **metadata):
    source = source_evidence(context(**metadata))[0]
    return assess_source_time(source, policy or TemporalPolicy("2025-06-30"))


@pytest.mark.parametrize("changes", [
    {"as_of": "today"}, {"as_of": "2025-02-30"}, {"as_of": "2025-6-1"},
    {"as_of": "2025-06-30T00:00:00Z"}, {"as_of": 2025},
    {"max_age_days": True}, {"max_age_days": -1}, {"max_age_days": 1.5},
    {"max_age_days": 365251}, {"require_publication_date": "yes"},
])
def test_policy_is_explicit_validated_startup_data(changes):
    with pytest.raises((ValueError, TypeError)):
        TemporalPolicy(**{"as_of": "2025-06-30", **changes})


def test_policy_immutable_and_every_setting_affects_binding():
    policy = TemporalPolicy("2025-06-30")
    with pytest.raises(FrozenInstanceError):
        policy.as_of = "2026-06-30"
    variants = [policy, TemporalPolicy("2025-06-29"), TemporalPolicy("2025-06-30", 0),
                TemporalPolicy("2025-06-30", require_publication_date=True)]
    assert len({p.fingerprint() for p in variants}) == 4
    copied = policy.as_dict(); copied["as_of"] = "2099-01-01"
    assert policy.as_of == "2025-06-30"


def test_retrieval_time_does_not_fill_missing_publication_or_prove_currentness():
    lax = assess(retrieved_at="2025-06-30T23:50:00Z")
    strict = assess(TemporalPolicy("2025-06-30", require_publication_date=True), retrieved_at="2025-06-30")
    age = assess(TemporalPolicy("2025-06-30", max_age_days=7), retrieved_at="2025-06-30")
    assert lax["status"] == strict["status"] == age["status"] == "unknown"
    assert not lax["blocks_completion"] and strict["blocks_completion"] and age["blocks_completion"]
    assert "published_at" not in lax["normalized_dates"]


@pytest.mark.parametrize("published,status", [("2025-06-23", "usable"), ("2025-06-22", "stale"),
                                              ("2025-06-30", "usable"), ("2025-07-01", "future")])
def test_age_boundary_and_cutoff_are_inclusive(published, status):
    result = assess(TemporalPolicy("2025-06-30", max_age_days=7), published_at=published)
    assert result["status"] == status
    assert result["blocks_completion"] == (status != "usable")


def test_historical_source_remains_usable_without_a_recency_requirement():
    assert assess(published_at="1999-03-01")["status"] == "usable"
    assert assess(TemporalPolicy("2000-01-01"), published_at="1999-03-01")["status"] == "usable"


def test_future_update_cannot_launder_historical_evidence_and_update_does_not_refresh_publication():
    assert assess(published_at="2020-01-01", updated_at="2025-07-01")["status"] == "future"
    assert assess(published_at="2025-06-01", updated_at="2025-05-01")["status"] == "invalid"
    result = assess(TemporalPolicy("2025-06-30", max_age_days=7), published_at="2020-01-01", updated_at="2025-06-30")
    assert result["status"] == "stale"


def test_future_scheduled_event_is_not_future_publication_or_observed_occurrence():
    result = assess(published_at="2025-06-20", event_date="2025-12-01")
    assert result["status"] == "usable" and result["date_truth_verified"] is False
    assert result["normalized_dates"]["event_date"] == "2025-12-01"
    assert "proof of occurrence" in result["limitation"]


@pytest.mark.parametrize("value", ["yesterday", "06/07/2025", "2025-02-29", "2025-06-30T12:00:00", "2025-06-30T99:00:00Z", 20250630, True, {"date": "2025-06-30"}, "x"*129])
def test_malformed_dates_block_without_echoing_large_model_values(value):
    result = assess(published_at=value)
    assert result["status"] == "invalid" and result["blocks_completion"]
    assert result["invalid_fields"] == ["published_at"]
    assert len(result["reported_dates"]["published_at"]) <= 128


def test_timezone_conversion_uses_explicit_utc_date_boundary():
    assert assess(published_at="2025-07-01T00:30:00+02:00")["status"] == "usable"
    assert assess(published_at="2025-06-30T23:30:00-02:00")["status"] == "future"


def test_publisher_local_time_is_usable_only_if_all_possible_utc_days_pass():
    from evo_ma.agents.evidence_policy import resolve_temporal_policy
    meta = dict(source_origin="public_web_fetch", body_fetched=True,
                date_metadata_origin="fetched_html_publisher_metadata")
    day = "2025-06-20T06:30:00"
    result = assess(published_at=day, **meta)
    assert result["status"] == "usable" and result["reported_dates"]["published_at"] == day
    assert "published_at" not in result["normalized_dates"]
    assert result["possible_utc_days"]["published_at"] == ["2025-06-19","2025-06-21"]
    assert assess(published_at="2025-06-30T06:30:00", **meta)["blocks_completion"]
    assert assess(published_at="2025-07-04T06:30:00", **meta)["status"] == "future"
    assert assess(TemporalPolicy("2025-06-30", max_age_days=10), published_at=day, **meta)["blocks_completion"]
    assert assess(published_at=day, updated_at="2025-06-19", **meta)["blocks_completion"]
    assert assess(published_at="2025-04-31T06:30:00", **meta)["status"] == "invalid"
    assert assess(published_at=day, body_fetched=False)["status"] == "invalid"
    strict = resolve_temporal_policy(TemporalPolicy("2025-06-30"), source_mode="local_only")
    assert strict.as_dict()["version"] == "source-time-v1"
    assert assess(strict, published_at=day, **meta)["blocks_completion"]


def test_source_date_fields_are_bound_to_actual_receipts_not_model_resume_values():
    ctx = context(published_at="2025-07-01")
    ctx.resume_state = {"published_at": "2020-01-01", "temporal_policy": {"as_of": "2099-01-01"}}
    policy = TemporalPolicy("2025-06-30")
    view = temporal_context(policy, ctx)
    assert view["policy_fingerprint"] == policy.fingerprint()
    assert view["sources"][0]["status"] == "future"
    assert view["sources"][0]["source_request_id"] == "source-request"
    assert view["sources"][0]["evidence_event_ids"] == ["source-event"]
    assert temporal_context(None, ctx) == {}
    with pytest.raises(TypeError):
        temporal_context({"as_of": "2099-01-01"}, ctx)


def test_discovery_dates_never_become_body_publication():
    result = assess(TemporalPolicy("2025-06-30", require_publication_date=True),
                    discovery_dates={"published_at": "2025-06-29"})
    assert result["status"] == "unknown" and result["blocks_completion"]


def test_conflicting_page_metadata_is_explicitly_invalid():
    result = assess(published_at="2025-06-20", date_metadata_errors=["published_at:conflicting_values"])
    assert result["status"] == "invalid"


@pytest.mark.parametrize("malformed", ["conflict", True, {"published_at": "conflict"}])
def test_malformed_error_metadata_cannot_be_ignored(malformed):
    assert assess(published_at="2025-06-20", date_metadata_errors=malformed)["status"] == "invalid"


def test_temporal_view_is_bounded_without_hiding_omitted_source_count():
    ctx = context(published_at="2025-06-20")
    ctx.observations *= 20
    view = temporal_context(TemporalPolicy("2025-06-30"), ctx)
    assert len(view["sources"]) == 16 and view["omitted_source_count"] == 4
