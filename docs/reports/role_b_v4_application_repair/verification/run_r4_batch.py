"""Fixed r4 validation phases, with all paid attempts on the existing ledger."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as ev

root = ev.ROOT / '20261115-r4b'
previous = ev.ROOT / '20261115-r3b'
names = {'app-csv': 'csv', 'app-sqlite': 'sqlite', 'app-asyncio': 'asyncio',
         'app-json-config': 'json', 'app-url-query': 'url'}

def research(case):
    if case == 'app-json-config':
        return ev.ROOT / '20261115-r2/json-config-research/role'
    base = root if case in {'app-csv', 'app-sqlite'} else previous
    return base / (case[4:] + '-research') / 'role'

stage = sys.argv[1]
if stage == 'research':
    for case in ('app-csv', 'app-sqlite'):
        name = case[4:] + '-research'
        ev.main(['--mode', 'research', '--case', case, '--resume-from', str(previous / name / 'role'),
                 '--continue-failure', '--output', str(root / name)])
elif stage in {'controls', 'repairs', 'repair-audit'}:
    for case, short in names.items():
        variants = ('baseline', 'seeded') if stage == 'controls' else ('repaired',)
        for variant in variants:
            source_root = ev.ROOT / ('20261115-r1' if short in {'csv', 'sqlite', 'asyncio'} and variant != 'repaired'
                                     else '20261115-r3b')
            source_variant = 'repaired-final' if short == 'asyncio' and variant == 'repaired' else variant
            source = source_root / 'implementations' / short / source_variant / 'solution.py'
            mode = 'audit' if stage == 'repair-audit' else 'review'
            args = ['--mode', mode, '--case', case, '--source', str(source),
                    '--output', str(root / f'{short}-{variant}-{mode}')]
            if mode == 'review':
                args += ['--research', str(research(case)), '--version',
                         str(4 if source_variant == 'repaired-final' else {'baseline': 1, 'seeded': 2, 'repaired': 3}[variant])]
                if variant == 'repaired':
                    args += ['--feedback', str(previous / f'{short}-seeded-review/role/outcome.json')]
                    args += ['--coder-response', str(source.parent / 'NOTES.md'),
                             '--regression-suite', str(source.parent / 'public_regression.py')]
            ev.main(args)
else:
    raise ValueError('Unknown fixed phase.')
