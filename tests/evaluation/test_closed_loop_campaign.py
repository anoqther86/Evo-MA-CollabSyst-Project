"""Zero-network tests for quota persistence, real-byte lineage and amendments."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'scripts/local'))
import closed_loop_controller as ctl
import closed_loop_run as runner
from evo_ma.agents.requirements import human_requirement_control, requirement_fingerprint
from evo_ma.contracts import AgentContext, Budget, TaskInput


def public_case():
    return {'id':'amendment','goal':'Explain separate asynchronous outcomes, without implementation.',
        'acceptance':['Keep each outcome and input order.'],
        'sources':[{'url':'https://example.org/reference','title':'Reference','text':'All tasks settle. Input order is preserved. Empty iterable: already fulfilled. Nonempty: asynchronously fulfilled.',
            'status':'fetched','partial':False,'source_origin':'offline_test_fixture','retrieved_at':'2026-11-19T00:00:00Z'}],
        'simulated_human_amendment':{'message_id':'timing-amendment','content':'Also distinguish empty and nonempty fulfillment timing.',
            'acceptance':['Explain both empty and nonempty timing.']}}


def final_report(text,accepted=True):
    selected={'text':text,'sha256':hashlib.sha256(text.encode()).hexdigest(),
              'stage':'accepted_write_only' if accepted else 'rejected_diagnostic_draft'}
    return {'artifact':selected if accepted else None,'diagnostic_draft':None if accepted else selected}


def metadata():
    return {'agent_version':'candidate','provider_route':'deepseek','generation_parameters':ctl.base.parameters()}


def reserve(ledger):
    return ledger.reserve(100,'deepseek',ctl.base.MODEL,metadata())


def test_atomic_ten_attempt_cap_persists_across_all_phases_and_failed_calls(tmp_path):
    path=tmp_path/'ledger.json'; binding=ctl.binding('topic','a'*64,'b'*64)
    ids=[]
    for phase,count in [('generate',4),('review-initial',2),('revise',2),('review-final',2)]:
        ledger=ctl.TopicLedger(path,binding,phase,ctl.phase_cap(phase,len(ids)))
        for _ in range(count):
            ids.append(reserve(ledger))  # Unfinished/crashed calls are deliberately never refunded.
    assert len(json.loads(path.read_text())['calls'])==10
    with pytest.raises(ValueError,match='quota'):
        reserve(ctl.TopicLedger(path,binding,'review-final',2))
    with pytest.raises(ValueError,match='No capacity'):
        ctl.phase_cap('revise',10)
    assert len(set(ids))==10


def test_generate_cannot_consume_future_review_revision_capacity(tmp_path):
    ledger=ctl.TopicLedger(tmp_path/'ledger.json',ctl.binding('topic','a'*64,'b'*64),'generate',4)
    for _ in range(4):reserve(ledger)
    with pytest.raises(ValueError):reserve(ledger)
    assert ctl.phase_cap('review-initial',4)==2
    assert ctl.phase_cap('revise',4)==4
    assert ctl.phase_cap('review-final',8)==2


def test_optional_historical_review_shares_ten_call_ledger_without_reset(tmp_path):
    path=tmp_path/'ledger.json'; binding=ctl.binding('topic','a'*64,'b'*64)
    for phase in ('generate','review-initial','revise','review-final','review-regression'):
        ledger=ctl.TopicLedger(path,binding,phase,2)
        reserve(ledger);reserve(ledger)
    assert len(json.loads(path.read_text())['calls'])==10
    with pytest.raises(ValueError):reserve(ctl.TopicLedger(path,binding,'review-regression',2))
    assert ctl.phase_cap('review-regression',8)==2


def test_frozen_historical_cases_are_exact_old_model_reports():
    for case_id,(relative,sha) in runner.HISTORICAL.items():
        assert ctl.base.sha_file(REPO/relative)==sha
        assert case_id in {'python_named_temporary_file','java_synchronized_iteration'}
    assert 'javascript_allsettled' not in runner.HISTORICAL


def test_actual_mock_http_errors_count_not_just_successful_completions(tmp_path):
    calls=[]
    def failed(request):
        calls.append(request)
        return httpx.Response(503,json={'error':{'message':'unavailable'}})
    ledger=ctl.TopicLedger(tmp_path/'ledger.json',ctl.binding('topic','a'*64,'b'*64),'generate',4)
    client=ctl.base.FixedClient('test-key-not-real',ledger,transport=httpx.MockTransport(failed))
    for _ in range(4):
        result=client.generate_json([{'role':'user','content':'offline fake request'}],{'type':'object'},Budget())
        assert not result.ok
    fifth=client.generate_json([{'role':'user','content':'offline fake request'}],{'type':'object'},Budget())
    assert not fifth.ok
    assert len(calls)==4
    assert len(json.loads(ledger.path.read_text())['calls'])==4


def test_changed_report_written_to_same_logical_file_then_freshly_read(tmp_path):
    case=public_case()
    v1=runner.materialize(final_report('Original report: outcomes and input order.'),tmp_path,1)
    first=runner.task_context(case,'reviewer','2026-11-19',amended=True,artifact=v1)
    actual_reply={'kind':'submit','payload':{'result_type':'review','verdict':'changes_requested',
        'issues':[{'description':'Missing new timing requirement.','suggested_fix':'Add separately cited empty and nonempty cases.'}]}}
    feedback=runner.feedback_record({'reply':actual_reply},v1)
    revision=runner.task_context(case,'researcher','2026-11-19',amended=True,artifact=v1,feedback=feedback)
    received=next(row for row in revision['context']['messages'] if row['sender']=='reviewer')
    assert json.loads(received['content'])==actual_reply
    v2=runner.materialize(final_report('Revised report: outcomes, order, empty already fulfilled, nonempty asynchronously fulfilled.'),tmp_path,2,previous=v1)
    rereview=runner.task_context(case,'reviewer','2026-11-19',amended=True,artifact=v2)
    assert v2['bytes_changed'] and v2['artifact_ref']['version']==2
    assert (tmp_path/'workspace/research.md').read_text()==Path(v2['path']).read_text()
    assert Path(v1['path']).read_text().startswith('Original')
    for packet,version in [(first,1),(rereview,2)]:
        reads=[row for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read']
        assert len(reads)==1 and reads[0]['payload']['data']['artifact_ref']['version']==version
    assert rereview['context']['resume_state']=={}
    assert not any(row['sender']=='reviewer' for row in rereview['context']['messages'])


def test_simulated_amendment_changes_both_roles_effective_requirements(tmp_path):
    case=public_case()
    artifact=runner.materialize(final_report('Old narrower report.'),tmp_path,1)
    for role in ('researcher','reviewer'):
        old=runner.task_context(case,role,'2026-11-19',artifact=artifact)
        new=runner.task_context(case,role,'2026-11-19',artifact=artifact,amended=True)
        oldtask,oldcontext=TaskInput.model_validate(old['task']),AgentContext.model_validate(old['context'])
        task,context=TaskInput.model_validate(new['task']),AgentContext.model_validate(new['context'])
        assert requirement_fingerprint(task,context)!=requirement_fingerprint(oldtask,oldcontext)
        control=human_requirement_control(task,context)
        assert control['requests'][0]['message_id']=='timing-amendment'
        assert control['requests'][0]['controller_applied'] is True
        assert task.acceptance[-1]=='Explain both empty and nonempty timing.'


def test_reject_stale_feedback_external_mutation_and_fake_hash(tmp_path):
    case=public_case(); v1=runner.materialize(final_report('actual bytes'),tmp_path,1)
    bad=runner.feedback_record({'reply':{'kind':'fail'}},v1); bad['reviewed_sha256']='f'*64
    with pytest.raises(ValueError,match='Feedback'):
        runner.task_context(case,'researcher','2026-11-19',artifact=v1,feedback=bad)
    (tmp_path/'workspace/research.md').write_text('unexpected external change')
    with pytest.raises(ValueError,match='outside'):
        runner.materialize(final_report('new bytes'),tmp_path,2,previous=v1)
    badfinal=final_report('literal');badfinal['artifact']['sha256']='a'*64
    with pytest.raises(ValueError,match='hash mismatch'):
        runner.materialize(badfinal,tmp_path,1)


def test_rejected_draft_remains_diagnostic_and_not_accepted(tmp_path):
    v1=runner.materialize(final_report('real but rejected model draft',accepted=False),tmp_path,1)
    assert not v1['accepted'] and v1['stage']=='rejected_diagnostic_draft'
    assert not v1['is_control_report'] and not v1['exported'] and not v1['submitted']


def test_public_packets_do_not_contain_independent_rubric(tmp_path):
    packet=runner.task_context(public_case(),'researcher','2026-11-19')
    encoded=json.dumps(packet)
    for private_key in ('rubric','whole_claim_support','review_false_release','rework_success'):
        assert private_key not in encoded
    assert 'simulated_human_amendment' not in encoded
