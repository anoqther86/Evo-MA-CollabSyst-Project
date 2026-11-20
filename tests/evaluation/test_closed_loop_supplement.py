"""Supplementary quotas preserve original Java accounting; HTTP has new profile."""
import json
from pathlib import Path
import sys

import httpx
import pytest

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'scripts/local'))
import closed_loop_supplement_run as run
from closed_loop_supplement_ledger import JavaSupplementLedger, HTTPTopicLedger, ThinkingClient, http_parameters
from evo_ma.contracts import Budget, TaskInput, AgentContext
from evo_ma.agents.requirements import human_requirement_control


def test_java_appends_two_exactly_without_reset_or_rebinding(tmp_path):
    original=run.base.load_object(run.JAVA_ARCHIVE);path=tmp_path/'topic-ledger.json'
    path.write_bytes(run.JAVA_ARCHIVE.read_bytes())
    ledger=JavaSupplementLedger(path,predecessor=original,image_sha='a'*64,supplement_sha='b'*64)
    metadata={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':run.base.parameters()}
    for _ in range(2):ledger.reserve(100,'deepseek',run.base.MODEL,metadata)
    current=json.loads(path.read_text())
    assert current['binding']==original['binding'] and current['calls'][:7]==original['calls']
    assert len(current['calls'])==9
    assert all(row['metadata']['execution_image_sha256']=='a'*64 for row in current['calls'][7:])
    with pytest.raises(ValueError):ledger.reserve(100,'deepseek',run.base.MODEL,metadata)
    fresh=JavaSupplementLedger(path,predecessor=original,image_sha='a'*64,supplement_sha='b'*64)
    with pytest.raises(ValueError):fresh.reserve(100,'deepseek',run.base.MODEL,metadata)


def test_java_rejects_changed_prior_entry_and_different_new_image(tmp_path):
    original=run.base.load_object(run.JAVA_ARCHIVE);path=tmp_path/'ledger.json';path.write_bytes(run.JAVA_ARCHIVE.read_bytes())
    meta={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':run.base.parameters()}
    ledger=JavaSupplementLedger(path,predecessor=original,image_sha='a'*64,supplement_sha='b'*64)
    ledger.reserve(100,'deepseek',run.base.MODEL,meta)
    with pytest.raises(ValueError,match='Unknown'):
        JavaSupplementLedger(path,predecessor=original,image_sha='c'*64,supplement_sha='b'*64).reserve(100,'deepseek',run.base.MODEL,meta)
    current=json.loads(path.read_text());current['calls'][0]['status']='tampered';path.write_text(json.dumps(current))
    with pytest.raises(ValueError,match='Original Java calls changed'):
        ledger.reserve(100,'deepseek',run.base.MODEL,meta)


def test_http_actual_mock_body_profile_and_reasoning_telemetry(tmp_path):
    bodies=[]
    def answer(request):
        body=json.loads(request.content);bodies.append(body)
        assert request.url==httpx.URL('https://api.deepseek.com/chat/completions')
        return httpx.Response(200,json={'model':'deepseek-v4-pro','choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':20,'completion_tokens':15,'total_tokens':35,
                'completion_tokens_details':{'reasoning_tokens':10},'prompt_cache_hit_tokens':8,'prompt_cache_miss_tokens':12}})
    ledger=HTTPTopicLedger(tmp_path/'ledger.json',{'profile':'new-http-test'},'generate',4)
    client=ThinkingClient('fake-local-test-key',ledger,transport=httpx.MockTransport(answer))
    result=client.generate_json([{'role':'user','content':'Offline mechanical fixture.'}],{'type':'object'},Budget())
    assert result.ok and len(bodies)==1
    actual={key:value for key,value in bodies[0].items() if key!='messages'}
    assert actual==http_parameters()
    assert actual['max_tokens']==8192 and actual['thinking']=={'type':'enabled'} and actual['reasoning_effort']=='low'
    assert 'temperature' not in actual and client.settings.timeout_s==60
    row=json.loads(ledger.path.read_text())['calls'][0]
    assert row['metadata']['generation_parameters']==actual and row['reasoning_tokens']==10
    assert row['cache_usage']['hit_tokens']==8 and row['cache_usage']['miss_tokens']==12
    assert run.base.parameters()['max_tokens']==4096 and run.base.parameters()['thinking']=={'type':'disabled'}


def test_http_ten_cap_errors_reserved_and_future_capacity_persist(tmp_path):
    path=tmp_path/'ledger.json';binding={'profile':'http-new-case'}
    meta={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':http_parameters()}
    for phase,count in [('generate',4),('review-initial',2),('revise',2),('review-final',2)]:
        ledger=HTTPTopicLedger(path,binding,phase,count)
        for _ in range(count):ledger.reserve(100,'deepseek',run.base.MODEL,meta)
    with pytest.raises(ValueError):HTTPTopicLedger(path,binding,'review-final',2).reserve(100,'deepseek',run.base.MODEL,meta)
    assert len(json.loads(path.read_text())['calls'])==10


def test_new_http_topic_and_simulated_change_have_distinct_current_scope():
    case=run.base.load_object(run.CASES)['cases'][0]
    assert case['id']=='http_response_cache_directives'
    for role in ('researcher','reviewer'):
        packet=run.packet_for(case,role,'2026-11-19',amended=True)
        task=TaskInput.model_validate(packet['task']);context=AgentContext.model_validate(packet['context'])
        assert task.run_id==run.NAME and task.task_id=='http-cache-report'
        assert all(message.scope_id=='group:http-cache-report' for message in context.messages)
        control=human_requirement_control(task,context)
        assert control['requests'][0]['controller_applied'] is True
        assert 'private_evaluator_only' not in json.dumps(packet)
