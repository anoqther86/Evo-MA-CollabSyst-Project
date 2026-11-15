"""Copy new reviewed development versions; never overwrite changed old bytes."""
from pathlib import Path
import shutil
import hashlib

source = Path(__file__).resolve().parents[1] / 'implementations'
destination = Path('/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair/20261115-r3b/implementations')
count = 0
for path in source.rglob('*'):
    if not path.is_file() or path.suffix not in {'.py', '.md'}:
        continue
    target = destination / path.relative_to(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() != path.read_bytes():
            if path.suffix != '.md':
                raise ValueError('Use a new version directory; never overwrite prior code.')
            prior = target.with_name(target.stem + '.prior-' + hashlib.sha256(target.read_bytes()).hexdigest()[:12] + '.md')
            if not prior.exists():
                shutil.copyfile(target, prior)
            shutil.copyfile(path, target)
            count += 1
        continue
    shutil.copyfile(path, target)
    count += 1
print(f'Copied {count} new implementation files; existing versions preserved.')
