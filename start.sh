#!/usr/bin/env bash
# Start PII Masker from this folder. Keep this window open while you use it.
# Stop it with Ctrl+C here, or ./stop.sh from any window (not Ctrl+Z, which only pauses it).
# Options are passed to the app, e.g.  ./start.sh --port 8766 --no-browser
# If the port is busy, the next free one is used; a second start from this folder only opens the running one.
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || { echo "PII Masker is not installed here yet. Run ./install.sh first."; exit 1; }

# Saved settings from install.sh (for example the name model).
[ -f .env ] && set -a && . ./.env && set +a
exec .venv/bin/python -m pii_masker "$@"
