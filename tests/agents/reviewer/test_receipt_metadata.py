"""Verify actual report binding, metadata scope and independent full-report review."""
import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.contracts import AgentContext, TaskInput
from test_quote_review import audit, invoke, main, update_report
from test_report_registry import fixture
from test_v2 import FACT


LIVE = Path(__file__).resolve().parents[3] / 'docs/reports/course_source_metadata/final'
CLOSEOUT = LIVE.parent / 'closeout'


def classified(statement):
    task, ctx, _ = fixture()
    task.acceptance = ['Every material assertion must be supported by its own attached source passage.']
    update_report(task, ctx, FACT + '\nSource:', statement + '\nSource:')
    receipt = ctx.observations[1].payload['data']
    receipt.update(body_kind='complete_local_card', source_origin='local_evidence_card_with_primary_excerpt',
                   provenance='Harbour Council, 2024-04-08, https://harbour.example.org/bulletin',
                   sha256=hashlib.sha256(receipt['text'].encode()).hexdigest())
    return task, ctx


def test_archived_campus_c4_has_receipt_witnesses_and_keeps_independent_document_criteria():
    archive = Path(__file__).resolve().parents[3] / 'docs/reports/course_internal_audit/closeout/campus-fresh/reviewer/step-01'
    packet = json.loads((archive / 'public/input.json').read_bytes())
    task, ctx = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    old = json.loads((archive / 'call-01-result.json').read_bytes())['content']['checks']
    assert [row['assessment'] for row in old if row['fragment_id'].startswith('C4:')] == ['insufficient'] * 2
    # Replay the original checks only for fragments still sent to the model.
    content = {'checks': [row for row in old if not row['fragment_id'].startswith('C4:')]}
    reply, model, _ = invoke(task, ctx, [content, main(task)])
    assert reply.payload.verdict == 'pass'
    first, second = [json.loads(prompt[-1]['content']) for prompt in model.prompts]
    assert not any(row['claim_id'] == 'C4' for row in first['fragment_catalog'])
    identity = [row for row in second['quote_audit']['checks'] if row['claim_id'] == 'C4']
    assert len(identity) == 2 and all(row['quote_excerpt'] is None for row in identity)
    assert all(row['evidence_basis'] == 'receipt_metadata' for row in identity)
    assert second['public_criteria'] == task.acceptance
    assert second['occurrence_context'][-1]['source_metadata']['publisher'] == 'HKUST'
    assert 'source record' in reply.resume_state['citation_checks'][-1]['reason']


def test_verified_publisher_does_not_prove_an_unsupported_quantity():
    task, ctx = classified('Harbour Council reports that the limit is 200 items.')
    negative = audit(task, ctx, insufficient=['C1'])
    negative['checks'][0]['reason'] = 'The passage gives 20 items for standard accounts, not 200.'
    reply, model, _ = invoke(task, ctx, [negative, main(task)])
    first = json.loads(model.prompts[0][-1]['content'])
    verified = first['fragment_catalog'][0]['verified_attribution']
    assert verified['witness'] == 'Harbour Council' and verified['quote_required']
    assert '200 items' in verified['proposition']
    assert reply.payload.verdict == 'changes_requested'
    assert '200 items' in reply.payload.issues[0].expected and 'Harbour Council' not in reply.payload.issues[0].expected


def test_separate_attribution_fragment_only_exempts_the_prefix():
    task, ctx = classified('According to Harbour Council, the limit is 20 items for standard accounts.')
    raw = audit(task, ctx)
    content = {'checks': [row for row in raw['checks'] if row['fragment_id'] == 'C1:F2']}
    reply, model, _ = invoke(task, ctx, [content, main(task)])
    first = json.loads(model.prompts[0][-1]['content'])
    assert [row['fragment_id'] for row in first['fragment_catalog']] == ['C1:F2']
    assert first['pairs'][0]['verified_attribution']['witness'] == 'Harbour Council'
    assert reply.payload.verdict == 'pass'


def test_identity_only_report_still_requires_a_separate_document_judgment():
    task, ctx = classified('The upstream publisher is Harbour Council.')
    reply, model, logs = invoke(task, ctx, [main(task)])
    assert reply.payload.verdict == 'pass' and model.calls == 1
    evidence = next(data for name, data in logs if name == 'quote_entailment_audit')
    assert evidence['model_called'] is False and evidence['checks'][0]['metadata_witness']['field'] == 'publisher'
    assert evidence['checks'][0]['metadata_witness']['witness'] == 'Harbour Council'
    incomplete, _, _ = invoke(task, ctx, [{'issues': None}])
    assert incomplete.payload.verdict == 'blocked'


@pytest.mark.parametrize('label,correction', [
    ('a local evidence card with a primary excerpt from a Valley Council publication', 'Harbour Council'),
    ('a full original publication', 'bounded excerpt'),
])
def test_false_upstream_publisher_or_whole_publication_requires_specific_correction(label, correction):
    task, ctx = classified('The source card is ' + label + '.')
    reply, _, _ = invoke(task, ctx, [audit(task, ctx), main(task)])
    assert reply.payload.verdict == 'changes_requested'
    issue, = reply.payload.issues
    assert correction in issue.expected and 'C1, Statement, line' in issue.location
    assert reply.resume_state['citation_checks'][0]['assessment'] == 'contradicted'


@pytest.mark.parametrize('verbatim,expected', [
    ('The council adopted the plan in April.', 'changes_requested'),
    ('The north gallery offered free admission.', 'pass'),
])
def test_only_curator_wording_cannot_be_promoted_to_publisher_direct_speech(verbatim, expected):
    paraphrase = 'The north gallery offered free admission.'
    statement = f'Harbour Council wrote, “{paraphrase}”'
    task, ctx = classified(statement)
    update_report(task, ctx, '  - Quote: ' + FACT, '  - Quote: ' + paraphrase)
    card = ctx.observations[1].payload['data']
    card['text'] = ("Source metadata: Harbour Council. Publication date 2024-04-08.\n"
                    f"Curator's source context (paraphrased): {paraphrase}\n"
                    f"Verbatim source excerpt: {verbatim}\nUpstream publication: https://harbour.example.org/bulletin")
    card['sha256'] = hashlib.sha256(card['text'].encode()).hexdigest()
    judgment = main(task)
    if expected == 'changes_requested':
        judgment['criteria'][0].update(assessment='contradicted', counterevidence="The words appear in the curator's paraphrase.")
        judgment['issues'] = [dict(criterion_index=0, kind='quote_support', claim_id='C1', report_excerpt=statement,
            reason="These are the curator's words.", expected='Distinguish paraphrase and direct quotation.',
            evidence_quote=None, scope_witness=None)]
    reply, _, _ = invoke(task, ctx, [audit(task, ctx), judgment])
    assert reply.payload.verdict == expected
    if expected == 'changes_requested':
        issue, = reply.payload.issues
        assert 'curator' in issue.expected and 'verbatim' in issue.expected
        assert paraphrase in issue.observed and set(issue.evidence_event_ids) == {'read', 'fetch'}
        task.acceptance.append('Meet the separate report-length requirement.')
        failed, _, _ = invoke(task, ctx, [audit(task, ctx), {'issues': None}])
        assert failed.payload.verdict == 'changes_requested' and 'curator' in failed.payload.issues[0].expected
        assert failed.resume_state['review_checks'][1]['assessment'] == 'insufficient'


@pytest.mark.parametrize('constraint', ['The publisher must appear verbatim in the attached quote.', 'corrupt receipt', 'conflicting publisher'])
def test_explicit_literal_policy_or_unverified_metadata_keeps_full_quote_coverage(constraint):
    task, ctx = classified('According to Harbour Council, the limit is 20 items for standard accounts.')
    if constraint == 'corrupt receipt':
        ctx.observations[1].payload['data']['sha256'] = 'f' * 64
    elif constraint == 'conflicting publisher':
        ctx.observations[1].payload['data']['publisher'] = 'Other Council'
    else:
        task.acceptance.append(constraint)
    raw = audit(task, ctx)
    raw['checks'][0].update(assessment='insufficient', quote_excerpt=None, reason='The quote does not identify Harbour Council.')
    reply, model, _ = invoke(task, ctx, [raw, main(task)])
    first = json.loads(model.prompts[0][-1]['content'])
    assert len(first['fragment_catalog']) == 2
    assert not any('verified_attribution' in row for row in first['fragment_catalog'])
    assert reply.payload.verdict == 'changes_requested'


@pytest.mark.parametrize('case,claim,text', [
    ('publisher', 'C1', 'Fern Library District'), ('fact', 'C1', 'noon'),
    ('whole', 'C2', 'bounded excerpt'), ('quotation', 'C1', 'curator')])
def test_live_accuracy_rubric_preserves_the_actual_model_repairs(case, claim, text):
    step = LIVE / case / 'reviewer'
    packet = json.loads((step/'public/input.json').read_bytes())
    task, ctx = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    saved = [json.loads(p.read_bytes())['content'] for p in sorted(step.glob('call-*-result.json'))]
    reply, _, _ = invoke(task, ctx, saved)
    assert reply.payload.verdict == 'changes_requested'
    assert all(issue.criterion == task.acceptance[0] for issue in reply.payload.issues)
    assert any(claim in issue.location and text in issue.expected for issue in reply.payload.issues)


@pytest.mark.parametrize('criterion', [
    'The spelling of the file name must be accurate.', 'Publisher attributions must be accurate.',
    'Reported facts must be accurate. Quotations are optional.'])
def test_content_gap_does_not_create_an_accuracy_obligation_for_unrelated_fields_or_waivers(criterion):
    step = LIVE / 'fact/reviewer'
    packet = json.loads((step/'public/input.json').read_bytes())
    task, ctx = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    task.acceptance = [criterion]
    saved = [json.loads(p.read_bytes())['content'] for p in sorted(step.glob('call-*-result.json'))]
    reply, _, _ = invoke(task, ctx, saved)
    assert reply.payload.verdict == 'blocked'


def test_actual_campus_omission_objection_must_account_for_the_existing_findings():
    from evo_ma.agents.reviewer.quote_review import _existing_coverage_examples
    from evo_ma.agents.reviewer.report_registry import report_registry
    step = LIVE / 'campus-fresh/reviewer/step-01'
    packet = json.loads((step/'public/input.json').read_bytes())
    task, ctx = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    pairs = report_registry(task, ctx)['pairs']
    report = (LIVE/'campus-fresh/version-1/research.md').read_bytes().decode()
    issue = next(item for item in json.loads((step/'call-02-result.json').read_bytes())['content']['issues']
                 if item['kind'] == 'task_coverage')
    audits = {p['claim_id']: {'assessment': 'supported'} for p in pairs}
    assert _existing_coverage_examples(issue, pairs, audits, [report]) == ['C2']
    # A genuinely absent additional detail still belongs to independent review.
    incomplete = {**issue, 'expected': issue['expected'] + ' Add duration (e.g., the discussion lasted for forty minutes).'}
    assert _existing_coverage_examples(incomplete, pairs, audits, [report]) == []
    audits['C2']['assessment'] = 'insufficient'
    assert _existing_coverage_examples(issue, pairs, audits, [report]) == []


def live_packet(step):
    packet = json.loads((step/'public/input.json').read_bytes())
    return (TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context']),
            [json.loads(p.read_bytes())['content'] for p in sorted(step.glob('call-*-result.json'))])


@pytest.mark.parametrize('case', ['campus-bytes/step', 'campus-fresh/reviewer/step-01'])
def test_archived_blanket_omission_needs_one_grounded_outstanding_requirement(case):
    task, ctx, saved = live_packet(CLOSEOUT / case)
    reply, model, _ = invoke(task, ctx, saved)
    assert reply.payload.verdict == 'blocked' and model.calls == 2
    assert not any('organizers' in issue.expected or 'Add the required reporting brief content' in issue.expected
                   for issue in reply.payload.issues)
    assert 'Reinspect the outstanding task requirement' in reply.resume_state['review_checks'][0]['counterevidence']
    index = json.loads(model.prompts[1][-1]['content'])['coverage_index']
    assert index['C1'] == index['C2'] == 'assigned_source'
    if 'campus-fresh' in case:
        assert index['C3'] == 'instructions'


@pytest.mark.parametrize('evidence,expected', [
    ('Publication date 2026-10-04.', 'changes_requested'),
    ('The east hall reading session begins at noon.', 'blocked'),
    ('Publication date 2031-03-01.', 'blocked'),
])
def test_genuinely_missing_fact_with_new_current_source_passage_can_be_requested(evidence, expected):
    from evo_ma.agents.reviewer.report_registry import report_registry
    task, ctx, saved = live_packet(CLOSEOUT / 'good/reviewer')
    task.acceptance.append('Include the publication date of the east source.')
    first = report_registry(task, ctx)['pairs'][0]
    judgment = main(task)
    judgment['criteria'][1].update(assessment='contradicted', counterevidence='East session date is missing from the findings.')
    judgment['issues'] = [dict(kind='task_coverage', claim_id=None, criterion_index=1,
        report_excerpt=first['statement'], reason='The report gives a session time but omits the source publication date.',
        expected='Add the publication date for the east source.', evidence_quote=None, scope_witness=None,
        coverage_gap=dict(nearest_claim_id=first['claim_id'], required_words='publication date of the east source',
                          remaining_gap='Give the publication date for the east source, 2026-10-04.',
                          basis='source_detail', source_claim_id=first['claim_id'], source_excerpt=evidence))]
    reply, _, _ = invoke(task, ctx, [saved[0], judgment])
    assert reply.payload.verdict == expected
    if expected == 'changes_requested':
        assert len(reply.payload.issues) == 1 and '2026-10-04' in reply.payload.issues[0].expected
        assert reply.resume_state['review_checks'][0]['assessment'] == 'supported'
