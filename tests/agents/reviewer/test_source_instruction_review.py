"""The wording of a supplied instruction can support a rule, not a claimed observation."""
from pathlib import Path

import pytest

from evo_ma.agents.reviewer.quote_review import _evidence_criterion
from test_quote_review import audit, main, update_report
from test_receipt_metadata import live_packet
from test_whole_report_coverage import run


def test_observed_compliance_requires_evidence_even_when_the_signal_itself_is_correct():
    step = Path(__file__).resolve().parents[3] / 'docs/reports/course_final_transfer/night-ferry/original-review/step-01'
    task, ctx, _ = live_packet(step)
    update_report(task, ctx, "Passengers are instructed to board the replacement ferry when two blue lamps are lit.",
                  "Passengers actually boarded the replacement ferry when two blue lamps were lit.")
    checked = audit(task, ctx, insufficient=["C3"])
    for row in checked["checks"]:
        if row["assessment"] == "insufficient":
            row["reason"] = "The boarding directive gives the signal but never says passengers actually boarded."
    reply, _ = run(task, ctx, [checked, main(task)])
    assert reply.payload.verdict == 'changes_requested', reply.payload.summary
    issue, = reply.payload.issues
    assert 'C3' in issue.location and 'mid-night-ferry-source-2' in issue.evidence_event_ids
    assert 'actually boarded' in issue.expected


@pytest.mark.parametrize('criterion', [
    'State that the instructions are from the supplied notices.',
    'Use only the supplied records.',
    'Retrieve the raw files from the supplied documents.',
    'List the names of the supplied reports.',
    'Report what the source says. Quotation evidence is optional.',
])
def test_source_policy_or_metadata_alone_does_not_impose_a_factual_support_criterion(criterion):
    assert _evidence_criterion([criterion]) is None
