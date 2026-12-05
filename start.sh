#!/usr/bin/env bash
# One-command start for macOS and Linux: creates .venv on first run, installs requirements, opens the dashboard.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11 or newer is required")'
  echo "First run: creating .venv and installing requirements (a minute or two)..."
  "$PY" -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
fi
PORT="${PIA_PORT:-8765}"
echo "Portfolio Intelligence AI: http://127.0.0.1:${PORT}  (Ctrl+C to stop)"
( sleep 3
  if command -v open >/dev/null; then open "http://127.0.0.1:${PORT}"
  elif command -v xdg-open >/dev/null; then xdg-open "http://127.0.0.1:${PORT}"; fi ) >/dev/null 2>&1 &
exec .venv/bin/python -m pia.cli serve
