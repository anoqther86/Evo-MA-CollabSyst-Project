"""A statement about a setting, source scope, and a runtime prediction are different assertions."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.quote_entailment import statement_fragments, witness_alignment_concerns
from evo_ma.agents.researcher.proposal_audit import (
    _expand_fact_pointers, _issue_claim_anchors, _judgment_diagnostic, validate_judgment,
)
from evo_ma.contracts import TaskInput


QUOTE = "If scheduled is false, the value of retry_delay is ignored."


def codes(statement, part, quote=QUOTE, witness=QUOTE):
    return {r["code"] for r in witness_alignment_concerns(statement, part, quote, witness)}


@pytest.mark.parametrize("statement,part", [
    ("The retry_delay option is ignored, meaning this option does not control retry timing.",
     "meaning this option does not control retry timing."),
    ("Retry_delay does not determine retry timing.", "Retry_delay does not determine retry timing."),
    ("该配置说明 retry_delay 的值被忽略，换言之该参数不影响重试间隔。", "换言之该参数不影响重试间隔。"),
])
def test_scoped_ignored_input_paraphrase(statement, part):
    assert not codes(statement, part)


@pytest.mark.parametrize("statement,part", [
    ("The value is ignored and records are always retained.", "records are always retained."),
    ("当某个参数被忽略，系统永不清理记录。", "系统永不清理记录。"),
    ("The attached quote does not specify limits and records remain intact.",
     "records remain intact."),
    ("Scheduled does not determine retry timing.", "Scheduled does not determine retry timing."),
    ("该参数不控制该模式的删除行为，因此记录永远保留。", "因此记录永远保留。"),
    ("The ignored flag implies records are never removed.", "The ignored flag implies records are never removed."),
    ("该参数被忽略从而数据不会删除。", "该参数被忽略从而数据不会删除。"),
])
def test_ignored_parameter_cannot_prove_outcomes_or_other_settings(statement, part):
    assert "IGNORED_OPTION_TO_OUTCOME" in codes(statement, part)


def test_local_omission_is_about_the_complete_attached_literal():
    for statement in ["The attached quotation does not specify timing at restart or shutdown.",
                      "所附引文未为重启或关闭另行列出自动更新时点。"]:
        assert all(not codes(statement, part) for part in statement_fragments(statement))
    claim = "The attached excerpt does not specify timing at restart."
    assert "IGNORED_OPTION_TO_OUTCOME" in codes(claim, claim, QUOTE + " Always retry at restart.", QUOTE)
    other = "The attached quote does not mention that retry_delay is ignored."
    assert "IGNORED_OPTION_TO_OUTCOME" in codes(other, other)
    contradicted = "The attached quotation does not mention retry_delay."
    assert "IGNORED_OPTION_TO_OUTCOME" in codes(contradicted, contradicted)
    cn = "这段引文未说明恢复时点。"
    witness = "当未启用调度时，重试参数被忽略。"
    assert not codes(cn, cn, witness, witness)


@pytest.mark.parametrize("statement", [
    "The manual does not specify timing at restart or shutdown.",
    "This paragraph does not list the schedule at startup or upon reboot.",
    "官方页面此段未为重启或关闭另行列出自动更新时点。",
])
def test_one_ignored_input_quote_cannot_prove_a_broader_source_omission(statement):
    for part in statement_fragments(statement):
        assert "EXCERPT_TO_BROADER_SOURCE_ABSENCE" in codes(statement, part)


def test_canonical_replay_changes_only_the_precise_issue_in_both_genuine_judgments():
    path = Path(__file__).resolve().parents[2] / "docs/reports/role_b_scope_coverage_20261120/final-source-followup/live"
    final = json.loads((path / "final.json").read_text(encoding="utf-8"))
    audits = [e["data"] for e in final["events"] if e["event"] == "researcher_proposal_audit"]
    for event in audits:
        inp = event["audit_input"]
        report = inp["proposed_report"]
        claim = report["claims"][3]
        parts = statement_fragments(claim["statement"])
        assert not codes(claim["statement"], parts[2], claim["quote"], "the value of delete_on_close is ignored.")
        for index in (3, 4):
            assert codes(claim["statement"], parts[index], claim["quote"], claim["quote"]) == {
                "EXCERPT_TO_BROADER_SOURCE_ABSENCE"}
        expanded = _expand_fact_pointers(event["raw_judgment"], inp["claim_fragment_catalog"],
                                         _issue_claim_anchors(report["claims"], report["content"]))
        reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                                resume_state={"claims": report["claims"], "handoff": report["handoff"]})
        with pytest.raises(ValueError) as caught:
            validate_judgment(expanded, reply, TaskInput.model_validate(inp["task"]))
        error = _judgment_diagnostic(caught.value)["errors"][0]
        assert error["path"] == ["claim_checks", 3, "assertion_checks", 3, "quote_excerpt"]
        assert error["risk_codes"] == ["EXCERPT_TO_BROADER_SOURCE_ABSENCE"]
