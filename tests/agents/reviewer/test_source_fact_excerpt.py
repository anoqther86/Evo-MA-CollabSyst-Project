"""Bind whole-report source objections without inventing a numbered claim."""
import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.agents.evidence import FetchedSource
from evo_ma.agents.reviewer.quote_review import _excerpt_source_fact_events
from evo_ma.agents.reviewer.quote_review import _bound_pairs
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, TaskInput
from test_quote_review import audit, invoke, issue, main, update_report
from test_report_registry import fixture
from test_v2 import FACT, URL, observation


EXCERPT = 'The source does not explain the empty-batch case.'
PASSAGE = 'An empty batch is already complete.'


def test_nonclaim_source_fact_becomes_actionable_with_real_receipts():
    bound, ctx, _ = fixture(two=True)
    update_report(bound, ctx, '## Evidence', EXCERPT + '\n\n## Evidence')
    ctx.observations[1].payload['data']['text'] += ' ' + PASSAGE
    judgment = main(bound)
    judgment['criteria'][0]['assessment'] = 'contradicted'
    finding = issue(kind='source_fact', report_excerpt=EXCERPT)
    finding.update(evidence_quote=PASSAGE,
        reason='The current source explicitly covers this case.',
        expected='Replace the incorrect source-absence statement with the documented empty-batch condition.')
    judgment['issues'] = [finding]
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2 and reply.payload.verdict == 'changes_requested'
    public = reply.payload.issues[0]
    assert EXCERPT in public.observed and PASSAGE in public.observed
    assert set(public.evidence_event_ids) == {'read', 'fetch'}
    assert 'C1' not in public.location
    assert all(row['assessment'] == 'supported' for row in reply.resume_state['citation_checks'])


def ingredients():
    report = 'Report\n' + EXCERPT
    digest = hashlib.sha256(report.encode()).hexdigest()
    source = FetchedSource('https://docs.example.org/one', frozenset({'https://docs.example.org/one'}),
        PASSAGE, frozenset({'fetch-one'}), False, 'request-one')
    pairs = [{'claim_id': 'C1', 'report_sha256': digest, 'read_event_ids': ['read-own']},
             {'claim_id': 'C2', 'report_sha256': digest, 'read_event_ids': ['read-own']}]
    finding = {'report_excerpt': EXCERPT, 'evidence_quote': PASSAGE}
    return finding, pairs, {'C1': source, 'C2': source}, [report]


def test_duplicate_pairs_using_one_source_do_not_create_ambiguity():
    assert _excerpt_source_fact_events(*ingredients()) == ['fetch-one', 'read-own']


@pytest.mark.parametrize('fault', ['absent_excerpt', 'absent_quote', 'missing_passage',
    'multiple_reports', 'wrong_report_sha', 'distinct_sources', 'independent_fetch'])
def test_unbound_or_ambiguous_nonclaim_source_fact_stays_unresolved(fault):
    finding, pairs, bindings, reports = ingredients()
    if fault == 'absent_excerpt': finding['report_excerpt'] = 'An invented report statement.'
    elif fault == 'absent_quote': finding['evidence_quote'] = None
    elif fault == 'missing_passage': finding['evidence_quote'] = 'A nonexistent source passage.'
    elif fault == 'multiple_reports': reports.append(reports[0] + '\nDifferent artifact.')
    elif fault == 'wrong_report_sha': pairs = [{**pair, 'report_sha256': '0' * 64} for pair in pairs]
    else:
        url = 'https://docs.example.org/two' if fault == 'distinct_sources' else bindings['C1'].url
        bindings['C2'] = FetchedSource(url, frozenset({url}), PASSAGE,
            frozenset({'fetch-two'}), False, 'request-two')
    with pytest.raises(ValueError):
        _excerpt_source_fact_events(finding, pairs, bindings, reports)


def test_passage_in_another_reports_source_cannot_fill_missing_own_evidence():
    finding, pairs, bindings, reports = ingredients()
    other_report = 'Unrelated report.'
    pairs.append({'claim_id': 'C3', 'report_sha256': hashlib.sha256(other_report.encode()).hexdigest(),
                  'read_event_ids': ['read-other']})
    source = bindings['C1']
    bindings['C3'] = source
    unrelated = FetchedSource(source.url, source.urls, 'No relevant passage here.',
        frozenset({'fetch-unrelated'}), False, 'request-unrelated')
    bindings['C1'] = bindings['C2'] = unrelated
    with pytest.raises(ValueError):
        _excerpt_source_fact_events(finding, pairs, bindings, [*reports, other_report])


def test_unrelated_report_events_are_not_attached_to_valid_objection():
    finding, pairs, bindings, reports = ingredients()
    other_report = 'Unrelated report.'
    pairs.append({'claim_id': 'C3', 'report_sha256': hashlib.sha256(other_report.encode()).hexdigest(),
                  'read_event_ids': ['read-other']})
    bindings['C3'] = FetchedSource('https://docs.example.org/other', frozenset({'https://docs.example.org/other'}),
        PASSAGE, frozenset({'fetch-other'}), False, 'request-other')
    assert _excerpt_source_fact_events(finding, pairs, bindings, [*reports, other_report]) == ['fetch-one', 'read-own']


@pytest.mark.parametrize('own_source_has_passage', [False, True])
def test_canonical_entry_condition_cannot_borrow_another_cited_sources_passage(own_source_has_passage):
    bound, ctx, _ = fixture(two=True)
    other_url, other_statement = 'https://docs.example.org/voltage', 'The documented voltage is 12 volts.'
    old = ctx.observations[0].payload['data']['text']
    text = old.replace(other_statement + '\nSource: ' + URL, other_statement + '\nSource: ' + other_url)
    text = text.replace('**C2** (line 6) → S1', '**C2** (line 6) → S2')
    text = text.replace('  - Conditions: documented scope', '  - Conditions: ' + EXCERPT, 1)
    text += f'\n- S2: <{other_url}>; event: `forged-print-event`; origin: `snapshot`\n'
    update_report(bound, ctx, old, text)
    ctx.observations[1].payload['data']['text'] = FACT + (' ' + PASSAGE if own_source_has_passage else '')
    ctx.observations.append(type(ctx.observations[1]).model_validate(observation('fetch-other', {
        'tool_name': 'search.fetch', 'url': other_url, 'status': 'fetched', 'text': other_statement + ' ' + PASSAGE})))
    judgment = main(bound)
    judgment['criteria'][0]['assessment'] = 'contradicted'
    finding = issue(kind='source_fact', report_excerpt='Conditions: ' + EXCERPT)
    finding['evidence_quote'] = PASSAGE
    judgment['issues'] = [finding]
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2
    if own_source_has_passage:
        assert reply.payload.verdict == 'changes_requested'
        assert set(reply.payload.issues[0].evidence_event_ids) == {'read', 'fetch'}
    else:
        assert reply.payload.verdict == 'blocked'
        assert all(row.severity == 'blocking' and not row.evidence_event_ids for row in reply.payload.issues)


@pytest.mark.parametrize('explicit_url', [None, 'https://docs.example.org/two', 'https://docs.example.org/two/other'])
def test_report_wide_text_does_not_choose_among_sources_by_passage_match(explicit_url):
    finding, pairs, bindings, reports = ingredients()
    first = bindings['C1']
    bindings['C1'] = FetchedSource(first.url, first.urls, 'No such condition.', first.evidence_event_ids, False, first.request_id)
    second_url = 'https://docs.example.org/two'
    bindings['C2'] = FetchedSource(second_url, frozenset({second_url}), PASSAGE, frozenset({'fetch-two'}), False, 'request-two')
    if explicit_url:
        finding['report_excerpt'] += ' Source: ' + explicit_url
        reports = ['Report\n' + finding['report_excerpt']]
        digest = hashlib.sha256(reports[0].encode()).hexdigest()
        pairs = [{**pair, 'report_sha256': digest} for pair in pairs]
    if explicit_url == second_url:
        assert _excerpt_source_fact_events(finding, pairs, bindings, reports) == ['fetch-two', 'read-own']
    else:
        with pytest.raises(ValueError):
            _excerpt_source_fact_events(finding, pairs, bindings, reports)


def test_actual_archived_js_objection_keeps_its_original_evidence_binding():
    # This revalidates recorded provenance, not a fresh semantic model judgment.
    root = Path(__file__).resolve().parents[3] / 'docs/reports/role_b_v44_js_loop_20261120/results/review-initial'
    packet = json.loads((root / 'public/input.json').read_text())
    actual = json.loads((root / 'call-02-result.json').read_text())['result']['content']
    task, context = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    registry = report_registry(task, context)
    assert registry['status'] == 'ready'
    _, bindings, _ = _bound_pairs(registry, context, TemporalPolicy(packet['as_of']))
    reports = [row.payload['data']['text'] for row in context.observations
               if row.payload.get('data', {}).get('tool_name') == 'files.read']
    finding = actual['issues'][0]
    assert finding['claim_id'] is None and finding['kind'] == 'source_fact'
    assert _excerpt_source_fact_events(finding, registry['pairs'], bindings, reports) == [
        'fetch-event-1', 'review-initial-read-v1-event']
