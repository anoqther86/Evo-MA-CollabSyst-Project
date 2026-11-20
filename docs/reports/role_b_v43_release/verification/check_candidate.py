import hashlib
import json
import pathlib
import subprocess
import tarfile

BASE = pathlib.Path('/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP')
REPO = BASE / 'Evo-MA-CollabSyst-RoleB'
CHECKS = BASE / '.release_checks/v43'
candidate = json.loads((CHECKS / 'candidate.json').read_text(encoding='utf-8-sig'))
tree = candidate['tree']
archive = CHECKS / ('candidate-' + tree + '.tar')
destination = pathlib.Path('/tmp/role-b-v43-' + tree)
if destination.exists():
    raise SystemExit('Fresh publication-check directory required.')
destination.mkdir()
byte_checks = []
with tarfile.open(archive) as packed:
    members = packed.getmembers()
    for member in members:
        target = (destination / member.name).resolve()
        if not target.is_relative_to(destination.resolve()) or not (member.isfile() or member.isdir()):
            raise SystemExit('Unexpected archive member.')
    for name in candidate['staged_paths']:
        if not name.startswith(('src/', 'tests/', 'scripts/', 'fixtures/', 'docs/reports/')):
            continue
        blob = packed.extractfile(name).read()
        local = (REPO / name).read_bytes()
        byte_checks.append({'path': name, 'exact_bytes': blob == local,
                            'archive_sha256': hashlib.sha256(blob).hexdigest()})
    if any(not check['exact_bytes'] for check in byte_checks):
        (CHECKS / 'byte-audit.json').write_text(json.dumps(byte_checks, indent=2), encoding='utf-8')
        raise SystemExit('Staged evidence/source bytes changed.')
    packed.extractall(destination)
image = pathlib.Path('/home/aurora/evocollab-sandbox/images/role-b-closed-loop-r2-python311.sif')
image_sha = hashlib.sha256(image.read_bytes()).hexdigest()
if image_sha != '165897c6c2b15697ddfe5ae1e93153eedfe94e6c2657359791c12be8a4d57944':
    raise SystemExit('Installed candidate image changed.')
audit = {'tree': tree, 'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
         'checked_staged_files': len(byte_checks), 'all_exact_bytes': True,
         'image_sha256': image_sha, 'checks': byte_checks, 'paid_api_calls': 0}
(CHECKS / 'byte-audit.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
print(json.dumps({key: audit[key] for key in ('tree', 'checked_staged_files', 'all_exact_bytes', 'paid_api_calls')}), flush=True)
container = ['/usr/bin/apptainer', 'exec', '--containall', '--cleanenv', '--no-eval', '--no-home',
    '--net', '--network', 'none', '--bind', str(destination) + ':/repo:ro',
    '--env', 'PYTHONDONTWRITEBYTECODE=1', '--pwd', '/repo', str(image)]
integrity = 'import pathlib,evo_ma; a=pathlib.Path("/repo/src/evo_ma"); b=pathlib.Path(evo_ma.__file__).parent; bad=[str(p.relative_to(a)) for p in a.rglob("*.py") if p.read_bytes() != (b/p.relative_to(a)).read_bytes()]; print({"installed_source_mismatches":bad}); assert not bad'
subprocess.run([*container, 'python', '-I', '-c', integrity], check=True)
with (CHECKS / 'pytest-release.txt').open('w', encoding='utf-8') as log:
    process = subprocess.Popen([*container, 'python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in process.stdout:
        log.write(line)
        log.flush()
        print(line, end='', flush=True)
    code = process.wait()
if code:
    raise SystemExit(code)
print('STAGED_RELEASE_OFFLINE_CHECK_PASSED', flush=True)
