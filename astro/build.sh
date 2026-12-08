#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$here/frontend"
# npm ci is explicit; this command does not silently install packages/network.
npm test
npm run build -- --outDir ../web --emptyOutDir false
