#!/usr/bin/env bash
# Stop the PII Masker app that runs from this folder (also one paused with Ctrl+Z).
# Usage: ./stop.sh      Other PII Masker installs on this computer are left running.
set -u
APP_DIR="$(cd "$(dirname "$0")" && pwd -P)"

cwd_of() {  # working folder of a process
  if [ -r "/proc/$1/cwd" ]; then readlink "/proc/$1/cwd"
  elif command -v lsof >/dev/null 2>&1; then lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1; fi
}

# The app is a Python process "-m pii_masker" whose working folder is this folder (start.sh sets that).
PIDS=""
for pid in $(pgrep -f -- "-m pii_masker" 2>/dev/null); do
  cmd="$(ps -o command= -p "$pid" 2>/dev/null)"
  printf '%s' "$cmd" | grep -qi python || continue
  printf '%s' "$cmd" | grep -q -- "-m pii_masker plugin" && continue
  dir="$(cwd_of "$pid")"
  [ -n "$dir" ] && [ "$(cd "$dir" 2>/dev/null && pwd -P)" = "$APP_DIR" ] && PIDS="$PIDS $pid"
done
if [ -z "${PIDS// /}" ]; then
  echo "PII Masker is not running from this folder."
  exit 0
fi

# Ask it to stop. It finishes requests and masking jobs in progress first, then turns Claude masking off.
# Resume it if it was paused (Ctrl+Z) so it can; force it only after 2 minutes.
kill $PIDS 2>/dev/null
alive="$PIDS"
for i in $(seq 1 120); do
  kill -CONT $alive 2>/dev/null
  sleep 1
  still=""; for pid in $alive; do kill -0 "$pid" 2>/dev/null && still="$still $pid"; done
  alive="$still"; [ -z "$alive" ] && break
  [ "$i" = 3 ] && echo "Waiting for work in progress to finish…"
done
if [ -n "$alive" ]; then
  kill -9 $alive 2>/dev/null
  # A forced stop cannot switch masking off itself; do it here so the switch matches the stopped server.
  [ -x "$APP_DIR/.venv/bin/python" ] && (cd "$APP_DIR" && .venv/bin/python -m pii_masker plugin off >/dev/null 2>&1)
  echo "PII Masker stopped (forced after 2 minutes)."
else
  echo "PII Masker stopped. Claude masking is off."
fi
