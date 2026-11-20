"""One historical-input regression, never a resumed or completed research task."""
from pathlib import Path
import json
import sys
repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as ev

source = ev.ROOT / '20261115-r5/human-url-research-resolved/role/step-06-case.json'
output = ev._new_output(ev.ROOT / '20261115-r6/researcher-human-format-replay')
freeze = ev.frozen_state()
snapshot = output / 'historical-input.json'
snapshot.write_bytes(source.read_bytes())
ev.old.write_json(output / 'manifest.json', {
    'kind': 'historical_input_single_step_regression', 'source_input': str(source),
    'input_sha256': ev.old.digest(source.read_bytes()), 'freeze': freeze,
    'original_failed_task_resumed': False, 'proposed_tools_executed': False,
    'original_step_recovery_or_time_limits_reset': False,
    'historical_budget_fields': 'Reproduced input only; not an authorization to resume the exhausted task.',
    'interpretation': 'A valid action would establish only that this saved step can pass current validation, not completion.',
    'budget_profile': ev.PROFILE, 'same_shared_150_call_ledger': True})
ev.old.write_json(output / 'ledger-before.json', ev.old.read_json(ev.LEDGER))
result = ev.execute(snapshot, real=True, provider='deepseek', agent_version='v4',
                    budget_profile=ev.PROFILE, cache_layout=True)
ev.old.write_json(output / 'step-result.json', result)
ev.old.write_json(output / 'ledger-after.json', ev.old.read_json(ev.LEDGER))
if ev.frozen_state() != freeze:
    raise RuntimeError('Frozen inputs changed during replay')
try:
    worker = json.loads(result.get('stdout', '{}'))
except ValueError:
    worker = {}
reply = worker.get('reply') or {}
ev.old.write_json(output / 'summary.json', {
    'kind': 'historical_input_single_step_regression', 'reply_kind': reply.get('kind'),
    'payload': reply.get('payload'), 'human_decisions': reply.get('resume_state', {}).get('human_decisions'),
    'usage': worker.get('usage'), 'tools_executed': False, 'research_completed': False,
    'freeze_verified': True})
print(json.dumps(ev.old.read_json(output / 'summary.json'), ensure_ascii=False), flush=True)
