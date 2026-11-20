#!/bin/bash
# Run under a CPU allocation with an immutable commit and shared project venv.
set -euo pipefail
umask 077
: "${SLURM_JOB_ID:?requires a CPU batch job}"
: "${PHASE_SOURCE:?full tested Git revision}"
: "${PHASE_EVIDENCE:?external evidence directory}"
: "${PHASE_CHECK:?offline or live}"
repo=$(git rev-parse --show-toplevel)
run_dir="$PHASE_EVIDENCE/$SLURM_JOB_ID"
mkdir -p "$run_dir"
temp_dir=$(mktemp -d)
trap 'rm -rf -- "$temp_dir"' EXIT
mkdir "$temp_dir/source"
git archive "$PHASE_SOURCE" | tar -x -C "$temp_dir/source"
git rev-parse "$PHASE_SOURCE" > "$run_dir/source.txt"
python_bin="$repo/.venv/bin/python"
"$python_bin" -m venv --without-pip "$temp_dir/venv"
python_test="$temp_dir/venv/bin/python"
"$python_bin" - "$temp_dir" <<'PY'
from pathlib import Path
import sys, site
tmp=Path(sys.argv[1])
dep=Path(site.getsitepackages()[0])
target=next((tmp/'venv/lib').glob('python*/site-packages'))
(target/'phase2.pth').write_text(str(tmp/'source/src')+'\n'+str(dep)+'\n')
PY
cd "$temp_dir/source"
export PYTHONDONTWRITEBYTECODE=1 LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
export EVO_DATA_DIR="$PHASE_EVIDENCE/data"
"$python_test" -I -c 'import evo_ma,sys;print("source",evo_ma.__file__,sys.version)'
case "$PHASE_CHECK" in
  offline)
    "$python_test" - <<'PY'
import socket
try:
    with socket.create_connection(('api1.hkgai.net',443),timeout=5):
        print('HKGAI gateway TCP/443 reachable from CPU allocation')
except (OSError,TimeoutError) as exc: print('gateway preflight:',type(exc).__name__)
PY
    if "$python_test" -m pytest -q --disable-warnings --tb=short --junitxml="$run_dir/pytest.xml" >"$run_dir/pytest.txt" 2>&1; then test_rc=0; else test_rc=$?; fi
    tail -10 "$run_dir/pytest.txt"
    "$python_test" scripts/integration/rehearse.py --mode offline --session "desk-offline-$SLURM_JOB_ID" --data-dir "$EVO_DATA_DIR" --output "$run_dir/rehearsal.json"
    exit "$test_rc"
    ;;
  live)
    "$python_test" scripts/integration/rehearse.py --mode live --session "desk-live-$SLURM_JOB_ID" --data-dir "$EVO_DATA_DIR" --env-file "$repo/.env" --output "$run_dir/rehearsal.json"
    ;;
  *) exit 2 ;;
esac
