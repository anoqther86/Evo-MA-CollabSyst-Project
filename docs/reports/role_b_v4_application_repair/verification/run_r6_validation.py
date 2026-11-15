"""Bounded final human-update checks; all earlier failures remain archived."""
from pathlib import Path
import sys
repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as ev

root = ev.ROOT / '20261115-r6'
prior = ev.ROOT / '20261115-r3b'
r4, r5 = ev.ROOT / '20261115-r4b', ev.ROOT / '20261115-r5'
stage = sys.argv[1]
if stage == 'url-initial':
    # Same original handoff as r5, so the clarification comparison is not confounded by replacement sources.
    ev.main(['--mode', 'review', '--case', 'app-url-query',
             '--source', str(prior / 'implementations/url/baseline/solution.py'),
             '--research', str(prior / 'url-query-research/role'), '--version', '1',
             '--amendment', 'url-conflicting-merge-update', '--inject-after', '1',
             '--output', str(root / 'human-url-review')])
elif stage == 'url-resolve':
    original = root / 'human-url-review/role'
    if ev.old.read_json(original / 'outcome.json')['terminal_status'] != 'WAITING_HUMAN':
        print('No actual clarification request; future answer withheld.', flush=True)
    else:
        ev.main(['--mode', 'review', '--case', 'app-url-query', '--resume-from', str(original),
                 '--resolve', '--output', str(root / 'human-url-review-resolved')])
elif stage in {'amended-audit', 'amended-review'}:
    short = sys.argv[2]
    if short not in {'json', 'url'}:
        raise ValueError('Unknown amended application')
    case = 'app-json-config-amended' if short == 'json' else 'app-url-query-amended'
    mode = 'audit' if stage.endswith('audit') else 'review'
    source = prior / 'implementations' / short / 'amended/solution.py'
    args = ['--mode', mode, '--case', case, '--source', str(source),
            '--output', str(root / f'human-{short}-amended-{mode}')]
    if mode == 'review':
        research = r4 / ('human-json-research/role' if short == 'json' else 'human-url-research/role')
        feedback = (r5 / 'human-json-review/role/outcome.json' if short == 'json'
                    else root / 'human-url-review-resolved/role/outcome.json')
        args += ['--research', str(research), '--feedback', str(feedback), '--version', '4',
                 '--coder-response', str(source.parent / 'NOTES.md'),
                 '--regression-suite', str(source.parent / 'public_regression.py')]
    ev.main(args)
else:
    raise ValueError('Unknown final validation phase')
