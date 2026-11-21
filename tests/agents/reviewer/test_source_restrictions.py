from pathlib import Path

import pytest

from evo_ma.agents.evidence import FetchedSource
from evo_ma.agents.reviewer.document_coverage import UnitCoverage, coverage_requirements
from evo_ma.agents.reviewer.quote_review import Criterion, WholeReportJudgment
from evo_ma.agents.reviewer.source_restrictions import assigned_source_restriction, explicit_source_declaration, resolve_source_restrictions
from test_receipt_metadata import live_packet
from test_whole_report_coverage import run


@pytest.mark.parametrize("instruction", [
    "Rely solely on the provided evidence for this analysis.",
    "Using only the documents supplied in this task",
    "Consult the attached records only.",
    "Use the supplied records for this brief.",
    "Base the analysis on the provided documents.",
    "Only use the assigned materials.",
    "Do not cite outside sources.",
    "Only the enclosed texts may be consulted.",
    "No outside sources are permitted.",
    "The report must rely exclusively on the evidence provided.",
    "请仅使用所提供的材料。",
])
def test_standalone_evidence_constraints(instruction):
    assert assigned_source_restriction(instruction)


@pytest.mark.parametrize("requirement", [
    "Use only the supplied notes published before June.",
    "Use only the supplied records approved by the editor.",
    "Use only the supplied notes and quote both authors.",
    "Describe which sources you used.",
    "State that only the supplied notes were used.",
    "Explain the limits of the supplied evidence.",
    "在报告中声明仅使用所提供的材料。",
])
def test_narrower_source_selection_or_requested_report_content_still_needs_review(requirement):
    assert not assigned_source_restriction(requirement)


def test_each_requirement_retains_its_basis_including_latest_request():
    text = "Summarize the count. Use only the supplied records."
    human = {"requests":[{"content":"Explicitly state that only the supplied records were used."}]}
    units = coverage_requirements(text, ["Include a methods statement."], human)
    assert [r["text"] for r in units if r.get("review_basis") == "assigned_sources"] == ["Use only the supplied records."]
    assert any(r["text"] == human["requests"][0]["content"] and r["review_basis"] == "source_declaration" for r in units)
    chinese = coverage_requirements("写出总数。仅使用给定资料。", [], {})
    assert [u["text"] for u in chinese if u.get("review_basis")] == ["仅使用给定资料。"]


@pytest.mark.parametrize("text", [
    "Include a sentence in the brief explicitly stating that only the two supplied records were used.",
    "Write one disclosure acknowledging that we used exclusively the provided documents.",
    "在报告中明确声明仅使用了所提供的资料。",
])
def test_explicit_authored_statement_is_distinct_from_an_evidence_use_rule(text):
    assert explicit_source_declaration(text)
    assert not assigned_source_restriction(text)
    assert not explicit_source_declaration("Use only the supplied records.")


@pytest.mark.parametrize("fault", [None, "foreign", "partial", "no receipt", "new claim", "no citations"])
def test_source_use_uses_current_citation_bindings_even_if_author_already_declares_compliance(fault):
    row = UnitCoverage(unit_id="U1", assessment="answered", reason="The author declares compliance.", witnesses=[])
    criterion = Criterion(criterion_index=0, assessment="contradicted", rationale="A declaration is missing.",
                          counterevidence="The judge requests a declaration.")
    result = WholeReportJudgment(summary="First judgment", criteria=[criterion], issues=[],
        human_decisions=[], clarification_question=None, unit_checks=[row])
    unit = coverage_requirements("Use only the supplied records.", ["Use only the supplied records."], {})
    source = FetchedSource("urn:s", frozenset({"urn:s"}), "A single finding.", frozenset() if fault == "no receipt"
                           else frozenset({"e1"}), fault == "partial", "read-1")
    roles = [{"claim_id":"C1","material_role":None if fault=="foreign" else "assigned_source"}]
    lines = [{"line":3, "claim_ids":["C2" if fault=="new claim" else "C1"], "text":"A single finding."},
             {"line":5, "claim_ids":[], "text":"Only the supplied records were used."}]
    checked = resolve_source_restrictions(result, unit, lines, {} if fault=="no citations" else {"C1":source}, roles)
    assert checked.unit_checks[0].assessment == ("unresolved" if fault else "answered")
    assert checked.criteria[0].assessment == ("insufficient" if fault else "supported")
    assert checked.unit_checks[0].witnesses == [] and checked.unit_checks[0].correction is None


@pytest.mark.parametrize("version,expected", [("original-review","pass"), ("omission-review","changes_requested")])
def test_archived_attendance_decision_ignores_unrequested_declaration_keeps_verified_design_edit(version,expected):
    root = Path(__file__).resolve().parents[3] / "docs/reports/course_final_transfer/attendance-pilot"
    task, context, raw = live_packet(root/version/"step-01")
    reply, model = run(task,context,raw)
    assert model.calls == 2
    assert reply.payload.verdict == expected, reply.payload.summary
    if expected == "changes_requested":
        issue, = reply.payload.issues
        assert "keep the meeting time fixed" in issue.expected.lower()
        assert "mid-attendance-pilot-source-2" in issue.evidence_event_ids
        assert "only the supplied" not in issue.expected.lower()


def test_requested_disclosure_requires_its_own_authored_answer():
    root = Path(__file__).resolve().parents[3] / "docs/reports/course_final_transfer/attendance-pilot"
    task, context, raw = live_packet(root/"original-review/step-01")
    task.goal = task.goal.replace("Use only the supplied notes.", "State that only the supplied notes were used.")
    unit = next(u for u in coverage_requirements(task.goal, task.acceptance, {}) if u.get("review_basis") == "source_declaration")
    row = next(r for r in raw[1]["unit_checks"] if r["unit_id"] == unit["id"])
    row.update(assessment="missing", witnesses=[], criterion_index=0, source_excerpt=None, source_claim_id=None,
               reason="The requested declaration is missing.", correction="State that only the supplied notes were used.")
    reply, _ = run(task,context,raw)
    assert reply.payload.verdict == "changes_requested", reply.payload.summary
    issue, = reply.payload.issues
    assert "only the supplied notes were used" in issue.expected
