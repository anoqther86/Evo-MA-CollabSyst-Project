"""One-shot archive/accounting of the last two already authorized requests."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO / 'docs/reports/role_b_closed_loop_20261119d'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open('x', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--report-name', required=True)
    args = parser.parse_args()
    source = args.source
    if (source.parent != Path('/home/aurora/evocollab-sandbox/reports')
            or not source.name.startswith('role-b-closed-loop-20261119d-')):
        raise ValueError('Unexpected archive location.')
    destination = (REPORT / args.report_name).resolve()
    if not destination.is_relative_to(REPORT.resolve()) or destination == REPORT.resolve():
        raise ValueError('Destination must remain inside this experiment report.')
    target = destination / 'results'
    old = read(REPORT / 'acceptance-recovery/results/ledger-after.json')
    baseline = read(REPORT / 'acceptance-recovery/final-accounting.json')
    ledger = read(source / 'ledger-after.json')
    outcome = read(source / 'outcome.json')
    extra = ledger['calls'][12:]
    if (len(old['calls']) != 12 or ledger['calls'][:12] != old['calls']
            or ledger['binding'] != old['binding'] or ledger['max_calls'] != 14
            or len(extra) > 2 or len(ledger['calls']) > 14
            or ledger['quota_amendments'] != old['quota_amendments']):
        raise ValueError('Original history or authorized total changed.')
    if target.exists() or any(path.is_symlink() for path in (source, *source.parents)):
        raise ValueError('Archive exists or source aliases another path.')
    if any(path.is_symlink() for path in source.rglob('*')):
        raise ValueError('Aliased source member.')
    destination.mkdir(exist_ok=True)
    shutil.copytree(source, target)
    manifest = []
    for path in sorted(source.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if sha(path) != sha(target / relative):
            raise ValueError('Archive copy hash mismatch.')
        manifest.append({'path': relative.as_posix(), 'sha256': sha(path), 'bytes': path.stat().st_size})
    known = dict.fromkeys(baseline['combined_known_usage'], 0)
    unknown_usage = unknown_cache = 0
    for call in extra:
        usage = call.get('usage')
        if isinstance(usage, dict) and usage.get('total_tokens', 0) > 0:
            for name in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                known[name] += usage[name]
        else:
            unknown_usage += 1
        cache = call.get('cache_usage', {})
        if cache.get('status') == 'known':
            known['cache_hit_tokens'] += cache['hit_tokens']
            known['cache_miss_tokens'] += cache['miss_tokens']
        else:
            unknown_cache += 1
    result = {
        'current_request_attempts': 40 + len(extra), 'followup_attempts': len(extra),
        'approved_extension_attempts_used': len(ledger['calls']) - 10,
        'approved_extension_max': 4, 'topic_totals': {'python': 10, 'java': 9, 'javascript': 9, 'http': len(ledger['calls'])},
        'known_followup_usage': known,
        'combined_known_usage': {key: baseline['combined_known_usage'][key] + value for key, value in known.items()},
        'combined_unknown_usage_calls': baseline['combined_unknown_usage_calls'] + unknown_usage,
        'followup_unknown_cache_calls': unknown_cache, 'currency_cost': None,
        'original_twelve_calls_and_binding_preserved': True, 'original_user_quota_amendment_preserved': True,
        'allocation_note': 'Root reallocated the remaining two requests within the already authorized four-request total; this is not new user approval.',
        'archived_files': len(manifest), 'all_archive_hashes_verified': True,
        'collector_sha256': sha(Path(__file__)), 'outcome': outcome,
        'semantic_grade_inferred': False,
        'usage_limitation': 'Two earlier timeout charges remain unknown and excluded from known token totals, but all attempts count.'}
    save(destination / 'collected-evidence-manifest.json', manifest)
    save(destination / 'final-accounting.json', result)
    print(json.dumps({key: result[key] for key in ('current_request_attempts', 'topic_totals', 'combined_known_usage',
          'combined_unknown_usage_calls', 'archived_files')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
