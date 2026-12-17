#!/usr/bin/env bash
# PII Masker installer for macOS and Linux. Everything stays on this computer.
#
#   Inside a copy of the repo:  ./install.sh
#   Without a copy:             curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
#                               (creates ./pii-masker in the current folder)
# Options:
#   --start           start the app when the install is done
#   --no-plugin       skip the Claude Code plugin
#   --install-claude  install Claude Code too if it is missing
#   --small | --large name model: small (about 150 MB memory) or large (about 750 MB); default medium (about 400 MB)
#   --step NAME       run one step only: files, python, packages, model, claude, plugin
# Run it again at any time to update; finished steps are skipped.
set -euo pipefail
export PATH="$PATH:$HOME/.local/bin:$HOME/.claude/local:/opt/homebrew/bin:/usr/local/bin"
# Download without keeping copies in pip's or uv's shared cache, so nothing is left behind outside this folder.
export PIP_NO_CACHE_DIR=1 UV_NO_CACHE=1

REPO_URL="https://github.com/thamilselvan-v-1041/pii-masker.git"
START_DIR="$(pwd)"
INSTALL_DIR="${PII_MASKER_DIR:-pii-masker}"
case "$INSTALL_DIR" in /*) ;; *) INSTALL_DIR="$START_DIR/$INSTALL_DIR" ;; esac
START=0; PLUGIN=1; CLAUDE=0; MODEL=""; ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --start) START=1 ;;
    --no-plugin) PLUGIN=0 ;;
    --install-claude) CLAUDE=1 ;;
    --small) MODEL="en_core_web_sm" ;;
    --large) MODEL="en_core_web_lg" ;;
    --step) ONLY="${2:-}"; shift ;;
    -h|--help) sed -n '2,13p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

step() { [ -n "$ONLY" ] || printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
fail() { printf '\n\033[31mError: %s\033[0m\n' "$*" >&2; exit 1; }
rel()  { [ "$1" = "$START_DIR" ] && echo "." || echo "./${1#"$START_DIR"/}"; }

# 1. App files: this folder if the script is inside a copy, else ./pii-masker (cloned or updated).
do_files() {
  step 1/6 "App files"
  local here=""
  if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; fi
  if [ -n "$here" ] && [ -d "$here/pii_masker" ]; then
    APP_DIR="$here"; ok "Using this folder"
  elif [ -d "$INSTALL_DIR/pii_masker" ]; then
    APP_DIR="$INSTALL_DIR"
    if git -C "$APP_DIR" pull -q --ff-only 2>/dev/null; then ok "Updated $(rel "$APP_DIR")"; else ok "Using $(rel "$APP_DIR")"; fi
  else
    command -v git >/dev/null || fail "git is needed to download the app. Install git (macOS: xcode-select --install), then run this again."
    git clone -q --depth 1 "$REPO_URL" "$INSTALL_DIR"
    APP_DIR="$INSTALL_DIR"; ok "Downloaded to $(rel "$APP_DIR")"
  fi
  cd "$APP_DIR"
  chmod +x ./*.sh 2>/dev/null || true
}

# 2. Python 3.10+: an installed one, else a private copy in .tools (no admin password needed).
find_python() {
  PY=""
  local cand
  [ -x .tools/python-path ] && PY="$(cat .tools/python-path)" && [ -x "$PY" ] && return 0
  [ "${PII_MASKER_PRIVATE_PYTHON:-0}" = 1 ] && { PY=""; return 1; }
  for cand in python3.14 python3.13 python3.12 python3.11 python3.10 python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      PY="$(command -v "$cand")"; return 0
    fi
  done
  return 1
}
do_python() {
  step 2/6 "Python"
  if ! find_python; then
    warn "Python 3.10 or newer not found; downloading a private copy into .tools (about 50 MB)"
    mkdir -p .tools
    curl -fsSL https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$PWD/.tools" UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 \
      || fail "Could not download Python. Install Python 3.10+ from https://www.python.org/downloads/ and run this again."
    UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" .tools/uv python install -q 3.12 || fail "Could not install Python."
    PY="$(UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" .tools/uv python find 3.12)"
    printf '%s\n' "$PY" > .tools/python-path; chmod +x .tools/python-path
  fi
  ok "$("$PY" --version)"
}

# 3. Private Python environment (.venv) with the app's packages.
do_packages() {
  step 3/6 "Packages (first time: a few minutes)"
  if [ ! -x .venv/bin/python ]; then
    find_python || do_python
    "$PY" -m venv .venv || fail "Could not create .venv. On Debian/Ubuntu: sudo apt install python3-venv"
  fi
  .venv/bin/python -m pip install -q --disable-pip-version-check --upgrade pip
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
  ok "Installed in .venv"
}

# 4. Name-detection model; the choice is saved in .env for start.sh.
do_model() {
  step 4/6 "Name model"
  local saved=""; [ -f .env ] && saved="$(sed -n 's/^PII_MASKER_NER_MODEL=//p' .env | tail -1)"
  MODEL="${MODEL:-${saved:-en_core_web_md}}"
  if ! .venv/bin/python -c "import $MODEL" 2>/dev/null; then
    .venv/bin/python -m spacy download "$MODEL" >/dev/null || fail "Could not download the name model $MODEL"
  fi
  if [ -f .env ]; then grep -v '^PII_MASKER_NER_MODEL=' .env > .env.tmp || true; mv .env.tmp .env; fi
  echo "PII_MASKER_NER_MODEL=$MODEL" >> .env
  ok "$MODEL"
}

# 5. Claude Code: found, installed on request (--install-claude or --step claude), or skipped.
do_claude() {
  step 5/6 "Claude Code"
  if command -v claude >/dev/null 2>&1; then ok "Found"; return 0; fi
  if [ "$CLAUDE" = 1 ] || [ "$ONLY" = claude ]; then
    curl -fsSL https://claude.ai/install.sh | bash >/dev/null 2>&1 || fail "Could not install Claude Code. See https://claude.com/claude-code"
    command -v claude >/dev/null 2>&1 && ok "Installed. Sign in once by running: claude" || fail "Claude Code installed but not found on PATH."
  else
    warn "Not installed. Install it later from https://claude.com/claude-code (or rerun with --install-claude)"
    return 3
  fi
}

# 6. PII Masker plugin in Claude Code.
do_plugin() {
  step 6/6 "Claude Code plugin"
  if [ "$PLUGIN" = 0 ]; then ok "Skipped (--no-plugin)"; return 0; fi
  local msg rc=0; msg="$(./plugin.sh add)" || rc=$?
  case $rc in 0) ok "$msg" ;; 3) warn "Skipped: Claude Code is not installed. Add it later with ./plugin.sh add"; return 3 ;; *) warn "$msg"; return 1 ;; esac
}

# One step only (used by the PII Masker Mac app to show progress step by step).
if [ -n "$ONLY" ]; then
  APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; cd "$APP_DIR"
  case "$ONLY" in
    files) do_files ;; python) do_python ;; packages) do_packages ;; model) do_model ;;
    claude) do_claude ;; plugin) do_plugin ;;
    *) fail "Unknown step: $ONLY" ;;
  esac
  exit $?
fi

do_files
do_python
do_packages
do_model
do_claude || true
do_plugin || true

# Done: next steps, with paths relative to where the installer was run.
if [ "$APP_DIR" = "$START_DIR" ]; then GO=""; else GO="cd $(rel "$APP_DIR") && "; fi
printf '\n\033[1mPII Masker is installed in %s\033[0m\n' "$(rel "$APP_DIR")"
echo "  Start:      ${GO}./start.sh   (opens http://127.0.0.1:8765)"
echo "  Stop:       ${GO}./stop.sh"
echo "  Plugin:     ${GO}./plugin.sh add | remove"
echo "  Uninstall:  ${GO}./uninstall.sh"

[ "$START" = 1 ] && exec ./start.sh
exit 0
