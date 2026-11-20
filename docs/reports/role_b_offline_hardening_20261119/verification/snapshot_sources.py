"""Hash only implementation/test inputs and compare installed package bytes."""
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
    args = parser.parse_args()
    repo, installed = Path('/repo'), Path(evo_ma.__file__).parent
    entries, mismatches = [], []
    for directory in ('src', 'tests'):
        for file in sorted((repo / directory).rglob('*')):
            if not file.is_file() or '__pycache__' in file.parts or file.suffix == '.pyc':
                continue
            row = {'path':file.relative_to(repo).as_posix(), 'sha256':digest(file), 'bytes':file.stat().st_size}
            if file.is_relative_to(repo / 'src/evo_ma'):
                copied = installed / file.relative_to(repo / 'src/evo_ma')
                row['installed_matches'] = copied.is_file() and digest(copied) == row['sha256']
                if not row['installed_matches']:
                    mismatches.append(row['path'])
            entries.append(row)
    result = {'baseline_commit':'59221215a30e436a8d36634bbb43c1232f5f6902',
              'scope':'local uncommitted offline-hardening candidate',
              'installed_package':str(installed), 'package_source_mismatches':mismatches,
              'pyproject_sha256':digest(repo / 'pyproject.toml'), 'files':entries}
    Path(args.output).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'hashed_files':len(entries), 'package_source_mismatches':mismatches}))
    if mismatches:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
