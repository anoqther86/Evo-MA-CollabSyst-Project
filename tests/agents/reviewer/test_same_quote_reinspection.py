"""Paired scope/reinspection controls and immutable recorded-response replay.

Scripted corrected judgments validate the protocol, not live semantic accuracy.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import (
    audit_quote_pairs, quote_pair_catalog, witness_alignment_concerns,
)
from evo_ma.agents.reviewer.quote_review import ReviewJudgment, _reconcile_witnesses, _same_quote_reinspection
from evo_ma.contracts import AgentContext, Budget, TaskInput
from test_quote_review import CapturingModel, invoke, main


def risk(statement, part, quote):
    return {row['code'] for row in witness_alignment_concerns(statement, part, quote, quote)}


@pytest.mark.parametrize('statement,part,quote', [
    ('If retain=False, records are never purged.', ' records are never purged.',
     'Records are not purged upon session closure.'),
    ('当 retain=False 时，记录不会自动清理。', '记录不会自动清理。',
     'To retain records during restart, set retain to false.'),
    ('当retain=False时，记录不会自动清理。', '记录不会自动清理。',
     '在会话结束时记录不会清理。'),
    ('The lock will not be released.', 'The lock will not be released.',
     'The lock will not be released while the lease is active.'),
    ('Records are never purged at all.', 'Records are never purged at all.',
     'Records are not purged upon session closure.'),
    ('记录任何时候都不会清理。', '记录任何时候都不会清理。',
     '在会话结束时记录不会清理。'),
])
def test_event_specific_witness_cannot_silently_approve_unqualified_absence(statement, part, quote):
    assert 'OUTCOME_SCOPE_WIDENING' in risk(statement, part, quote)


@pytest.mark.parametrize('statement,part,quote', [
    ('Records are not purged upon session closure.', 'Records are not purged upon session closure.',
     'Records are not purged upon session closure.'),
    ('When the session closes, records are not purged.', ' records are not purged.',
     'Records are not purged upon session closure.'),
    ('当 retain=False 时，会话结束时记录不会自动清理。', '会话结束时记录不会自动清理。',
     'To retain records during session closure, set retain to false.'),
    ('The lock is never released.', 'The lock is never released.',
     'The lock is never released automatically.'),
    ('The lock is never released.', 'The lock is never released.',
     'The lock is never released at any time, including after expiration.'),
])
def test_narrow_claims_parameter_conditions_and_true_broad_evidence_remain_available(statement, part, quote):
    assert 'OUTCOME_SCOPE_WIDENING' not in risk(statement, part, quote)


def test_source_attributed_preference_differs_from_user_advice_and_real_recommendation():
    quote = 'Either keep a local copy or request a remote copy.'
    assert 'ALTERNATIVES_WITHOUT_ATTRIBUTED_PREFERENCE' in risk(
        'The manual recommends the latter alternative.', 'The manual recommends the latter alternative.', quote)
    assert risk('We recommend the latter alternative.', 'We recommend the latter alternative.', quote) == set()
    actual = quote + ' The latter is recommended for this workload.'
    assert risk('The manual recommends the latter alternative.', 'The manual recommends the latter alternative.', actual) == set()


def recorded(name):
    folder = Path(__file__).resolve().parents[3] / 'docs/reports/role_b_v44/python/results' / name
    packet = json.loads((folder / 'public/input.json').read_text(encoding='utf-8'))
    responses = [json.loads((folder / f'call-{index:02d}-result.json').read_text(encoding='utf-8'))['result']['content']
                 for index in (1, 2)]
    return TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context']), responses


def explicit_recheck(old, quote, **changes):
    return {'fragment_id': old['fragment_id'], 'assessment': 'supported', 'quote_excerpt': quote,
        'scope_relation': 'same_scope', 'counterexample': None,
        'reason': 'The original attached purpose instruction explicitly supplies the asserted event-specific outcome.',
        'reinspection_basis': 'overlooked_original_quote',
        'scope_argument': 'The claim and this existing passage both concern only this same event; no broader lifecycle guarantee is inferred.',
        **changes}


def test_actual_a_unchanged_contradictory_remedy_requests_reinspection_without_automatic_pass():
    bound, ctx, responses = recorded('sample-a'); before = deepcopy(responses)
    result, model, logs = invoke(bound, ctx, responses)
    assert responses == before and model.calls == 2
    assert result.payload.verdict == 'blocked'
    assert result.resume_state['quote_audit']['unsupported_claim_ids'] == []
    assert result.resume_state['quote_audit']['unverified_claim_ids'] == ['C1']
    assert any(event == 'reviewer_same_quote_reinspection' for event, _ in logs)
    assert 'already in the original attached quote' in result.resume_state['review_checks'][1]['rationale']


def test_actual_a_can_pass_after_explicit_fresh_semantic_reinspection_of_same_quote():
    bound, ctx, responses = recorded('sample-a')
    old = responses[0]['checks'][-1]
    passage = 'make sure not to delete the file upon closure (set the delete parameter to be false)'
    judgment = main(bound); judgment['witness_rechecks'] = [explicit_recheck(old, passage)]
    result, model, logs = invoke(bound, ctx, [responses[0], judgment])
    assert model.calls == 2 and result.payload.verdict == 'pass'
    assert result.resume_state['citation_checks'][0]['assessment'] == 'supported'
    assert any(event == 'reviewer_witness_reconciliation' for event, _ in logs)


def test_actual_b_scoped_replacement_witness_needs_recheck_and_c4_stays_actionable():
    bound, ctx, responses = recorded('sample-b')
    result, model, logs = invoke(bound, ctx, responses)
    assert model.calls == 2 and result.payload.verdict == 'changes_requested'
    assert any('C4' in issue.location for issue in result.payload.issues)
    assert 'C3' in result.resume_state['quote_audit']['unverified_claim_ids']
    audit = next(data for event, data in logs if event == 'quote_entailment_audit')
    assert any(row['fragment_id'] == 'C3:F3' and any(c['code'] == 'OUTCOME_SCOPE_WIDENING'
               for c in row['concerns']) for row in audit['alignment_concerns'])


def isolated(pair, *, contradicted=False, second_negative=False):
    catalog = quote_pair_catalog([pair])['fragment_catalog']
    raw = {'checks': [{'fragment_id': row['fragment_id'], 'assessment': 'supported',
        'quote_excerpt': pair['quote'], 'reason': 'Scripted fixture.'} for row in catalog]}
    raw['checks'][-1].update(assessment='contradicted' if contradicted else 'insufficient',
                            reason='The original quotation does not establish this fragment.')
    if not contradicted:
        raw['checks'][-1]['quote_excerpt'] = None
    if second_negative:
        raw['checks'][0].update(assessment='insufficient', quote_excerpt=None, reason='A distinct first-part gap remains.')
    return audit_quote_pairs([pair], model=CapturingModel([raw]), budget=Budget(), binding={'fixture': 'current'})


def compact(rows, issue=None):
    return ReviewJudgment.model_validate({'summary': 'Current report reviewed.',
        'criteria': [{'criterion_index': 0, 'assessment': 'contradicted' if issue else 'supported',
                      'rationale': 'Inspect the complete current quotation.', 'counterevidence': 'The observed relation needs checking.'}],
        'issues': [issue] if issue else [], 'human_decisions': [], 'clarification_question': None,
        'witness_rechecks': rows})


NARROW = {'claim_id': 'resource', 'statement': 'On shutdown, records are retained.',
          'quote': 'To retain records upon shutdown, enable preservation.'}


@pytest.mark.parametrize('change', [
    {'reinspection_basis': None}, {'fragment_id': 'invented:F1'},
    {'scope_argument': ' '}, {'quote_excerpt': 'Evidence from another source.'},
    {'scope_relation': 'narrower_scope'}, {'counterexample': 'The stated outcome may still be absent.'},
])
def test_missing_binding_borrowed_evidence_or_scope_gap_cannot_withdraw_negative(change):
    audit = isolated(NARROW); old = audit['claims'][0]['findings'][0]
    with pytest.raises(ValueError):
        _reconcile_witnesses(compact([explicit_recheck(old, NARROW['quote'], **change)]), [NARROW], audit)


def test_explicit_contradictions_and_other_negative_fragments_remain_protected():
    audit = isolated(NARROW, contradicted=True); old = audit['claims'][0]['findings'][0]
    with pytest.raises(ValueError):
        _reconcile_witnesses(compact([explicit_recheck(old, NARROW['quote'])]), [NARROW], audit)
    pair = {**NARROW, 'statement': 'Preservation is supported and records are retained on shutdown.'}
    audit = isolated(pair, second_negative=True); old = audit['claims'][0]['findings'][-1]
    after = _reconcile_witnesses(compact([explicit_recheck(old, pair['quote'])]), [pair], audit)
    assert len(after['claims'][0]['findings']) == 1
    assert after['claims'][0]['findings'][0]['reason'] == 'A distinct first-part gap remains.'


def test_broad_absence_cannot_withdraw_gap_using_an_event_only_passage():
    pair = {'claim_id': 'resource', 'statement': 'Records are never purged.',
            'quote': 'Records are not purged upon session closure.'}
    audit = isolated(pair); old = audit['claims'][0]['findings'][0]
    with pytest.raises(ValueError):
        _reconcile_witnesses(compact([explicit_recheck(old, pair['quote'])]), [pair], audit)


def remedy(pair):
    return {'criterion_index': 0, 'kind': 'quote_support', 'claim_id': pair['claim_id'],
        'report_excerpt': pair['statement'], 'reason': 'The quotation lacks the asserted support.',
        'expected': 'Replace the quotation with "' + pair['quote'] + '".',
        'evidence_quote': None, 'scope_witness': None}


def test_repeated_existing_evidence_does_not_erase_broad_or_multiple_negative_findings():
    pair = {'claim_id': 'resource', 'statement': 'Records are never purged.',
            'quote': 'Records are not purged upon session closure.'}
    audit = isolated(pair)
    _, after = _same_quote_reinspection(compact([], remedy(pair)), [pair], audit)
    assert after == audit and after['unsupported_claim_ids'] == ['resource']
    multi = {**NARROW, 'statement': 'Preservation is supported and records are retained on shutdown.'}
    audit = isolated(multi, second_negative=True)
    _, after = _same_quote_reinspection(compact([], remedy(multi)), [multi], audit)
    assert after == audit and len(after['claims'][0]['findings']) == 2


def test_old_adverse_anchor_is_not_a_proposed_replacement():
    pair = {'claim_id': 'resource', 'statement': 'Preservation is the preferred policy.',
            'quote': 'Preservation and replication are available options.'}
    audit = isolated(pair)
    issue = remedy(pair)
    issue.update(expected='Add evidence that establishes the asserted preference.',
                 evidence_quote=pair['quote'])
    _, after = _same_quote_reinspection(compact([], issue), [pair], audit)
    assert after == audit and after['unsupported_claim_ids'] == ['resource']
