"""Exact replay and nonreset continuation invariants; no paid transport."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(REPO / 'scripts/local'))
import v44_js_resume as resume
from evo_ma.contracts import Budget


def test_replay_requires_exact_real_messages_schema_and_stops_at_two():
    path = resume.ARCHIVE / 'review-initial'; client = resume.ReplayClient(path)
    for index in (1, 2):
        request = resume.base.load_object(path / f'call-{index:02d}-request.json')
        result = resume.base.load_object(path / f'call-{index:02d}-result.json')['result']
        if index == 1:
            changed = deepcopy(request['messages']); changed[-1]['content'] += 'changed task'
            with pytest.raises(ValueError): client.generate_json(changed, request['schema'], Budget())
            assert client.calls == 0
        assert client.generate_json(request['messages'], request['schema'], Budget()).model_dump(mode='json') == result
    with pytest.raises(ValueError): client.generate_json(request['messages'], request['schema'], Budget())
    assert client.calls == 2 and client.ledger.last_request_id is None


def test_same_topic_prefix_binding_cap_and_only_revision_review_append():
    predecessor = resume.base.load_object(resume.ARCHIVE / 'ledger-after.json')
    resume.assert_prefix(predecessor, predecessor)
    current = deepcopy(predecessor)
    for index in range(6):
        row = deepcopy(predecessor['calls'][0]); row['request_id'] = f'local-mock-{index}'
        row['metadata']['phase'] = 'revise' if index < 4 else 'review-final'; current['calls'].append(row)
    resume.assert_prefix(current, predecessor)
    changed = deepcopy(current); changed['calls'][0]['status'] = 'edited-history'
    with pytest.raises(ValueError): resume.assert_prefix(changed, predecessor)
    changed = deepcopy(current); changed['binding']['max_calls'] = 14
    with pytest.raises(ValueError): resume.assert_prefix(changed, predecessor)
    changed = deepcopy(current); changed['calls'].append(deepcopy(current['calls'][-1]))
    with pytest.raises(ValueError): resume.assert_prefix(changed, predecessor)
    changed = deepcopy(current); changed['calls'][4]['metadata']['phase'] = 'generate'
    with pytest.raises(ValueError): resume.assert_prefix(changed, predecessor)


def test_real_replayed_feedback_and_human_update_reach_revision_then_fresh_read(tmp_path):
    from test_v44_js_loop import accepted
    first = resume.base.load_object(resume.ARCHIVE / 'version-1/lineage.json')
    first['path'] = str(resume.ARCHIVE / 'version-1/research.md')
    reviewed = resume.base.load_object(resume.REPLAY / 'final.json')['reply']
    assert reviewed['payload']['verdict'] == 'changes_requested'
    feedback = {'reply': reviewed, 'reviewed_sha256': first['artifact_ref']['sha256'], 'reviewed_version': 1,
                'reply_sha256': resume.original.digest(__import__('json').dumps(reviewed, ensure_ascii=False, sort_keys=True).encode())}
    case = resume.base.load_object(resume.original.DATA / 'case.json')
    packet = resume.original.packet_for(case, 'revise', artifact=first, feedback=feedback)
    assert case['simulated_human_amendment']['content'] in packet['task']['goal']
    message = next(row for row in packet['context']['messages'] if row['sender'] == 'reviewer')
    assert __import__('json').loads(message['content']) == reviewed
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    (workspace / 'research.md').write_bytes(Path(first['path']).read_bytes())
    fixture = accepted(packet, 'Explicit offline replacement bytes\n', first['artifact_ref']['sha256'])
    second = resume.original.deliver(tmp_path, fixture, packet, first)
    final_packet = resume.original.packet_for(case, 'review-final', artifact=second)
    assert not any(row['sender'] == 'reviewer' for row in final_packet['context']['messages'])
    read = next(row for row in final_packet['context']['observations']
                if row['payload'].get('data', {}).get('tool_name') == 'files.read')['payload']['data']
    assert read['artifact_ref']['version'] == 2 and read['text'] == (workspace / 'research.md').read_text()
    assert read['artifact_ref']['sha256'] != first['artifact_ref']['sha256']
