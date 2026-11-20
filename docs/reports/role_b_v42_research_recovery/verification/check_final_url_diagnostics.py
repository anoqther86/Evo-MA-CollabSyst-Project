"""Evaluator-only check of the final URL result, without paid API calls."""
from pathlib import Path
import json
import sys
from urllib.parse import unquote_plus

ROOT = Path(__file__).resolve().parents[1]
old = ROOT / '20261117-r5/app-url-human-resolved/role'
new = ROOT / '20261117-r6/app-url-human-audit-resumed/role'
read = lambda p: json.loads(p.read_text(encoding='utf-8-sig'))
previous = read(old / 'outcome.json')
outcome = read(new / 'outcome.json')
case = read(new / 'step-06-case.json')
worker = read(new / 'step-06-result.json')
events = [json.loads(line) for line in worker['stderr'].splitlines() if line]
audits = [event for event in events if event['event'] == 'researcher_proposal_audit']
result = {
    'paid_api_calls_for_this_check': 0, 'python': sys.version.split()[0],
    'same_task_id': previous['final_reply']['task_id'] == outcome['final_reply']['task_id'],
    'same_clarified_requirements_fingerprint': previous['requirements_fingerprint'] == outcome['requirements_fingerprint'],
    'previous_cumulative_requests': previous['usage']['calls'],
    'current_cumulative_requests': outcome['usage']['calls'],
    'incremental_requests': outcome['usage']['calls'] - previous['usage']['calls'],
    'terminal_status': outcome['terminal_status'], 'artifact_ref': outcome['artifact_ref'],
    'audits': [{'attempt': a['critic_attempt'], 'version': a['critic_version'],
                'status': a['verdict'], 'diagnostic': a['validation_diagnostic'],
                'invalid_value': a['raw_judgment']['criterion_checks'][2]['assessment'],
                'raw_issues_count': len(a['raw_judgment']['issues'])} for a in audits],
    'incoming_pending_advisory': 'pending_research_revision' in case['context']['resume_state'],
    'outgoing_pending_advisory': 'pending_research_revision' in outcome['final_reply']['resume_state'],
    'unquote_plus_witness': {'input': 'a%2Bb+c%2Fd', 'actual': unquote_plus('a%2Bb+c%2Fd'),
                           'meaning': 'Percent escapes decode their represented characters; plus becomes space.'},
}
assert result['same_task_id'] and result['same_clarified_requirements_fingerprint']
assert result['incremental_requests'] == 3
assert result['terminal_status'] == 'FAILED' and result['artifact_ref'] is None
assert result['unquote_plus_witness']['actual'] == 'a+b c/d'
assert len(audits) == 2 and all(row['invalid_value'] == 'supported' for row in result['audits'])
(new.parent / 'independent_diagnostics.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
