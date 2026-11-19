"""Final allowance includes both immutable predecessor ledgers and no refunds."""
import io
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/local'))
import support_rework_binding_followup as followup
import support_rework_binding_worker as worker
from evo_ma.contracts import Budget, ModelResult


def ledger(tmp_path,mode='python'):
    rule=followup.MODES[mode];records=[]
    for index,count in enumerate(rule['counts']):
        path=tmp_path/f'prior-{index}.json'
        if not path.exists():
            path.write_text(json.dumps({'calls':[{'status':'ok'} for _ in range(count)],'binding':{'case_id':rule['case']}}))
        records.append({'path':str(path),'sha256':followup.base.sha_file(path),'count':count})
    binding={'mode':mode,'case_id':rule['case'],'predecessors':records,'new_max_calls':10-sum(rule['counts'])}
    return followup.FinalLedger(tmp_path/'final/ledger.json',binding)


def reserve(current):
    return current.reserve(100,'deepseek',followup.base.MODEL,{'agent_version':'candidate',
        'provider_route':'deepseek','generation_parameters':followup.base.parameters()})


@pytest.mark.parametrize('mode,cap',[('w3c',1),('python',2)])
def test_combined_three_round_cap_survives_restart_and_retains_unknown_charge(tmp_path,mode,cap):
    first=ledger(tmp_path,mode);prior=[Path(row['path']).read_bytes() for row in first.binding['predecessors']]
    for _ in range(cap):reserve(ledger(tmp_path,mode))
    with pytest.raises(ValueError,match='exhausted'):reserve(ledger(tmp_path,mode))
    assert len(first._read()['calls'])==cap and first.verify_predecessors()+cap==10
    assert [Path(row['path']).read_bytes() for row in first.binding['predecessors']]==prior


@pytest.mark.parametrize('predecessor',[0,1])
def test_either_prior_ledger_change_blocks_next_reservation(tmp_path,predecessor):
    current=ledger(tmp_path);reserve(current)
    path=Path(current.binding['predecessors'][predecessor]['path'])
    value=json.loads(path.read_text());value['calls'][0]['status']='changed';path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='predecessor ledger changed'):reserve(current)
    assert len(current._read()['calls'])==1


@pytest.mark.parametrize('mode,cap',[('w3c',1),('python',2)])
def test_failed_http_calls_not_refunded_and_no_hidden_retry(tmp_path,mode,cap):
    current=ledger(tmp_path,mode);count=[]
    def fail(request):
        count.append(1);return httpx.Response(503,content=b'offline')
    client=followup.base.FixedClient('synthetic-key',current,transport=httpx.MockTransport(fail))
    outputs=[client.generate_json([{'role':'user','content':'Public original report'}],{},Budget()) for _ in range(cap+1)]
    assert len(count)==cap and len(current._read()['calls'])==cap and outputs[-1].usage.calls==0
    assert all(output.usage.calls==1 for output in outputs[:-1])


def test_final_allowance_cannot_drop_the_diagnostic_predecessor(tmp_path):
    current=ledger(tmp_path)
    binding={**current.binding,'predecessors':current.binding['predecessors'][:1],'new_max_calls':4}
    with pytest.raises(ValueError,match='fixed final topic allowance'):
        followup.FinalLedger(tmp_path/'bad/ledger.json',binding)


def test_latest_model_result_is_replayed_verbatim_without_http(monkeypatch,capsys):
    prior=ModelResult(ok=True,content={'actual':'latest bad review'}).model_dump(mode='json')
    bridge=worker.Bridge(prior)
    assert bridge.generate_json([],{},Budget()).model_dump(mode='json')==prior
    assert bridge.replayed==1 and capsys.readouterr().out==''
    repair=ModelResult(ok=True,content={'actual':'new repair'}).model_dump(mode='json')
    monkeypatch.setattr(sys,'stdin',io.StringIO(json.dumps(repair)+'\n'))
    assert bridge.generate_json([{'role':'user','content':'Repair original review'}],{},Budget()).content==repair['content']
    assert json.loads(capsys.readouterr().out)['type']=='model_request'
    assert bridge.replayed==1
