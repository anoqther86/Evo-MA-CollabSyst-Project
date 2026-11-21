"""Current-criterion formatting recovery, independent of application topics."""
from copy import deepcopy
import json

import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.handoff import HandoffError, handoff_contract, validate_handoff
from evo_ma.contracts import AgentContext, AgentServices, canonical_json
from evo_ma.role_b import _diagnostic_log
from test_proposal_audit import judgment
from test_researcher_v2 import CATALOG, fetched, task, write
from test_researcher_v4 import CapturingModel


def complete(criteria):
    return {"status": "complete", "addressed_criteria": list(criteria), "gaps": [],
            "implementation_steps": ["Application design: preserve the documented precondition."],
            "test_ideas": ["Unexecuted proposal: exercise normal and boundary values."]}


def invoke(responses, public_task, enabled=True):
    logs, model = [], CapturingModel(responses)
    reply = ResearcherAgentV4(proposal_audit=enabled).step(public_task, AgentContext(observations=[fetched()]),
        AgentServices(model=model, tool_catalog=CATALOG, log=lambda event, data: logs.append((event, data))))
    return reply, model, logs


def test_enabled_contract_is_at_trusted_tail_with_exact_current_criteria():
    criteria = ["Preserve \"alpha\" exactly; do not trim it.", "说明适用条件与未解决限制。"]
    bound = task().model_copy(update={"acceptance": criteria})
    query = {"kind": "tool", "payload": {"tool_name": "search.query", "arguments": {"query": "format resource limits"}}}
    _, model, _ = invoke([query], bound)
    tail = model.prompts[0][-1]
    assert tail["role"] == "system" and tail["content"].startswith("trusted_operational_state=")
    control = json.loads(tail["content"].split("=", 1)[1])
    contract = control["research_handoff_contract"]
    assert contract["current_criteria"] == criteria and contract["criteria_omitted"] == 0
    assert "STRINGS, not objects" in contract["proposal_rule"]
    assert "does not prove" in contract["scope"]
    _, baseline, _ = invoke([query], bound, enabled=False)
    assert "research_handoff_contract" not in canonical_json(baseline.prompts)


def test_current_task_update_replaces_prior_criteria_and_no_model_state_can_set_contract():
    original = task().model_copy(update={"acceptance": ["Preserve owner lifetime."]})
    updated = original.model_copy(update={"acceptance": ["Preserve owner lifetime.", "Also support cancellation."]})
    first, second = handoff_contract(original), handoff_contract(updated)
    first["current_criteria"].append("Invented waiver")
    assert "Invented waiver" not in original.acceptance
    assert second["current_criteria"] == updated.acceptance


def test_contract_byte_cap_preserves_original_long_unicode_criteria_without_truncation():
    criterion = "完整边界要求" * 2000
    bound = task().model_copy(update={"acceptance": [criterion]})
    contract = handoff_contract(bound)
    assert len(canonical_json(contract).encode("utf-8")) <= 6144
    assert contract["current_criteria"] == [] and contract["criteria_omitted"] == 1
    assert "original current task" in contract["criteria_note"]
    assert bound.acceptance == [criterion]
    assert handoff_contract(task())["current_criteria"] == [task().goal]


@pytest.mark.parametrize("mutation,reason", [
    (lambda row: row.update(extra="unsupported"), "STRUCTURE"),
    (lambda row: row.update(gaps="not a list"), "COVERAGE_LISTS"),
    (lambda row: row.update(gaps=[{"criterion": "Bound criterion"}]), "GAP_KEYS"),
    (lambda row: row.update(gaps=[{"criterion": "Bound criterion", "reason": " ", "next_action": "Search"}]), "GAP_TEXT"),
    (lambda row: row.update(addressed_criteria=["Paraphrased criterion"]), "CRITERION_COVERAGE"),
    (lambda row: row.update(status="partial"), "STATUS_GAPS"),
    (lambda row: row.update(implementation_steps=[{"step": "Objects are invalid"}]), "PROPOSAL_LIST"),
    (lambda row: row.update(test_ideas=["x" * 501]), "PROPOSAL_LIST"),
])
def test_fixed_reason_codes_identify_failure_without_relaxing_rules(mutation, reason):
    bound = task().model_copy(update={"acceptance": ["Bound criterion"]})
    raw = complete(bound.acceptance)
    mutation(raw)
    with pytest.raises(HandoffError) as captured:
        validate_handoff(raw, bound)
    assert captured.value.reason == reason


def test_local_handoff_preserves_longer_explicit_gaps_and_both_profiles_remain_bounded():
    local, web = ResearcherAgentV4(source_mode="local_only"), ResearcherAgentV4()
    bound = task()
    reason = ("This document covers the sampled population. " * 13).strip()
    row = {"status": "partial", "addressed_criteria": [], "gaps": [{"criterion": bound.goal,
           "reason": reason, "next_action": "Request the missing population breakdown."}],
           "implementation_steps": [], "test_ideas": []}
    assert 500 < len(reason) < 800
    assert validate_handoff(row, bound, gap_char_limit=local.gap_char_limit) == row
    with pytest.raises(HandoffError):
        validate_handoff(row, bound, gap_char_limit=web.gap_char_limit)
    row["gaps"][0]["reason"] = "g" * 801
    with pytest.raises(HandoffError):
        validate_handoff(row, bound, gap_char_limit=local.gap_char_limit)


def test_criterion_repair_receives_exact_contract_and_is_audited_only_after_format_fixed():
    criteria = ["Keep exact field values in arrival order.", "Explain the source's mode restriction."]
    bound = task().model_copy(update={"acceptance": criteria})
    bad, good = write(), write()
    bad["resume_state"]["handoff"] = complete(["Keep fields", "Explain mode"])
    good["resume_state"]["handoff"] = complete(criteria)
    reply, model, logs = invoke([bad, good, judgment(criteria=criteria, steps=1)], bound)
    assert reply.kind == "tool" and model.calls == 3
    repair = model.prompts[1][-1]["content"]
    assert "HANDOFF_INVALID" in repair and "Current controller-bound handoff contract DATA" in repair
    contract = json.loads(repair.split("DATA: ", 1)[1])
    assert contract["current_criteria"] == criteria
    assert "500 characters" in contract["proposal_rule"]
    assert [data["handoff_reason"] for event, data in logs if event == "researcher_validation_failure"] == ["CRITERION_COVERAGE"]
    assert len([event for event, _ in logs if event == "researcher_proposal_audit"]) == 1


def test_logger_emits_only_fixed_handoff_reason_without_private_rejected_values(capsys):
    base = {"code": "HANDOFF_INVALID", "field": "handoff", "violation": "guard_check", "attempt": 1,
            "prompt_version": "fixture", "handoff_reason": "CRITERION_COVERAGE", "repair_hint": "untrusted model text"}
    _diagnostic_log("researcher_validation_failure", base)
    logged = json.loads(capsys.readouterr().err)
    assert logged["handoff_reason"] == "CRITERION_COVERAGE"
    assert "untrusted model text" not in canonical_json(logged)
    _diagnostic_log("researcher_validation_failure", {**base, "handoff_reason": "untrusted model text"})
    assert "handoff_reason" not in json.loads(capsys.readouterr().err)
