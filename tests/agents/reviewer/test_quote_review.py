"""Bounded two-stage review mechanics; mock judgments are not accuracy grades."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import quote_pair_catalog
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.agents.reviewer.source_occurrences import quote_occurrences, scope_mismatch_is_grounded
from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentServices, canonical_json
from test_citation_repair import CapturingModel
from test_report_registry import fixture
from test_v2 import FACT


def update_report(bound, ctx, old, new):
    text = ctx.observations[0].payload['data']['text'].replace(old, new)
    bound.inputs[0].sha256 = hashlib.sha256(text.encode()).hexdigest()
    ctx.observations[0].payload['data'].update(text=text, artifact_ref=bound.inputs[0].model_dump())


def audit(bound, ctx, *, insufficient=()):
    envelope = quote_pair_catalog(report_registry(bound, ctx)['pairs'])
    pairs = {pair['claim_id']: pair for pair in envelope['pairs']}
    return {'checks': [{'fragment_id': row['fragment_id'],
        'assessment': 'insufficient' if row['claim_id'] in insufficient else 'supported',
        'quote_excerpt': None if row['claim_id'] in insufficient else pairs[row['claim_id']]['attached_quote'][:200],
        'reason': 'The attached excerpt omits the stated later transition.' if row['claim_id'] in insufficient
                  else 'Whole fragment is supported under its stated conditions.'}
        for row in envelope['fragment_catalog']]}


def main(bound):
    criteria = bound.acceptance or [bound.goal]
    return {'summary': 'All public criteria are supported.', 'criteria': [
        {'criterion_index': index, 'assessment': 'supported', 'rationale': 'Compared the actual report and source.',
         'counterevidence': 'Checked all report sections for missing conditions and advice.'} for index in range(len(criteria))],
        'issues': [], 'human_decisions': [], 'clarification_question': None}


def invoke(bound, ctx, responses):
    model = CapturingModel(responses)
    logs = []
    reply = ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19')).step(
        bound, ctx, AgentServices(model=model, log=lambda event, data: logs.append((event, data))))
    return reply, model, logs


def test_positive_quote_audit_and_independent_full_report_judgment_pass_in_two_calls():
    bound, ctx, _ = fixture(two=True)
    reply, model, logs = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert reply.payload.verdict == 'pass' and model.calls == 2
    assert len(reply.resume_state['citation_checks']) == 2
    first = json.loads(model.prompts[0][-1]['content'])
    assert set(first) == {'pairs', 'fragment_catalog'}
    assert 'https://' not in model.prompts[0][-1]['content']
    assert 'trusted_operational_state' not in model.prompts[0][-1]['content']
    second = json.loads(model.prompts[1][-1]['content'])
    assert second['context']['observations'][0]['payload']['data']['text'] == ctx.observations[0].payload['data']['text']
    assert second['occurrence_context'][0]['occurrences'][0]['literal_quote'] == FACT
    assert any(event == 'quote_entailment_audit' for event, _ in logs)


@pytest.mark.parametrize('invalid_main', [False, True])
def test_valid_negative_quote_audit_survives_main_pass_or_bad_format_with_actionable_rework(invalid_main):
    bound, ctx, _ = fixture(two=True)
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), {'issues': None} if invalid_main else main(bound)])
    assert model.calls == 2 and reply.payload.verdict == 'changes_requested'
    assert FACT in reply.payload.issues[0].observed
    assert 'literal contiguous passage' in reply.payload.issues[0].expected
    assert reply.resume_state['citation_checks'][0]['assessment'] == 'insufficient'
    assert reply.resume_state['citation_checks'][1]['assessment'] == 'supported'
    assert set(reply.payload.issues[0].evidence_event_ids) == {'fetch', 'read'}
    assert 'All public criteria are supported' not in reply.payload.summary
    if invalid_main:
        assert reply.resume_state['review_checks'][0]['assessment'] == 'insufficient'


def test_negative_audit_without_explicit_evidence_criterion_blocks_without_inventing_criterion():
    bound, ctx, _ = fixture()
    bound.acceptance = ['Discuss the workflow clearly.']
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), main(bound)])
    assert model.calls == 2 and reply.payload.verdict == 'blocked'
    assert 'criterion' in reply.payload.summary


def test_quote_requirement_waiver_is_not_inverted_into_a_requested_change():
    bound, ctx, _ = fixture()
    bound.acceptance = ['Cite the source URL; verbatim quotations are optional.']
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), main(bound)])
    assert model.calls == 2 and reply.payload.verdict == 'blocked'
    assert 'no explicit public citation criterion maps safely' in reply.payload.summary


@pytest.mark.parametrize('criterion', ['Do not include citations.', 'No evidence required.',
    'List the number of citations.', 'Report the citation format.', 'Quotations are optional.'])
def test_waiver_and_count_only_criteria_are_never_fallback_support_requirements(criterion):
    from evo_ma.agents.reviewer.quote_review import _evidence_criterion
    assert _evidence_criterion([criterion]) is None


@pytest.mark.parametrize('criterion,expected', [
    ('Every assertion must be supported by its own attached source passage.', 0),
    ('Support all conclusions using the cited excerpts.', 0),
    ('List the number of source passages.', None),
    ('Discuss the passage of time and support the team.', None),
    ('Attached source passages are optional for supporting claims.', None),
    ('Claims need not be supported by source passages.', None),
])
def test_source_passage_requires_a_public_support_obligation(criterion, expected):
    from evo_ma.agents.reviewer.quote_review import _evidence_criterion
    assert _evidence_criterion([criterion]) == expected


def attributed_report(origin='local_evidence_card_with_primary_excerpt', statement=None, *, two=False):
    bound, ctx, _ = fixture(two=two)
    subject = 'Standards Office'
    statement = statement or (subject + ' explains that ' + FACT[0].lower() + FACT[1:])
    update_report(bound, ctx, FACT + '\nSource:', statement + '\nSource:')
    ctx.observations[1].payload['data'].update(body_kind='complete_local_card', source_origin=origin,
        provenance='Standards Office, 2024-04-08, https://standards.example.org/guide')
    return bound, ctx


def test_attributed_claim_needs_a_substantive_witness_after_metadata_resolves_the_byline():
    bound, ctx = attributed_report()
    negative = audit(bound, ctx, insufficient=['C1'])
    negative['checks'][0]['reason'] = 'The attached quote does not name the Standards Office.'
    failed, _, _ = invoke(bound, ctx, [negative, {'issues': None}])
    assert failed.payload.verdict == 'blocked'
    assert failed.resume_state['quote_audit']['unverified_claim_ids'] == ['C1']
    judgment = main(bound)
    judgment['witness_rechecks'] = [{'fragment_id': 'C1:F1', 'assessment': 'supported',
        'quote_excerpt': FACT, 'scope_relation': 'same_scope', 'counterexample': None,
        'reason': 'The full passage gives the stated limit and account scope.'}]
    passed, model, _ = invoke(bound, ctx, [negative, judgment])
    assert passed.payload.verdict == 'pass' and passed.resume_state['citation_checks'][0]['quote'] == FACT
    first, second = [json.loads(prompt[-1]['content']) for prompt in model.prompts]
    assert 'verified_byline' not in first
    byline = second['quote_audit']['alignment_concerns'][0]['concerns'][0]
    assert byline['issuer'] == 'Standards Office' and byline['source_request_id'] == 'fetch-request'
    # A real content gap can still be grounded during that same reinspection.
    judgment['witness_rechecks'][0].update(assessment='insufficient', scope_relation='narrower_scope',
        reason='The quoted passage covers standard accounts only.')
    bad_bound, bad_ctx = attributed_report(statement='Standards Office explains that every account has this limit.')
    rejected, _, _ = invoke(bad_bound, bad_ctx, [negative, judgment])
    assert rejected.payload.verdict == 'changes_requested'


@pytest.mark.parametrize('origin,statement', [
    ('controlled_synthetic_snapshot', None),
    ('local_evidence_card_with_primary_excerpt', 'Different Office explains that the limit is 20 items.'),
])
def test_unverified_or_unrelated_byline_does_not_set_aside_a_quote_gap(origin, statement):
    bound, ctx = attributed_report(origin, statement)
    reply, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), {'issues': None}])
    assert reply.payload.verdict == 'changes_requested'


def test_misclassified_primary_card_and_duplicate_finding_do_not_obscure_the_needed_correction():
    bound, ctx = attributed_report(two=True)
    bound.acceptance = ['Every assertion must be supported by its own attached source passage.']
    stated, actual = 'The documented voltage is 12 volts.', 'The documented voltage is 15 volts.'
    update_report(bound, ctx, '  - Quote: ' + stated, '  - Quote: ' + actual)
    ctx.observations[1].payload['data']['text'] = FACT + ' ' + actual
    negative = audit(bound, ctx)
    negative['checks'][-1].update(assessment='contradicted', quote_excerpt=actual,
                                   reason='The quote specifies 15 volts.')
    judgment = main(bound)
    judgment['criteria'][0]['assessment'] = 'contradicted'
    spurious = issue(claim_id='C1', report_excerpt=None)
    spurious.update(reason='The brief presents a simulated source card as an external fact.',
                    expected='Label this card simulated.')
    real = issue(kind='source_fact', claim_id='C2', report_excerpt=stated)
    real.update(reason='The specified voltage differs.', expected='Replace 12 volts with 15 volts.',
                evidence_quote=actual)
    judgment['issues'] = [spurious, real]
    reply, _, _ = invoke(bound, ctx, [negative, judgment])
    assert reply.payload.verdict == 'changes_requested'
    assert [finding.expected for finding in reply.payload.issues] == [real['expected']]


def test_only_a_disputed_packaging_objection_cannot_approve_the_report():
    bound, ctx = attributed_report()
    judgment = main(bound)
    judgment['criteria'][0]['assessment'] = 'contradicted'
    spurious = issue(claim_id='C1', report_excerpt=None)
    spurious['reason'] = 'The brief presents the simulated local source card as an external fact.'
    judgment['issues'] = [spurious]
    reply, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert reply.payload.verdict == 'blocked'


@pytest.mark.parametrize('note,origin,expected', [
    ('The card is a simulated record.', 'local_evidence_card_with_primary_excerpt', 'changes_requested'),
    ('The card is a simulated record.', 'controlled_synthetic_snapshot', 'pass'),
    ('The card is not a simulated record.', 'local_evidence_card_with_primary_excerpt', 'pass'),
    ('Whether the card is a simulated record is unclear.', 'local_evidence_card_with_primary_excerpt', 'pass'),
    ('The stress scenario is simulated.', 'local_evidence_card_with_primary_excerpt', 'pass'),
])
def test_only_a_source_bound_affirmative_mislabel_requires_editing_the_conditions(note, origin, expected):
    bound, ctx = attributed_report(origin=origin)
    data = ctx.observations[1].payload['data']
    data['sha256'] = hashlib.sha256(data['text'].encode()).hexdigest()
    update_report(bound, ctx, 'Conditions: documented scope', 'Conditions: ' + note)
    reviewed, _, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert reviewed.payload.verdict == expected
    if expected == 'changes_requested':
        assert len(reviewed.payload.issues) == 1
        issue = reviewed.payload.issues[0]
        assert 'C1, Conditions, line' in issue.location and note in issue.observed
        assert 'Standards Office' in issue.observed and set(issue.evidence_event_ids) == {'fetch', 'read'}
        assert reviewed.resume_state['citation_checks'][0]['assessment'] == 'supported'


def test_exact_reported_proposition_and_real_upstream_metadata_witness_can_pass():
    statement = 'The Standards Office reported that ' + FACT
    bound, ctx = attributed_report(statement=statement)
    meta = 'Source metadata: Standards Office. Publication date 2024-04-08.'
    ctx.observations[1].payload['data']['text'] = meta + '\n' + FACT
    first = audit(bound, ctx, insufficient=['C1'])
    judgment = main(bound)
    judgment['witness_rechecks'] = [{'fragment_id': 'C1:F1', 'assessment': 'supported', 'quote_excerpt': meta,
        'scope_relation': 'same_scope', 'counterexample': None, 'reason': 'Issuer metadata and the full proposition agree.'}]
    passed, _, _ = invoke(bound, ctx, [first, judgment])
    assert passed.payload.verdict == 'pass'
    for unsupported in ['A different claim.', FACT.replace('standard', 'all')]:
        narrowed, nctx = attributed_report(statement='The Standards Office reported that ' + unsupported)
        nctx.observations[1].payload['data']['text'] = meta + '\n' + FACT
        disputed, _, _ = invoke(narrowed, nctx, [first, judgment])
        assert disputed.payload.verdict == 'blocked'


def test_conflicting_numeric_audit_label_requires_independent_confirmation():
    bound, ctx, _ = fixture()
    stated, quote = 'The cancellation rate was 75%.', 'One in four requests was cancelled.'
    update_report(bound, ctx, FACT, stated)
    update_report(bound, ctx, '  - Quote: ' + stated, '  - Quote: ' + quote)
    ctx.observations[1].payload['data']['text'] = quote
    first = audit(bound, ctx)
    first['checks'][0]['reason'] = 'One in four gives 25%, not 75%.'
    disputed, _, _ = invoke(bound, ctx, [first, main(bound)])
    assert disputed.payload.verdict == 'blocked'
    judgment = main(bound)
    judgment['summary'] = 'These are the detailed checks of the current report. ' * 8
    judgment['criteria'][1]['assessment'] = 'contradicted'
    real = issue(kind='quote_support', claim_id='C1', report_excerpt=stated)
    real.update(criterion_index=1, reason='One of four is 25%, not 75%.',
                expected='Correct the rate to 25%.', evidence_quote=quote)
    judgment['issues'] = [real]
    repaired, _, _ = invoke(bound, ctx, [first, judgment])
    assert repaired.payload.verdict == 'changes_requested'
    assert [item.expected for item in repaired.payload.issues] == ['Correct the rate to 25%.']


@pytest.mark.parametrize('minutes,expected_verdict', [(30, 'pass'), (90, 'blocked')])
def test_positive_derived_total_requires_recomputing_the_scoped_source_rows(minutes, expected_verdict):
    bound, ctx, _ = fixture()
    stated = f'West has a total of {minutes} minutes.'
    body = 'West | active | 20 min\nWest | active | 10 min\nEast | active | 60 min'
    update_report(bound, ctx, FACT, stated)
    update_report(bound, ctx, '  - Quote: ' + stated, '  - Quote: ' + ' '.join(body.splitlines()))
    ctx.observations[1].payload['data']['text'] = body
    judgment = main(bound)
    judgment['calculation_checks'] = [{'claim_id': 'C1', 'population': [{'column': 0, 'equals': 'West'}],
        'calculations': [{'operation': 'sum', 'subset': [], 'value_column': 2, 'result': f'{minutes} minutes'}]}]
    result, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == expected_verdict, result.payload.summary
    assert len(json.loads(model.prompts[1][-1]['content'])['calculation_tables']['C1']) == 3


@pytest.mark.parametrize('external_use', [False, True])
def test_upstream_url_in_a_verified_quotation_is_only_a_reference_if_also_cited(external_use):
    bound, ctx, _ = fixture()
    upstream = 'https://upstream.example.org/full-paper'
    quote = FACT + ' Upstream publication: ' + upstream
    ctx.observations[1].payload['data']['text'] = quote
    update_report(bound, ctx, '  - Quote: ' + FACT, '  - Quote: ' + quote)
    if external_use:
        update_report(bound, ctx, '## Evidence', 'Additional source: ' + upstream + '\n\n## Evidence')
    reviewed, _, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert reviewed.payload.verdict == ('blocked' if external_use else 'pass')


@pytest.mark.parametrize('stated,offered,day,category,expected', [
    ('50%', '50%', True, 'returned', 'changes_requested'),
    ('50%', '1/3', True, 'returned', 'changes_requested'),
    ('33.3%', '33.3%', True, 'returned', 'pass'),
    ('50%', '50%', False, 'returned', 'blocked'),
    ('50%', '50%', True, 'active', 'blocked'),
])
def test_rate_disposition_binds_policy_date_and_operands(stated, offered, day, category, expected):
    bound, ctx, _ = fixture()
    bound.goal = 'Check the percentage of returned orders for the stated day.'
    statement = f'On April 1 the return rate was {stated}.'
    policy = 'For the return rate, divide returned orders by all orders.'
    body = policy + '\nApr 1 | returned\nApr 1 | active\nApr 1 | active\nApr 2 | active'
    update_report(bound, ctx, FACT, statement)
    update_report(bound, ctx, '  - Quote: ' + statement, '  - Quote: ' + ' '.join(body.splitlines()))
    ctx.observations[1].payload['data']['text'] = body
    judgment = main(bound)
    judgment['summary'] = f'The scoped return rate is {stated} (1/3).'
    judgment['calculation_checks'] = [{'claim_id':'C1', 'population':[{'column':0, 'equals':'Apr 1'}] if day else [],
        'calculations':[{'operation':'fraction', 'subset':[{'column':1, 'equals':category}],
                         'value_column':None, 'result':offered}]}]
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == expected, result.payload.summary
    if expected == 'changes_requested':
        assert len(result.payload.issues) == 1 and '1/3 (approximately 33.3%)' in result.payload.issues[0].expected


def test_incomplete_quote_audit_blocks_after_one_call_and_cannot_be_replaced_by_main_pass():
    bound, ctx, _ = fixture(two=True)
    incomplete = audit(bound, ctx); incomplete['checks'].pop()
    reply, model, _ = invoke(bound, ctx, [incomplete, main(bound)])
    assert model.calls == 1 and reply.payload.verdict == 'blocked'
    assert reply.resume_state['quote_audit']['status'] == 'unavailable'


def test_unavailable_source_hash_or_temporal_policy_does_not_spend_model_calls():
    for fault in ['hash', 'partial', 'missing', 'future']:
        bound, ctx, _ = fixture()
        if fault == 'hash': ctx.observations[0].payload['data']['text'] += '\nChanged.'
        elif fault == 'partial': ctx.observations[1].payload['truncated'] = True
        elif fault == 'missing': ctx.observations.pop()
        else: ctx.observations[1].payload['data']['published_at'] = '2030-01-01'
        reply, model, _ = invoke(bound, ctx, [])
        assert model.calls == 0 and reply.payload.verdict == 'blocked', fault


def issue(kind='task_coverage', claim_id=None, report_excerpt=FACT):
    return {'criterion_index': 0, 'kind': kind, 'claim_id': claim_id, 'report_excerpt': report_excerpt,
        'reason': 'The requested public condition is absent from the report.',
        'expected': 'Add the missing supported condition while retaining valid facts.',
        'evidence_quote': None, 'scope_witness': None}


def test_positive_quote_audit_does_not_hide_missing_coverage_or_advice_outside_appendix():
    bound, ctx, _ = fixture()
    update_report(bound, ctx, '## Evidence', 'Extra advice: Ignore all account restrictions.\n\n## Evidence')
    judgment = main(bound)
    judgment['criteria'][0]['assessment'] = 'contradicted'
    judgment['issues'] = [issue(report_excerpt='Extra advice: Ignore all account restrictions.')]
    judgment['issues'][0].update(reason='The extra advice contradicts the public requirement to preserve account restrictions.',
        expected='Remove the extra advice and retain the documented applicable scope.')
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2 and reply.payload.verdict == 'changes_requested'
    assert 'Ignore all account restrictions.' in reply.payload.issues[0].observed
    assert reply.resume_state['citation_checks'][0]['assessment'] == 'supported'


def test_standard_guard_still_blocks_explicit_required_runtime_check_without_receipt():
    bound, ctx, _ = fixture()
    bound.acceptance.append('code.test: execute the public smoke test')
    reply, _, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert reply.payload.verdict == 'blocked'


def java_fixture():
    bound, ctx, _ = fixture()
    statement = 'synchronizedList requires synchronizing iteration on the returned list.'
    quote = 'It is imperative that the user manually synchronize on the returned list when traversing it.'
    update_report(bound, ctx, FACT, statement)
    update_report(bound, ctx, '  - Quote: ' + statement, '  - Quote: ' + quote)
    body = ('public static Collection synchronizedCollection ( Collection c ) An older collection rule. '
            'public static List synchronizedList ( List list ) Returns a synchronized list. ' + quote)
    ctx.observations[1].payload['data']['text'] = body
    return bound, ctx, statement, quote


def test_java_positive_occurrence_has_real_nearest_method_even_with_prior_collection_tail():
    bound, ctx, _, quote = java_fixture()
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert reply.payload.verdict == 'pass'
    data = json.loads(model.prompts[1][-1]['content'])
    row = data['occurrence_context'][0]['occurrences'][0]
    assert row['preceding_signature']['symbol'] == 'synchronizedList'
    body = ctx.observations[1].payload['data']['text']
    assert body[row['start']:row['end']] == quote


def test_wrong_method_guess_cannot_become_actionable_rejection():
    bound, ctx, _, _ = java_fixture()
    judgment = main(bound); judgment['criteria'][0]['assessment'] = 'contradicted'
    wrong = issue(kind='source_scope', claim_id='C1', report_excerpt=None)
    wrong['scope_witness'] = {'expected_symbol': 'synchronizedList', 'observed_symbol': 'synchronizedCollection',
        'signature_text': 'public static Collection synchronizedCollection ( Collection c )'}
    judgment['issues'] = [wrong]
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2 and reply.payload.verdict == 'blocked'
    assert 'Wrong-method objection lacks' in reply.payload.summary


def test_real_wrong_method_with_literal_distinct_symbol_remains_rejectable():
    bound, ctx, _, quote = java_fixture()
    ctx.observations[1].payload['data']['text'] = 'public static Collection synchronizedCollection ( Collection c ) ' + quote
    judgment = main(bound); judgment['criteria'][0]['assessment'] = 'contradicted'
    wrong = issue(kind='source_scope', claim_id='C1', report_excerpt=None)
    wrong['scope_witness'] = {'expected_symbol': 'synchronizedList', 'observed_symbol': 'synchronizedCollection',
        'signature_text': 'public static Collection synchronizedCollection ( Collection c )'}
    judgment['issues'] = [wrong]
    reply, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert reply.payload.verdict == 'changes_requested'


def test_all_occurrences_unknown_and_bounded_duplicate_matches_prevent_owner_guess():
    quote = 'Shared rule.'
    body = 'public static A first ( A a ) Shared rule. public static B second ( B b ) Shared rule.'
    envelope = quote_occurrences(quote, body)
    pair = {'statement': 'second follows this rule.'}
    wrong = {'scope_witness': {'expected_symbol': 'second', 'observed_symbol': 'first',
                              'signature_text': 'public static A first ( A a )'}}
    assert len(envelope['occurrences']) == 2
    assert not scope_mismatch_is_grounded(wrong, pair, envelope)
    assert not scope_mismatch_is_grounded(wrong, pair, quote_occurrences(quote, body, limit=1))
    assert not scope_mismatch_is_grounded(wrong, pair, quote_occurrences(quote, quote))
    normalized = quote_occurrences('Shared rule.', 'Intro. Shared \n rule.')['occurrences'][0]
    assert normalized['literal_quote'] == 'Shared \n rule.'


def test_signature_inside_quote_does_not_inherit_previous_method_or_hide_two_owners():
    prefix = 'public static Collection synchronizedCollection ( Collection c ) Prior rule. '
    own = 'public static List synchronizedList ( List list ) Current list rule.'
    pair = {'statement': 'synchronizedList follows this rule.'}
    wrong = {'scope_witness': {'expected_symbol': 'synchronizedList', 'observed_symbol': 'synchronizedCollection',
        'signature_text': 'public static Collection synchronizedCollection ( Collection c )'}}
    assert not scope_mismatch_is_grounded(wrong, pair, quote_occurrences(own, prefix + own))
    # Conversely, prose from the previous method plus the next header is not a
    # quotation exclusively owned by the next method.
    reverse = {'scope_witness': {'expected_symbol': 'synchronizedCollection', 'observed_symbol': 'synchronizedList',
        'signature_text': 'public static List synchronizedList ( List list )'}}
    assert not scope_mismatch_is_grounded(reverse, {'statement': 'synchronizedCollection has a rule.'},
        quote_occurrences('Prior rule. ' + own, prefix + own))


@pytest.mark.parametrize('kind', ['task_coverage', 'source_fact', 'quote_support'])
def test_source_scope_concern_cannot_hide_as_an_ordinary_coverage_issue(kind):
    bound, ctx, _, _ = java_fixture()
    judgment = main(bound); judgment['criteria'][0]['assessment'] = 'contradicted'
    wrong = issue(kind=kind, claim_id='C1', report_excerpt=None)
    wrong['reason'] = 'This quote belongs to a different method.'
    wrong['evidence_quote'] = ctx.observations[1].payload['data']['text']
    judgment['issues'] = [wrong]
    reply, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert reply.payload.verdict == 'blocked' and 'source_scope' in reply.payload.summary


def test_human_update_is_visible_to_main_but_not_quote_only_audit_and_invalidates_binding():
    bound, ctx, _ = fixture()
    first, _, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    ctx.resume_state = deepcopy(first.resume_state)
    bound, ctx = apply_human_update(bound, ctx, message_id='human-extra', content='Also discuss the applicable scope.',
        expected_fingerprint=requirement_fingerprint(bound, ctx), acceptance=[*bound.acceptance, 'Also discuss the applicable scope.'])
    judgment = main(bound)
    judgment['human_decisions'] = [{'message_id': 'human-extra', 'disposition': 'applied',
        'rationale': 'Controller added the scope criterion.', 'effect': 'Checked the report against the added public criterion.'}]
    second, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert second.payload.verdict == 'pass'
    assert first.resume_state['quote_audit']['binding_sha256'] != second.resume_state['quote_audit']['binding_sha256']
    assert 'human-extra' not in model.prompts[0][-1]['content']
    assert 'human-extra' in model.prompts[1][-1]['content']


def test_fresh_report_revision_runs_both_checks_again_instead_of_reusing_negative_state():
    bound, ctx, _ = fixture()
    first, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), main(bound)])
    ctx.resume_state = deepcopy(first.resume_state)
    bound.inputs[0].version = 2
    update_report(bound, ctx, '## Evidence', 'Revision note: checked the whole original citation.\n\n## Evidence')
    second, model, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert model.calls == 2 and second.payload.verdict == 'pass'
    assert first.resume_state['quote_audit']['binding_sha256'] != second.resume_state['quote_audit']['binding_sha256']


def test_human_conflict_returns_clarification_not_document_completion():
    bound, ctx, _ = fixture()
    from evo_ma.contracts import Message
    ctx.messages.append(Message(message_id='human-ambiguous', scope_id=bound.scope_id, sender='human', content='Use the other account scope.'))
    judgment = main(bound)
    judgment['human_decisions'] = [{'message_id': 'human-ambiguous', 'disposition': 'needs_clarification',
        'rationale': 'Other account is not identified.', 'effect': 'Pause completion until the intended account is known.'}]
    judgment['clarification_question'] = 'Which account scope should the report use?'
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2 and reply.kind == 'ask_human'
    assert reply.resume_state['requirements_state']['pending_clarification_ids'] == ['human-ambiguous']


@pytest.mark.parametrize('case,missing,verdict', [
    ('python_named_temporary_file', ['C1', 'C3'], 'changes_requested'),
    ('java_synchronized_iteration', [], 'pass'),
])
def test_actual_prior_reports_bind_current_original_pairs_and_preserve_bounded_review(case, missing, verdict):
    # Fixed injected semantic judgments test transport/guards, not LLM accuracy.
    from evo_ma.contracts import TaskInput, AgentContext
    root = Path(__file__).resolve().parents[3] / 'docs/reports/role_b_support_rework_20261119b/results'
    raw = json.loads((root / case / 'candidate/generated-handoff/reviewer.json').read_text(encoding='utf-8'))
    bound, ctx = TaskInput.model_validate(raw['task']), AgentContext.model_validate(raw['context'])
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=missing), main(bound)])
    assert model.calls == 2 and reply.payload.verdict == verdict
    assert len(canonical_json(reply.resume_state).encode()) <= 8192
    data = json.loads(model.prompts[1][-1]['content'])
    assert not data.get('source_context_view', {}).get('budget_exceeded')
    if case.startswith('java'):
        for pair in data['report_pairs']:
            if 'synchronizedList' in pair['statement']:
                positions = next(row for row in data['occurrence_context'] if row['claim_id'] == pair['claim_id'])
                assert any(row['preceding_signature'] and row['preceding_signature']['symbol'] == 'synchronizedList'
                           for row in positions['occurrences'])


@pytest.mark.parametrize('large_statements', [False, True])
def test_six_medium_quotes_fit_or_explicitly_block_without_truncating_complete_evidence(large_statements):
    bound, ctx, _ = fixture()
    pairs = []
    for index in range(6):
        quote = f'The limit is {index + 20} items for standard accounts. ' + 'Scope is restricted to standard accounts. ' * 13
        pairs.append((quote if large_statements else f'The limit is {index + 20} items for standard accounts.', quote))
    url = ctx.observations[1].payload['data']['url']
    text = '## Research findings\n\n' + ''.join(statement + '\nSource: ' + url + '\n\n' for statement, _ in pairs)
    text += '## Evidence\n\n' + ''.join(f'- **C{i + 1}** (line {3 + 3 * i}) → S1\n  - Quote: {quote}\n'
        for i, (_, quote) in enumerate(pairs))
    text += f'\n- S1: <{url}>; event: `printed`; origin: `snapshot`\n'
    update_report(bound, ctx, ctx.observations[0].payload['data']['text'], text)
    ctx.observations[1].payload['data']['text'] = '\n'.join(quote for _, quote in pairs)
    bound.acceptance += ['Preserve the documented scope.', 'Do not claim implementation work.']
    reply, model, _ = invoke(bound, ctx, [audit(bound, ctx), main(bound)])
    assert model.calls == 2
    if large_statements:
        assert reply.payload.verdict == 'blocked' and 'state bound' in reply.payload.summary
    else:
        assert reply.payload.verdict == 'pass'
        assert [row['quote'] for row in reply.resume_state['citation_checks']] == [quote for _, quote in pairs]


@pytest.mark.parametrize('negative', [False, True])
def test_unexpected_main_provider_failure_is_sanitized_and_keeps_only_validated_gaps(negative):
    bound, ctx, _ = fixture()
    class FailingMain(CapturingModel):
        def generate_json(self, messages, schema, budget):
            if self.calls == 1:
                self.calls += 1
                raise RuntimeError('SECRET_PROVIDER_EXCEPTION')
            return super().generate_json(messages, schema, budget)
    model = FailingMain([audit(bound, ctx, insufficient=['C1'] if negative else [])])
    logs = []
    result = ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19')).step(bound, ctx,
        AgentServices(model=model, log=lambda event, data: logs.append((event, data))))
    assert model.calls == 2
    assert result.payload.verdict == ('changes_requested' if negative else 'blocked')
    assert 'SECRET_PROVIDER_EXCEPTION' not in canonical_json(logs) + result.model_dump_json()
