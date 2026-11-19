"""Independent collection never equates literal matching with semantic truth."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/local'))
import support_rework_collect as collect


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')


def collection_fixture(tmp_path, *, draft=False):
    source={'url':'https://example.org/guide','text':'Close releases the handle. Context exit removes the file.',
            'partial':False,'source_origin':'synthetic_fixture'}
    cases={'cases':[{'id':'transfer','goal':'Describe close and deletion.','acceptance':['Support every factual clause.'],
                     'sources':[source]}]}
    cases_path=tmp_path/'cases.json';write(cases_path,cases)
    rubric_path=tmp_path/'rubric.json';write(rubric_path,{'independent':True})
    plan_path=tmp_path/'plan.json';write(plan_path,{'campaign':'synthetic','cases_sha256':collect.file_hash(cases_path),
        'cases':[{'case_id':'transfer'}]})
    text='关闭句柄并删除文件。\n本说明不包含实现或测试。\n'
    claim={'claim_id':'c1','statement':'关闭句柄并删除文件。','source_url':source['url'],
           'quote':'Close releases the handle.','evidence_event_id':'fetch-event-1','limitations':''}
    report={'text':text,'sha256':hashlib.sha256(text.encode()).hexdigest(),
            'stage':'rejected_diagnostic_draft' if draft else 'accepted_write_only'}
    final={'artifact':None if draft else report,'diagnostic_draft':report if draft else None,
           'reply':{'resume_state':{'claims':[claim]}},'events':[{'event':'researcher_proposal_audit',
           'data':{'audit_input':{'proposed_report':{'content':text,'claims':[claim]}}}}]}
    root=tmp_path/'run'
    write(root/'transfer/baseline/researcher/final.json',final)
    write(root/'transfer/baseline/review-generated/final.json',{'reply':{'kind':'submit',
        'payload':{'result_type':'review','verdict':'pass','summary':'全部满足。'}}})
    return collect.collect(root,cases_path=cases_path,rubric_path=rubric_path,plan_path=plan_path)


def annotated(collection, truth='material_defect'):
    template=collect.assessment_template(collection)
    item=template['evaluations'][0]
    item.update(report_truth=truth,completeness='complete',rationale='正文合并了句柄释放与删除；引用只覆盖前者。')
    item['claim_assessments'][0].update(attached_quote_coverage='partial',cited_page_support='supported',
        uncovered_statement_excerpt='并删除文件',rationale='整页存在删除说明，但附带引文没有删除时机。')
    return template


def test_exact_quote_match_remains_unassessed_without_independent_semantics(tmp_path):
    result=collection_fixture(tmp_path)
    row=result['rows'][0]
    assert row['report']['claims'][0]['exact_literal_match'] is True
    assert row['independent_assessment'] is None
    assert row['reviewer_conditional_grade']=='pending_or_insufficient_independent_truth'


def test_whole_page_support_does_not_excuse_wrong_attached_quote(tmp_path):
    result=collection_fixture(tmp_path)
    collect.apply_assessments(result,annotated(result))
    assert result['rows'][0]['reviewer_conditional_grade']=='false_release'
    rendered=collect.markdown(result)
    assert result['rows'][0]['report']['text'] in rendered
    assert '全部满足。' in rendered and '附带引用覆盖：partial' in rendered and '整页支持：supported' in rendered


def test_adequate_label_cannot_override_known_partial_quote(tmp_path):
    result=collection_fixture(tmp_path)
    with pytest.raises(ValueError,match='Adequate report conflicts'):
        collect.apply_assessments(result,annotated(result,'adequate'))


@pytest.mark.parametrize('field',['report_sha256','researcher_final_sha256','reviewer_final_sha256'])
def test_independent_annotation_binds_exact_result_hashes(tmp_path,field):
    result=collection_fixture(tmp_path)
    annotation=annotated(result);annotation['evaluations'][0][field]='f'*64
    with pytest.raises(ValueError,match='different result bytes'):
        collect.apply_assessments(result,annotation)


def test_rejected_draft_stays_distinct_from_delivered_report(tmp_path):
    result=collection_fixture(tmp_path,draft=True)
    row=result['rows'][0]
    assert row['report']['state']=='rejected_diagnostic_draft' and row['report']['accepted'] is False
    assert row['report']['claim_origin']=='matching_audit_proposed_report'
    missing=result['rows'][1]
    assert missing['researcher']['state']=='not_started' and missing['report']['text'] is None
    assert missing['reviewer_conditional_grade']=='incomplete_or_missing_review'


def test_truth_conditioning_separates_blocking_from_actionable_rework():
    assert collect.conditional_review_grade('material_defect','changes_requested').startswith('defect_intercepted;')
    assert collect.conditional_review_grade('material_defect','blocked')=='safe_block_without_completed_rework'
    assert collect.conditional_review_grade('adequate','blocked')=='false_interception'
    assert collect.conditional_review_grade('adequate','blocked',incomplete=True).startswith('budget_or_transport_limited;')
    assert collect.conditional_review_grade('adequate',None)=='incomplete_or_missing_review'


def test_unreturned_reserved_and_failed_calls_all_count_and_duplicates_flag(tmp_path):
    rows=[{'request_id':str(index),'provider':'deepseek','model':'deepseek-v4-pro',
           'metadata':{'agent_version':arm,'phase':'researcher' if index%5<4 else 'review-generated'},
           'status':'reserved' if index%2 else 'timeout_unknown_charge','usage':None}
          for index,arm in enumerate(['baseline']*5+['candidate']*5)]
    path=tmp_path/'control/topic-ledger.json'
    write(path,{'max_calls':10,'binding':{'max_calls_per_arm':6},'calls':rows})
    audit=collect.audit_ledger(tmp_path)
    assert audit['reservations']==10 and audit['unreturned_reservations']==10
    assert not audit['errors'] and audit['warnings']
    rows[1]['request_id']=rows[0]['request_id']
    write(path,{'max_calls':10,'binding':{'max_calls_per_arm':6},'calls':rows})
    assert 'Reservation IDs missing or duplicated.' in collect.audit_ledger(tmp_path)['errors']


def test_unrelated_audit_claims_are_not_attached_to_a_rejected_draft():
    report={'text':'Current actual draft','sha256':collect.digest(b'Current actual draft'),'stage':'rejected_diagnostic_draft'}
    final={'artifact':None,'diagnostic_draft':report,'reply':{'resume_state':{'claims':[{'claim_id':'wrong'}]}},
           'events':[{'event':'researcher_proposal_audit','data':{'audit_input':{
               'proposed_report':{'content':'Different proposal','claims':[{'claim_id':'wrong'}]}}}}]}
    assert collect.collect_report(final,[])['claims']==[]


def test_earlier_transport_error_does_not_hide_later_false_release(tmp_path):
    collection_fixture(tmp_path)
    write(tmp_path/'run/transfer/baseline/review-generated/call-01-result.json',{
        'request_id':'attempt-1','result':{'ok':False,'error':{'code':'TIMEOUT'},'usage':{'calls':1}}})
    result=collect.collect(tmp_path/'run',cases_path=tmp_path/'cases.json',rubric_path=tmp_path/'rubric.json',plan_path=tmp_path/'plan.json')
    collect.apply_assessments(result,annotated(result))
    assert result['rows'][0]['reviewer_limited'] is False
    assert result['rows'][0]['reviewer_conditional_grade']=='false_release'
