#!/usr/bin/env bash
# Start the full stack locally without Docker.
# Requires PostgreSQL and Redis already running.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> backend"
(cd "$root/backend" && alembic upgrade head && uvicorn app.main:app --reload --port 8000) &
backend_pid=$!

echo "==> celery worker"
(cd "$root/backend" && celery -A app.workers.celery_app.celery_app worker --loglevel=info) &
worker_pid=$!

echo "==> frontend"
(cd "$root/frontend" && npm run dev) &
frontend_pid=$!

trap 'kill $backend_pid $worker_pid $frontend_pid 2>/dev/null || true' EXIT
wait
