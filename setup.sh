#!/usr/bin/env bash
# Install the controller outside the checkout, or verify an existing deployment.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
# Preflight uses the default route without a credential. Provider selection is
# made in run.sh and does not affect the local sandbox or the sample roster.
unset EVO_LLM_API_KEY EVO_LLM_CREDENTIAL_PROVIDER EVO_TEAM_PROVIDER EVO_TEAM_MODEL
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 PIP_DISABLE_PIP_VERSION_CHECK=1
fail() { printf '%s\n' "$*" >&2; exit 2; }
mode=${1:---install}
case "$mode" in --install|--check) ;; *) fail "Use bash setup.sh [--install|--check]";; esac
(( $# <= 1 )) || fail "Use bash setup.sh [--install|--check]"
(( EUID != 0 )) || fail "Run setup as the regular user who will run the team."
[[ "$PWD" != *[:,]* ]] || fail "Move the checkout to a path without commas or colons."
[[ -x /usr/bin/apptainer ]] || fail "Install Apptainer at /usr/bin/apptainer first."
[[ -f /sys/fs/cgroup/cgroup.controllers ]] || fail "Enable cgroup v2."
for tool in systemctl systemd-run flock sha256sum timeout; do
    command -v "$tool" >/dev/null || fail "Required command missing: $tool"
done
systemctl --user show --property=Version --value >/dev/null || fail "Enable a systemd user session."

venv="$HOME/.local/share/evocollab/scenario-python"
py=${EVO_TEAM_PYTHON:-$venv/bin/python}
image=${EVO_TEAM_IMAGE:-$HOME/evocollab-sandbox/images/team-browser-python311.sif}
[[ "$py" == /* && "$image" == /* ]] || fail "Use absolute paths for EVO_TEAM_PYTHON and EVO_TEAM_IMAGE."
if [[ "$mode" == --install && -z "${EVO_TEAM_PYTHON:-}" && ! -x "$py" ]]; then
    [[ ! -e "$venv" || -f "$venv/pyvenv.cfg" ]] || fail "Unexpected directory at $venv. Set EVO_TEAM_PYTHON."
    if command -v python3.11 >/dev/null; then
        python3.11 -m venv "$venv"
    elif command -v uv >/dev/null; then
        uv venv --python 3.11 "$venv"
    else
        fail "Install Python 3.11 with venv or put uv on PATH."
    fi
fi
[[ -x "$py" ]] || fail "Missing Python environment. Run bash setup.sh or set EVO_TEAM_PYTHON."
"$py" -IB -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' ||
    fail "The Linux controller and workspace probes require Python 3.11. Check EVO_TEAM_PYTHON."

# A previous pip download may have stopped after creating the environment.
if [[ "$mode" == --install && -z "${EVO_TEAM_PYTHON:-}" ]]; then
    "$py" -IB -c 'import sys; sys.exit(sys.prefix == sys.base_prefix)' ||
        fail "Expected a virtual environment at $venv."
    "$py" -IB -m pip --version >/dev/null 2>&1 || "$py" -IB -m ensurepip --upgrade
    "$py" -IB -m pip install -r requirements.lock
    "$py" -IB -m pip check
fi
export PYTHONPATH="$PWD/src"
"$py" -B -c 'import pydantic, httpx, langgraph, langsmith; from evo_ma.integration import native_team, team_chat' ||
    fail "Install requirements.lock in the selected Python 3.11 environment."
"$py" -B -m evo_ma team --help >/dev/null
printf '3\n' | "$py" -B -m evo_ma.integration.team_chat >/dev/null

if [[ ! -f "$image" && -z "${EVO_CODE_RUNNER_SOCKET:-}" ]]; then
    [[ -z "${EVO_TEAM_IMAGE:-}" ]] || fail "Custom EVO_TEAM_IMAGE does not exist: $image"
    [[ "$mode" == --install ]] || fail "Missing runner image. Run bash setup.sh first."
    mkdir -p "$(dirname "$image")"
    build_args=(--fakeroot)
    # WSL can reject the binfmt_misc mount in the default subordinate-ID build.
    # Use Apptainer's root-mapped build mode there. Runtime isolation is unchanged.
    if grep -qi microsoft /proc/sys/kernel/osrelease; then
        command -v fakeroot >/dev/null || fail "Install the Ubuntu fakeroot package for WSL builds."
        build_args+=(--ignore-subuid)
    fi
    /usr/bin/apptainer build "${build_args[@]}" "$image" scripts/local/runner.def
fi
[[ -f "$image" || -S "${EVO_CODE_RUNNER_SOCKET:-}" ]] || fail "Missing runner image or service."

# Use a disposable team and an explicit leader. No assignment, API key or model call.
"$py" -IB - <<'PY'
import hashlib
import json
import os
import subprocess
import tempfile

with tempfile.TemporaryDirectory(prefix="evo-preflight-", dir="/tmp") as root:
    env = dict(os.environ, EVO_MANUAL_ROOT=root)
    cli = ["bash", "scripts/local/scenario-team.sh"]
    created = subprocess.run([*cli, "create", "check", "examples/makerspace", "--leader-id", "lead",
                              "--source-mode", "local_only"], env=env, stdout=subprocess.PIPE)
    if created.returncode:
        raise SystemExit(created.stdout.decode("utf-8", "replace") or "Sample team creation failed.")
    state = json.loads(subprocess.check_output([*cli, "status", "check"], env=env))
    if (state["status"] != "CREATED" or state["leader_id"] != "lead" or len(state["actors"]) != 4
            or state["task_count"] != 1 or state["tasks_started"] or state["api_calls"]):
        raise SystemExit("Unexpected sample team state.")
    try:
        subprocess.run([*cli, "prepare", "check"], env=env, check=True)
    finally:
        if not env.get("EVO_CODE_RUNNER_SOCKET"):
            tag = hashlib.sha256(f"{root}/deployments/check".encode()).hexdigest()[:16]
            subprocess.run(["systemctl", "--user", "stop", f"evo-prompt-{tag}.service"], check=False)
PY
echo "R17e preflight passed. Four members, one queued task, zero API calls."
