#!/usr/bin/env bash
# Installed candidate regression; no model API, keys or live search.
set -euo pipefail
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
out="$repo/docs/reports/role_b_offline_hardening_20261119/verification"
image='/home/aurora/evocollab-sandbox/images/role-b-offline-hardening-r2-python311.sif'
mkdir -p "$out"
sha256sum "$image" | tee "$out/image.sha256.txt"
container=(/usr/bin/apptainer exec --containall --cleanenv --no-eval --no-home --net --network none
    --bind "$repo:/repo:ro" --bind "$out:/verification:rw"
    --env PYTHONDONTWRITEBYTECODE=1 --pwd /repo "$image")
"${container[@]}" python -I -c 'import evo_ma; print(evo_ma.__file__); assert "/site-packages/" in evo_ma.__file__' | tee "$out/installed-package.txt"
"${container[@]}" python -m pytest -q -p no:cacheprovider 2>&1 | tee "$out/full-regression.txt"
"${container[@]}" python /repo/docs/reports/role_b_offline_hardening_20261119/verification/compare_guards.py --output /verification/guard_comparison.json
"${container[@]}" python /repo/docs/reports/role_b_offline_hardening_20261119/verification/snapshot_sources.py --output /verification/source_manifest.json
