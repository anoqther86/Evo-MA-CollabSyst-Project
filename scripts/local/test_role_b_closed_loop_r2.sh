#!/usr/bin/env bash
# Installed candidate regression, with no credentials or network access.
set -euo pipefail
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
out="$repo/docs/reports/role_b_closed_loop_20261119c/verification/r2"
image='/home/aurora/evocollab-sandbox/images/role-b-closed-loop-r2-python311.sif'
mkdir -p "$out"
sha256sum "$image" | tee "$out/image.sha256.txt"
container=(/usr/bin/apptainer exec --containall --cleanenv --no-eval --no-home --net --network none
    --bind "$repo:/repo:ro" --bind "$out:/verification:rw"
    --env PYTHONDONTWRITEBYTECODE=1 --pwd /repo "$image")
"${container[@]}" python -I -c 'import evo_ma; print(evo_ma.__file__); assert "/site-packages/" in evo_ma.__file__' | tee "$out/installed-package.txt"
"${container[@]}" python -m pytest -q -p no:cacheprovider 2>&1 | tee "$out/full-regression.txt"
"${container[@]}" python /repo/scripts/local/closed_loop_source_integrity.py --output /verification/source_manifest.json
