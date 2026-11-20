"""Freeze implementation/test hashes and compare installed candidate source bytes."""
import argparse
import hashlib
import json
from pathlib import Path

import evo_ma


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--compare')
    args = parser.parse_args()
    repo, installed = Path('/repo'), Path(evo_ma.__file__).parent
    entries, mismatches = [], []
    for directory in ('src', 'tests'):
        for file in sorted((repo / directory).rglob('*')):
            if not file.is_file() or '__pycache__' in file.parts or file.suffix == '.pyc':
                continue
            row = {'path': file.relative_to(repo).as_posix(), 'sha256': digest(file),
                   'bytes': file.stat().st_size}
            if file.is_relative_to(repo / 'src/evo_ma'):
                copied = installed / file.relative_to(repo / 'src/evo_ma')
                row['installed_matches'] = copied.is_file() and digest(copied) == row['sha256']
                if not row['installed_matches']:
                    mismatches.append(row['path'])
            entries.append(row)
    result = {'baseline_commit': '59221215a30e436a8d36634bbb43c1232f5f6902',
              'campaign': 'role_b_closed_loop_20261119c',
              'scope': 'Local closed-loop candidate; no push',
              'installed_package': str(installed), 'package_source_mismatches': mismatches,
              'pyproject_sha256': digest(repo / 'pyproject.toml'), 'files': entries}
    changed = []
    if args.compare:
        previous = json.loads(Path(args.compare).read_text(encoding='utf-8'))
        before = {row['path']: row['sha256'] for row in previous['files']}
        after = {row['path']: row['sha256'] for row in entries}
        changed = sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))
        if result['pyproject_sha256'] != previous['pyproject_sha256']:
            changed.append('pyproject.toml')
        result['changed_since_snapshot'] = changed
    with Path(args.output).open('x', encoding='utf-8') as handle:
        handle.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'hashed_files': len(entries), 'package_source_mismatches': mismatches,
                      'changed_since_snapshot': changed}))
    if mismatches or changed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
