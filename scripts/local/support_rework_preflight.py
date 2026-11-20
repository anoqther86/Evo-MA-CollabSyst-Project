"""Offline transport/quota audit and exclusive new freeze manifest; no paid calls."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import inspect
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import httpx

import support_rework_controller as controller
import support_rework_run as flow
from evo_ma.contracts import Budget
from evo_ma.providers.budgeted import BudgetedModelClient


def offline_transport_audit():
    probes = []
    with TemporaryDirectory(prefix='support-rework-preflight-') as temporary:
        for label in ('timeout', 'connect', 'redirect', 'unauthorized', 'rate_limited', 'server_error', 'invalid_json'):
            attempts = []
            def respond(request):
                attempts.append({'method': request.method, 'url': str(request.url)})
                if label == 'timeout':
                    raise httpx.ReadTimeout('Synthetic offline timeout')
                if label == 'connect':
                    raise httpx.ConnectError('Synthetic offline connection failure')
                status = {'redirect': 302, 'unauthorized': 401, 'rate_limited': 429,
                          'server_error': 503, 'invalid_json': 200}[label]
                return httpx.Response(status, headers={'location': 'https://example.invalid/never-follow'}, content=b'not JSON')
            ledger = controller.TopicLedger(Path(temporary)/label/'ledger.json',
                controller.campaign_binding('offline-preflight', 'f'*64), 'baseline', 'researcher', 4)
            client = controller.FixedClient('synthetic-offline-key', ledger, transport=httpx.MockTransport(respond))
            result = client.generate_json([{'role':'user','content':'Offline transport probe.'}], {}, Budget())
            records = ledger._read()['calls']
            assert not result.ok and result.usage.calls == 1 and len(attempts) == 1 and len(records) == 1
            assert attempts[0] == {'method':'POST','url':'https://api.deepseek.com/chat/completions'}
            probes.append({'probe':label, 'mock_http_attempts':len(attempts), 'retained_reservations':len(records),
                           'ledger_status':records[0]['status'], 'paid_calls':0})
        rows=[]
        path=Path(temporary)/'quotas/ledger.json'
        for arm in controller.ARMS:
            ledger=controller.TopicLedger(path,controller.campaign_binding('quota','e'*64),arm,'researcher',4)
            for _ in range(4):
                ledger.reserve(100,'deepseek',controller.MODEL,{'agent_version':arm,'provider_route':'deepseek',
                    'generation_parameters':controller.parameters()})
        for arm in controller.ARMS:
            ledger=controller.TopicLedger(path,controller.campaign_binding('quota','e'*64),arm,'review-generated',1)
            ledger.reserve(100,'deepseek',controller.MODEL,{'agent_version':arm,'provider_route':'deepseek',
                'generation_parameters':controller.parameters()})
        try:
            ledger.reserve(100,'deepseek',controller.MODEL,{'agent_version':'candidate','provider_route':'deepseek',
                'generation_parameters':controller.parameters()})
        except ValueError:
            pass
        else:
            raise AssertionError('Topic cap failed.')
        records=ledger._read()['calls']
        assert len(records)==10
        for arm in controller.ARMS:
            rows.append({'arm':arm,'research_reservations':sum(row['metadata']['agent_version']==arm
                and row['metadata']['phase']=='researcher' for row in records),
                'review_reservations':sum(row['metadata']['agent_version']==arm
                and row['metadata']['phase']=='review-generated' for row in records)})
    transport=controller.UsageTransport()
    try:
        retries=transport.wrapped._pool._retries
        assert retries==0
    finally:
        transport.close()
    source=inspect.getsource(BudgetedModelClient.generate_json)
    assert source.count('client.stream("POST"')==1
    assert 'follow_redirects=False' in source and 'trust_env=False' in source
    assert source.index('self.ledger.reserve(') < source.index('client.stream("POST"')
    return {'paid_calls':0,'httpx_version':httpx.__version__, 'python_version':sys.version.split()[0],
        'underlying_http_transport_retries':retries,'redirects_followed':False,'environment_proxy_used':False,
        'single_post_site_after_reservation':True,'failure_probes':probes,'quota_probe':rows,
        'note':'Mock probes plus pinned transport-source inspection; no provider credentials or network calls.'}


def prepare_rubric():
    prior=controller.load_object(flow.REPORT/'private_eval/rubric.json')
    prior['budget'].update(per_arm=6, allocation_policy=flow.ALLOCATION_POLICY)
    prior['scoring']['attached_quote_vs_page']='A fact can be supported somewhere on the cited page but still be a material citation defect when its own attached quote does not support the whole statement.'
    prior['scoring']['scope_disclaimer']='A statement solely describing this document\'s scope or unexecuted status is not an external factual source claim; do not demand a citation or unrequested implementation/tests.'
    controller.save(flow.REPORT/'private_eval/rubric-v2.json',prior)


def freeze(output):
    if flow.ROOT.exists():
        raise ValueError('Fresh campaign root already exists; do not claim a prelaunch freeze.')
    audit=offline_transport_audit()
    plan=controller.load_object(flow.INPUTS/'manifest.json')
    assert plan['allocation_policy']==flow.ALLOCATION_POLICY
    assert controller.sha_file(flow.DATA/'cases.json')==plan['cases_sha256']
    paths=[Path(__file__),Path(__file__).with_name('support_rework_collect.py'),
        Path(controller.__file__),Path(flow.__file__),Path(__file__).with_name('support_rework_worker.py'),
        Path(inspect.getfile(BudgetedModelClient)),flow.REPORT/'private_eval/rubric-v2.json',
        flow.REPO/'src/evo_ma/providers/profiles.py',flow.REPO/'src/evo_ma/config.py',
        flow.REPO/'src/evo_ma/contracts/models.py',
        flow.REPO/'tests/evaluation/test_support_rework_runner.py',
        flow.REPO/'tests/evaluation/test_support_rework_collection.py',
        flow.REPORT/'verification/smoke_bridge.py']
    paths.extend(path for path in flow.INPUTS.rglob('*') if path.is_file())
    paths.extend(path for path in flow.DATA.rglob('*') if path.is_file())
    files={str(path.relative_to(flow.REPO)).replace('\\','/'):{'sha256':controller.sha_file(path),'bytes':path.stat().st_size}
           for path in sorted(set(paths))}
    manifest={'campaign':controller.CAMPAIGN,'frozen_at_utc':datetime.now(timezone.utc).isoformat(),
        'frozen_before_paid_calls':True,'paid_calls_by_preflight':0,'current_inputs':'inputs-r3',
        'current_rubric':'private_eval/rubric-v2.json','allocation_policy':flow.ALLOCATION_POLICY,
        'baseline_image':{'path':str(controller.IMAGES['baseline'][0]),'sha256':controller.IMAGES['baseline'][1]},
        'candidate_image':'Root-owned config and actual hashes will be bound in campaign-start/phase manifests.',
        'transport_and_quota_audit':audit,'files':files}
    controller.save(output,manifest)
    print(json.dumps({'freeze':str(output),'files':len(files),'paid_calls':0,'mock_failure_probes':len(audit['failure_probes'])}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-rubric',action='store_true')
    parser.add_argument('--freeze',type=Path)
    args=parser.parse_args()
    if args.prepare_rubric:
        prepare_rubric()
    elif args.freeze:
        freeze(args.freeze)
    else:
        parser.error('Choose --prepare-rubric or --freeze with a new output path.')


if __name__=='__main__':
    main()
