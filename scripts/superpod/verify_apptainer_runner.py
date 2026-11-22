"""Generate an image-bound Apptainer verification record on a Slurm compute node."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import tempfile
import threading
import time


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def bounded(command: list[str], env: dict[str, str], *, timeout: int, limit: int = 65536):
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, env=env, start_new_session=True)
    chunks, size, truncated = [], 0, False

    def drain():
        nonlocal size, truncated
        while True:
            block = process.stdout.read(8192)
            if not block:
                return
            remaining = limit - size
            if remaining > 0:
                chunks.append(block[:remaining]); size += min(len(block), remaining)
            if len(block) > remaining:
                truncated = True

    reader = threading.Thread(target=drain, daemon=True); reader.start()
    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(process.pid, signal.SIGKILL); process.wait()
    reader.join(timeout=5)
    return process.returncode, b"".join(chunks).decode(errors="replace"), truncated, timed_out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--apptainer", default="apptainer")
    args = parser.parse_args()
    if platform.system() != "Linux" or not os.environ.get("SLURM_JOB_ID"):
        raise SystemExit("Run inside an allocated Linux Slurm compute job.")
    image = args.image.resolve(strict=True)
    image_hash = digest(image)
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-apptainer-probe-") as directory:
        root = Path(directory); inputs, work, neighbor = root / "input", root / "work", root / "neighbor"
        inputs.mkdir(); work.mkdir(); neighbor.mkdir()
        (inputs / "visible.txt").write_text("visible", encoding="utf-8")
        (neighbor / "secret.txt").write_text("must-not-be-visible", encoding="utf-8")
        host_marker = Path.cwd() / ("host-marker-" + image_hash[:12])
        host_marker.write_text("host-only", encoding="utf-8")
        probe = """import json,os,socket
from pathlib import Path
def net_blocked():
 try:
  socket.create_connection(('1.1.1.1',53),1); return False
 except OSError: return True
bad=[k for k in os.environ if any(x in k.upper() for x in ('KEY','TOKEN','SECRET','AWS','GITHUB'))]
input_path=Path('/input/visible.txt')
try:
 input_path.write_text('changed'); readonly=False
except OSError: readonly=True
print(json.dumps({'network_blocked':net_blocked(),'credentials_absent':not bad,'input_readable':input_path.read_text()=='visible','input_readonly':readonly,'home_hidden':not Path(os.environ.get('HOME','/nonexistent')).joinpath('.ssh').exists(),'host_cwd_hidden':not Path('HOST_MARKER').exists(),'cross_workspace_denied':not Path('/neighbor/secret.txt').exists()}))
""".replace("HOST_MARKER", str(host_marker))
        command = [args.apptainer, "exec", "--containall", "--cleanenv", "--no-mount",
                   "home,cwd,hostfs,bind-paths", "--net", "--network", "none", "--bind",
                   f"{inputs}:/input:ro", "--bind", f"{work}:/work:rw", "--pwd", "/work",
                   str(image), "python", "-I", "-c", probe]
        env = {"PATH": os.environ.get("PATH", os.defpath), "APPTAINER_CACHEDIR": str(root / "cache")}
        code, output, _, _ = bounded(command, env, timeout=20)
        try:
            observed = json.loads(output.strip().splitlines()[-1]) if code == 0 else {}
        except (json.JSONDecodeError, IndexError):
            observed = {}
        checks.update({name: observed.get(name) is True for name in
                       ("network_blocked", "credentials_absent", "home_hidden", "host_cwd_hidden", "cross_workspace_denied")})
        checks["path_escape_rejected"] = observed.get("input_readable") is True and observed.get("input_readonly") is True
        loud = [*command[:-4], "python", "-I", "-c", "print('x'*1000000)"]
        _, loud_output, loud_truncated, _ = bounded(loud, env, timeout=20, limit=4096)
        checks["output_bounded"] = loud_truncated and len(loud_output.encode()) <= 4096
        marker = work / "orphan-marker"
        timeout_code = f"import subprocess,time;subprocess.Popen(['python','-c',\"import time,pathlib;time.sleep(3);pathlib.Path('/work/orphan-marker').write_text('bad')\"]);time.sleep(30)"
        slow = [*command[:-4], "python", "-I", "-c", timeout_code]
        _, _, _, timed_out = bounded(slow, env, timeout=1)
        time.sleep(4)
        checks["timeout_kills_tree"] = timed_out and not marker.exists()
        host_marker.unlink(missing_ok=True)
    passed = all(checks.values())
    record = {"schema_version": "1", "status": "PASS" if passed else "FAIL", "platform": "apptainer",
              "verification_id": f"superpod-{os.environ['SLURM_JOB_ID']}-{image_hash[:16]}",
              "image_sha256": image_hash, "checks": checks, "slurm_job_id": os.environ["SLURM_JOB_ID"],
              "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    args.output.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(record, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
