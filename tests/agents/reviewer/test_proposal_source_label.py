import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import audit_quote_pairs
from evo_ma.agents.reviewer.proposal_source import proposal_label, title_labels_permitted
from evo_ma.contracts import Budget
from test_citation_repair import CapturingModel
from test_receipt_metadata import live_packet
from test_whole_report_coverage import run


ARCHIVE = Path(__file__).resolve().parents[3] / "docs/reports/course_final_transfer/attendance-pilot/original-review/step-01"


def assigned_record(title):
    _, ctx, _ = live_packet(ARCHIVE)
    return {**ctx.observations[-1].payload["data"], "title":title}


def test_matching_label_stays_bound_to_one_pair_and_does_not_replace_its_semantic_check():
    task, ctx, replies = live_packet(ARCHIVE)
    reply, model = run(task, ctx, replies)
    assert reply.payload.verdict == "pass", reply.payload.summary
    audit = json.loads(model.prompts[0][-1]["content"])
    labeled = [p for p in audit["pairs"] if "proposal_source_label" in p]
    assert [p["claim_id"] for p in labeled] == ["C3"]
    assert labeled[0]["proposal_source_label"]["assigned_document_title"] == "Evaluator's design note"
    assert {f["fragment_id"] for f in audit["fragment_catalog"] if f["claim_id"]=="C3"} == {"C3:F1","C3:F2"}
    full = json.loads(model.prompts[1][-1]["content"])
    assert [x["claim_id"] for x in full["occurrence_context"] if x.get("proposal_source_label")] == ["C3"]


@pytest.mark.parametrize("title,statement,valid", [
    ("Conservator’s restoration plan", "The conservator recommends lowering the shelves.", True),
    ("Conservator’s rejected plan", "The conservator recommends lowering the shelves.", False),
    ("Conservator’s plan", "For summer, the conservator recommends lowering the shelves.", True),
    ("Planner's notes", "The planner recommends lowering the shelves.", True),
    ("Planner's notes", "The caretaker recommends lowering the shelves.", False),
    ("Notes about the planner", "The planner proposes closing the gap.", False),
    ("Review of the planner's proposal", "The planner proposes closing the gap.", False),
    ("Planner's proposal", "The planner approved the changes.", False),
    ("Planner's proposal", "The planner completed the changes.", False),
    ("Planner's proposal", "The planner authored and signed the report.", False),
])
def test_label_is_not_generic_authorship_execution_or_topic(title,statement,valid):
    assert bool(proposal_label(statement, assigned_record(title))) == valid


def test_an_explicit_quote_only_rule_turns_off_title_context():
    task, ctx, replies = live_packet(ARCHIVE)
    task.acceptance[0] += " Identify the author from the passage itself."
    assert not title_labels_permitted(task, ctx)
    _, model = run(task, ctx, replies)
    audit = json.loads(model.prompts[0][-1]["content"])
    assert not any("proposal_source_label" in p for p in audit["pairs"])


def test_unbound_title_or_wrong_recommendation_cannot_gain_acceptance_from_a_label():
    src = assigned_record("Planner's proposal")
    statement = "The planner proposes closing the route."
    assert proposal_label(statement, {**src, "sha256":"0" * 64}) is None
    pair = {"claim_id":"C1","statement":statement,"quote":"For the next trip, keep the route open."}
    label = proposal_label(statement, src)
    model = CapturingModel([{"checks":[{"fragment_id":"C1:F1","assessment":"contradicted",
        "quote_excerpt":"keep the route open.", "reason":"Keeping the route open contradicts the proposed closure."}]}])
    verdict = audit_quote_pairs([pair], model=model, budget=Budget(), binding={"run":"test"},
                                proposal_labels={"C1":label})
    assert model.calls == 1
    assert verdict["unsupported_claim_ids"] == ["C1"]
    assert not any(c.get("evidence_basis")=="receipt_metadata" for c in verdict["checks"])
