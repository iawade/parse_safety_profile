#!/usr/bin/env bash
#
# Script:  01_eqtl_landscape_donut.sh
# Purpose: "Landscape of <GENE> eQTLs" donut, tables and draft slide text from
#          ANY finished safety profile.
#
# Usage (seconds; head node is fine):
#   DATA_DIR=<output dir> bash 01_eqtl_landscape_donut.sh /path/to/safety_workflow/OXTR
#   DATA_DIR=<output dir> PROFILE_BASE=/path/to/safety_workflow bash 01_eqtl_landscape_donut.sh OXTR
# Optional:
#   N_TOTAL_EQTL_DATASETS=<n>  eQTL datasets in the profile's DAL release (adds the
#                              "X% of all eQTL datasets" sentence; query in README)
#   BACKGROUND=<tsv>           genome-wide eQTL landscape for the Fisher's test
#                              (default: the BI global landscape table below)

set -euxo pipefail

CODE_DIR=$(cd "$(dirname "$0")" && pwd)
source "${CODE_DIR}/lib_common.sh"
resolve_profile "${1:-}"
require_output_dir
# Genome-wide eQTL landscape (all protein-coding genes; signals per tissue category)
BACKGROUND=${BACKGROUND:-/data/scratch/project/bi/bi-cgas-sting/eQTL_survey/Chunks/GlobalLandscapeSummary.GeneSummary.TissueCounts.tsv}
[[ -f "${BACKGROUND}" ]] || { echo "ERROR: BACKGROUND not found: ${BACKGROUND}" >&2; exit 1; }

umask 002   # keep project outputs group-writable
mkdir -p "${DATA_DIR}/${GENE}"
echo "Host: $(hostname)  Code ref: $(git -C "${CODE_DIR}" describe --always --dirty 2>/dev/null || echo 'not committed')"
singularity inspect --labels "${SIF}" | grep -E 'image\.(version|revision)' || true

EXTRA=()
[[ -n "${N_TOTAL_EQTL_DATASETS:-}" ]] && EXTRA+=(--n-total-eqtl-datasets "${N_TOTAL_EQTL_DATASETS}")

singularity exec -B /data:/data "${SIF}" \
  python "${CODE_DIR}/eqtl_landscape_donut.py" \
    --profile-dir "${PROFILE_DIR}" --background "${BACKGROUND}" \
    --out-dir "${DATA_DIR}/${GENE}" "${EXTRA[@]}"
