#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
py=${EVO_TEAM_PYTHON:-"$HOME/.local/share/evocollab/scenario-python/bin/python"}
[[ -x "$py" ]] || { echo "Run bash setup.sh first." >&2; exit 2; }
export PYTHONPATH="$PWD/src" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
export EVO_TEAM_PROVIDER=${EVO_TEAM_PROVIDER:-deepseek}
case "$EVO_TEAM_PROVIDER" in deepseek|hkgai) ;; *) echo "Unknown provider" >&2; exit 2;; esac
if [[ -z "${EVO_LLM_API_KEY:-}" ]]; then
    read -rs -p "$EVO_TEAM_PROVIDER API key (hidden, current session only): " EVO_LLM_API_KEY
    echo
    [[ -n "$EVO_LLM_API_KEY" ]] || exit 2
    export EVO_LLM_API_KEY EVO_LLM_CREDENTIAL_PROVIDER="$EVO_TEAM_PROVIDER"
else
    [[ "${EVO_LLM_CREDENTIAL_PROVIDER:-}" == "$EVO_TEAM_PROVIDER" ]] || { echo "Set EVO_LLM_CREDENTIAL_PROVIDER to the matching provider." >&2; exit 2; }
fi
exec "$py" -B -m evo_ma.integration.team_chat
