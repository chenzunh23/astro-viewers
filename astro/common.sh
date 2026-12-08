#!/usr/bin/env bash
set -euo pipefail
ASTRO_CODE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export CELLECT_ROOT=${CELLECT_ROOT:-$(cd -- "$ASTRO_CODE_ROOT/../.." && pwd)}
export ASTRO_VIEWER_BUNDLE=${ASTRO_VIEWER_BUNDLE:-/home/czh23/analysis/2026-12/2026-12-05/astro_viewer_sam}
export PYTHONPATH="$ASTRO_CODE_ROOT/src:$CELLECT_ROOT${ASTRO_VIEWER_PRODUCT_SRC:+:$ASTRO_VIEWER_PRODUCT_SRC}${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1} OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-1}
PYTHON=${PYTHON:-/home/czh23/miniconda3/envs/cellect/bin/python}
