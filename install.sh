#!/usr/bin/env bash
# PII Masker - one-step install for macOS and Linux.
#
#   From a copy of the repo:   ./install.sh
#   Without a copy (installs into ./pii-masker under the current folder):
#                              curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
#
# Options:
#   --start       start the app when the install is done
#   --no-plugin   do not add the Claude Code plugin
#   --small       small name model: about 150 MB of memory, weaker name detection
#   --large       large name model: about 750 MB of memory (no better on our test set)
#                 (default: medium name model, about 400 MB of memory)
#
# Everything is installed on this computer only. No files of yours are uploaded.
set -euo pipefail

REPO_URL="https://github.com/thamilselvan-v-1041/pii-masker.git"
# Install into a "pii-masker" folder inside the folder this is run from (override with PII_MASKER_DIR).
START_DIR="$(pwd)"
INSTALL_DIR="${PII_MASKER_DIR:-pii-masker}"
case "$INSTALL_DIR" in /*) ;; *) INSTALL_DIR="$START_DIR/$INSTALL_DIR" ;; esac
START=0; PLUGIN=1; MODEL="en_core_web_md"
for arg in "$@"; do
  case "$arg" in
    --start) START=1 ;;
    --no-plugin) PLUGIN=0 ;;
    --small) MODEL="en_core_web_sm" ;;
    --large) MODEL="en_core_web_lg" ;;
    -h|--help) sed -n '2,15p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mError: %s\033[0m\n' "$*" >&2; exit 1; }

# 1. Find the app folder: the folder this script is in, or clone it.
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
if [ -n "$SCRIPT_DIR" ] && [ -d "$SCRIPT_DIR/pii_masker" ]; then
  APP_DIR="$SCRIPT_DIR"
elif [ -d "$INSTALL_DIR/pii_masker" ]; then
  APP_DIR="$INSTALL_DIR"
  say "Updating the app in ${APP_DIR#"$START_DIR"/}"
  git -C "$APP_DIR" pull --ff-only || echo "Could not update (local changes?). Using the copy as it is."
else
  command -v git >/dev/null || fail "git is needed. Install git, then run this again."
  say "Downloading PII Masker to ./${INSTALL_DIR#"$START_DIR"/}"
  git clone --depth 1 "$REPO_URL" "$INSTALL_DIR"
  APP_DIR="$INSTALL_DIR"
fi
cd "$APP_DIR"

# 2. Find Python 3.10 or newer.
PY=""
for cand in python3.14 python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$(command -v "$cand")"; break
  fi
done
[ -n "$PY" ] || fail "Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/ and run this again."
echo "Using $("$PY" --version) at $PY"

# 3. Private Python environment with the app's packages.
if [ ! -x .venv/bin/python ]; then
  say "Creating the app's Python environment (.venv)"
  "$PY" -m venv .venv || fail "Could not create .venv. On Debian/Ubuntu run: sudo apt install python3-venv"
fi
say "Installing packages (the first time takes a few minutes)"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt

# 4. Name-detection model (only downloaded once).
if .venv/bin/python -c "import $MODEL" 2>/dev/null; then
  echo "Name model $MODEL is already installed."
else
  say "Downloading the name-detection model $MODEL"
  .venv/bin/python -m spacy download "$MODEL"
fi
# Remember the chosen model for start.sh (replaces any earlier choice).
if [ -f .env ]; then grep -v '^PII_MASKER_NER_MODEL=' .env > .env.tmp || true; mv .env.tmp .env; fi
echo "PII_MASKER_NER_MODEL=$MODEL" >> .env
echo "Name model in use: $MODEL"

# 5. The start script that comes with the app.
chmod +x start.sh

# 6. Claude Code plugin (optional).
if [ "$PLUGIN" = 1 ]; then
  if command -v claude >/dev/null 2>&1; then
    if claude plugin list 2>/dev/null | grep -q 'pii-masker@'; then
      echo "Claude Code plugin pii-masker is already installed."
    else
      say "Adding the Claude Code plugin"
      if claude plugin marketplace list 2>/dev/null | grep -qE '^[[:space:]]*❯?[[:space:]]*pii-masker[[:space:]]*$'; then
        echo "Marketplace pii-masker is already added."
      else
        claude plugin marketplace add thamilselvan-v-1041/pii-masker || true
      fi
      claude plugin install pii-masker@pii-masker || echo "Plugin not installed. In Claude Code run: /plugin install pii-masker@pii-masker"
    fi
  else
    echo "Claude Code was not found, so the plugin was skipped. After installing Claude Code, run in it:"
    echo "  /plugin marketplace add thamilselvan-v-1041/pii-masker"
    echo "  /plugin install pii-masker@pii-masker"
  fi
fi

# Show paths relative to the folder the installer was run from.
if [ "$APP_DIR" = "$START_DIR" ]; then
  WHERE="this folder"; RUN="./start.sh"
elif [ "${APP_DIR#"$START_DIR"/}" != "$APP_DIR" ]; then
  REL="${APP_DIR#"$START_DIR"/}"; WHERE="./$REL"; RUN="cd $REL && ./start.sh"
else
  WHERE="$APP_DIR"; RUN="cd \"$APP_DIR\" && ./start.sh"
fi
say "PII Masker is installed in $WHERE"
echo "Start it any time with:  $RUN"
echo "It opens at http://127.0.0.1:8765 and runs only on this computer."

if [ "$START" = 1 ]; then
  exec ./start.sh
fi
