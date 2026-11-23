#!/usr/bin/env bash
# On the existing classroom Ubuntu setup, run this checkout with a private per-group workspace.
set -euo pipefail
umask 077
repo=$(cd "$(dirname "$0")/../.." && pwd)
command=${1:?supply a team command}
group=${2:?supply a group ID}
shift 2
[[ "$group" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$ && "$group" != *..* ]] || { echo 'Invalid group ID' >&2; exit 2; }
python=${EVO_TEAM_PYTHON:-"$HOME/.local/share/evocollab/scenario-python/bin/python"}
image=${EVO_TEAM_IMAGE:-"$HOME/evocollab-sandbox/images/role-b-support-rework-r5-python311.sif"}
checkout=$(printf '%s' "$repo" | sha256sum | cut -c1-12)
root=${EVO_MANUAL_ROOT:-"${XDG_DATA_HOME:-$HOME/.local/share}/evocollab/prompt-native/$checkout"}
export EVO_DATA_DIR="$root/data" PYTHONPATH="$repo/src" PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
runtime="$root/deployments/$group"
if [[ ! -x "$python" ]]; then echo "Set EVO_TEAM_PYTHON to the installed Ubuntu project Python 3.11 environment." >&2; exit 2; fi
provider=${EVO_TEAM_PROVIDER:-${EVO_LLM_CREDENTIAL_PROVIDER:-deepseek}}
case "$provider" in
    deepseek) export EVO_MODEL=deepseek-v4-pro EVO_LLM_BASE_URL=https://api.deepseek.com/v1 ;;
    hkgai) export EVO_MODEL=t2_hkgai-v3_fp8_1m_e10 EVO_LLM_BASE_URL=https://api1.hkgai.net ;;
    *) echo 'The team provider must be deepseek or hkgai.' >&2; exit 2 ;;
esac
if [[ -n "${EVO_LLM_API_KEY:-}" && "${EVO_LLM_CREDENTIAL_PROVIDER:-}" != "$provider" ]]; then
    echo "Use the saved $provider credential for this group." >&2
    exit 2
fi
export EVO_MODE=real EVO_LLM_PROVIDER="$provider"
export EVO_LLM_TIMEOUT_S="${EVO_LLM_TIMEOUT_S:-90}" EVO_LLM_MAX_OUTPUT_TOKENS=8192
export EVO_TEAM_ROLE_LAUNCHER="$runtime/native-tools"
if [[ "$command" == prepare || "$command" == create ]]; then
    mkdir -p "$root/deployments"
    (
        flock -x 9
        if [[ ! -e "$runtime" ]]; then
            # Publish the path only after all four workspace probes pass. An interrupted
            # first setup can be retried for the same group without deleting its files.
            stage=$(mktemp -d "$root/deployments/.bootstrap-XXXXXXXX")
            "$python" "$repo/scripts/integration/prepare_team_roles.py" --native-only --repo "$repo" --runtime-dir "$stage/workspaces"
            ln -s "$stage/workspaces" "$runtime"
        fi
        "$python" -c 'import os; from evo_ma.integration.native_space import verified_native_launcher; verified_native_launcher(os.environ["EVO_TEAM_ROLE_LAUNCHER"])'
    ) 9>"$runtime.lock" >&2
fi
if [[ "$command" == create ]]; then
    folder=${1:?choose the extracted scenario folder}
    shift
    exec "$python" -m evo_ma team create --session "$group" --roster "$folder/01_role_initialization.md" \
         --task-pack "$folder" --mode live --require-delivery-approval "$@"
fi
service_command=$command
if [[ "$command" == review-delivery ]]; then
    # Signing an archived version is a requester action with no agent execution.
    decision=
    previous=
    for arg in "$@"; do
        case "$arg" in
            --decision=*) decision=${arg#--decision=} ;;
            *) [[ "$previous" != --decision ]] || decision=$arg ;;
        esac
        previous=$arg
    done
    if [[ "$decision" == accept-current ]]; then service_command=; fi
fi
case "$service_command" in
    prepare|start|post|resume|reply|review-delivery)
        # Each group has its own short Unix socket. Callers can supply their own
        # verified service (e.g. a course-specific public behavior test suite).
        if [[ -z "${EVO_CODE_RUNNER_SOCKET:-}" ]]; then
            tag=$(printf '%s' "$runtime" | sha256sum | cut -c1-16)
            socketdir="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/evo-$tag"
            export EVO_CODE_RUNNER_SOCKET="$socketdir/code.sock"
            (
                flock -x 9
                if ! systemctl --user --quiet is-active "evo-prompt-$tag.service"; then
                    systemd-run --user --unit="evo-prompt-$tag" --collect --property=RuntimeMaxSec=1800 \
                        --property="RuntimeDirectory=evo-$tag" --property=RuntimeDirectoryMode=0700 \
                        --setenv="PYTHONPATH=$PYTHONPATH" "$python" -m evo_ma.integration.code_runner serve \
                        --socket "$EVO_CODE_RUNNER_SOCKET" --image "$image" --public-tests "$repo/scripts/local/package_check" >&2
                    for _ in {1..60}; do [[ ! -S "$EVO_CODE_RUNNER_SOCKET" ]] || break; sleep .25; done
                    [[ -S "$EVO_CODE_RUNNER_SOCKET" ]] || { echo "Unable to start the group's verified execution service." >&2; exit 2; }
                fi
            ) 9>"$runtime/runner.lock"
        fi
        ;;
esac
if [[ "$command" == prepare ]]; then
    "$python" -c 'from pathlib import Path; from evo_ma.integration.code_runner import VerifiedCodeRunner; import sys; assert VerifiedCodeRunner.connect(Path(sys.argv[1])).isolation_verified' "$EVO_CODE_RUNNER_SOCKET"
    echo "Verified member workspaces and code service for $group."
    exit 0
fi
exec "$python" -m evo_ma team "$command" --session "$group" "$@"
