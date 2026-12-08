#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
port=${1:-8778}
status=${2:-}
if (( $# > 0 )); then shift; fi
if (( $# > 0 )); then shift; fi
arguments=(--port "$port")
if [[ -n "$status" ]]; then arguments+=(--status "$status"); fi
exec "$PYTHON" -B -u "$ASTRO_CODE_ROOT/serve.py" "${arguments[@]}" "$@"
