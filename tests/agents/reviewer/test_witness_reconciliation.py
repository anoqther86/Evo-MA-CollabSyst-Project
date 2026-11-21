"""Current-pair second-stage reconciliation; deterministic protocol tests."""
from copy import deepcopy
import json

import pytest

from evo_ma.agents.quote_entailment import audit_quote_pairs, quote_pair_catalog
from evo_ma.agents.reviewer.quote_review import ReviewJudgment, _reconcile_witnesses
from evo_ma.contracts import Budget
from test_quote_review import CapturingModel, audit, fixture, invoke, main, update_report
from test_v2 import FACT


PAIR = {'claim_id': 'C1', 'statement': 'If licensed, the panel emits a signal.',
        'quote': 'If licensed, the panel emits a signal.'}


def pending():
    raw = {'checks': [{'fragment_id': row['fragment_id'], 'assessment': 'supported',
                      'quote_excerpt': PAIR['quote'], 'reason': 'Scripted current-pair fixture.'}
                     for row in quote_pair_catalog([PAIR])['fragment_catalog']]}
    raw['checks'][1]['quote_excerpt'] = 'If licensed'
    return audit_quote_pairs([PAIR], model=CapturingModel([raw]), budget=Budget(),
                             binding={'current_fixture': 'same-original-pair'})


def recheck(**changes):
    return {'fragment_id': 'C1:F2', 'assessment': 'supported', 'quote_excerpt': PAIR['quote'],
            'scope_relation': 'same_scope', 'counterexample': None,
            'reason': 'The complete original conditional sentence supplies this effect.', **changes}


def judgment(rows):
    return ReviewJudgment.model_validate({'summary': 'Current pair reviewed.',
        'criteria': [{'criterion_index': 0, 'assessment': 'supported',
                      'rationale': 'Current report inspected.', 'counterevidence': ''}],
        'issues': [], 'human_decisions': [], 'clarification_question': None, 'witness_rechecks': rows})


def test_corrected_witness_in_same_original_quote_can_recover_adequate_report():
    original = pending(); checked = _reconcile_witnesses(judgment([recheck()]), [PAIR], original)
    assert checked['status'] == 'complete' and checked['alignment_reconciled']
    assert checked['claims'][0]['assessment'] == 'supported'
    assert original['status'] == 'alignment_pending'  # Preserve the first-stage record.
    assert original['checks'][1]['quote_excerpt'] == 'If licensed'


@pytest.mark.parametrize('rows', [[], [recheck(), recheck()], [recheck(fragment_id='invented')],
    [recheck(quote_excerpt='Another pair supports this effect.')], [recheck(quote_excerpt='If licensed')],
    [recheck(scope_relation='narrower_scope')], [recheck(scope_relation='unknown')],
    [recheck(assessment='insufficient', quote_excerpt=None, scope_relation='unknown')],
    [recheck(counterexample='The quote can hold while the asserted effect is absent.')]])
def test_incomplete_borrowed_still_shifted_and_self_contradictory_rechecks_cannot_pass(rows):
    with pytest.raises(ValueError):
        _reconcile_witnesses(judgment(rows), [PAIR], pending())


def test_unresolved_alignment_is_unknown_not_actionable_defect():
    checked = _reconcile_witnesses(judgment([recheck(assessment='unresolved', quote_excerpt=None,
        scope_relation='unknown', reason='The scope relation remains uncertain.')]), [PAIR], pending())
    assert checked['status'] == 'alignment_pending' and checked['unsupported_claim_ids'] == []
    assert checked['claims'][0]['unverified'] and checked['claims'][0]['findings'] == []


def test_new_gap_from_current_whole_quote_becomes_actionable_without_erasing_old_negative():
    checked = _reconcile_witnesses(judgment([recheck(assessment='insufficient', quote_excerpt=None,
        scope_relation='narrower_scope', reason='This quotation covers only the stated condition, not the added outcome.')]), [PAIR], pending())
    assert checked['status'] == 'complete' and checked['unsupported_claim_ids'] == ['C1']
    with pytest.raises(ValueError, match='cannot erase'):
        _reconcile_witnesses(judgment([recheck()]), [PAIR], checked)


def scenario():
    bound, ctx, _ = fixture()
    update_report(bound, ctx, FACT, PAIR['quote'])
    ctx.observations[1].payload['data']['text'] = PAIR['quote']
    raw = audit(bound, ctx)
    raw['checks'][1]['quote_excerpt'] = 'If licensed'
    return bound, ctx, raw


def test_actual_two_stage_controller_passes_only_after_current_witness_reconciliation():
    bound, ctx, raw = scenario()
    full = main(bound); full['witness_rechecks'] = [recheck()]
    result, model, logs = invoke(bound, ctx, [raw, full])
    assert model.calls == 2 and result.payload.verdict == 'pass'
    second = json.loads(model.prompts[1][-1]['content'])
    assert second['quote_audit']['checks'][1]['quote_excerpt'] == 'If licensed'
    assert second['quote_audit']['alignment_concerns'][0]['fragment_id'] == 'C1:F2'
    assert any(event == 'reviewer_witness_reconciliation' for event, _ in logs)


def test_main_pass_cannot_hide_omitted_recheck_and_unresolved_recheck_does_not_invent_rework():
    for rows in ([], [recheck(assessment='unresolved', quote_excerpt=None, scope_relation='unknown')]):
        bound, ctx, raw = scenario(); full = main(bound); full['witness_rechecks'] = rows
        result, model, _ = invoke(bound, ctx, [raw, full])
        assert model.calls == 2 and result.payload.verdict == 'blocked'
        assert not any('C1' in issue.location for issue in result.payload.issues)


def test_additional_missed_gap_can_be_reported_even_when_first_stage_had_no_warning():
    bound, ctx, _ = fixture(); full = main(bound)
    full['witness_rechecks'] = [recheck(fragment_id='C1:F1', assessment='insufficient', quote_excerpt=None,
        scope_relation='narrower_scope', reason='The original quotation does not establish the broader assertion.')]
    result, model, _ = invoke(bound, ctx, [audit(bound, ctx), full])
    assert model.calls == 2 and result.payload.verdict == 'changes_requested'
    assert 'C1' in result.payload.issues[0].location
    assert 'literal contiguous passage' in result.payload.issues[0].expected
