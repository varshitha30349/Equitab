#!/usr/bin/env bash
# Everything CI would run.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> frontend typecheck"
(cd "$root/frontend" && npm run typecheck)

echo "==> frontend build"
(cd "$root/frontend" && npm run build)

echo "==> backend tests"
(cd "$root/backend" && python -m pytest -q)

echo "==> solver import"
(cd "$root/solver" && python -c "from equitab_solver import instance, model, mus; print('solver ok')")

echo "all checks passed"
