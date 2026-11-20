"""Clearly labelled simulated mid-task human amendments, both actual roles."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as ev

root = ev.ROOT / '20261115-r4b'
previous = ev.ROOT / '20261115-r3b'
stage = sys.argv[1]
if stage == 'initial':
    for mode in ('research', 'review'):
        for case, short, amendment in (
                ('app-json-config', 'json', 'json-root-list-update'),
                ('app-url-query', 'url', 'url-conflicting-merge-update')):
            args = ['--mode', mode, '--case', case, '--amendment', amendment, '--inject-after', '1',
                    '--output', str(root / f'human-{short}-{mode}')]
            if mode == 'review':
                research = (ev.ROOT / '20261115-r2/json-config-research/role' if short == 'json'
                            else previous / 'url-query-research/role')
                args += ['--source', str(previous / 'implementations' / short / 'baseline/solution.py'),
                         '--research', str(research), '--version', '1']
            ev.main(args)
elif stage == 'resolve':
    for mode in ('research', 'review'):
        original = root / f'human-url-{mode}' / 'role'
        result = ev.old.read_json(original / 'outcome.json')
        if result['terminal_status'] != 'WAITING_HUMAN':
            print(f'{mode}: no actual clarification request; scripted answer was NOT supplied.', flush=True)
            continue
        ev.main(['--mode', mode, '--case', 'app-url-query', '--resume-from', str(original), '--resolve',
                 '--output', str(root / f'human-url-{mode}-resolved')])
elif stage in {'amended-audit', 'amended-review'}:
    for short, case in (('json', 'app-json-config-amended'), ('url', 'app-url-query-amended')):
        mode = 'audit' if stage == 'amended-audit' else 'review'
        args = ['--mode', mode, '--case', case,
                '--source', str(previous / 'implementations' / short / 'amended/solution.py'),
                '--output', str(root / f'human-{short}-amended-{mode}')]
        if mode == 'review':
            suffix = '-resolved' if short == 'url' else ''
            args += ['--research', str(root / f'human-{short}-research{suffix}/role'),
                     '--feedback', str(root / f'human-{short}-review{suffix}/role/outcome.json'), '--version', '4']
        ev.main(args)
else:
    raise ValueError('Unknown fixed human-input phase.')
