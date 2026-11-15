"""Recorded r5 follow-up; preserves every r4 failure and the same 150-call ledger."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as ev

root = ev.ROOT / '20261115-r5'
prior = ev.ROOT / '20261115-r3b'
r4 = ev.ROOT / '20261115-r4b'
stage = sys.argv[1]
if stage == 'human-initial':
    for mode, short, case, amendment in (
        ('review', 'json', 'app-json-config', 'json-root-list-update'),
        ('review', 'url', 'app-url-query', 'url-conflicting-merge-update'),
        ('research', 'url', 'app-url-query', 'url-conflicting-merge-update'),
    ):
        args = ['--mode', mode, '--case', case, '--amendment', amendment,
                '--inject-after', '1', '--output', str(root / f'human-{short}-{mode}')]
        if mode == 'review':
            research = (ev.ROOT / '20261115-r2/json-config-research/role'
                        if short == 'json' else prior / 'url-query-research/role')
            args += ['--source', str(prior / 'implementations' / short / 'baseline/solution.py'),
                     '--research', str(research), '--version', '1']
        ev.main(args)
elif stage == 'human-resolve':
    for mode in ('review', 'research'):
        original = root / f'human-url-{mode}' / 'role'
        outcome = ev.old.read_json(original / 'outcome.json')
        if outcome['terminal_status'] != 'WAITING_HUMAN':
            print(f'{mode}: no actual clarification request; future answer withheld.', flush=True)
            continue
        ev.main(['--mode', mode, '--case', 'app-url-query', '--resume-from', str(original),
                 '--resolve', '--output', str(root / f'human-url-{mode}-resolved')])
elif stage in {'amended-audit', 'amended-review'}:
    selected = (sys.argv[2],) if len(sys.argv) > 2 else ('json', 'url')
    if not set(selected) <= {'json', 'url'}:
        raise ValueError('Unknown amended application')
    for short in selected:
        case = f'app-{short}-' + ('config' if short == 'json' else 'query') + '-amended'
        mode = 'audit' if stage.endswith('audit') else 'review'
        source = prior / 'implementations' / short / 'amended/solution.py'
        args = ['--mode', mode, '--case', case, '--source', str(source),
                '--output', str(root / f'human-{short}-amended-{mode}')]
        if mode == 'review':
            research = (r4 / 'human-json-research/role' if short == 'json'
                        else root / 'human-url-research-resolved/role')
            feedback = root / ('human-json-review/role/outcome.json' if short == 'json'
                               else 'human-url-review-resolved/role/outcome.json')
            args += ['--research', str(research), '--feedback', str(feedback), '--version', '4',
                     '--coder-response', str(source.parent / 'NOTES.md'),
                     '--regression-suite', str(source.parent / 'public_regression.py')]
        ev.main(args)
elif stage == 'csv-fresh':
    # A separately identified new r5 replication, not a reset of the exhausted r2/r3/r4 task.
    ev.main(['--mode', 'research', '--case', 'app-csv', '--output', str(root / 'csv-research-fresh')])
else:
    raise ValueError('Unknown fixed r5 phase')
