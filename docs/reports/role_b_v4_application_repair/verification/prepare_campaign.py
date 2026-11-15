"""Preserve prior campaigns and exact baseline code; no network or API calls."""
from pathlib import Path
import hashlib
import json
import shutil

base = Path('/home/aurora/evocollab-sandbox')
root = base / 'reports/role-b-v4-application-repair/20261115-r1'
root.mkdir(parents=True, exist_ok=True)
ledgers = {}
for folder in base.glob('role-b-*-control'):
    if folder.name == 'role-b-application-repair-v4-control':
        continue
    for file in folder.glob('*.json'):
        ledgers[str(file)] = hashlib.sha256(file.read_bytes()).hexdigest()
destination = root / 'prior-ledgers-sha256.json'
with destination.open('x') as handle:
    json.dump(ledgers, handle, indent=2)
prior = base / 'reports/role-b-v4-application/20261115/implementations'
manifest = {'origin': 'Exact pre-existing development code, reused as frozen controls.', 'files': {}}
for case in ('csv', 'sqlite', 'asyncio'):
    for old, label in (('v1', 'baseline'), ('v2', 'seeded')):
        source = prior / case / old / 'solution.py'
        target = root / 'implementations' / case / label / 'solution.py'
        target.parent.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(source, target)
        manifest['files'][str(target.relative_to(root))] = {
            'origin': str(source), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}
with (root / 'baseline-code-provenance.json').open('x') as handle:
    json.dump(manifest, handle, indent=2)
print(json.dumps({'root': str(root), 'old_ledgers_preserved': len(ledgers), 'baseline_files': len(manifest['files'])}))
