#!/usr/bin/env bash
#
# Script:  03_perturbation_profile.sh
# Purpose: Editable "<GENE> perturbation profile" slide (team template, .pptx ->
#          Google Slides) from ANY finished safety profile, plus public LoF
#          evidence (gnomAD, OMIM, MGI, DAL VSAS).
#
# Usage (head node is fine; needs MYSTRA_API_TOKEN in the environment):
#   DATA_DIR=<output dir> MGI_ID=MGI:109147 bash 03_perturbation_profile.sh /path/to/safety_workflow/OXTR
#   DATA_DIR=<output dir> PROFILE_BASE=/path/to/safety_workflow MGI_ID=... bash 03_perturbation_profile.sh OXTR
#   ITEMS=<edited items.tsv> ...   # redraw after filtering (set show=FALSE)
# Optional: HYPOTHESIS=up|down (default up = agonism)
# Before the first run: bash 00_setup_python_pptx.sh
# Curate the literature in ${DATA_DIR}/<GENE>/<gene>_literature.tsv
#   (columns: column, pmid, finding, vs_agonism, source; column = mouse_ko | ko_human | het | human)

set -euxo pipefail

CODE_DIR=$(cd "$(dirname "$0")" && pwd)
source "${CODE_DIR}/lib_common.sh"
resolve_profile "${1:-}"
require_output_dir
require_pptx
HYPOTHESIS=${HYPOTHESIS:-up}
OUT="${DATA_DIR}/${GENE}"
DATE=$(date +%Y%m%d)
gene_lc=${GENE,,}

umask 002
mkdir -p "${OUT}"
echo "Host: $(hostname)  Code ref: $(git -C "${CODE_DIR}" describe --always --dirty 2>/dev/null || echo 'not committed')"
echo "Profile: ${PROFILE_DIR}  Output: ${OUT}  dalq: ${DALQ_DIR}"

# Same DAL release as the safety profile, so the slide matches it
RELEASE=$(grep -oE '"dal_release": *"[^"]+"' "${PROFILE_DIR}/.stage/options.json" | cut -d'"' -f4)
LOF_JSON="${OUT}/${gene_lc}_lof_evidence_${DATE}.json"
LIT="${OUT}/${gene_lc}_literature.tsv"
[[ -f "${LIT}" ]] || printf 'column\tpmid\tfinding\tvs_agonism\tsource\n' > "${LIT}"

set +x   # never trace anything that could expand the token
[[ -n "${MYSTRA_API_TOKEN:-}" ]] || { echo "MYSTRA_API_TOKEN not set" >&2; exit 1; }
set -x
singularity exec -B /data:/data -B "${HOME}:${HOME}" --env DALQ_DIR="${DALQ_DIR}" "${SIF}" \
  python "${CODE_DIR}/fetch_lof_evidence.py" --gene "${GENE}" ${MGI_ID:+--mgi-id "${MGI_ID}"} \
    --release "${RELEASE}" --out "${LOF_JSON}"

EXTRA=()
[[ -n "${ITEMS:-}" ]] && EXTRA+=(--items "${ITEMS}")
PYTHONPATH="${PPTX_LIB}" singularity exec -B /data:/data -B "${HOME}:${HOME}" "${SIF}" \
  python "${CODE_DIR}/perturbation_profile_pptx.py" \
    --profile-dir "${PROFILE_DIR}" --lof-evidence "${LOF_JSON}" --literature "${LIT}" \
    --hypothesis "${HYPOTHESIS}" --out-dir "${OUT}" "${EXTRA[@]}"
