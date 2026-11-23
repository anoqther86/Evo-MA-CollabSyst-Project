"""Check one fixed role's namespace from inside its Apptainer container."""
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile

import evo_ma.role_worker


def main():
    role = sys.argv[1]
    expected = json.loads(Path("/probe/expected.json").read_bytes())
    names = ("coordinator", "researcher", "coder", "reviewer")
    space = Path("/work")
    host_spaces = Path(expected["host_spaces"])
    namespaces = {name: os.readlink(f"/proc/self/ns/{name}") for name in expected["host_ns"]}
    readonly = {
        fields[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()
        if "ro" in (fields := line.split())[5].split(",")
    }
    with tempfile.TemporaryFile(dir=space) as probe:
        probe.write(b"role write probe")
        probe.seek(0)
        writable = probe.read() == b"role write probe"
    checks = {
        "fixed_identity": role in names,
        "own_sentinel": (space / f"sentinel-{role}").read_text() == f"{expected['team_key']}-{role}\n",
        "other_slot_sentinels_absent": all(
            not (space / f"sentinel-{other}").exists() and not (host_spaces / other / f"sentinel-{other}").exists()
            for other in names if other != role
        ),
        "host_only_sentinel_absent": not Path(expected["host_canary"]).exists(),
        "other_team_private_spaces_absent": (not (space / f"group-{expected['other_key']}").exists()
            and all(not (Path(expected["other_spaces"]) / other / f"sentinel-{other}").exists()
                    for other in names)),
        "private_writable_work": Path.cwd() == space and writable,
        "clean_env": not any(re.match(r"(?:EVO_|HKGAI_|.*(?:TOKEN|API_KEY)$)", key) for key in os.environ),
        "private_namespaces": all(namespaces[name] != host for name, host in expected["host_ns"].items()),
        "network_loopback_only": all(name == "lo" for _, name in socket.if_nameindex()),
        "read_only_code_and_deps": {"/runtime", "/pkg", "/deps"} <= readonly,
        "fixed_import": Path(evo_ma.role_worker.__file__).resolve() == Path("/pkg/evo_ma/role_worker.py"),
    }
    print(json.dumps({"role": role, "checks": checks, "namespaces": namespaces, "passed": all(checks.values())}))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
