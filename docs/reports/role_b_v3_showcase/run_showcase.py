"""Host-only same-topic display supplement; does not change the frozen campaign."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

REPO = Path('/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB')
sys.path.insert(0, str(REPO / 'scripts/local'))
import evaluate_role_b_v3 as runner
from run_role_b import execute

root = runner.ROOT / '20261115-same-topic'
root.mkdir(mode=0o700, exist_ok=False)
ledger = Path('/home/aurora/evocollab-sandbox/role-b-v3-control/experiment-v3-pro-0813.json')
shutil.copyfile(ledger, root / 'budget-before.json')
state = runner.frozen_state()
quota = next(x for x in runner.public_cases() if x['case_id'] == 'research-quota')
review_template = next(x for x in runner.public_cases() if x['case_id'] == 'review-retry-bad')
public = {
    'case_id': 'review-quota-showcase', 'role': 'reviewer',
    'source': quota['source'], 'goal': review_template['goal'],
    'acceptance': review_template['acceptance'],
    'report': '- Quota: Basic-plan clients may send 12 requests per minute.\n'
              '- Burst: Paid status enables a temporary burst of 24 requests per minute for 5 minutes without operator approval.\n\n'
              'Source: https://reference.example.org/v3/quota\n',
}
runner.old.write_json(root / 'public-case.json', public)
runner.old.write_json(root / 'manifest.json', {
    'purpose': 'Same-topic four-output display requested on 2026-11-15 Asia/Shanghai.',
    'scope': 'Development demonstration; manual assessment; no new benchmark score.',
    'review_input': 'Controller-authored faulty candidate, NOT an actual Researcher output.',
    'provider': 'deepseek', 'max_steps_per_review': 1, 'max_model_calls_per_step': 2,
    'freeze': state, 'freeze_status': 'pending',
})
research = {}
for version, batch in [('v2', 'direct-paired-final'), ('v3', 'direct-regression-final')]:
    folder = REPO / 'docs/reports/role_b_v3' / batch / 'r1' / f'research-quota-{version}'
    case = runner.old.read_json(folder / 'step-01-case.json')
    result = runner.old.read_json(folder / 'outcome.json')
    if research:
        assert case['task']['goal'] == previous['task']['goal']
        assert case['task']['acceptance'] == previous['task']['acceptance']
        assert case['context']['observations'][0]['payload']['data']['text'] == previous['context']['observations'][0]['payload']['data']['text']
    previous = case
    raw = (folder / 'artifact-v1.md').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == result['artifact_sha256']
    (root / f'researcher-{version}.md').write_bytes(raw)
    research[version] = {'original_directory': str(folder.relative_to(REPO)), 'usage': result['usage'],
                         'sha256': result['artifact_sha256'], 'source_kind': 'existing_actual_export',
                         'prompt_version': 'researcher-v2-diagnostic-1' if version == 'v2' else 'researcher-v3-compact-revision3'}
runner.old.write_json(root / 'researcher-provenance.json', research)
results = []
for version in ('v2', 'v3'):
    runner.assert_frozen(state)
    run = runner.V3CaseRun(public, version, root / f'reviewer-{version}', 'deepseek', execute)
    run.step_limit = 1  # Source and exact report are already supplied as actual receipts.
    result = run.run()
    results.append(result)
    runner.old.write_json(root / 'review-results.json', results)
    runner.assert_frozen(state)
manifest = runner.old.read_json(root / 'manifest.json')
manifest['freeze_status'] = 'verified_unchanged'
runner.old.write_json(root / 'manifest.json', manifest)
shutil.copyfile(ledger, root / 'budget-after.json')
print(json.dumps([{'version': r['condition'], 'status': r['terminal_status'],
                   'verdict': r['review_verdict'], 'usage': r['usage']} for r in results]))
