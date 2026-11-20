"""Trusted fixed development sequence; uses the campaign's shared 150-call cap."""
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'scripts/local'))
import evaluate_role_b_v4_application_repair as experiment

root = experiment.ROOT / '20261115-r2'
for case in sys.argv[1:]:
    if case not in {'app-csv', 'app-sqlite', 'app-asyncio', 'app-json-config', 'app-url-query'}:
        raise ValueError('Unknown fixed public application.')
    experiment.main(['--mode', 'research', '--case', case, '--output', str(root / (case[4:] + '-research'))])
