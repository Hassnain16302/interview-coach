#!/usr/bin/env bash
# Local Interview Coach — launcher for macOS/Linux (dev convenience).
# Windows users: use run.bat instead.
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

if [ ! -f .venv/.deps-installed ]; then
  pip install --upgrade pip
  pip install -r requirements.txt
  touch .venv/.deps-installed
fi

[ -f .env ] || cp .env.example .env

echo "Guided model setup (asks before any download):"
python -m app.setup_models || true

echo "Health checks:"
python -m app.health || true
echo
echo "Starting the app at http://127.0.0.1:${APP_PORT:-8756} — Ctrl+C to stop."
exec python -m app.main
