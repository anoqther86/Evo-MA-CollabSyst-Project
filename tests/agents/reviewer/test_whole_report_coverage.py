"""Whole-doc coverage binds model decisions to the authored report, across independent lines."""
import json
from pathlib import Path

import pytest

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.document_coverage import coverage_requirements
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentServices
from test_citation_repair import CapturingModel
from test_quote_review import main, update_report
from test_receipt_metadata import live_packet


CAMPUS = (Path(__file__).resolve().parents[3] / 'docs/reports/course_source_metadata/boundary/campus/step')


def setup(missing=False):
    task, ctx, saved = live_packet(CAMPUS)
    if missing:
        update_report(task, ctx, 'convene at HKUST to shape the future of higher education in the AI era.\nSource:',
                      'convene at HKUST.\nSource:')
    lines = ctx.observations[0].payload['data']['text'].splitlines()
    units = coverage_requirements(task.goal, task.acceptance, {})
    rows = []
    for unit, number in zip(units, [3, 9, 9, 6, 6, 3, 12, 6], strict=True):
        rows.append(dict(unit_id=unit['id'], assessment='answered', reason='The current finding gives the requested value.',
                         witnesses=[dict(line=number, excerpt=lines[number-1])]))
    if missing:
        rows[4].update(assessment='missing', reason='The participants are given but the AI-related purpose is absent.',
            correction='Add that the purpose is to shape the future of higher education in the AI era.',
            source_claim_id='C2', source_excerpt='shape the future of higher education in the AI era')
    return task, ctx, [saved[0], {**main(task),'unit_checks':rows}]


def run(task, ctx, answers):
    model = CapturingModel(answers)
    role = ReviewerAgentV4(source_mode='local_only',temporal_policy=TemporalPolicy('2026-11-21'))
    result = role.step(task,ctx,AgentServices(model=model))
    return result, model


def test_distributed_answers_cover_the_genuine_archived_draft():
    reply, model = run(*setup())
    assert reply.payload.verdict == 'pass', reply.payload.summary
    assert model.calls == 2
    envelope = json.loads(model.prompts[1][-1]['content'])
    assert len(envelope['coverage_units']) == 8
    assert all('publication across different channels' not in r['text'] for r in envelope['coverage_units'])


def test_missing_answer_survives_in_the_appendix_but_must_be_added_to_authored_body():
    reply, model = run(*setup(missing=True))
    assert reply.payload.verdict == 'changes_requested', reply.payload.summary
    issue, = reply.payload.issues
    assert 'line 6' in issue.location and 'higher education in the AI era' in issue.expected
    assert 'mid-s2t1-source-1' in issue.evidence_event_ids


@pytest.mark.parametrize('failure',['absent unit','echoed source','bad source','missing edit'])
def test_incomplete_or_misbound_coverage_does_not_authorize_release(failure):
    task, ctx, answers = setup(missing=True)
    rows = answers[1]['unit_checks']
    if failure == 'absent unit':
        rows.pop()
    elif failure == 'echoed source':
        rows[4].update(assessment='answered', correction=None, witnesses=[dict(line=6, excerpt=rows[4]['source_excerpt'])])
    elif failure == 'bad source':
        rows[4]['source_excerpt'] = 'an invented purpose'
    else:
        rows[4]['correction'] = None
    reply, _ = run(task,ctx,answers)
    assert reply.payload.verdict == 'blocked'


def test_explicit_background_is_skipped_only_with_a_following_assigned_section():
    goal = "Preserve anonymity.\nBackground: plan a conference.\nTask: Report two registration windows."
    units = coverage_requirements(goal, ['Give each window.'], {'requests':[{'content':'Name the cutoff.'}]})
    assert all('plan a conference' not in r['text'] for r in units)
    assert any('Preserve anonymity' in r['text'] for r in units)
    assert any('cutoff' in r['text'] for r in units)
    assert any('plan a conference' in r['text'] for r in coverage_requirements(goal.split('Task:')[0], [], {}))
    protected = goal.replace('Task:', 'Constraints: limit disclosure.\nTask:')
    assert any('limit disclosure' in r['text'] for r in coverage_requirements(protected, [], {}))

TRIAL = CAMPUS.parents[3] / 'course_document_coverage/trial'


def test_actual_omitted_loan_route_has_an_insertion_point_and_single_concrete_edit():
    task, ctx, raw = live_packet(TRIAL / 'loan-missing/reviewer')
    reply, model = run(task, ctx, raw)
    assert reply.payload.verdict == 'changes_requested' and model.calls == 2, reply.payload.summary
    issue, = reply.payload.issues
    assert issue.criterion == task.acceptance[0] and 'Parcel Room' in issue.expected
    assert 'insert after line' in issue.location
    assert {'mid-instrument-handover-source-3','report-event'} <= set(issue.evidence_event_ids)


@pytest.mark.parametrize('case,ids', [('campus-good',['U4','U5']), ('campus-missing',['U2','U4','U5','U6','U8'])])
def test_reinspect_actual_campus_conflicting_decisions_on_original_report(case, ids):
    task, ctx, raw = live_packet(TRIAL / (case + '/reviewer'))
    body = ctx.observations[0].payload['data']['text'].splitlines()
    lines = {'U2':9,'U4':6,'U5':6,'U6':3,'U8':9}
    readings = []
    for uid in ids:
        n = lines[uid]
        reading = dict(unit_id=uid, status='found_in_report', report_witnesses=[dict(line=n, excerpt=body[n-1])],
                       explanation='The authored finding on this line supplies the requested detail.')
        if uid == 'U5' and case == 'campus-missing':
            reading.update(status='absent_from_report', report_witnesses=[], criterion_index=0,
                           explanation='The report names the participants but omits why they convened.')
        readings.append(reading)
    repair = dict(unit_id='U5', criterion_index=0, correction='Add their aim to shape the future of higher education in the AI era.',
                  source_id='C2', source_excerpt='shape the future of higher education in the AI era', insert_after_line=6)
    reply, model = run(task, ctx, [*raw, {'readings':readings}, {'repairs':[repair]}])
    assert model.calls == (3 if case == 'campus-good' else 4), reply.payload.summary
    if case == 'campus-good':
        assert reply.payload.verdict == 'pass', reply.payload.summary
    else:
        assert reply.payload.verdict == 'changes_requested', reply.payload.summary
        issue, = reply.payload.issues
        assert 'AI era' in issue.expected and 'conveners' not in issue.expected

@pytest.mark.parametrize('source_type_status', ['found_in_report', 'uncertain'])
def test_verified_unstructured_omission_cannot_mask_a_genuine_edit(source_type_status):
    packet = TRIAL.parent / 'verified/campus-missing/reviewer'
    task, ctx, raw = live_packet(packet)
    body = ctx.observations[0].payload['data']['text'].splitlines()
    rows = []
    for uid, n in [('U2',9), ('U5',6), ('U7',12), ('U8',9)]:
        reading = dict(unit_id=uid, status='found_in_report',
            report_witnesses=[dict(line=n, excerpt=body[n-1])], explanation='The authored finding supplies the answer.')
        if uid == 'U5':
            reading.update(status='absent_from_report', report_witnesses=[], criterion_index=0,
                explanation='The report identifies the participants but the AI-related purpose is absent.')
        if uid == 'U7':
            reading.update(status=source_type_status,criterion_index=0)
        rows.append(reading)
    reply, model = run(task, ctx, [*raw, {'readings':rows}])
    assert model.calls == 3 and reply.payload.verdict == 'changes_requested', reply.payload.summary
    issue, = reply.payload.issues
    assert 'shape the future of higher education in the AI era' in issue.expected
    assert 'controlled_synthetic' not in issue.expected
