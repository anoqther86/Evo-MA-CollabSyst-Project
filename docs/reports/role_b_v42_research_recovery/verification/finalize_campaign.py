"""Archive allowlisted results and independently account for the stopped campaign.

No API, secret access, ledger mutation, executable copying or source edits.
Run only after the final live process has stopped.
"""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

REPORT = Path(__file__).resolve().parents[1]
REPO = REPORT.parents[2]
BASE = Path('/home/aurora/evocollab-sandbox')
LIVE = BASE / 'reports/role-b-v42-research-recovery'
LEDGER = BASE / 'role-b-research-recovery-v42-control/research-recovery-v42-pro.json'
STAGES = [
    '20261117-r1/app-csv', '20261117-r1/app-sqlite',
    '20261117-r2/sqlite-prior-proposal-audit',
    '20261117-r3/sqlite-prior-proposal-audit',
    '20261117-r3/app-csv-resumed', '20261117-r4/app-csv-resumed',
    '20261117-r5/app-url-human', '20261117-r5/app-url-human-resolved',
    '20261117-r5/app-csv-fresh', '20261117-r6/app-url-human-audit-resumed',
]

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def sha(path):
    return hashlib.file_digest(path.open('rb'), 'sha256').hexdigest()

def write(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')

def usage(calls):
    keys = ('prompt_tokens', 'completion_tokens', 'total_tokens')
    known = [r['provider_usage'] for r in calls
             if all(isinstance(r.get('provider_usage', {}).get(k), int) for k in keys)]
    cache = [r['cache_usage'] for r in calls
             if r.get('cache_usage', {}).get('status') == 'known']
    return {'requests': len(calls), 'statuses': dict(Counter(r['status'] for r in calls)),
            'known_provider_usage_requests': len(known),
            'unknown_provider_usage_requests': len(calls) - len(known),
            'reported_tokens': {k: sum(r[k] for r in known) for k in keys},
            'known_cache_usage_requests': len(cache),
            'unknown_cache_usage_requests': len(calls) - len(cache),
            'reported_cache_hit_tokens': sum(r['hit_tokens'] for r in cache),
            'reported_cache_miss_tokens': sum(r['miss_tokens'] for r in cache)}

def main():
    copies = []
    for stage in STAGES:
        source = LIVE / stage
        if not (source / 'ledger-after.json').is_file():
            raise RuntimeError(f'No terminal ledger snapshot: {stage}')
        for path in sorted(source.rglob('*')):
            if path.is_symlink() or not path.is_file() or path.suffix not in {'.json', '.md'}:
                continue
            rel = path.relative_to(LIVE)
            dest = REPORT / rel
            if dest.exists() and dest.read_bytes() != path.read_bytes():
                raise RuntimeError(f'Previously archived result changed: {rel}')
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copyfile(path, dest)
            copies.append({'path': str(rel), 'bytes': path.stat().st_size, 'sha256': sha(path)})
    ledger = read(LEDGER)
    if ledger['max_calls'] != 50 or len(ledger['calls']) > 50:
        raise RuntimeError('Shared request limit changed or exceeded.')
    if any(c['status'] == 'reserved' for c in ledger['calls']):
        raise RuntimeError('Unfinished provider request; do not finalize yet.')
    final_ids = {c['request_id'] for c in ledger['calls']}
    if len(final_ids) != len(ledger['calls']):
        raise RuntimeError('Duplicate request IDs in ledger.')
    all_ids, stages = set(), []
    for index, stage in enumerate(STAGES):
        directory = REPORT / stage
        before_path = directory / 'ledger-before.json'
        before = read(before_path)['calls'] if before_path.exists() else []
        if not before_path.exists() and index != 0:
            raise RuntimeError(f'Missing noninitial before snapshot: {stage}')
        after = read(directory / 'ledger-after.json')['calls']
        before_ids = {c['request_id'] for c in before}
        after_ids = {c['request_id'] for c in after}
        if before_ids != all_ids or not before_ids.issubset(after_ids):
            raise RuntimeError(f'Non-contiguous stage ledger: {stage}')
        new = [c for c in after if c['request_id'] not in before_ids]
        new_ids = {c['request_id'] for c in new}
        if all_ids.intersection(new_ids):
            raise RuntimeError(f'Overlapping stage attribution: {stage}')
        all_ids.update(new_ids)
        manifest = read(directory / 'manifest.json')
        outcome_path = directory / 'role/outcome.json'
        outcome = read(outcome_path if outcome_path.exists() else directory / 'outcome.json')
        stages.append({'stage': stage, 'mode': manifest.get('mode', 'role'),
                       'status': outcome.get('terminal_status', outcome.get('status')),
                       'task_id': outcome.get('final_reply', {}).get('task_id'),
                       'artifact_ref': outcome.get('artifact_ref'),
                       'cumulative_role_usage': outcome.get('usage'),
                       'campaign_before': len(before), 'campaign_after': len(after),
                       'request_ids': [c['request_id'] for c in new],
                       'incremental_usage': usage(new),
                       'freeze_status': manifest.get('freeze_status'),
                       'image_sha256': manifest['freeze']['image_sha256']})
    if all_ids != final_ids:
        raise RuntimeError('Archived stages do not account for final ledger.')
    last_manifest = read(REPORT / STAGES[-1] / 'manifest.json')
    freeze_files = last_manifest['freeze']['files']
    mismatches = [p for p, h in freeze_files.items() if sha(REPO / p) != h]
    image = BASE / 'images/role-b-research-recovery-v42-r6-python311.sif'
    actual_image_sha = sha(image)
    protocol = read(REPO / 'fixtures/dev_eval/role_b_v42_research_recovery/protocol_manifest.json')
    protocol_mismatches = [r['path'] for r in protocol['frozen_files']
                           if sha(REPO / r['path']) != r['sha256']]
    if mismatches or protocol_mismatches or actual_image_sha != last_manifest['freeze']['image_sha256']:
        raise RuntimeError(f'Final freeze/protocol changed: {mismatches}, {protocol_mismatches}')
    from snapshot_prior_ledgers import snapshot
    old = snapshot()
    old['matches_before'] = old['files'] == read(REPORT / 'verification/prior_ledgers_before.json')['files']
    if not old['matches_before']:
        raise RuntimeError('Historical ledger set changed.')
    write(REPORT / 'verification/prior_ledgers_after.json', old)
    shutil.copyfile(LEDGER, REPORT / 'verification/campaign_ledger_final.json')
    result = {'schema_version': 1, 'observed_at_utc': datetime.now(timezone.utc).isoformat(),
              'hard_max_calls': 50, 'final_ledger_sha256': sha(LEDGER),
              'total': usage(ledger['calls']), 'currency_cost': None,
              'currency_cost_status': 'not_queried',
              'attribution_complete_without_overlap': True, 'stages': stages,
              'original_protocol_and_fixtures_unchanged': True,
              'final_freeze_files_checked': len(freeze_files),
              'final_freeze_mismatches': mismatches,
              'final_image_sha256': actual_image_sha,
              'historical_ledgers_unchanged': old['matches_before'],
              'historical_ledger_count': len(old['files']),
              'source_change_interpretation': 'Prior revisions intentionally differ; each archived run records its own verified freeze.',
              'archived_files': copies}
    write(REPORT / 'verification/campaign_accounting.json', result)
    print(json.dumps({k:v for k,v in result.items() if k not in {'stages', 'archived_files'}}, indent=2))

if __name__ == '__main__':
    main()
