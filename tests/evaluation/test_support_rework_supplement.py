"""Supplement remains separate and cannot reuse or refund original quota."""
import io
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/local'))
import support_rework_supplement as supplement
import support_rework_supplement_worker as worker
from evo_ma.contracts import Budget, ModelResult


def ledger(tmp_path,mode='java-audit'):
    topic=supplement.MODES[mode]
    source=tmp_path/'original.json'
    if not source.exists():
        source.write_text(json.dumps({'calls':[{'status':'ok'} for _ in range(8)],'binding':{'case_id':topic}}))
    binding={'case_id':topic,'original_count':8,'supplement_max_calls':2,'combined_topic_max_calls':10,
        'original_ledger_sha256':supplement.base.sha_file(source),'mode':mode}
    return supplement.SupplementLedger(tmp_path/'new/ledger.json',binding,original_path=source)


def reserve(current):
    return current.reserve(100,'deepseek',supplement.base.MODEL,{'agent_version':'candidate',
        'provider_route':'deepseek','generation_parameters':supplement.base.parameters()})


def test_supplement_caps_two_across_restart_and_retains_unreturned_attempts(tmp_path):
    first=ledger(tmp_path);original=first.original_path.read_bytes()
    reserve(first)
    second=ledger(tmp_path);reserve(second)
    with pytest.raises(ValueError,match='budget exhausted'):
        reserve(ledger(tmp_path))
    assert len(second._read()['calls'])==2
    assert first.original_path.read_bytes()==original


@pytest.mark.parametrize('change_count',[True,False])
def test_any_original_ledger_mutation_blocks_next_reservation(tmp_path,change_count):
    current=ledger(tmp_path);reserve(current)
    data=json.loads(current.original_path.read_text())
    if change_count:data['calls'].append({'status':'reserved'})
    else:data['calls'][0]['status']='changed'
    current.original_path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='Original topic ledger changed'):
        reserve(current)
    assert len(current._read()['calls'])==1


def test_actual_error_attempts_count_once_each_and_third_does_not_send(tmp_path):
    current=ledger(tmp_path);attempts=[]
    def fail(request):
        attempts.append(1)
        return httpx.Response(503,content=b'offline')
    client=supplement.base.FixedClient('synthetic-key',current,transport=httpx.MockTransport(fail))
    results=[client.generate_json([{'role':'user','content':'Public diagnostic'}],{},Budget()) for _ in range(3)]
    assert len(attempts)==2 and len(current._read()['calls'])==2
    assert [result.usage.calls for result in results]==[1,1,0]
    assert results[-1].error.code=='BUDGET_EXCEEDED'


def test_wrong_original_count_or_case_is_not_a_new_budget_authorization(tmp_path):
    current=ledger(tmp_path)
    with pytest.raises(ValueError,match='original count'):
        supplement.SupplementLedger(tmp_path/'other.json',{**current.binding,'original_count':7},original_path=current.original_path)
    with pytest.raises(ValueError):
        supplement.SupplementLedger(tmp_path/'other.json',{**current.binding,'case_id':'different'},original_path=current.original_path)


def test_archived_first_result_replays_without_bridge_request_then_only_repair_is_sent(monkeypatch,capsys):
    original=ModelResult(ok=True,content={'unchanged':'original model response'}).model_dump(mode='json')
    bridge=worker.Bridge(original)
    first=bridge.generate_json([{'role':'user','content':'New prompt'}],{},Budget())
    assert first.model_dump(mode='json')==original and capsys.readouterr().out=='' and bridge.replays==1
    repair=ModelResult(ok=True,content={'repair':'actual new response'}).model_dump(mode='json')
    monkeypatch.setattr(sys,'stdin',io.StringIO(json.dumps(repair)+'\n'))
    second=bridge.generate_json([{'role':'user','content':'Bounded repair'}],{},Budget())
    packet=json.loads(capsys.readouterr().out)
    assert packet['type']=='model_request' and packet['messages'][0]['content']=='Bounded repair'
    assert second.content=={'repair':'actual new response'} and bridge.replays==1


def test_python_two_phases_share_four_remaining_calls_with_two_per_phase(tmp_path):
    source=tmp_path/'python-original.json'
    source.write_text(json.dumps({'calls':[{'status':'ok'} for _ in range(6)],
        'binding':{'case_id':'python_named_temporary_file'}}))
    binding={'case_id':'python_named_temporary_file','original_count':6,'supplement_max_calls':4,
        'combined_topic_max_calls':10,'original_ledger_sha256':supplement.base.sha_file(source),
        'phase_caps':{'python-audit':2,'python-review':2}}
    shared=tmp_path/'shared/ledger.json'
    audit=supplement.SupplementLedger(shared,binding,original_path=source,phase='python-audit')
    reserve(audit);reserve(audit)
    with pytest.raises(ValueError,match='budget exhausted'):reserve(audit)
    review=supplement.SupplementLedger(shared,binding,original_path=source,phase='python-review')
    reserve(review);reserve(review)
    with pytest.raises(ValueError,match='budget exhausted'):reserve(review)
    assert len(review._read()['calls'])==4
    assert [row['metadata']['phase'] for row in review._read()['calls']]==['python-audit']*2+['python-review']*2
    assert supplement.base.sha_file(source)==binding['original_ledger_sha256']


def test_python_phase_cannot_claim_remaining_audit_capacity_for_more_reviews(tmp_path):
    source=tmp_path/'python-original.json'
    source.write_text(json.dumps({'calls':[{} for _ in range(6)],'binding':{'case_id':'python_named_temporary_file'}}))
    binding={'case_id':'python_named_temporary_file','original_count':6,'supplement_max_calls':4,
        'combined_topic_max_calls':10,'original_ledger_sha256':supplement.base.sha_file(source),
        'phase_caps':{'python-audit':2,'python-review':2}}
    review=supplement.SupplementLedger(tmp_path/'shared/ledger.json',binding,original_path=source,phase='python-review')
    reserve(review);reserve(review)
    with pytest.raises(ValueError,match='budget exhausted'):reserve(review)
    assert len(review._read()['calls'])==2
