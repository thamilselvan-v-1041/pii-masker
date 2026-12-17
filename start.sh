#!/usr/bin/env bash
# Start PII Masker. Keep this window open while you use it; press Ctrl+C to stop.
# Options are passed on, for example: ./start.sh --port 8766 --no-browser
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Not installed yet. Run ./install.sh first."; exit 1; }
[ -f .env ] && set -a && . ./.env && set +a
exec .venv/bin/python -m pii_masker "$@"
