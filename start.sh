#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c "import fastapi, sqlalchemy, jwt" >/dev/null 2>&1; then
  .venv/bin/pip install -r backend/requirements.txt
fi

if [[ ! -f var/medtrace.db ]]; then
  if [[ -f dataset/mimic_subset/manifest.json ]]; then
    .venv/bin/python scripts/load_database.py
  else
    echo "MIMIC subset not ready; initializing explicitly labeled synthetic demo data only."
    .venv/bin/python scripts/load_database.py --synthetic-only
  fi
fi

if [[ ! -d frontend/node_modules ]]; then
  (cd frontend && npm install)
fi

cleanup() {
  [[ -n "${API_PID:-}" ]] && kill "$API_PID" 2>/dev/null || true
  [[ -n "${WEB_PID:-}" ]] && kill "$WEB_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd backend && ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000) &
API_PID=$!
(cd frontend && npm run dev -- --host 127.0.0.1) &
WEB_PID=$!

echo ""
echo "MedTrace: http://127.0.0.1:5173"
echo "API docs: http://127.0.0.1:8000/api/docs"
echo "Demo: clinician / clinician123"
echo "Press Ctrl+C to stop."
# Portable on macOS Bash 3.2 (which lacks `wait -n`).
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
  sleep 2
done
echo "One service stopped; shutting down the other."
cleanup
