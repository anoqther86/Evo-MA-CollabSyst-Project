#!/usr/bin/env bash
# New local candidate: preserve all earlier paid-campaign images and ledgers.
set -euo pipefail
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
stage='/home/aurora/evocollab-sandbox/build/role-b-closed-loop-r1'
image='/home/aurora/evocollab-sandbox/images/role-b-closed-loop-r1-python311.sif'
if [[ $EUID -ne 0 || -e "$stage" || -e "$image" ]]; then
    echo 'Use root and fresh fixed paths; preserve previous snapshots.' >&2
    exit 1
fi
mkdir -p "$stage"
tar -C "$repo" --exclude='__pycache__' --exclude='*.pyc' -cf - src pyproject.toml | tar -C "$stage" -xf -
/usr/bin/apptainer build --disable-cache "$image" "$repo/scripts/local/images/role-b-closed-loop-r1-python311.def"
chown root:root "$image"
chmod 0444 "$image"
sha256sum "$image"
