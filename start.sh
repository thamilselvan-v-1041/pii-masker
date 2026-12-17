#!/usr/bin/env bash
# Start PII Masker from this folder. Keep this window open while you use it.
# Stop it with Ctrl+C here, or ./stop.sh from any window (not Ctrl+Z, which only pauses it).
# Options are passed to the app, e.g.  ./start.sh --port 8766 --no-browser
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || { echo "PII Masker is not installed here yet. Run ./install.sh first."; exit 1; }

# Port the app will use (default 8765, or --port N); refuse to start twice.
PORT=8765
prev=""
for arg in "$@"; do [ "$prev" = "--port" ] && PORT="$arg"; case "$arg" in --port=*) PORT="${arg#--port=}" ;; esac; prev="$arg"; done
if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use. PII Masker may already be running: open http://127.0.0.1:$PORT"
  echo "To restart it, run ./stop.sh first, or choose another port with --port."
  exit 1
fi

# Saved settings from install.sh (for example the name model).
[ -f .env ] && set -a && . ./.env && set +a
exec .venv/bin/python -m pii_masker "$@"
