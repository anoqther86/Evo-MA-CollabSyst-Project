"""Quote-only protocol guards, not a test of a scripted model's semantic skill."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.quote_entailment import (
    audit_quote_pairs, quote_pair_catalog, statement_fragments, validate_quote_judgment,
)
from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage, canonical_json


PAIR = {'claim_id':'C1', 'statement':'The pump supports saline and is safe to run dry.',
        'quote':'The pump supports saline.', 'source_url':'https://example.org/pump',
        'evidence_event_id':'E1'}
BINDING = {'artifact_sha256':'a'*64, 'requirements_sha256':'b'*64,
           'source_sha256':'c'*64, 'policy_sha256':'d'*64}


def response(envelope, *, adverse=None):
    adverse = adverse or {}
    pairs = {pair['claim_id']:pair for pair in envelope['pairs']}
    return {'checks':[{'fragment_id':row['fragment_id'],
        'assessment':adverse.get(row['fragment_id'], 'supported'),
        'quote_excerpt':None if row['fragment_id'] in adverse else pairs[row['claim_id']]['attached_quote'],
        'reason':'The attached text does not establish this outcome.' if row['fragment_id'] in adverse
                 else 'This asserted part is in its attached text.'}
        for row in envelope['fragment_catalog']]}


class Model:
    def __init__(self, content=None, *, error=False, raises=False):
        self.content, self.error, self.raises = content, error, raises
        self.calls = []

    def generate_json(self, messages, schema, budget):
        self.calls.append((deepcopy(messages), deepcopy(schema), budget))
        if self.raises:
            raise RuntimeError('Do not leak raw provider details.')
        if self.error:
            return ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message='unavailable'),
                               usage=ModelUsage(calls=1))
        raw = self.content if self.content is not None else response(json.loads(messages[-1]['content']))
        return ModelResult(ok=True,content=deepcopy(raw),usage=ModelUsage(calls=1,total_tokens=200))


def audit(model, pairs=None, binding=None, budget=None):
    return audit_quote_pairs(pairs or [deepcopy(PAIR)], model=model,
        binding=BINDING if binding is None else binding, budget=budget or Budget())


@pytest.mark.parametrize('statement,parts', [
    ('The pump supports saline and is safe to run dry.', ['The pump supports saline and ','is safe to run dry.']),
    ('The pump supports saline; dry-running is separate.', ['The pump supports saline;',' dry-running is separate.']),
    ('If active, the sensor stores readings or reports a gap.', ['If active,',' the sensor stores readings or ','reports a gap.']),
    ('传感器支持低温测量，并且可以在真空中工作。', ['传感器支持低温测量，并且','可以在真空中工作。']),
    ('open_channel(retry=True, close=True) defaults to closing and preserves data.',
     ['open_channel(retry=True, close=True) defaults to closing and ','preserves data.']),
    ('The "salt and pepper" mode supports v1.2 and v1.3.', ['The "salt and pepper" mode supports v1.2 and ','v1.3.']),
    ('The `a,b` field and the [one,two] tuple are accepted. ', ['The `a,b` field and ','the [one,two] tuple are accepted. ']),
])
def test_fragment_boundaries_are_lossless_and_keep_context(statement,parts):
    assert statement_fragments(statement)==parts
    assert ''.join(parts)==statement


@pytest.mark.parametrize('mutation', ['omit','duplicate','invent','borrow','ellipsis','empty_reason','missing_witness','extra_verdict'])
def test_invalid_or_cross_quote_judgments_cannot_approve(mutation):
    pairs = [deepcopy(PAIR), {'claim_id':'C2','statement':'A dry pump is safe.', 'quote':'A dry pump is safe.'}]
    envelope = quote_pair_catalog(pairs)
    raw = response(envelope)
    if mutation=='omit': raw['checks'].pop()
    elif mutation=='duplicate': raw['checks'][1]=deepcopy(raw['checks'][0])
    elif mutation=='invent': raw['checks'][0]['fragment_id']='UNKNOWN:F1'
    elif mutation=='borrow': raw['checks'][0]['quote_excerpt']=pairs[1]['quote']
    elif mutation=='ellipsis': raw['checks'][0]['quote_excerpt']='The pump ... saline.'
    elif mutation=='empty_reason': raw['checks'][0]['reason']=' '
    elif mutation=='missing_witness': raw['checks'][0]['quote_excerpt']=None
    else: raw['verdict']='pass'
    model = Model(raw)
    result = audit(model,pairs)
    assert result['status']=='unavailable' and result['reason']=='JUDGMENT_INVALID'
    assert result['claims']==[] and result['checks']==[] and len(model.calls)==1


def test_one_adverse_fragment_cannot_disappear_in_overall_claim_label():
    envelope = quote_pair_catalog([PAIR])
    model = Model(response(envelope,adverse={'C1:F2':'insufficient'}))
    result = audit(model)
    assert result['status']=='complete' and result['unsupported_claim_ids']==['C1']
    assert result['claims'][0]['assessment']=='insufficient'
    assert result['claims'][0]['findings'][0]['statement_part']=='is safe to run dry.'
    assert result['checks'][0]['assessment']=='supported'
    assert result['is_semantic_proof'] is False
    assert result['usage']['calls']==1


def test_contradiction_requires_its_own_literal_witness():
    envelope = quote_pair_catalog([PAIR])
    raw = response(envelope,adverse={'C1:F2':'contradicted'})
    with pytest.raises(ValueError,match='literal evidence'):
        validate_quote_judgment(raw,envelope)
    raw['checks'][1]['quote_excerpt']=PAIR['quote']
    result = audit(Model(raw))
    # The parser does not assert that this scripted semantic judgment is correct.
    assert result['claims'][0]['assessment']=='contradicted'
    assert result['is_semantic_proof'] is False


def test_model_never_sees_full_sources_report_other_fields_or_identity_binding():
    pair = {**PAIR, 'source_text':'SOURCE_ONLY_6709', 'task':'TASK_ONLY_1368',
            'report':'REPORT_ONLY_9251','old_judgment':'JUDGMENT_ONLY_5846'}
    binding = {**BINDING, 'human_update':'PRIVATE_CURRENT_UPDATE_5198'}
    model = Model()
    result = audit(model,[pair],binding)
    assert result['status']=='complete'
    sent = canonical_json(model.calls[0][:2])
    assert all(marker not in sent for marker in [pair['source_text'],pair['task'],pair['report'],
        pair['old_judgment'],pair['source_url'],pair['evidence_event_id'],binding['human_update']])
    view = json.loads(model.calls[0][0][-1]['content'])
    assert set(view)=={'pairs','fragment_catalog'}
    assert view['pairs']==[{'claim_id':PAIR['claim_id'],'statement':PAIR['statement'],'attached_quote':PAIR['quote']}]
    assert view['fragment_catalog'][1]['statement_part']=='is safe to run dry.'


@pytest.mark.parametrize('changed', list(BINDING))
def test_current_artifact_human_source_and_policy_bindings_change_stamp_without_leaking(changed):
    model = Model()
    before = audit(model)
    after = audit(model,binding={**BINDING,changed:'e'*64})
    assert before['binding_sha256']!=after['binding_sha256']
    assert before['input_sha256']==after['input_sha256']
    assert model.calls[0][0]==model.calls[1][0] and len(model.calls)==2


def test_quote_or_statement_changes_invalidate_pair_and_prompt_hashes():
    before = audit(Model())
    after = audit(Model(),[{**PAIR,'quote':PAIR['quote']+' This excerpt has changed.'}])
    assert before['pairs_sha256']!=after['pairs_sha256']
    assert before['input_sha256']!=after['input_sha256']


@pytest.mark.parametrize('kwargs,reason', [({'error':True},'MODEL_UNAVAILABLE'),({'raises':True},'MODEL_ERROR')])
def test_failure_is_unavailable_with_one_call_and_no_semantic_verdict(kwargs,reason):
    model = Model(**kwargs)
    result = audit(model)
    assert result['status']=='unavailable' and result['reason']==reason
    assert len(model.calls)==1 and result['claims']==[] and result['unsupported_claim_ids']==[]
    assert 'provider details' not in canonical_json(result)
    assert result['usage']['calls']==1
    assert result['usage_is_estimate'] is bool(kwargs.get('raises'))


@pytest.mark.parametrize('budget', [Budget(steps_remaining=0),Budget(remaining_seconds=0)])
def test_budget_exhaustion_does_not_call_provider_or_pass(budget):
    model = Model()
    result = audit(model,budget=budget)
    assert result['reason']=='BUDGET_EXCEEDED' and not result['model_called'] and not model.calls


@pytest.mark.parametrize('pairs', [[],[PAIR]*17,[PAIR,PAIR],[{**PAIR,'quote':''}],
    [{**PAIR,'statement':'x'*4001}],[{**PAIR,'statement':';'.join(['x']*18)}],
    [{**PAIR,'claim_id':'invalid id'}]])
def test_input_and_fragment_bounds_fail_before_model(pairs):
    model = Model()
    result = audit_quote_pairs(pairs,model=model,budget=Budget(),binding=BINDING)
    assert result['status']=='unavailable' and result['reason']=='INPUT_INVALID'
    assert not model.calls and not result['model_called']


def test_full_material_is_hash_bound_even_though_not_shown_and_logging_is_copy_safe():
    logs=[]; model=Model()
    result=audit_quote_pairs([PAIR],model=model,budget=Budget(),binding=BINDING,
        log=lambda event,data: logs.append((event,data)))
    altered=audit(Model(),[{**PAIR,'evidence_event_id':'E2'}])
    assert result['pairs_sha256']!=altered['pairs_sha256']
    assert result['input_sha256']==altered['input_sha256']
    logs[0][1]['checks'].clear()
    assert result['checks'] and logs[0][0]=='quote_entailment_audit'


def test_no_binding_is_not_a_reusable_approval():
    model=Model()
    assert audit(model,binding={})['reason']=='INPUT_INVALID'
    assert not model.calls


def test_signature_default_only_vs_added_runtime_fact_have_different_coverage_obligations():
    signature='open_channel(retry=True, close=True)'
    pairs=[{'claim_id':'defaults','statement':'The close option defaults to true.','quote':signature},
        {'claim_id':'behavior','statement':'The close option defaults to true and records are flushed on close.',
         'quote':signature}]
    envelope=quote_pair_catalog(pairs)
    raw=response(envelope,adverse={'behavior:F2':'insufficient'})
    result=audit(Model(raw),pairs)
    assert result['claims'][0]['assessment']=='supported'
    assert result['claims'][1]['assessment']=='insufficient'
    assert result['unsupported_claim_ids']==['behavior']


def test_conditional_guarantee_keeps_shared_precondition_in_original_statement():
    statement='If a verified backup exists, restoration preserves settings and recovers records.'
    pair={'claim_id':'restore','statement':statement,
          'quote':'If a verified backup exists, restoration preserves settings.'}
    envelope=quote_pair_catalog([pair])
    assert envelope['pairs'][0]['statement']==statement
    assert [row['statement_part'] for row in envelope['fragment_catalog']]==[
        'If a verified backup exists,',' restoration preserves settings and ','recovers records.']
    raw=response(envelope,adverse={'restore:F3':'insufficient'})
    model=Model(raw)
    result=audit(model,[pair])
    assert result['claims'][0]['findings'][0]['statement_part']=='recovers records.'
    prompt=model.calls[0][0][0]['content']
    assert 'SAME preconditions' in prompt and 'failure before the claimed trigger' in prompt


def test_archived_generated_python_miss_gets_separate_runtime_and_transition_obligations():
    root=Path(__file__).resolve().parents[2]
    file=root/'docs/reports/role_b_support_rework_20261119b/results/python_named_temporary_file/candidate/researcher/final.json'
    record=json.loads(file.read_text(encoding='utf-8'))
    old_audits=[row['data'] for row in record['events'] if row['event']=='researcher_proposal_audit']
    pairs=old_audits[-1]['audit_input']['proposed_report']['claims']
    envelope=quote_pair_catalog(pairs)
    # These checks establish exposure/coverage only. A live model still has to
    # decide whether the actual quote entails each assertion.
    first=[row['statement_part'] for row in envelope['fragment_catalog'] if row['claim_id']=='C1']
    third=[row['statement_part'] for row in envelope['fragment_catalog'] if row['claim_id']=='C3']
    assert len(first)>=2 and '删除' in first[-1] and '默认参数' in first[0]
    assert any('关闭' in part for part in third)
    assert any('上下文退出' in part and '关闭' not in part for part in third)
    assert ''.join(third)==next(pair['statement'] for pair in pairs if pair['claim_id']=='C3')


def test_malformed_positive_witness_retains_only_uniquely_bound_negative_fragments():
    pairs=[deepcopy(PAIR),{'claim_id':'C2','statement':'A dry pump is safe.','quote':'A dry pump is safe.'}]
    envelope=quote_pair_catalog(pairs)
    raw=response(envelope,adverse={'C1:F2':'insufficient'})
    raw['checks'][0]['quote_excerpt']=pairs[1]['quote']
    result=audit(Model(raw),pairs)
    assert result['status']=='partial' and result['unsupported_claim_ids']==['C1']
    assert [row['fragment_id'] for row in result['checks']]==['C1:F2']
    assert set(result['unverified_fragment_ids'])=={'C1:F1','C2:F1'}
    assert set(result['unverified_claim_ids'])=={'C1','C2'}
    assert all(row['assessment']!='supported' for row in result['claims'])
    assert result['claims'][1]['findings']==[] and result['claims'][1]['unverified']
    assert result['is_semantic_proof'] is False


@pytest.mark.parametrize('duplicate',['identical','positive','malformed'])
def test_any_duplicate_id_invalidates_negative_row_without_cherry_picking(duplicate):
    envelope=quote_pair_catalog([PAIR]);raw=response(envelope,adverse={'C1:F2':'insufficient'})
    extra=deepcopy(raw['checks'][1])
    if duplicate=='positive':extra.update(assessment='supported',quote_excerpt=PAIR['quote'])
    elif duplicate=='malformed':del extra['assessment']
    raw['checks'].append(extra)
    result=audit(Model(raw))
    assert result['status']=='unavailable' and result['unsupported_claim_ids']==[]
    assert result['claims']==[] and result['checks']==[]


@pytest.mark.parametrize('bad',['unknown','borrowed_contradiction','empty_reason','missing_id'])
def test_invalid_negative_never_becomes_a_retained_finding(bad):
    envelope=quote_pair_catalog([PAIR]);raw=response(envelope,adverse={'C1:F2':'insufficient'})
    row=raw['checks'][1]
    if bad=='unknown':row['fragment_id']='UNKNOWN:F1'
    elif bad=='borrowed_contradiction':row.update(assessment='contradicted',quote_excerpt='Other source explicitly forbids it.')
    elif bad=='empty_reason':row['reason']=' '
    else:del row['fragment_id']
    result=audit(Model(raw))
    assert result['status']=='unavailable' and not result['unsupported_claim_ids']


def test_missing_other_rows_does_not_erase_independently_valid_negative_or_create_positive():
    envelope=quote_pair_catalog([PAIR]);raw=response(envelope,adverse={'C1:F2':'insufficient'})
    raw['checks']=raw['checks'][1:]
    result=audit(Model(raw))
    assert result['status']=='partial' and result['unsupported_claim_ids']==['C1']
    assert result['unverified_fragment_ids']==['C1:F1']
    assert result['claims'][0]['assessment']=='insufficient' and result['claims'][0]['unverified']


def test_actual_archived_js_borrowed_witnesses_cannot_pass_but_valid_C1_negatives_survive():
    root=Path(__file__).resolve().parents[2]
    folder=root/'docs/reports/role_b_closed_loop_20261119c/results/javascript_allsettled/review-final'
    request=json.loads((folder/'call-01-request.json').read_text(encoding='utf-8'))
    result=json.loads((folder/'call-01-result.json').read_text(encoding='utf-8'))
    envelope=json.loads(request['messages'][-1]['content'])
    pairs=[{'claim_id':row['claim_id'],'statement':row['statement'],'quote':row['attached_quote']}
           for row in envelope['pairs']]
    raw=result['result']['content'];before=deepcopy(raw)
    checked=audit(Model(raw),pairs)
    assert raw==before and checked['status']=='partial'
    assert checked['unsupported_claim_ids']==['C1']
    assert {'C5','C6'}<=set(checked['unverified_claim_ids'])
    assert all(row['assessment']!='supported' for row in checked['claims'])
    assert {row['fragment_id'] for row in checked['checks']}=={'C1:F1','C1:F2'}


def test_punctuation_and_coordinating_words_do_not_become_factual_assertions():
    from evo_ma.agents.quote_entailment import statement_fragments, witness_alignment_concerns
    for statement in (
        "Keep 1,200,000 units in reserve, but return the excess.",
        "Specify the event, when and where it opened, and its attendees.",
        "如果有空位，或者提供备选项，但不要假定已有座位。",
    ):
        parts = statement_fragments(statement)
        assert "".join(parts) == statement
        assert not any(p.strip().lower() in {"and", "or", "but", "或者"} or p.startswith("者") for p in parts)
    assert "1,200,000" in statement_fragments("Keep 1,200,000 units, but return the excess.")[0]
    assert not witness_alignment_concerns("Report when and where it opened.", "when and where it opened",
        "Indicate when and where it opened, with attribution.", "when and where it opened")
