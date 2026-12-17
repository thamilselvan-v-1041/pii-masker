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

# Ask it to stop; resume it if it was paused, so it can; force it after 10 seconds.
kill $PIDS 2>/dev/null
alive="$PIDS"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  kill -CONT $alive 2>/dev/null
  sleep 1
  still=""; for pid in $alive; do kill -0 "$pid" 2>/dev/null && still="$still $pid"; done
  alive="$still"; [ -z "$alive" ] && break
done
[ -n "$alive" ] && kill -9 $alive 2>/dev/null
echo "PII Masker stopped."
