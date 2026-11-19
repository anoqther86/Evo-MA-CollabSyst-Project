"""Timeout continuation preserves failed attempts and the original topic cap."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import httpx
import pytest

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'scripts/local'))
import closed_loop_timeout_recovery as run
from evo_ma.contracts import Budget


def predecessor():return run.base.load_object(run.ARCHIVE)
def meta():return {'agent_version':'candidate','provider_route':'deepseek','generation_parameters':run.http_parameters()}


def test_original_five_plus_revision_three_and_final_two_never_exceeds_ten(tmp_path):
    old=predecessor();path=tmp_path/'ledger.json';path.write_bytes(run.ARCHIVE.read_bytes())
    assert len(old['calls'])==5 and sum(row['status']=='timeout_unknown_charge' for row in old['calls'])==2
    revision=run.ContinuationLedger(path,predecessor=old,phase='revise',plan_sha='a'*64,image_sha='b'*64)
    for _ in range(3):revision.reserve(100,'deepseek',run.base.MODEL,meta())
    with pytest.raises(ValueError):revision.reserve(100,'deepseek',run.base.MODEL,meta())
    final=run.ContinuationLedger(path,predecessor=old,phase='review-final',plan_sha='a'*64,image_sha='b'*64)
    for _ in range(2):final.reserve(100,'deepseek',run.base.MODEL,meta())
    with pytest.raises(ValueError):final.reserve(100,'deepseek',run.base.MODEL,meta())
    current=json.loads(path.read_text())
    assert len(current['calls'])==10 and current['calls'][:5]==old['calls'] and current['binding']==old['binding']
    assert sum(row['metadata']['phase']=='revise' for row in current['calls'])==4


def test_replayed_revision_input_changes_only_time_allowance():
    old=run.base.load_object(run.original.REPORT/'results/http_response_cache_directives/revise/public/input.json')
    new=run.extend_budget(old)
    assert new['context']['remaining_budget']['remaining_seconds']==600
    new['context']['remaining_budget']['remaining_seconds']=old['context']['remaining_budget']['remaining_seconds']
    assert new==old


def test_new_bridge_uses180_while_original_still60_and_shape_checks_remain():
    packet={'type':'model_request','messages':[{'role':'user','content':'offline'}],'schema':{'type':'object'},
            'budget':Budget(remaining_seconds=600).model_dump(mode='json')}
    assert run.validate_long_request(packet)[2].remaining_seconds==180
    assert run.base.validate_request(packet)[2].remaining_seconds==60
    assert run.long_bridge.__globals__['validate_request'] is run.validate_long_request
    assert run.base.run_worker.__globals__['validate_request'] is run.base.validate_request
    bad=deepcopy(packet);bad['unexpected']='forbidden'
    with pytest.raises(ValueError):run.validate_long_request(bad)


def test_actual_mock_request_keeps_profile_but_uses180_timeout(tmp_path):
    old=predecessor();path=tmp_path/'ledger.json';path.write_bytes(run.ARCHIVE.read_bytes());bodies=[]
    def answer(request):
        bodies.append(json.loads(request.content))
        assert request.extensions['timeout']['read']==180
        return httpx.Response(200,json={'model':run.base.MODEL,'choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':20,'completion_tokens':15,'total_tokens':35}})
    ledger=run.ContinuationLedger(path,predecessor=old,phase='revise',plan_sha='a'*64,image_sha='b'*64)
    client=run.LongClient('fake-local-only-key',ledger,transport=httpx.MockTransport(answer))
    result=client.generate_json([{'role':'user','content':'Offline mechanical test.'}],{'type':'object'},Budget(remaining_seconds=180))
    assert result.ok and len(bodies)==1
    assert {key:value for key,value in bodies[0].items() if key!='messages'}==run.http_parameters()
    appended=json.loads(path.read_text())['calls'][5]
    assert appended['metadata']['provider_timeout_s']==180 and appended['metadata']['role_remaining_seconds']==600
