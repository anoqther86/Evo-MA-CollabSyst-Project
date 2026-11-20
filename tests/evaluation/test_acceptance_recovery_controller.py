"""Authorized +4 accounting and real local guarded write/read/re-review mechanics."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import httpx
import pytest

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'scripts/local'))
import acceptance_recovery_controller as ctl
import acceptance_recovery_worker as worker
from test_exact_draft_critic_recovery import scripted_pass
from evo_ma.contracts import Budget, ModelResult, ModelUsage


def original_ledger():
    return ctl.base.load_object(ctl.prior.REPORT/'results/http-ledger-after.json')


def amended(tmp_path):
    old=original_ledger();path=tmp_path/'ledger.json';ctl.base.save(path,old)
    record=ctl.amendment('a'*64,'b'*64,'c'*64)
    ctl.apply_amendment(path,old,record)
    return old,path,record


def metadata(phase):return {'agent_version':'candidate','provider_route':'deepseek','generation_parameters':ctl.parameters(phase)}


def test_explicit_additive_amendment_preserves_original_ten_binding_and_charges(tmp_path):
    old,path,record=amended(tmp_path)
    current=ctl.base.load_object(path)
    assert current['calls']==old['calls'] and current['binding']==old['binding']
    assert current['max_calls']==14 and current['quota_amendments']==[record]
    assert sum(row['status']=='timeout_unknown_charge' for row in current['calls'])==2
    for phase in ('critic','reviewer'):
        ledger=ctl.RecoveryLedger(path,old,record,phase)
        for _ in range(2):ledger.reserve(100,'deepseek',ctl.base.MODEL,metadata(phase))
        with pytest.raises(ValueError):ledger.reserve(100,'deepseek',ctl.base.MODEL,metadata(phase))
    assert len(ctl.base.load_object(path)['calls'])==14
    with pytest.raises(ValueError):ctl.apply_amendment(path,old,record)


def test_authorization_tamper_and_old_entry_changes_fail_closed(tmp_path):
    old,path,record=amended(tmp_path);ledger=ctl.RecoveryLedger(path,old,record,'critic')
    data=ctl.base.load_object(path);data['quota_amendments'][0]['authorization_sha256']='f'*64
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):ledger.reserve(100,'deepseek',ctl.base.MODEL,metadata('critic'))
    data['quota_amendments']=[record];data['calls'][0]['status']='tampered';path.write_text(json.dumps(data))
    with pytest.raises(ValueError):ledger.reserve(100,'deepseek',ctl.base.MODEL,metadata('critic'))


@pytest.mark.parametrize('phase,limit',[('critic',16384),('reviewer',8192)])
def test_real_mock_request_profile_and_timeout_match_authorized_phase(tmp_path,phase,limit):
    old,path,record=amended(tmp_path);seen=[]
    def answer(request):
        body=json.loads(request.content);seen.append(body)
        assert body['max_tokens']==limit and body['reasoning_effort']=='low' and body['thinking']=={'type':'enabled'}
        assert 'temperature' not in body and request.extensions['timeout']['read']==180
        return httpx.Response(200,json={'model':ctl.base.MODEL,'choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
    ledger=ctl.RecoveryLedger(path,old,record,phase)
    client=ctl.PhaseClient('fake-local-only-key',ledger,transport=httpx.MockTransport(answer))
    result=client.generate_json([{'role':'user','content':'local mock'}],{'type':'object'},Budget(remaining_seconds=180))
    assert result.ok and len(seen)==1 and len(ctl.base.load_object(path)['calls'])==11


class QueueModel:
    def __init__(self,rows):self.rows=rows;self.calls=0
    def generate_json(self,messages,schema,budget):
        row=self.rows[self.calls];self.calls+=1
        return ModelResult(ok=True,content=deepcopy(row),usage=ModelUsage())


def accepted_fixture():
    bundle=ctl.replay.bundle();model=QueueModel([scripted_pass(bundle)])
    result=worker.run({'phase':'critic','bundle':bundle},model)
    assert result['accepted_action'] and model.calls==1 and result['author_replays']==2
    return bundle,result


def test_mock_end_to_end_fresh_critic_real_cas_write_version3_and_fresh_two_call_reviewer(tmp_path):
    bundle,result=accepted_fixture()
    old_v2=ctl.prior.REPORT/'results/version-2-research.md';old_hash=ctl.base.sha_file(old_v2)
    v1=ctl.prior.original.REPORT/'results/http_response_cache_directives/version-1/research.md'
    expected=bundle['author_results'][1]['content']['payload']['arguments']['expected_sha256']
    ctl.stage_predecessor(tmp_path,v1,expected)
    delivered=ctl.deliver_accepted(tmp_path,result,bundle)
    assert delivered['artifact_ref']['version']==3 and delivered['artifact_ref']['artifact_id']=='research-brief'
    assert delivered['accepted'] and not delivered['historical_version2_relabelled']
    assert ctl.base.sha_file(tmp_path/'workspace/research.md')==ctl.replay.EXPECTED_DRAFT_SHA
    assert ctl.base.sha_file(old_v2)==old_hash
    case=ctl.base.load_object(ctl.prior.original.CASES)['cases'][0]
    packet=ctl.prior.original.packet_for(case,'reviewer',bundle['packet']['as_of'],amended=True,artifact=delivered)
    packet['phase']='reviewer'
    reads=[row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read']
    assert len(reads)==1 and reads[0]['artifact_ref']['version']==3 and reads[0]['text']==bundle['draft']['text']
    assert packet['context']['resume_state']=={} and not any(row['sender']=='reviewer' for row in packet['context']['messages'])
    class FreshModel:
        calls=0
        def generate_json(self,messages,schema,budget):
            self.calls+=1;data=json.loads(messages[-1]['content'])
            if self.calls==1:
                assert set(data)=={'pairs','fragment_catalog'}
                pairs={row['claim_id']:row for row in data['pairs']}
                content={'checks':[{'fragment_id':row['fragment_id'],'assessment':'supported',
                    'quote_excerpt':pairs[row['claim_id']]['attached_quote'][:200],'reason':'Scripted mechanics fixture only.'} for row in data['fragment_catalog']]}
            else:
                assert data['context']['observations'][0]['payload']['data']['artifact_ref']['version']==3
                content={'summary':'Scripted current-artifact mechanics check.','criteria':[{'criterion_index':i,'assessment':'supported',
                    'rationale':'Scripted mechanics fixture.','counterevidence':'Scripted checks of current artifact only.'} for i in range(len(packet['task']['acceptance']))],
                    'issues':[],'human_decisions':[{'message_id':row['message_id'],'disposition':'applied',
                        'rationale':'Controller-applied current amendment.','effect':'Review current amended criteria.'} for row in packet['context']['messages'] if row['sender']=='human'],
                    'clarification_question':None}
            return ModelResult(ok=True,content=content,usage=ModelUsage())
    model=FreshModel();review=worker.run(packet,model)
    assert model.calls==2 and review['reply']['payload']['verdict']=='pass'
    # This is a local scripted mechanical transaction, never a live accuracy result.


def test_stale_staging_or_missing_fresh_acceptance_cannot_deliver(tmp_path):
    bundle,result=accepted_fixture();v1=ctl.prior.original.REPORT/'results/http_response_cache_directives/version-1/research.md'
    expected=bundle['author_results'][1]['content']['payload']['arguments']['expected_sha256']
    target=ctl.stage_predecessor(tmp_path,v1,expected);target.write_text('unexpected newer file')
    with pytest.raises(ValueError,match='Compare-and-write'):ctl.deliver_accepted(tmp_path,result,bundle)
    result['accepted_action']=False
    with pytest.raises(ValueError,match='No real'):ctl.deliver_accepted(tmp_path,result,bundle)
    assert not (tmp_path/'version-3').exists()


def test_prepare_checks_frozen_historical_sources_not_just_internal_consistency():
    proposal=ctl.base.load_object(ctl.PROPOSAL);assert ctl.verify_proposal_sources(proposal)['draft']['sha256']==ctl.replay.EXPECTED_DRAFT_SHA
    changed=deepcopy(proposal);key=next(iter(changed['frozen_sources']));changed['frozen_sources'][key]='f'*64
    with pytest.raises(ValueError,match='Approved historical'):ctl.verify_proposal_sources(changed)
