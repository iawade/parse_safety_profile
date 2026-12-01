# Shared settings for the runner scripts (sourced, not run).
#
# resolve_profile <GENE | /path/to/profile/GENE>
#   Accepts a gene name (looked up under PROFILE_BASE) or the path to any safety
#   profile directory. Sets PROFILE_DIR and GENE (= the directory name, which is
#   how the safety workflow names its files: <GENE>_safety_report.tsv etc.).
resolve_profile() {
  local target=${1:?Usage: <script> <GENE | path/to/safety_profile/GENE>}
  if [[ -d "${target}" ]]; then
    PROFILE_DIR=$(cd "${target}" && pwd)
  else
    : "${PROFILE_BASE:?Gene name given but PROFILE_BASE is not set; pass the profile path instead}"
    PROFILE_DIR="${PROFILE_BASE}/${target}"
  fi
  GENE=$(basename "${PROFILE_DIR}")
  [[ -f "${PROFILE_DIR}/07_report/${GENE}_safety_report.tsv" ]] || {
    echo "ERROR: ${PROFILE_DIR} is not a finished safety profile (no 07_report/${GENE}_safety_report.tsv)" >&2; return 1; }
}

# Pinned Workshop image (resolved from workshop-latest.sif); override with SIF=...
SIF=${SIF:-/data/singularity/workshop/workshop-v0.31.1.sif}

# python-pptx is not in the Workshop image: one-off install with 00_setup_python_pptx.sh
PPTX_LIB=${PPTX_LIB:-${HOME}/.local/share/pptx-pylib}

# The runner's own telsprompter install provides dalq (DAL queries) and the logo
TELS_SKILLS=${TELS_SKILLS:-$(ls -d "${HOME}"/.claude/plugins/cache/*/genomics-telsprompter/*/skills 2>/dev/null | sort -V | tail -1)}
DALQ_DIR=${DALQ_DIR:-${TELS_SKILLS}/database-query/scripts}
LOGO=${LOGO:-${TELS_SKILLS}/presentation-generator/templates/helix-icon-light.png}

require_output_dir() {
  : "${DATA_DIR:?Set DATA_DIR to an output directory, e.g. DATA_DIR=/data/scratch/project/<partner>/<project>/perturbation_slides}"
}
require_pptx() {
  [[ -f "${PPTX_LIB}/pptx/__init__.py" ]] || {
    echo "ERROR: python-pptx not found in PPTX_LIB=${PPTX_LIB}; run: bash 00_setup_python_pptx.sh" >&2; return 1; }
}
