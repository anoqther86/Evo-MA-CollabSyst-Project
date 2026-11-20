import json
from pathlib import Path
import sys

import httpx
import pytest

REPO=Path(__file__).resolve().parents[2];sys.path.insert(0,str(REPO/'scripts/local'))
import accepted_review_followup as run
from evo_ma.contracts import Budget

ARCHIVE=REPO/'docs/reports/role_b_closed_loop_20261119d/acceptance-recovery/results'


def test_preserves_original12_and_amendment_and_stops_after_remaining2(tmp_path):
    old=run.base.load_object(ARCHIVE/'ledger-after.json');path=tmp_path/'ledger.json';run.base.save(path,old)
    allocation={'plan_sha256':'a'*64,'image_sha256':'b'*64}
    run.apply_allocation(path,old,allocation);ledger=run.FollowupLedger(path,old,allocation)
    metadata={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':run.parameters()}
    for _ in range(2):ledger.reserve(100,'deepseek',run.base.MODEL,metadata)
    with pytest.raises(ValueError):ledger.reserve(100,'deepseek',run.base.MODEL,metadata)
    current=run.base.load_object(path)
    assert current['calls'][:12]==old['calls'] and current['binding']==old['binding']
    assert current['quota_amendments']==old['quota_amendments'] and len(current['calls'])==14


def test_fresh_version3_read_and_actual16k300s_mock_client(tmp_path):
    delivery=run.base.load_object(ARCHIVE/'version-3/lineage.json')
    # Relocate this test's immutable archived receipt; production lineage stays unchanged.
    delivery['path']=str(ARCHIVE/'version-3/research.md')
    packet=run.fresh_input(delivery)
    read=next(row for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read')
    assert read['request_id']=='accepted-v3-followup-read' and read['payload']['data']['artifact_ref']['version']==3
    assert read['payload']['data']['text']==Path(delivery['path']).read_text()
    assert packet['context']['resume_state']=={} and not any(row['sender']=='reviewer' for row in packet['context']['messages'])
    old=run.base.load_object(ARCHIVE/'ledger-after.json');path=tmp_path/'ledger.json';run.base.save(path,old)
    allocation={'plan_sha256':'a'*64,'image_sha256':'b'*64};run.apply_allocation(path,old,allocation)
    def answer(request):
        body=json.loads(request.content);assert body['max_tokens']==16384 and body['reasoning_effort']=='low'
        assert request.extensions['timeout']['read']==300 and 'temperature' not in body
        return httpx.Response(200,json={'choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
    client=run.FollowupClient('fake-local-only',run.FollowupLedger(path,old,allocation),transport=httpx.MockTransport(answer))
    assert client.generate_json([{'role':'user','content':'localmock'}],{'type':'object'},Budget(remaining_seconds=300)).ok
