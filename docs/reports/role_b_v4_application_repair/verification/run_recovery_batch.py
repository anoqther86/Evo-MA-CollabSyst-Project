"""Continue actual failed research, preserving its task budget and evidence."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as experiment

for case in sys.argv[1:]:
    if case not in {'app-csv', 'app-sqlite', 'app-asyncio', 'app-url-query'}:
        raise ValueError('Unknown fixed failed application.')
    name = case[4:] + '-research'
    experiment.main(['--mode', 'research', '--case', case,
        '--resume-from', str(experiment.ROOT / '20261115-r2' / name / 'role'),
        '--continue-failure', '--output', str(experiment.ROOT / '20261115-r3b' / name)])
