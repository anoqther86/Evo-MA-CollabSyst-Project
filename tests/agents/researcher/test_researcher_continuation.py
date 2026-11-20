"""Bounded recoverable failures do not execute rejected actions or reset budgets."""
from copy import deepcopy
import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.v4 import search_state
from evo_ma.agents.source_context import _terms, _passages
from evo_ma.contracts import AgentContext, Message, canonical_json
from test_case_antecedent import CASE, CAVEAT
from test_example_comments import OLD, NEW, TEXT
from test_proposal_audit import run
from test_researcher_v2 import URL, QUOTE, claim, fetched, task, write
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


def evidence_case():
    rows = [claim(claim_id="C3", statement="When batch=true and durable=false, delivery is not guaranteed.", quote=CAVEAT),
            claim(claim_id="C6", statement="The Receiver() comment reads 'delivery is confirmed'.", quote=(OLD + NEW).strip())]
    return write(claims=rows, content="{{research_report}}"), AgentContext(observations=[
        fetched(text=" ".join([CASE, CAVEAT, TEXT]))])


@pytest.mark.parametrize("repair_c3", [False, True])
def test_two_evidence_failures_carry_only_latest_scoped_errors_and_static_advice(repair_c3):
    first, ctx = evidence_case()
    last = deepcopy(first)
    if repair_c3:
        last["resume_state"]["claims"][0]["quote"] = CASE + " " + CAVEAT
    result, model, logs = run([first, last], context=ctx)
    assert result.kind == "fail" and result.payload.error_code == "INVALID_REPLY" and model.calls == 2
    packet = result.resume_state["action_validation_recovery"]
    assert packet["diagnostic_codes"] == ["EVIDENCE_POLICY_UNRESOLVED"] * 2
    assert not packet["budget_refilled"] and not packet["rejected_action_executed"]
    expected = {("C6", "EXAMPLE_COMMENT_BOUNDARY")}
    if not repair_c3:
        expected.add(("C3", "CASE_ANTECEDENT_OMITTED"))
    assert {(r["claim_id"], r["code"]) for r in packet["claim_repairs"]} == expected
    assert all(set(r) == {"code", "claim_id", "advice"} and r["advice"] for r in packet["claim_repairs"])
    assert CAVEAT not in canonical_json([packet, logs]) and "Receiver()" not in canonical_json([packet, logs])


def test_successful_action_drops_echoed_advice_and_changed_human_scope_clears_it_before_prompt():
    first, ctx = evidence_case()
    failure, _, _ = run([first, deepcopy(first)], context=ctx)
    ctx = ctx.model_copy(update={"resume_state": failure.resume_state})
    echo = query("other source")
    echo["resume_state"] = deepcopy(failure.resume_state)
    result, _, _ = run([echo], context=ctx)
    assert result.kind == "tool" and "claim_repairs" not in canonical_json(result.resume_state)
    change = Message(message_id="new-request", scope_id=task().scope_id, sender="human", content="Please focus on delivery times.")
    changed = ctx.model_copy(update={"messages": [change]})
    _, model, _ = run([query("delivery times")], context=changed)
    assert "claim_repairs" not in canonical_json(model.prompts[0])


def test_optional_advice_does_not_displace_original_recovery_packet_at_the_capacity_limit():
    first, ctx = evidence_case()
    unpadded, _, _ = run([first, deepcopy(first)], context=ctx)
    baseline = deepcopy(unpadded.resume_state)
    del baseline["action_validation_recovery"]["claim_repairs"]
    pad = "x" * (7500 - len(canonical_json(baseline).encode()))
    padded = ctx.model_copy(update={"resume_state": {"padding": pad}})
    retried, _, _ = run([first, deepcopy(first)], context=padded)
    packet = retried.resume_state["action_validation_recovery"]
    assert packet == baseline["action_validation_recovery"] and retried.resume_state["padding"] == pad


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
