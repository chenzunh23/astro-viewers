#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
exec "$PYTHON" -B -u "$ASTRO_CODE_ROOT/comparison/epoch_comparison.py" "$@"
