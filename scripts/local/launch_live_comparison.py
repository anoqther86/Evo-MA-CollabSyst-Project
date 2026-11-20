"""Execute the frozen three-topic plan; all paid calls use shared hard ledgers."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_compare_controller as controller

REPO = Path(__file__).resolve().parents[2]
INPUTS = REPO / 'docs/reports/role_b_live_comparison_20261119/inputs'
ROOT = Path('/home/aurora/evocollab-sandbox/reports/role-b-live-comparison-20261119')


def ledger_for(case):
    path = ROOT / case / 'control/topic-ledger.json'
    return json.loads(path.read_text()) if path.exists() else {'calls':[]}


def main():
    plan = json.loads((INPUTS/'manifest.json').read_text())
    ROOT.mkdir(parents=True, exist_ok=False)
    controller.save(ROOT/'campaign-start.json', {'started_at':datetime.now(timezone.utc).isoformat(),
        'plan_sha256':controller.sha_file(INPUTS/'manifest.json'),
        'controller_sha256':controller.sha_file(Path(controller.__file__)),
        'worker_sha256':controller.sha_file(Path(__file__).with_name('live_compare_worker.py')),
        'max_topics':3,'max_http_attempts_total':30,'plan':plan})
    for case in plan['cases']:
        case_id = case['case_id']
        for arm in case['arm_order']:
            phases = ['researcher'] + ['review-'+label for label in case['review_order']]
            for phase in phases:
                used = sum(row['metadata']['agent_version'] == arm for row in ledger_for(case_id)['calls'])
                cap = 2 if phase == 'researcher' else min(2, 5-used)
                if cap < 1:
                    raise ValueError('Plan could not reserve a comparison phase within the arm cap.')
                print(f'START {case_id} {arm} {phase} phase_cap={cap}', flush=True)
                code = controller.main(['--topic',str(INPUTS/case_id/'topic.json'),
                    '--input',str(INPUTS/case_id/phase/'input.json'),'--phase',phase,'--arm',arm,
                    '--phase-limit',str(cap),'--run-root',str(ROOT)])
                if code:
                    raise RuntimeError('Controller phase failed; stop before further spending.')
                phase_dir = ROOT/case_id/arm/phase
                for result_path in phase_dir.glob('call-*-result.json'):
                    error = json.loads(result_path.read_text()).get('result',{}).get('error') or {}
                    if any(f'status {status}' in error.get('message','') for status in (400,401,403,404,429)):
                        raise RuntimeError('Provider configuration/auth/rate error; stop rather than repeat calls.')
    rows = []
    for case in plan['cases']:
        calls = ledger_for(case['case_id'])['calls']
        rows.append({'case_id':case['case_id'], 'http_attempts':len(calls),
            'by_arm':{arm:sum(row['metadata']['agent_version'] == arm for row in calls) for arm in controller.ARMS},
            'prompt_tokens':sum((row.get('usage') or {}).get('prompt_tokens',0) for row in calls),
            'completion_tokens':sum((row.get('usage') or {}).get('completion_tokens',0) for row in calls),
            'unknown_usage_attempts':sum(row.get('usage') is None for row in calls),
            'statuses':{status:sum(row['status']==status for row in calls) for status in sorted({row['status'] for row in calls})}})
    summary = {'completed_at':datetime.now(timezone.utc).isoformat(), 'cases':rows,
               'http_attempts_total':sum(row['http_attempts'] for row in rows)}
    controller.save(ROOT/'campaign-summary.json',summary)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
