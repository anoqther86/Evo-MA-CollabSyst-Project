"""Fresh comparison limits and protocol tests; fake HTTP only, no API keys."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/local'))
import live_compare_controller as runner
from evo_ma.contracts import Budget


KEY = 'synthetic-comparison-secret'


def ledger(tmp_path, arm='baseline', phase='researcher', cap=2, topic='synthetic-topic'):
    return runner.TopicLedger(tmp_path/'control'/'topic.json',runner.campaign_binding(topic,'a'*64),arm,phase,cap)


def client(tmp_path, handler, **kwargs):
    return runner.FixedClient(KEY,ledger(tmp_path,**kwargs),transport=httpx.MockTransport(handler))


def response(content=None):
    return {'model':runner.MODEL, 'choices':[{'finish_reason':'stop','message':{
        'content':json.dumps(content or {'answer':'observed'})}}],
        'usage':{'prompt_tokens':12,'completion_tokens':6,'total_tokens':18,
                 'prompt_cache_hit_tokens':8,'prompt_cache_miss_tokens':4}}


def call(model):
    return model.generate_json([{'role':'user','content':'Synthetic public question.'}],{'type':'object'},Budget())


def test_official_parameters_and_cache_are_recorded_without_secret(tmp_path):
    requests = []
    def handle(request):
        requests.append(request)
        assert str(request.url) == 'https://api.deepseek.com/chat/completions'
        assert request.headers['Authorization'] == 'Bearer '+KEY
        payload = json.loads(request.content)
        assert {k:payload[k] for k in runner.parameters()} == runner.parameters()
        return httpx.Response(200,json=response())
    model = client(tmp_path,handle)
    result = call(model)
    assert result.ok and len(requests) == 1
    saved = model.ledger._read()['calls'][0]
    assert saved['status'] == 'ok' and saved['usage']['total_tokens'] == 18
    assert saved['cache_usage']['hit_tokens'] == 8
    assert saved['cache_usage']['miss_tokens'] == 4
    assert KEY not in model.ledger.path.read_text()


@pytest.mark.parametrize('failure',['http','timeout','invalid-json','incomplete'])
def test_every_failed_http_attempt_charged_once_without_retry(tmp_path,failure):
    requests = []
    def handle(request):
        requests.append(request)
        if failure == 'timeout':
            raise httpx.ReadTimeout('synthetic',request=request)
        if failure == 'http':
            return httpx.Response(503,text=KEY)
        if failure == 'invalid-json':
            return httpx.Response(200,text='not json '+KEY)
        body = response();body['choices'][0]['finish_reason'] = 'length'
        return httpx.Response(200,json=body)
    model = client(tmp_path,handle)
    result = call(model)
    assert not result.ok and result.usage.calls == 1 and len(requests) == 1
    assert len(model.ledger._read()['calls']) == 1
    assert KEY not in json.dumps(result.model_dump())
    assert KEY not in model.ledger.path.read_text()


def test_phase_cap_persists_across_client_instances_and_does_not_call_http(tmp_path):
    calls = []
    def handle(request):
        calls.append(request);return httpx.Response(200,json=response())
    assert call(client(tmp_path,handle,cap=1)).ok
    blocked = call(client(tmp_path,handle,cap=1))
    assert not blocked.ok and blocked.error.code == 'BUDGET_EXCEEDED'
    assert blocked.usage.calls == 0 and len(calls) == 1


def test_arm_five_and_topic_ten_shared_by_roles_and_restarts(tmp_path):
    requests = []
    def handle(request):
        requests.append(request);return httpx.Response(200,json=response())
    for arm in runner.ARMS:
        for phase, count in [('researcher',2),('review-clean',2),('review-adverse',1)]:
            model = client(tmp_path,handle,arm=arm,phase=phase,cap=2)
            for _ in range(count):
                assert call(model).ok
        denied = call(client(tmp_path,handle,arm=arm,phase='review-adverse',cap=2))
        assert not denied.ok and denied.error.code == 'BUDGET_EXCEEDED'
    assert len(requests) == 10
    assert len(ledger(tmp_path)._read()['calls']) == 10


def test_reserved_crash_attempt_keeps_quota_and_topic_binding_cannot_change(tmp_path):
    retained = ledger(tmp_path,cap=1)
    metadata = {'agent_version':'baseline','provider_route':'deepseek','generation_parameters':runner.parameters()}
    retained.reserve(100,'deepseek',runner.MODEL,metadata)
    model = client(tmp_path,lambda r:pytest.fail('No HTTP after charged crash'),cap=1)
    assert call(model).error.code == 'BUDGET_EXCEEDED'
    with pytest.raises(ValueError):
        ledger(tmp_path,topic='changed-topic')._read()


def test_bad_reservation_metadata_rejected_without_creating_budget(tmp_path):
    bound = ledger(tmp_path)
    with pytest.raises(ValueError):
        bound.reserve(100,'deepseek',runner.MODEL,{'agent_version':'candidate'})
    assert not bound.path.exists()


@pytest.mark.parametrize('mutation',[
    lambda p:p.update(endpoint='https://example.invalid'),
    lambda p:p['messages'][0].update(role='tool'),
    lambda p:p.update(messages='not a list'),
    lambda p:p.update(schema=[]),
    lambda p:p['budget'].update(remaining_seconds=float('inf')),
    lambda p:p['messages'][0].update(content='x'*(runner.INPUT_LIMIT+1)),
])
def test_protocol_cannot_control_endpoint_or_unbounded_input(mutation):
    packet = {'type':'model_request','messages':[{'role':'user','content':'public'}],
              'schema':{'type':'object'},'budget':Budget().model_dump()}
    mutation(packet)
    with pytest.raises((TypeError,ValueError)):
        runner.validate_request(packet)


def test_worker_command_has_only_explicit_public_mounts_no_credentials(monkeypatch,tmp_path):
    monkeypatch.setenv('EVO_LLM_API_KEY',KEY)
    monkeypatch.setenv('APPTAINERENV_EVO_LLM_API_KEY',KEY)
    monkeypatch.setenv('HTTP_PROXY','secret-proxy')
    command = runner.worker_command(tmp_path/'worker.py',tmp_path/'public','baseline')
    assert '--network' in command and command[command.index('--network')+1] == 'none'
    binds = [command[i+1] for i,item in enumerate(command) if item == '--bind']
    assert len(binds) == 2 and all(item.endswith(':ro') for item in binds)
    assert not any('control' in item or 'private_eval' in item for item in binds)
    environment = runner.clean_environment()
    assert not any('KEY' in key or 'PROXY' in key or 'APPTAINERENV' in key for key in environment)
    assert KEY not in str(environment)


def test_actual_stdio_protocol_with_mock_provider_and_no_child_key(tmp_path,monkeypatch):
    monkeypatch.setenv('EVO_LLM_API_KEY',KEY)
    script = tmp_path/'child.py'
    script.write_text('''import json, os, sys
packet=json.loads(sys.stdin.readline())
print(json.dumps({'type':'model_request','messages':[{'role':'user','content':'public'}], 'schema':{'type':'object'},'budget':{'steps_remaining':2,'remaining_seconds':60}}),flush=True)
result=json.loads(sys.stdin.readline())
print(json.dumps({'type':'final','seen':result['content'],'credential_present':'EVO_LLM_API_KEY' in os.environ}),flush=True)
''',encoding='utf-8')
    phase = tmp_path/'phase';phase.mkdir()
    model = client(tmp_path,lambda request:httpx.Response(200,json=response({'answer':KEY})))
    result = runner.run_worker([sys.executable,str(script)],{'task':{}},model,phase,timeout=10)
    assert result['ok'] and result['worker_final']['credential_present'] is False
    assert result['worker_final']['seen']['answer'] == '[redacted]'
    for file in phase.iterdir():
        assert KEY not in file.read_text()


def test_secret_in_public_packet_prevents_worker_launch(tmp_path):
    model = client(tmp_path,lambda request:pytest.fail('No HTTP'))
    with pytest.raises(ValueError):
        runner.run_worker(['never-execute'],{'bad':KEY},model,tmp_path)


def test_dry_run_has_no_credential_or_ledger_side_effect(tmp_path,monkeypatch,capsys):
    image = tmp_path/'image';image.write_text('immutable fixture')
    monkeypatch.setattr(runner,'IMAGES',{arm:(image,runner.sha_file(image)) for arm in runner.ARMS})
    topic = tmp_path/'topic.json';topic.write_text('{"case_id":"transfer-topic"}')
    public = tmp_path/'public.json';public.write_text('{"task":{},"context":{}}')
    worker = tmp_path/'worker.py';worker.write_text('# offline fixture')
    root = tmp_path/'runs'
    status = runner.main(['--topic',str(topic),'--input',str(public),'--worker',str(worker),
        '--arm','baseline','--phase','researcher','--phase-limit','2','--run-root',str(root),'--dry-run'])
    assert status == 0 and not root.exists()
    assert json.loads(capsys.readouterr().out)['dry_run']


def test_existing_phase_is_not_modified_even_on_rerun_error(tmp_path,monkeypatch,capsys):
    image = tmp_path/'image';image.write_text('immutable fixture')
    monkeypatch.setattr(runner,'IMAGES',{arm:(image,runner.sha_file(image)) for arm in runner.ARMS})
    monkeypatch.setenv('EVO_LLM_API_KEY',KEY)
    monkeypatch.setenv('EVO_LLM_CREDENTIAL_PROVIDER','deepseek')
    topic = tmp_path/'topic.json';topic.write_text('{"case_id":"same-topic"}')
    public = tmp_path/'public.json';public.write_text('{"task":{},"context":{}}')
    worker = tmp_path/'worker.py';worker.write_text('# offline fixture')
    root = tmp_path/'runs';phase = root/'same-topic'/'baseline'/'researcher';phase.mkdir(parents=True)
    (phase/'preserved.json').write_text('{"original":true}')
    status = runner.main(['--topic',str(topic),'--input',str(public),'--worker',str(worker),
        '--arm','baseline','--phase','researcher','--phase-limit','2','--run-root',str(root)])
    assert status == 1 and sorted(p.name for p in phase.iterdir()) == ['preserved.json']
    assert KEY not in capsys.readouterr().out


def test_streaming_usage_telemetry_handles_real_transport_shape(tmp_path):
    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            raw = json.dumps(response()).encode()
            yield raw[:17]
            yield raw[17:]
    model = client(tmp_path,lambda request:httpx.Response(200,stream=Stream()))
    assert call(model).ok
    saved = model.ledger._read()['calls'][0]
    assert saved['cache_usage']['status'] == 'known' and saved['cache_usage']['hit_tokens'] == 8


def test_input_byte_limit_fails_before_http_or_reservation(tmp_path):
    model = client(tmp_path,lambda request:pytest.fail('No HTTP'))
    result = model.generate_json([{'role':'user','content':'x'*(runner.INPUT_LIMIT+1)}],{},Budget())
    assert not result.ok and result.error.code == 'BUDGET_EXCEEDED'
    assert result.usage.calls == 0 and not model.ledger.path.exists()
