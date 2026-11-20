"""Offline controller invariants; mock verdicts are not semantic model evidence."""
from copy import deepcopy
from pathlib import Path
import json
import sys

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'scripts/local'))
import v44_js_loop as run
import v44_loop_transport as transport
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.contracts import AgentContext, Budget, TaskInput


def case():
    return run.base.load_object(run.DATA / 'case.json')


def accepted(packet, text, previous=None):
    """Explicit scripted controller receipt fixture, never used by the live runner."""
    sha = run.digest(text.encode())
    binding = {'report_sha256': sha, 'source_fingerprint': 'a' * 64,
        'requirements_fingerprint': requirement_fingerprint(TaskInput.model_validate(packet['task']),
                                                            AgentContext.model_validate(packet['context'])),
        'critic_version': 'offline-mechanics-only', 'evidence_policy_fingerprint': 'b' * 64}
    stamp = {**binding, 'verdict': 'pass'}
    args = {'path': 'research.md', 'mode': 'update' if previous else 'create', 'content': text}
    if previous: args['expected_sha256'] = previous
    return {'reply': {'task_id': packet['task']['task_id'], 'kind': 'tool',
        'payload': {'tool_name': 'files.write', 'arguments': args}, 'resume_state': {'proposal_audit': stamp}},
        'events': [{'event': 'researcher_proposal_audit', 'data': {**stamp, 'model_called': True,
            'judgment_is_model_based': True, 'audit_input': {'audit_binding': binding,
                'proposed_report': {'content': text}}}}]}


def review(verdict):
    return {'reply': {'kind': 'submit', 'payload': {'verdict': verdict, 'summary': 'Offline scripted judgment'},
                     'resume_state': {}}}


def test_budget_reserves_both_reviews_and_never_refunds_errors(tmp_path):
    path = tmp_path / 'ledger.json'; binding = {'profile': 'offline-v44', 'max_calls': 10}
    metadata = {'agent_version': 'candidate', 'provider_route': 'deepseek', 'generation_parameters': transport.parameters()}
    prefix = []
    for phase, count in [('generate', 4), ('review-initial', 2), ('revise', 2), ('review-final', 2)]:
        used = len(prefix)
        ledger = transport.TopicLedger(path, binding, phase, transport.phase_cap(phase, used))
        for _ in range(count): ledger.reserve(100, 'deepseek', run.base.MODEL, metadata)
        current = run.base.load_object(path)['calls']
        assert current[:used] == prefix
        prefix = current
        with pytest.raises(ValueError): ledger.reserve(100, 'deepseek', run.base.MODEL, metadata)
    assert len(prefix) == 10 and all(row['status'] == 'reserved' for row in prefix)
    with pytest.raises(ValueError): transport.phase_cap('revise', 8)


def test_actual_accepted_bytes_feedback_amendment_and_fresh_final_read(tmp_path):
    seen = []
    def execute(phase, packet):
        seen.append(deepcopy(packet))
        if phase == 'generate':
            assert case()['simulated_human_amendment']['content'] not in packet['task']['goal']
            return accepted(packet, 'Initial real-byte fixture\n')
        if phase == 'review-initial':
            assert case()['simulated_human_amendment']['content'] in packet['task']['goal']
            return review('changes_requested')
        if phase == 'revise':
            assert any(row['sender'] == 'reviewer' for row in packet['context']['messages'])
            return accepted(packet, 'Changed byte fixture with additional boundary\n', run.digest(b'Initial real-byte fixture\n'))
        assert phase == 'review-final'
        assert not any(row['sender'] == 'reviewer' for row in packet['context']['messages'])
        assert packet['context']['resume_state'].get('review_checks') is None
        read = next(row for row in packet['context']['observations'] if row['payload'].get('data', {}).get('tool_name') == 'files.read')
        assert read['payload']['data']['artifact_ref']['version'] == 2
        assert read['payload']['data']['text'] == (tmp_path / 'workspace/research.md').read_text()
        return review('pass')
    outcome = run.workflow(case(), tmp_path, execute)
    assert [row['phase'] for row in seen] == list(transport.PHASES)
    assert outcome['actual_rework_loop'] and outcome['bytes_changed']
    assert (tmp_path / 'version-1/research.md').read_text() == 'Initial real-byte fixture\n'
    assert run.base.load_object(tmp_path / 'actual-feedback.json')['reply']['payload']['verdict'] == 'changes_requested'


def test_rejected_initial_report_stops_without_diagnostic_promotion(tmp_path):
    def execute(phase, packet):
        assert phase == 'generate'
        return {'reply': {'task_id': packet['task']['task_id'], 'kind': 'fail',
            'payload': {'error_code': 'MODEL_ERROR', 'message': 'offline failure', 'recoverable': False}, 'resume_state': {}},
            'diagnostic_draft': {'text': 'must not be installed'}}
    outcome = run.workflow(case(), tmp_path, execute)
    assert not outcome['actual_rework_loop'] and not (tmp_path / 'workspace/research.md').exists()


def test_initial_pass_is_not_manufactured_rework(tmp_path):
    phases = []
    def execute(phase, packet):
        phases.append(phase)
        return accepted(packet, 'All needed facts already included\n') if phase == 'generate' else review('pass')
    outcome = run.workflow(case(), tmp_path, execute)
    assert phases == ['generate', 'review-initial']
    assert outcome['outcome'] == 'pass_first_not_rework' and not outcome['actual_rework_loop']


def test_stale_or_unaccepted_write_fails_closed(tmp_path):
    packet = run.packet_for(case(), 'generate')
    bad = accepted(packet, 'first'); bad['reply']['resume_state']['proposal_audit']['verdict'] = 'revise'
    with pytest.raises(ValueError): run.deliver(tmp_path, bad, packet)
    first = run.deliver(tmp_path, accepted(packet, 'first'), packet)
    revised_packet = run.packet_for(case(), 'revise', artifact=first)
    final = accepted(revised_packet, 'second', first['artifact_ref']['sha256'])
    (tmp_path / 'workspace/research.md').write_text('outside mutation')
    with pytest.raises(ValueError): run.deliver(tmp_path, final, revised_packet, first)
    assert (tmp_path / 'workspace/research.md').read_text() == 'outside mutation'


def test_fixed_body_timeout_and_overlay_mount_exclude_private_data(tmp_path):
    calls = []
    def answer(request):
        body = json.loads(request.content); calls.append(body)
        assert body['max_tokens'] == 16384 and body['thinking'] == {'type': 'enabled'}
        assert body['reasoning_effort'] == 'low' and 'temperature' not in body
        assert request.extensions['timeout']['read'] == 300
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok":true}'}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}})
    ledger = transport.TopicLedger(tmp_path / 'ledger.json', {'profile': 'offline-v44'}, 'generate')
    client = transport.Client('fake-local-only', ledger, transport=httpx.MockTransport(answer))
    assert client.generate_json([{'role': 'user', 'content': 'offline mock'}], {'type': 'object'}, Budget(remaining_seconds=1300)).ok
    assert len(calls) == 1
    command = transport.worker_command(run.WORKER, tmp_path / 'public', Path('/images/r2.sif'))
    binds = [command[index + 1] for index, value in enumerate(command) if value == '--bind']
    assert len(binds) == 3 and all('private_eval' not in value for value in binds)
    assert f'{REPO / "src/evo_ma"}:/candidate/evo_ma:ro' in binds
    assert command[command.index('--network') + 1] == 'none'
    assert '/candidate/evo_ma/__init__.py' in command[-1]


def test_source_case_is_neutral_and_frozen_rubric_is_not_in_packet():
    source = case()['sources'][0]
    assert source['text_sha256'] == run.digest(source['text'].encode())
    assert source['raw_sha256'] == run.base.sha_file(run.RAW)
    payload = run.packet_for(case(), 'generate')
    assert set(payload) == {'phase', 'task', 'context', 'as_of'}
    assert 'private_evaluator_only' not in json.dumps(payload)
    assert 'already fulfilled' not in payload['task']['goal'].lower()
    assert 'asynchronously fulfilled' not in payload['task']['goal'].lower()


def test_real_researcher_guard_stamp_can_drive_actual_controller_write(tmp_path):
    # Production agent/guard with explicitly scripted local author and critic.
    # This checks the acceptance handoff, not factual model performance.
    sys.path.insert(0, str(REPO / 'tests/agents/researcher'))
    from test_proposal_audit import judgment
    from test_researcher_v2 import fetched, task, write
    from test_researcher_v4 import CapturingModel
    from v44_js_worker import run as worker_run
    current = task(); context = AgentContext(observations=[fetched()])
    packet = {'phase': 'generate', 'task': current.model_dump(mode='json'),
              'context': context.model_dump(mode='json'), 'as_of': run.AS_OF}
    model = CapturingModel([write(), judgment()])
    final = worker_run(packet, model)
    delivery = run.deliver(tmp_path, final, packet)
    assert model.calls == 2 and delivery['accepted']
    assert delivery['artifact_ref']['sha256'] == run.base.sha_file(tmp_path / 'workspace/research.md')
    assert not final['actual_delivery_performed']  # The host controller, not the worker, wrote it.
