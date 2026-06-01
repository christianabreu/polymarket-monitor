#!/usr/bin/env bash
# Linux / macOS / Raspberry Pi launcher.
# Creates a virtual environment on first run, installs deps, then runs the monitor.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Creating virtual environment…"
  python3 -m venv .venv
  ./.venv/bin/pip install --upgrade pip
  ./.venv/bin/pip install -r requirements.txt
fi

# First-run convenience: copy example config if the real one is missing.
[ -f config.yaml ] || cp config.yaml.example config.yaml
if [ ! -f .env ]; then
  echo "ERROR: .env not found. Copy .env.example to .env and fill it in." >&2
  exit 1
fi

exec ./.venv/bin/python -m src.main
