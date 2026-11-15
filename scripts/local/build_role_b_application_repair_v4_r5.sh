#!/usr/bin/env bash
# Separate application evaluation snapshot; preserve all prior campaigns.
set -euo pipefail
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
stage='/home/aurora/evocollab-sandbox/build/role-b-application-repair-v4-r5'
image='/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r5-python311.sif'
if [[ $EUID -ne 0 || -e "$stage" || -e "$image" ]]; then
    echo 'Use root and fresh fixed application build/image paths; preserve previous snapshots.' >&2
    exit 1
fi
mkdir -p "$stage"
tar -C "$repo" --exclude='__pycache__' --exclude='*.pyc' -cf - src pyproject.toml | tar -C "$stage" -xf -
/usr/bin/apptainer build --disable-cache "$image" "$repo/scripts/local/images/role-b-application-repair-v4-r5-python311.def"
chown root:root "$image"
chmod 0444 "$image"
sha256sum "$image"
