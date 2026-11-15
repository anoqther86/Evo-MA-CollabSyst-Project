"""Compact actual replies from simulated mid-task user-update runs."""
from pathlib import Path
import json

root = Path('/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair/20261115-r4b')
for role in sorted(root.glob('human-*/role')):
    print(role.parent.name)
    for path in sorted(role.glob('step-*-result.json'))[-3:]:
        data = json.loads(path.read_text())
        try:
            worker = json.loads(data.get('stdout', '{}'))
        except ValueError:
            worker = {}
        reply = worker.get('reply') or {}
        print(json.dumps({'step': path.name, 'kind': reply.get('kind'),
                          'payload': reply.get('payload'), 'error': worker.get('error')}, ensure_ascii=False))
    final = role / 'outcome.json'
    if final.exists():
        data = json.loads(final.read_text())
        print(json.dumps({k: data.get(k) for k in ['terminal_status', 'review_verdict', 'human_updates',
                                                   'requirements_fingerprint', 'action_failure_history']}, ensure_ascii=False))
