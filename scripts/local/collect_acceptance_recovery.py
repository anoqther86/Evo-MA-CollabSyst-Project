"""Archive the authorized recovery once, without altering prior evidence."""
import hashlib
import json
from pathlib import Path
import shutil

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO / 'docs/reports/role_b_closed_loop_20261119d'
SOURCE = Path('/home/aurora/evocollab-sandbox/reports/role-b-closed-loop-20261119d-acceptance-recovery')
TARGET = REPORT / 'acceptance-recovery/results'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open('x', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)


def main():
    outcome = read(SOURCE / 'outcome.json')
    ledger = read(SOURCE / 'ledger-after.json')
    before = read(REPORT / 'acceptance-recovery/inputs/predecessor-ledger.json')
    previous = read(REPORT / 'timeout-recovery/final-accounting.json')
    extra = ledger['calls'][10:]
    if (len(before['calls']) != 10 or ledger['calls'][:10] != before['calls']
            or ledger['binding'] != before['binding'] or ledger['max_calls'] != 14
            or len(extra) > 4 or not ledger.get('quota_amendments')
            or outcome['http_topic_attempts'] != len(ledger['calls'])):
        raise ValueError('Recovery quota or predecessor integrity mismatch.')
    phases = [row['metadata']['recovery_phase'] for row in extra]
    if any(phase not in {'critic', 'reviewer'} for phase in phases) or any(phases.count(phase) > 2 for phase in set(phases)):
        raise ValueError('Recovery phase count invalid.')
    if TARGET.exists() or any(path.is_symlink() for path in (SOURCE, *SOURCE.parents)):
        raise ValueError('Archive already exists or source is aliased.')
    source_files = sorted(path for path in SOURCE.rglob('*') if path.is_file())
    if any(path.is_symlink() for path in SOURCE.rglob('*')):
        raise ValueError('Aliased archive member rejected.')
    shutil.copytree(SOURCE, TARGET)
    manifest = []
    for path in source_files:
        relative = path.relative_to(SOURCE)
        if sha(path) != sha(TARGET / relative):
            raise ValueError('Archive copy hash mismatch.')
        manifest.append({'path': relative.as_posix(), 'sha256': sha(path), 'bytes': path.stat().st_size})
    known = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0,
             'cache_hit_tokens': 0, 'cache_miss_tokens': 0}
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
    combined = {name: previous['combined_known_usage'][name] + value for name, value in known.items()}
    accounting = {
        'scope': 'Current user request, including explicitly authorized HTTP-only extension.',
        'new_attempts': len(extra), 'new_phase_counts': {phase: phases.count(phase) for phase in sorted(set(phases))},
        'current_request_attempts': 28 + len(ledger['calls']),
        'topic_totals': {'python': 10, 'java': 9, 'javascript': 9, 'http': len(ledger['calls'])},
        'topic_caps': {'python': 10, 'java': 10, 'javascript': 10, 'http': 14},
        'new_known_usage': known, 'combined_known_usage': combined,
        'new_unknown_usage_calls': unknown_usage, 'new_unknown_cache_calls': unknown_cache,
        'combined_unknown_usage_calls': previous['combined_unknown_charge_timeout_attempts'] + unknown_usage,
        'prior_unknown_charge_timeout_attempts': 2, 'currency_cost': None,
        'original_ten_calls_and_binding_preserved': True, 'old_archives_unchanged_by_collection': True,
        'authorization': '../inputs/authorization.json', 'quota_amendments': ledger['quota_amendments'],
        'outcome': outcome, 'archived_files': len(manifest), 'all_archive_hashes_verified': True,
        'semantic_grade_inferred': False, 'collector_sha256': sha(Path(__file__)),
        'usage_limitation': 'Known token totals exclude unknown-charge attempts, but every attempt counts toward the topic cap.'}
    save(REPORT / 'acceptance-recovery/collected-evidence-manifest.json', manifest)
    save(REPORT / 'acceptance-recovery/final-accounting.json', accounting)
    first = read(REPORT / 'results/http_response_cache_directives/review-initial/final.json')['reply']
    critic = read(TARGET / 'critic/final.json')
    parts = [
        '# Actual report correction and accepted-delivery recovery',
        'The original failed runs remain preserved. Historical author outputs were replayed locally; only the internal critic and final Reviewer make new paid requests. The exact original corrected content is retained, not replaced by a reference answer.',
        '## Original generated report',
        (REPORT / 'results/http_response_cache_directives/version-1/research.md').read_text(encoding='utf-8'),
        '## Actual initial Reviewer feedback after the simulated human amendment',
        '```json\n' + json.dumps(first['payload'], ensure_ascii=False, indent=2) + '\n```',
        '## Actual new internal-audit result',
        '```json\n' + json.dumps({'reply_kind': critic['reply']['kind'],
            'accepted_pending_write': critic.get('accepted_action', False),
            'author_replays': critic.get('author_replays'), 'fresh_critic_calls': critic.get('critic_calls'),
            'proposal_audit': critic['reply'].get('resume_state', {}).get('proposal_audit'),
            'failure_payload': critic['reply']['payload'] if not critic.get('accepted_action') else None},
            ensure_ascii=False, indent=2) + '\n```']
    if outcome.get('accepted_delivery'):
        parts += ['## Actual accepted version 3',
            'These bytes were written after a fresh validated internal audit in a new recovery staging branch. The old diagnostic version 2 was not relabelled.',
            (TARGET / 'version-3/research.md').read_text(encoding='utf-8')]
    else:
        parts += ['## Delivery status', 'No new accepted write occurred. The existing revision remains a diagnostic draft.']
    if (TARGET / 'reviewer/final.json').exists():
        review = read(TARGET / 'reviewer/final.json')['reply']
        parts += ['## Actual fresh Reviewer result', '```json\n' + json.dumps({
            'kind': review['kind'], 'payload': review['payload'],
            'review_checks': review.get('resume_state', {}).get('review_checks'),
            'human_decisions': review.get('resume_state', {}).get('human_decisions')},
            ensure_ascii=False, indent=2) + '\n```']
    parts += ['## Recorded outcome', '```json\n' + json.dumps(outcome, ensure_ascii=False, indent=2) + '\n```',
        'See final-accounting.json for counted requests and unknown charges. Source-based independent grading is separate from the protocol result.']
    with (REPORT / 'acceptance-recovery/ACTUAL_OUTPUTS.md').open('x', encoding='utf-8') as handle:
        handle.write('\n\n'.join(parts) + '\n')
    print(json.dumps({key: accounting[key] for key in ('new_attempts', 'current_request_attempts', 'topic_totals',
          'new_known_usage', 'combined_known_usage', 'combined_unknown_usage_calls', 'archived_files')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
