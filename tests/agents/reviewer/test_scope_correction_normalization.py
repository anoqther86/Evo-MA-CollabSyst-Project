"""Deterministic presentation regressions; archived model decisions stay frozen."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import audit_quote_pairs
from evo_ma.agents.reviewer.quote_review import (
    _reconcile_witnesses, _scope_correction, _whole_claim_quote_requirement,
)
from evo_ma.contracts import Budget
from test_quote_review import CapturingModel, invoke
from test_same_quote_reinspection import compact, recorded, remedy


ROOT = Path(__file__).resolve().parents[3]


def test_actual_b_frozen_judgments_get_bounded_correction_and_consistent_criterion():
    task, context, responses = recorded('sample-b')
    responses[1] = json.loads((ROOT / 'docs/reports/role_b_v44/python/reinspection/sample-b/call-02-result.json').read_text())['result']['content']
    original = deepcopy(responses)
    reply, model, _ = invoke(task, context, responses)
    assert responses == original and model.calls == 2
    assert reply.payload.verdict == 'changes_requested'
    assert len(reply.payload.issues) == 2
    c3, c4 = reply.payload.issues
    assert 'C3' in c3.location and '文件不会被自动删除。' in c3.expected
    assert 'make sure not to delete the file upon closure (set the delete parameter to be false)' in c3.expected
    assert '上下文中' not in c3.expected and '整个范围' in c3.expected
    assert c4.expected == responses[1]['issues'][1]['expected']
    assert reply.resume_state['review_checks'][2]['assessment'] == 'insufficient'
    assert reply.resume_state['review_checks'][3]['assessment'] == 'contradicted'
    assert reply.resume_state['review_checks'][0]['assessment'] == 'supported'


def test_actual_a_positive_reinspection_remains_pass():
    task, context, responses = recorded('sample-a')
    responses[1] = json.loads((ROOT / 'docs/reports/role_b_v44/python/reinspection/sample-a/call-02-result.json').read_text())['result']['content']
    reply, _, _ = invoke(task, context, responses)
    assert reply.payload.verdict == 'pass' and not reply.payload.issues


@pytest.mark.parametrize('criterion', [
    'Every complete claim must be supported by its own quotation.',
    'Each full assertion needs evidence that establishes it in the attached excerpt.',
    '每条声明的所附引文与正确来源页面共同支持该完整声明。',
    '每个完整声明均需有其自身连续引文支持。',
])
def test_explicit_whole_claim_support_criteria(criterion):
    assert _whole_claim_quote_requirement(criterion)


@pytest.mark.parametrize('criterion', [
    'Every complete claim needs a source URL and its attached quote must match that page.',
    'Verify provenance for all attached excerpts.',
    'Each whole claim must include its own citation; semantic support is optional.',
    'Each complete claim need not be supported by its own quotation.',
    '每个完整声明只需所附引用的正确 URL；无需证明内容。',
    'Support the deployment decision with sources.',
])
def test_provenance_only_waived_or_unrelated_criteria_are_not_reinterpreted(criterion):
    assert not _whole_claim_quote_requirement(criterion)


def scope_fixture():
    pair = {'claim_id': 'R1', 'statement': 'Records are never purged.',
            'quote': 'Records are not purged during an active session.'}
    audit = audit_quote_pairs([pair], model=CapturingModel([{'checks': [{
        'fragment_id': 'R1:F1', 'assessment': 'supported', 'quote_excerpt': pair['quote'],
        'reason': 'Scripted first-reader selection.'}]}]), budget=Budget(), binding={'current': True})
    judgment = compact([{'fragment_id': 'R1:F1', 'assessment': 'insufficient', 'quote_excerpt': None,
        'scope_relation': 'narrower_scope', 'counterexample': None,
        'reason': 'The original quote covers only an active session, not all events.'}])
    return pair, _reconcile_witnesses(judgment, [pair], audit)


def test_held_out_scope_gap_uses_actual_original_witness_when_second_reader_has_none():
    pair, audit = scope_fixture()
    issue = remedy(pair)
    issue['expected'] = 'Narrow to active sessions or system shutdown; otherwise add evidence.'
    _scope_correction(issue, pair, audit)
    assert 'R1' in issue['expected'] and pair['statement'] in issue['expected']
    assert pair['quote'] in issue['expected']
    assert 'system shutdown' not in issue['expected']
    assert 'full original scope' in issue['expected']


@pytest.mark.parametrize('change', ['unconfirmed', 'unknown', 'multiple', 'borrowed', 'unrelated_warning'])
def test_unconfirmed_or_multi_issue_corrections_keep_their_independent_actions(change):
    pair, audit = scope_fixture()
    finding = audit['claims'][0]['findings'][0]
    if change == 'unconfirmed':
        finding['witness_rechecked'] = False
    elif change == 'unknown':
        audit['claims'][0]['unverified'] = True
    elif change == 'multiple':
        audit['claims'][0]['findings'].append({**finding, 'fragment_id': 'R1:F2'})
    elif change == 'borrowed':
        audit['alignment_concerns'][0]['quote_excerpt'] = 'An unrelated source says nothing is ever purged.'
    else:
        audit['alignment_concerns'][0]['concerns'] = [{'code': 'CONDITION_WITHOUT_CONSEQUENT'}]
    issue = remedy(pair); before = deepcopy(issue)
    _scope_correction(issue, pair, audit)
    assert issue == before
