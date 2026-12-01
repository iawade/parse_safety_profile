#!/usr/bin/env bash
# One-off: install python-pptx (pinned) for the slide scripts into PPTX_LIB.
# The Workshop image lacks python-pptx and lxml, so they live outside the image.
#   bash 00_setup_python_pptx.sh            # installs to ~/.local/share/pptx-pylib
#   PPTX_LIB=/some/shared/dir bash 00_setup_python_pptx.sh
set -euxo pipefail
CODE_DIR=$(cd "$(dirname "$0")" && pwd)
source "${CODE_DIR}/lib_common.sh"
mkdir -p "${PPTX_LIB}"
# PIP_USER=0: some accounts have pip's user mode on, which clashes with --target
singularity exec -B /data:/data -B "${HOME}:${HOME}" "${SIF}" \
  sh -c "PIP_USER=0 python -m pip install --quiet --target '${PPTX_LIB}' python-pptx==1.0.2"
PYTHONPATH="${PPTX_LIB}" singularity exec -B /data:/data "${SIF}" python -c "import pptx, lxml; print('python-pptx', pptx.__version__, 'ok')"
