"""Generic selection guards and archived regressions; no scripted accuracy claim."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import (
    audit_quote_pairs, quote_pair_catalog, witness_alignment_concerns,
)
from evo_ma.contracts import Budget
from test_quote_entailment import BINDING, Model, response


def codes(statement, part, quote, witness):
    return {row['code'] for row in witness_alignment_concerns(statement, part, quote, witness)}


@pytest.mark.parametrize('statement,part,quote,witness,code', [
    ('If the seal is intact, the vessel retains pressure.', ' the vessel retains pressure.',
     'If the seal is intact, the vessel retains pressure.', 'If the seal is intact', 'CONDITION_WITHOUT_CONSEQUENT'),
    ('当校验通过时，数据能够恢复。', '当校验通过时，',
     'If verification succeeds, the data can be restored.', 'the data can be restored', 'CONSEQUENT_WITHOUT_CONDITION'),
    ('The obsolete option is ignored and records are never removed.', 'records are never removed.',
     'The obsolete option is ignored.', 'The obsolete option is ignored.', 'IGNORED_OPTION_TO_OUTCOME'),
    ('当 purge=False 时，clean_on_exit 被忽略，数据不会自动清理。', '数据不会自动清理。',
     'If purge is false, the value of clean_on_exit is ignored.',
     'If purge is false, the value of clean_on_exit is ignored.', 'IGNORED_OPTION_TO_OUTCOME'),
    ('If priority=1, dispatch is immediate.', ' dispatch is immediate.',
     'If priority=2, dispatch is immediate. If priority=1, dispatch waits.',
     'If priority=2, dispatch is immediate.', 'EXPLICIT_CONDITION_VALUE_MISMATCH'),
])
def test_held_out_wrong_clause_and_branch_witnesses_require_reinspection(statement, part, quote, witness, code):
    assert code in codes(statement, part, quote, witness)


@pytest.mark.parametrize('statement,part,quote,witness', [
    ('If the seal is intact, the vessel retains pressure.', ' the vessel retains pressure.',
     'If the seal is intact, the vessel retains pressure.', 'If the seal is intact, the vessel retains pressure.'),
    ('当校验通过时，数据能够恢复。', '当校验通过时，',
     'If verification succeeds, the data can be restored.', 'If verification succeeds, the data can be restored.'),
    ('The obsolete option is ignored.', 'The obsolete option is ignored.',
     'The obsolete option is ignored.', 'The obsolete option is ignored.'),
    ('clean_on_exit 被忽略。', 'clean_on_exit 被忽略。',
     'If purge is false, the value of clean_on_exit is ignored.',
     'If purge is false, the value of clean_on_exit is ignored.'),
    ('The file remains after closing.', 'The file remains after closing.',
     'The obsolete option is ignored. The file remains after closing.', 'The file remains after closing.'),
    ('If priority=1, dispatch waits.', ' dispatch waits.',
     'If priority=1, dispatch waits.', 'If priority=1, dispatch waits.'),
    ('If x is disabled the file remains open.', 'If x is disabled the file remains open.',
     'If x is disabled the file remains open.', 'If x is disabled the file remains open.'),
    ('When offline tasks queue.', 'When offline tasks queue.',
     'When offline tasks queue.', 'When offline tasks queue.'),
    ('如果断网任务会排队。', '如果断网任务会排队。',
     '如果断网任务会排队。', '如果断网任务会排队。'),
    ('即使断网任务仍会排队。', '即使断网任务仍会排队。',
     '即使断网任务仍会排队。', '即使断网任务仍会排队。'),
    ('如需保留记录，应启用日志。', '如需保留记录，',
     'If you want to retain records, enable logging.', 'If you want to retain records'),
    ('If another writer is present, callers serialize access.', 'If another writer is present,',
     'Callers must serialize all access.', 'Callers must serialize all access.'),
    ('若在事务中创建，记录会保留。', '若在事务中创建，',
     'In case the record is created in a transaction, it is retained.', 'In case the record is created in a transaction'),
    ('参数默认为 retry=True。', '参数默认为 retry=True。',
     'If retry is true (the default), a failed request can repeat.', 'If retry is true (the default)'),
])
def test_positive_scope_matched_controls_do_not_gain_automatic_defects(statement, part, quote, witness):
    assert witness_alignment_concerns(statement, part, quote, witness) == []


def test_selection_warning_does_not_claim_the_whole_quote_is_defective():
    pair = {'claim_id': 'C1', 'statement': 'If licensed, the panel emits a signal.',
            'quote': 'If licensed, the panel emits a signal.'}
    envelope = quote_pair_catalog([pair]); raw = response(envelope)
    raw['checks'][1]['quote_excerpt'] = 'If licensed'
    result = audit_quote_pairs([pair], model=Model(raw), budget=Budget(), binding=BINDING)
    assert result['status'] == 'alignment_pending'
    assert result['unsupported_claim_ids'] == []
    assert result['unverified_claim_ids'] == ['C1']
    assert result['claims'][0]['findings'] == []
    assert result['checks'][1]['assessment'] == 'supported'  # Original model response remains visible.
    assert result['alignment_concerns'][0]['fragment_id'] == 'C1:F2'


def test_condition_only_counterevidence_does_not_create_a_valid_contradiction():
    pair = {'claim_id': 'C1', 'statement': 'If licensed, the panel emits a signal.',
            'quote': 'If licensed, the panel emits a signal.'}
    raw = response(quote_pair_catalog([pair]))
    raw['checks'][1].update(assessment='contradicted', quote_excerpt='If licensed')
    result = audit_quote_pairs([pair], model=Model(raw), budget=Budget(), binding=BINDING)
    assert result['status'] == 'alignment_pending' and result['unsupported_claim_ids'] == []


def archived(folder):
    root = Path(__file__).resolve().parents[2] / 'docs/reports'
    request = json.loads((root / folder / 'call-01-request.json').read_text(encoding='utf-8'))
    raw = json.loads((root / folder / 'call-01-result.json').read_text(encoding='utf-8'))['result']['content']
    envelope = json.loads(request['messages'][-1]['content'])
    pairs = [{'claim_id': row['claim_id'], 'statement': row['statement'], 'quote': row['attached_quote']}
             for row in envelope['pairs']]
    return pairs, raw


def test_archived_http_shifted_witnesses_are_uncertain_not_false_report_defects():
    pairs, raw = archived('role_b_closed_loop_20261119d/acceptance-recovery/review-followup/results')
    before = deepcopy(raw)
    result = audit_quote_pairs(pairs, model=Model(raw), budget=Budget(), binding=BINDING)
    assert raw == before and result['status'] == 'alignment_pending'
    assert {row['fragment_id'] for row in result['alignment_concerns']} == {'C4:F2', 'C4:F3', 'C4:F4'}
    assert result['unsupported_claim_ids'] == [] and result['unverified_claim_ids'] == ['C4']


def test_archived_python_ignored_flag_inference_is_no_longer_an_unqualified_approval():
    pairs, raw = archived('role_b_closed_loop_20261119c/results/python_named_temporary_file/review-initial')
    result = audit_quote_pairs(pairs, model=Model(raw), budget=Budget(), binding=BINDING)
    assert result['status'] == 'alignment_pending'
    assert 'C3:F3' in {row['fragment_id'] for row in result['alignment_concerns']}
    assert result['unsupported_claim_ids'] == ['C4']  # Preserve the valid existing defect.
    c3 = next(row for row in result['claims'] if row['claim_id'] == 'C3')
    assert c3['unverified'] and c3['findings'] == []
    assert next(row for row in result['checks'] if row['fragment_id'] == 'C3:F2')['assessment'] == 'supported'
