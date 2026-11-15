"""Execute public/private controls, or actual Reviewer, without projecting labels."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as experiment

stage = sys.argv[1]
if stage not in {'audit', 'review'}:
    raise ValueError('Choose audit or review.')
root = experiment.ROOT / '20261115-r3b'
for case in sys.argv[2:]:
    short = {'app-csv': 'csv', 'app-sqlite': 'sqlite', 'app-asyncio': 'asyncio',
             'app-json-config': 'json', 'app-url-query': 'url'}[case]
    source_root = experiment.ROOT / ('20261115-r1' if short in {'csv', 'sqlite', 'asyncio'} else '20261115-r3b')
    research = (experiment.ROOT / '20261115-r2/json-config-research/role' if short == 'json'
                else root / (case[4:] + '-research') / 'role')
    for variant in ('baseline', 'seeded'):
        source = source_root / 'implementations' / short / variant / 'solution.py'
        args = ['--mode', stage, '--case', case, '--source', str(source),
                '--output', str(root / f'{short}-{variant}-{stage}')]
        if stage == 'review':
            args += ['--research', str(research), '--version', '1' if variant == 'baseline' else '2']
        experiment.main(args)
