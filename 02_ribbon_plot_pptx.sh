#!/usr/bin/env bash
#
# Script:  02_ribbon_plot_pptx.sh
# Purpose: Simple editable ribbon slide (reduced <-> increased expression only,
#          .pptx -> Google Slides) plus an items TSV, from ANY safety profile.
#          For the full team template use 03_perturbation_profile.sh.
#
# Usage (seconds; head node is fine; no DAL token needed):
#   DATA_DIR=<output dir> bash 02_ribbon_plot_pptx.sh /path/to/safety_workflow/OXTR
#   DATA_DIR=<output dir> PROFILE_BASE=/path/to/safety_workflow bash 02_ribbon_plot_pptx.sh OXTR
#   ITEMS=<edited items.tsv> ...   # redraw after filtering (set show=FALSE)
# Before the first run: bash 00_setup_python_pptx.sh

set -euxo pipefail

CODE_DIR=$(cd "$(dirname "$0")" && pwd)
source "${CODE_DIR}/lib_common.sh"
resolve_profile "${1:-}"
require_output_dir
require_pptx

umask 002
mkdir -p "${DATA_DIR}/${GENE}"
echo "Host: $(hostname)  Code ref: $(git -C "${CODE_DIR}" describe --always --dirty 2>/dev/null || echo 'not committed')"
singularity inspect --labels "${SIF}" | grep -E 'image\.version' || true

EXTRA=()
[[ -n "${ITEMS:-}" ]] && EXTRA+=(--items "${ITEMS}")
[[ -f "${LOGO}" ]] && EXTRA+=(--logo "${LOGO}")

PYTHONPATH="${PPTX_LIB}" singularity exec -B /data:/data -B "${HOME}:${HOME}" "${SIF}" \
  python "${CODE_DIR}/ribbon_plot_pptx.py" \
    --profile-dir "${PROFILE_DIR}" --out-dir "${DATA_DIR}/${GENE}" "${EXTRA[@]}"
