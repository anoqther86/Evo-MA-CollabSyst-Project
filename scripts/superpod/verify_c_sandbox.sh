#!/usr/bin/env bash
set -euo pipefail

# Run only inside an allocated SuperPOD compute job. This script records facts;
# it does not convert an unavailable capability into a pass.
report=${1:-coder_superpod_evidence.txt}
{
  echo "timestamp_utc=$(date -u +%FT%TZ)"
  echo "host=$(hostname)"
  echo "kernel=$(uname -sr)"
  echo "python=$(python3 --version 2>&1 || true)"
  echo "apptainer=$(apptainer --version 2>&1 || true)"
  echo "slurm_job_id=${SLURM_JOB_ID:-UNSET}"
  echo "pwd=$PWD"
  echo "gpu_visibility=${CUDA_VISIBLE_DEVICES:-UNSET}"
  echo "nvidia_smi_begin"
  nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv,noheader 2>&1 || true
  echo "nvidia_smi_end"
  if ! command -v apptainer >/dev/null 2>&1; then
    echo "result=UNVERIFIED"
    echo "reason=apptainer_not_available"
    exit 2
  fi
  if [[ -z ${SLURM_JOB_ID:-} ]]; then
    echo "result=UNVERIFIED"
    echo "reason=not_inside_allocated_slurm_job"
    exit 2
  fi
  echo "result=READY_FOR_IMAGE_TESTS"
} | tee "$report"
