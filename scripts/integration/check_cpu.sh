#!/bin/bash
# Run under a CPU allocation with an immutable commit and shared project venv.
set -euo pipefail
umask 077
: "${SLURM_JOB_ID:?requires a CPU batch job}"
: "${PHASE_SOURCE:?full tested Git revision}"
: "${PHASE_EVIDENCE:?external evidence directory}"
: "${PHASE_CHECK:?offline, live, coordinator-mid or coordinator-probe}"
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
run_tests() {
    local rc=0
    "$python_test" -m pytest -q --disable-warnings --tb=short --junitxml="$run_dir/pytest.xml" >"$run_dir/pytest.txt" 2>&1 || rc=$?
    tail -10 "$run_dir/pytest.txt"
    return "$rc"
}
case "$PHASE_CHECK" in
  offline)
    "$python_test" - <<'PY'
import socket
try:
    with socket.create_connection(('api1.hkgai.net',443),timeout=5):
        print('HKGAI gateway TCP/443 reachable from CPU allocation')
except (OSError,TimeoutError) as exc: print('gateway preflight:',type(exc).__name__)
PY
    test_rc=0
    run_tests || test_rc=$?
    "$python_test" scripts/integration/rehearse.py --mode offline --session "desk-offline-$SLURM_JOB_ID" --data-dir "$EVO_DATA_DIR" --output "$run_dir/rehearsal.json"
    exit "$test_rc"
    ;;
  live)
    session="desk-live-$SLURM_JOB_ID"
    flags=()
    if [[ -n ${PHASE_RESUME_SESSION:-} ]]; then
        session="$PHASE_RESUME_SESSION"
        flags+=(--continue-session)
    fi
    if [[ -n ${PHASE_RETRY_SESSION:-} ]]; then
        session="$PHASE_RETRY_SESSION"
        flags=(--retry-round-two)
    fi
    live_rc=0
    "$python_test" scripts/integration/rehearse.py "${flags[@]}" --mode live --session "$session" --data-dir "$EVO_DATA_DIR" --env-file "$repo/.env" --output "$run_dir/rehearsal.json" || live_rc=$?
    if [[ ${PHASE_TEST_ALSO:-0} == 1 ]]; then
        test_rc=0
        run_tests || test_rc=$?
        if [[ ${PHASE_OFFLINE_ALSO:-0} == 1 ]]; then
            "$python_test" scripts/integration/rehearse.py --mode offline --session "desk-offline-$SLURM_JOB_ID" --data-dir "$EVO_DATA_DIR" --output "$run_dir/offline.json"
        fi
        if (( test_rc )); then exit "$test_rc"; fi
    fi
    exit "$live_rc"
    ;;
  coordinator-mid)
    : "${MID_PROFILE:?teacher scenario profile}" "${MID_SESSION:?fixed session ID}" "${MID_ARCHIVE:?path to Mid_Test.zip}"
    driver_rc=0
    "$python_test" scripts/integration/check_coordinator_mid.py \
      --archive "$MID_ARCHIVE" --profile "$MID_PROFILE" --session "$MID_SESSION" \
      --data-dir "$EVO_DATA_DIR" --env-file "$repo/.env" --round-seconds 390 \
      --reply-wait-seconds 390 || driver_rc=$?
    "$python_test" scripts/integration/summarize_coordinator_mid.py \
      --data-dir "$EVO_DATA_DIR" --session "$MID_SESSION" --output "$run_dir/coordinator.json"
    exit "$driver_rc"
    ;;
  coordinator-probe)
    rc=0
    run_tests || rc=$?
    probe_rc=0
    "$python_test" scripts/integration/probe_coordinator_handoff.py \
      --data-dir "$EVO_DATA_DIR" --env-file "$repo/.env" --output "$run_dir/development-probes.json" || probe_rc=$?
    demo_rc=0
    timeout -k 5s 240s "$python_test" scripts/integration/rehearse.py \
      --mode live --session "coord-dev-$SLURM_JOB_ID" --data-dir "$EVO_DATA_DIR" \
      --env-file "$repo/.env" --output "$run_dir/development-rehearsal.json" || demo_rc=$?
    echo "pytest=$rc decision_probes=$probe_rc development_rehearsal=$demo_rc"
    if (( rc )); then exit "$rc"; fi
    if (( probe_rc )); then exit "$probe_rc"; fi
    exit "$demo_rc"
    ;;
  *) exit 2 ;;
esac
