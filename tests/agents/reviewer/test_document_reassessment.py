"""Replay contradictory real HKGAI judgments; the optional third answer is an explicit double."""
import json
from copy import deepcopy

import pytest

from evo_ma.agents.reviewer.report_registry import report_registry
from test_quote_review import invoke, main
from test_receipt_metadata import LIVE, live_packet


CONFIRM = LIVE.parent / 'confirmation'
PRIOR = CONFIRM / 'prior-campus/step'
FRESH = CONFIRM / 'campus-fresh/reviewer/step-01'


def withdrawn(step):
    task, ctx, raw = live_packet(step)
    replacement = main(task)
    pairs = {p['claim_id']: p for p in report_registry(task, ctx)['pairs']}
    witnesses = [('C2', 'more than 130 higher education leaders convene at HKUST', 'More than 130 higher education leaders convene at HKUST'),
                 ('C4', pairs.get('C4', pairs['C1'])['statement'], 'This complete local study card contains a bounded excerpt of the upstream publication.')]
    if step == FRESH:
        witnesses = [('C1', 'opened on November 4 at the Shaw Auditorium, over two days (C1)',
                      'the two-day forum opened on November 4 at its Shaw Auditorium.')]
    replacement['issue_decisions'] = [dict(original_issue_index=i, disposition='withdraw', adopted_issue_index=None,
        requirement_excerpt='supported within the scope of its own attached source passage', report_excerpt=report,
        source_claim_id=claim, source_excerpt=source, rationale='The existing report passage states the disputed detail within the scope of its own source.')
        for i, (claim, report, source) in enumerate(witnesses)]
    return task, ctx, raw, replacement


@pytest.mark.parametrize('step', [PRIOR, FRESH])
def test_two_actual_conflicts_can_only_pass_after_complete_independent_reassessment(step):
    task, ctx, raw, replacement = withdrawn(step)
    reply, model, logs = invoke(task, ctx, [*raw, replacement])
    assert reply.payload.verdict == 'pass' and model.calls == 3
    last = json.loads(model.prompts[-1][-1]['content'])
    assert last['public_criteria'] == task.acceptance and last['report_pairs'] == report_registry(task, ctx)['pairs']
    assert 'conflicts with' in last['document_conflict']['diagnostic']
    assert len(last['document_conflict']['previous_judgment']['issues']) == len(raw[1]['issues'])
    assert any(name == 'reviewer_document_reassessment' and data['usage']['calls'] == 1 for name, data in logs)


@pytest.mark.parametrize('fault', ['no steps', 'malformed', 'missing decision', 'absent source',
                                   'absent report', 'unresolved pass', 'unanchored adoption'])
def test_no_budget_or_invalid_reassessment_cannot_approve(fault):
    task, ctx, raw, replacement = withdrawn(PRIOR)
    if fault == 'no steps':
        ctx.remaining_budget.steps_remaining = 2
    elif fault == 'malformed':
        replacement = {}
    elif fault == 'missing decision':
        replacement['issue_decisions'].pop()
    elif fault == 'absent source':
        replacement['issue_decisions'][0]['source_excerpt'] = 'An invented organizer approved the event.'
    elif fault == 'absent report':
        replacement['issue_decisions'][0]['report_excerpt'] = 'A statement absent from this submission.'
    elif fault == 'unresolved pass':
        replacement['issue_decisions'][0]['disposition'] = 'unresolved'
    else:
        replacement['issue_decisions'][0]['disposition'] = 'adopt'
    reply, model, _ = invoke(task, ctx, [*raw, replacement])
    assert reply.payload.verdict == 'blocked' and model.calls == (2 if fault == 'no steps' else 3)


def test_reassessment_can_adopt_a_real_missing_source_detail():
    task, ctx, previous = live_packet(CONFIRM/'good/reviewer')
    task.acceptance.append('Report the east publication date.')
    claim = report_registry(task, ctx)['pairs'][0]
    source = 'Publication date 2026-10-04.'
    issue = dict(criterion_index=1, kind='task_coverage', claim_id=None, report_excerpt=claim['statement'],
        reason='The east publication date is missing from the findings.', expected='Add the date of publication.',
        evidence_quote=None, scope_witness=None, coverage_gap=dict(required_words='east publication date',
            nearest_claim_id=claim['claim_id'], remaining_gap='Give the publication date, 2026-10-04.',
            basis='source_detail', source_claim_id=claim['claim_id'], source_excerpt=source))
    contradictory = {**main(task), 'issues':[issue]}
    replacement = {**main(task), 'issues':[issue], 'issue_decisions':[dict(
        original_issue_index=0, disposition='adopt', adopted_issue_index=0, requirement_excerpt='east publication date',
        report_excerpt=claim['statement'], source_claim_id=claim['claim_id'], source_excerpt=source,
        rationale='The report gives the east event time but omits the date of publication.')]}
    replacement['criteria'][1].update(assessment='contradicted', counterevidence='The east source gives a publication date omitted from the findings.')
    reply, model, _ = invoke(task, ctx, [previous[0], contradictory, replacement])
    assert model.calls == 3 and reply.payload.verdict == 'changes_requested'
    issue, = reply.payload.issues
    assert issue.criterion == task.acceptance[1] and '2026-10-04' in issue.expected


def test_withdrawing_a_document_objection_cannot_erase_the_independent_quote_defect():
    task, ctx, saved = live_packet(CONFIRM/'fact/reviewer')
    task.acceptance.append('Every material assertion must be supported by its own attached quotation.')
    west = report_registry(task, ctx)['pairs'][-1]
    report = west['statement']
    source = 'The west hall reading session runs every Sunday.'
    complaint = dict(criterion_index=0, kind='task_coverage', claim_id=None, report_excerpt=report,
        reason='The judge questions the reported west schedule.', expected='Re-examine the west statement.',
        scope_witness=None, evidence_quote=None)
    contradictory = {**main(task), 'issues':[complaint]}
    replacement = {**main(task), 'issue_decisions':[dict(original_issue_index=0, disposition='withdraw',
        adopted_issue_index=None, requirement_excerpt='Both session facts', report_excerpt=report, source_claim_id='C3',
        source_excerpt=source, rationale='The west statement matches its own attached scheduling record.')]}
    reply, model, _ = invoke(task, ctx, [saved[0], contradictory, replacement])
    assert model.calls == 3 and reply.payload.verdict == 'changes_requested'
    assert any('C1' in issue.location and 'Sunday' in issue.expected for issue in reply.payload.issues)


@pytest.mark.parametrize('basis,pinned', [('source_detail', False), ('presentation', False), ('source_detail', True)])
def test_archived_publication_description_does_not_authorize_an_external_fact_edit(basis, pinned):
    task, ctx, saved = live_packet(LIVE.parent/'delivery/prior-campus/step')
    issue = saved[1]['issues'][1]
    assert 'account is an external fact' in issue['expected']
    if basis == 'presentation':
        issue['coverage_gap'].update(basis=basis, source_claim_id=None, source_excerpt=None)
    if pinned:
        issue['claim_id'] = 'C4'
    reply, _, _ = invoke(task, ctx, saved)
    assert reply.payload.verdict == 'blocked' and not reply.payload.issues
    assert 'already identifies the source type' in reply.resume_state['review_checks'][0]['counterevidence']


def test_adopted_document_issue_is_screened_for_the_same_provenance_promotion():
    task, ctx, saved = live_packet(LIVE.parent/'delivery/prior-campus/step')
    promotion = saved[1]['issues'][1]
    original = {**main(task), 'issues':[{**promotion, 'reason':'The distinction needs reinspection.',
        'expected':'Re-examine the cited classification.', 'coverage_gap':None}]}
    adopted = deepcopy(saved[1])
    adopted.update(issues=[promotion], issue_decisions=[dict(original_issue_index=0, disposition='adopt',
        adopted_issue_index=0, requirement_excerpt='distinguish a simulated record from an external fact',
        report_excerpt=promotion['report_excerpt'], source_claim_id='C4', source_excerpt=promotion['evidence_quote'],
        rationale='The source record identifies the upstream publication.')])
    reply, model, _ = invoke(task, ctx, [saved[0], original, adopted])
    assert model.calls == 3 and reply.payload.verdict == 'blocked' and not reply.payload.issues
    assert 'substantive evidence' in reply.resume_state['review_checks'][0]['counterevidence']


def test_truly_omitted_source_classification_still_receives_a_sourced_correction():
    from test_quote_review import audit, update_report
    task, ctx, _ = live_packet(CONFIRM/'good/reviewer')
    previous = report_registry(task, ctx)['pairs'][1]['statement']
    update_report(task, ctx, previous, 'The east hall reading session begins at noon.')
    task.acceptance = ['Identify the type of the supplied east source.']
    pairs = report_registry(task, ctx)['pairs']
    raw = audit(task, ctx)
    raw['checks'] = [row for row in raw['checks'] if row['fragment_id'] not in {'C1:F1', 'C3:F1'}]
    judgment = main(task)
    judgment['criteria'][0].update(assessment='contradicted', counterevidence='The statements cover the session facts without identifying the east source type.')
    witness = 'This complete local study card contains a bounded excerpt of the upstream publication.'
    judgment['issues'] = [dict(criterion_index=0, kind='task_coverage', claim_id=None,
        report_excerpt=pairs[1]['statement'], reason='The findings omit the type of source supplied.',
        expected='Identify the supplied east file as a bounded excerpt attributed to its publisher.',
        evidence_quote=witness, scope_witness=None, coverage_gap=dict(required_words='type of the supplied east source',
        nearest_claim_id='C2', remaining_gap='Identify the file as a study card containing a bounded excerpt of the publication.',
        basis='source_detail', source_claim_id='C2', source_excerpt=witness))]
    reply, _, _ = invoke(task, ctx, [raw, judgment])
    assert reply.payload.verdict == 'changes_requested'
    issue, = reply.payload.issues
    assert 'bounded excerpt' in issue.expected and 'external fact' not in issue.expected
