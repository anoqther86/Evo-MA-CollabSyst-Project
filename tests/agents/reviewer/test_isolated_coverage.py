"""An unverifiable unit cannot supply an edit, suppress another edit, or allow release."""
import pytest
from pathlib import Path

from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentServices
from test_receipt_metadata import live_packet
from test_whole_report_coverage import TRIAL, run


@pytest.mark.parametrize('fault', ['bad source', 'bad anchor', 'empty correction', 'bad criterion',
                                  'unavailable reinspection', 'same criterion'])
@pytest.mark.parametrize('reverse', [False, True])
def test_genuine_undisputed_gap_survives_unverified_sibling(fault, reverse):
    task, ctx, answers = live_packet(TRIAL / 'loan-missing/reviewer')
    rows = answers[1]['unit_checks']
    row = next(r for r in rows if r['unit_id'] == 'U4')
    row.update(assessment='missing', reason='An unconfirmed independent claim about the label.',
               correction='Add the label colour violet.', criterion_index=1, witnesses=[],
               source_claim_id='material/1', source_excerpt='The label colour is violet.')
    if fault == 'bad anchor':
        row['witnesses'] = [dict(line=6, excerpt='Words absent from the numbered line')]
    elif fault == 'empty correction':
        row['correction'] = None
    elif fault == 'bad criterion':
        row['criterion_index'] = 15
    elif fault == 'same criterion':
        row['criterion_index'] = 0
    elif fault == 'unavailable reinspection':
        row.update(assessment='answered', witnesses=[], correction=None, source_claim_id=None, source_excerpt=None)
        ctx.remaining_budget.steps_remaining = 2
    if reverse:
        rows.reverse()
    reply, _ = run(task, ctx, answers)
    assert reply.payload.verdict == 'changes_requested', reply.payload.summary
    only, = reply.payload.issues
    assert 'Parcel Room' in only.expected and 'violet' not in only.expected
    assert 'mid-instrument-handover-source-3' in only.evidence_event_ids
    if fault != 'same criterion':
        assert reply.resume_state['review_checks'][1]['assessment'] == 'insufficient'


def test_unverified_gap_alone_stays_unresolved_with_no_author_edit():
    task, ctx, answers = live_packet(TRIAL / 'loan-missing/reviewer')
    for row in answers[1]['unit_checks']:
        if row['assessment'] == 'missing':
            row['source_excerpt'] = 'There is no such passage.'
    reply, _ = run(task, ctx, answers)
    assert reply.payload.verdict == 'blocked'
    assert not reply.payload.issues
    assert reply.resume_state['review_checks'][0]['assessment'] == 'insufficient'


@pytest.mark.parametrize('proof', ['different wording','different criterion','different event','none','bound'])
def test_uncited_evidence_exception_is_bound_to_the_exact_validated_edit(proof):
    base = Path(__file__).resolve().parents[3] / 'docs/reports/course_final_transfer/attendance-pilot'
    task, ctx, answers = live_packet(base / 'omission-review/step-01')
    accepted, model = run(task, ctx, answers)
    assert accepted.payload.verdict == 'changes_requested'
    edit, = accepted.payload.issues
    # The proposed location is in the handoff. Only the newly found eligible
    # material, not the source supporting the two completed earlier claims, is cited.
    source_event = 'mid-attendance-pilot-source-2'
    assert source_event in edit.evidence_event_ids and 'mid-attendance-pilot-source-1' not in edit.evidence_event_ids
    verified = set()
    if proof != 'none':
        verified.add((edit.criterion if proof != 'different criterion' else 'other',
                      edit.expected if proof != 'different wording' else 'Add a different conclusion.',
                      source_event if proof != 'different event' else 'review-report-event'))
    role = ReviewerAgentV4(source_mode='local_only', temporal_policy=TemporalPolicy('2026-11-21'))
    reply = role._guard_current(accepted, task, local_material_context(task, ctx), AgentServices(model=model),
                                verified_source_edits=verified)
    assert reply.payload.verdict == ('changes_requested' if proof == 'bound' else 'blocked')
