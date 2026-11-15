"""Read-only compact campaign progress (no credentials)."""
from pathlib import Path
import json
import sys

root = Path('/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair')
for role in sorted(root.glob('20261115-*/*/role')):
    if len(sys.argv) > 1 and not str(role.parent.relative_to(root)).startswith(sys.argv[1]):
        continue
    final = role / 'outcome.json'
    if final.exists():
        data = json.loads(final.read_text())
        print(json.dumps({'case': str(role.parent.relative_to(root)), 'status': data['terminal_status'],
            'verdict': data.get('review_verdict'), 'calls': data['usage']['calls'],
            'reason': data.get('reason'), 'error': data.get('failure_diagnostic'),
            'failure': (data.get('final_reply') or {}).get('payload') if data['terminal_status'] in {'FAILED', 'BUDGET_EXCEEDED'} else None,
            'issues': len(data.get('review_issues', []))}))
    else:
        steps = sorted(role.glob('step-*-result.json'))
        latest = json.loads(steps[-1].read_text()) if steps else {}
        try:
            output = json.loads(latest.get('stdout', '{}'))
        except ValueError:
            output = {}
        reply = output.get('reply') or {}
        print(json.dumps({'case': str(role.parent.relative_to(root)), 'completed_steps': len(steps),
            'last_kind': reply.get('kind'), 'tool': reply.get('payload', {}).get('tool_name'),
            'error': reply.get('payload', {}).get('error_code')}))
ledger = Path('/home/aurora/evocollab-sandbox/role-b-application-repair-v4-control/application-repair-v4-pro.json')
if ledger.exists():
    data = json.loads(ledger.read_text())
    calls = data.get('calls', [])
    print(json.dumps({'ledger': {'calls': len(calls), 'max_calls': data.get('max_calls'),
        'statuses': {s: sum(c.get('status') == s for c in calls) for s in {c.get('status') for c in calls}},
        'usage': {k: sum((c.get('usage') or {}).get(k, 0) for c in calls)
                  for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}}}))
