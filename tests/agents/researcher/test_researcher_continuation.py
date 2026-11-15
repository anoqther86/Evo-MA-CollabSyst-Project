"""Bounded recoverable failures do not execute rejected actions or reset budgets."""
from copy import deepcopy
import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.v4 import search_state
from evo_ma.agents.source_context import _terms, _passages
from evo_ma.contracts import AgentContext, canonical_json
from test_researcher_v2 import URL, QUOTE, claim, write
from test_researcher_v4 import invoke, query
from test_researcher_v4_repair import fetch
from test_researcher_v4_windows import window


def exhausted(*, cap=262144):
    return window(0, size=12000, cap=cap, text=QUOTE, next_offset=None, available_text_chars=len(QUOTE))


@pytest.mark.parametrize("offset", [len(QUOTE), len(QUOTE) + 1000])
def test_known_exhausted_end_blocks_empty_or_beyond_end_fetch(offset):
    bad = fetch(url=URL, offset=offset, max_chars=12000)
    result, model, _ = invoke([bad, deepcopy(bad)], [exhausted()])
    assert result.kind == "fail" and result.payload.recoverable and model.calls == 2
    recovery = result.resume_state["action_validation_recovery"]
    assert recovery["diagnostic_codes"] == ["FETCH_WINDOW_ALREADY_READ"] * 2
    assert recovery["rejected_action_executed"] is False and recovery["budget_refilled"] is False
    assert "actual source body" not in canonical_json(recovery) and len(canonical_json(recovery)) < 500


def test_exhausted_end_still_allows_proven_larger_download_or_new_link_discovery():
    for args in ({"max_bytes": 262144}, {"discover_links": True, "max_bytes": 65536}):
        result, model, _ = invoke([fetch(url=URL, offset=len(QUOTE), max_chars=12000, **args)], [exhausted(cap=65536)])
        assert result.kind == "tool" and model.calls == 1


def test_mixed_window_then_quote_error_returns_fixed_diagnostics_not_rejected_draft():
    bad = write(claims=[claim(quote="REJECTED PROPOSAL MUST NOT ENTER RECOVERY GUIDANCE")])
    result, model, _ = invoke([fetch(url=URL, offset=len(QUOTE), max_chars=12000), bad], [exhausted()])
    assert result.kind == "fail" and result.payload.recoverable and model.calls == 2
    assert result.resume_state["action_validation_recovery"]["diagnostic_codes"] == ["FETCH_WINDOW_ALREADY_READ", "QUOTE_NOT_EXACT"]
    assert "REJECTED PROPOSAL" not in canonical_json(result.model_dump(mode="json"))


def test_receipt_derived_exhausted_metadata_does_not_claim_remote_completeness():
    state = search_state(AgentContext(observations=[exhausted()]))
    end = state["exhausted_windows"][0]
    assert end["known_downloaded_end"] == len(QUOTE)
    assert end["remote_body_may_be_longer"] is True
    assert end["same_cap_fetch_at_or_beyond_end_allowed"] is False
    assert not state["coverage_sufficient_inferred"]


def test_explicit_focus_prioritizes_go_rust_topic_already_in_broad_goal():
    data = {"task": {"goal": "Go cancellation Rust ownership Java Duration resource limits", "acceptance": []},
            "context": {"resume_state": {"source_view_focus": "ownership"}, "observations": []}}
    terms = _terms(data)
    assert terms["ownership"] > terms["java"]
    text = "opening navigation " * 50 + ("Go cancellation Java Duration resource limits. " * 70) + ("Rust ownership details. " * 90)
    spans = _passages(text, 2000, terms, [])
    assert any("Rust ownership details." in text[start:end] for start, end in spans)


def test_prompt_distinguishes_unexecuted_proposals_from_missing_research():
    assert "not executing\nthe application is NOT a research gap" in ResearcherAgentV4.system_prompt
