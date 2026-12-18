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
# Downloads are kept in .tools/cache inside the app folder (not in a shared cache), so updates and reinstalls of the
# packages are quick and uninstalling (which removes the folder) leaves nothing behind.
export PIP_NO_CACHE_DIR=1
SPACY_MODELS_VERSION=3.8.0  # matches spacy>=3.8,<3.9 in requirements.txt
# All packages for this computer in one file on GitHub (built by .github/workflows/packages.yml for Python 3.12):
# much faster than ~60 downloads from PyPI on networks where PyPI is slow.
BUNDLE_URL="https://github.com/thamilselvan-v-1041/pii-masker/releases/download/packages"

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

# uv downloads packages in parallel (several times faster than pip on slow networks): one on PATH, else a private copy.
find_uv() {
  UV=""
  if [ -x .tools/uv ]; then UV="$PWD/.tools/uv"; elif command -v uv >/dev/null 2>&1; then UV="$(command -v uv)"; fi
  if [ -z "$UV" ]; then
    mkdir -p .tools
    curl -fsSL https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$PWD/.tools" UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 \
      && [ -x .tools/uv ] && UV="$PWD/.tools/uv"
  fi
  [ -n "$UV" ]
}
model_choice() {
  local saved=""; [ -f .env ] && saved="$(sed -n 's/^PII_MASKER_NER_MODEL=//p' .env | tail -1)"
  echo "${MODEL:-${saved:-en_core_web_md}}"
}

# Progress for the PII Masker app (it reads these lines); shown as text when run in a terminal.
progress() {  # progress FRACTION TEXT
  if [ -n "$ONLY" ]; then echo "@progress $1 $2"; else printf '\r  %s          ' "$2"; fi
}

# Download a file in 8 parallel pieces (much faster than one connection on slow networks), with progress.
# pget URL FILE LABEL [FROM SPAN]: progress goes from FROM to FROM+SPAN of the step (default 0 to 1).
# Falls back to one connection if the server does not tell the size.
pget() {
  local url="$1" out="$2" label="$3" p0="${4:-0}" span="${5:-1}" size n=8 i from to pids="" have mb total
  size="$(curl -fsSLI "$url" 2>/dev/null | tr -d '\r' | awk 'tolower($1)=="content-length:" {v=$2} END {print v+0}')"
  rm -f "$out" "$out".part*
  if [ "${size:-0}" -lt 4000000 ]; then
    curl -fsSL --retry 2 -o "$out" "$url"; return $?
  fi
  total=$((size / 1048576))
  for i in $(seq 0 $((n - 1))); do
    from=$((i * size / n)); to=$(((i + 1) * size / n - 1))
    curl -fsSL --retry 3 -r "$from-$to" -o "$out.part$i" "$url" & pids="$pids $!"
  done
  while :; do
    have=$(cat "$out".part* 2>/dev/null | wc -c | tr -d ' ')
    mb=$((have / 1048576))
    progress "$(awk "BEGIN {printf \"%.3f\", $p0 + $span * $have / $size}")" "$label ($mb of $total MB)"
    kill -0 $pids 2>/dev/null || break
    sleep 1
  done
  for i in $pids; do wait "$i" || { rm -f "$out".part*; return 1; }; done
  for i in $(seq 0 $((n - 1))); do cat "$out.part$i"; done > "$out"; rm -f "$out".part*
  [ "$(wc -c < "$out" | tr -d ' ')" = "$size" ] || { rm -f "$out"; return 1; }
  [ -n "$ONLY" ] || printf '\n'
}

req_hash() { tr -d '\r' < requirements.txt | shasum -a 256 | cut -d' ' -f1; }

# Fast path: Python 3.12 and every package from GitHub (two downloads). Returns 1 to fall back to PyPI.
bundle_install() {
  local m="$1" plat
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) plat=macos-arm64 ;; Darwin-x86_64) plat=macos-x86_64 ;; *) return 1 ;;
  esac
  find_uv || return 1
  local want; want="$(req_hash)" || return 1
  # already installed from the bundle for these requirements, with the chosen model
  if [ "$(cat .tools/packages.done 2>/dev/null)" = "$want" ] && .venv/bin/python -c "import $m" 2>/dev/null; then return 0; fi
  # The bundle is for Python 3.12: build a new environment next to the current one and swap it in when it works.
  local py; UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" "$UV" python install -q 3.12 >/dev/null 2>&1 || return 1
  py="$(UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" "$UV" python find 3.12 2>/dev/null)" || return 1
  rm -rf .tools/packages .tools/packages.tar.gz .venv.new; mkdir -p .tools/packages
  progress 0.02 "Downloading Python packages…"
  if ! pget "$BUNDLE_URL/packages-$plat.tar.gz" .tools/packages.tar.gz "Downloading Python packages" 0.02 0.68 \
      || ! tar -xzf .tools/packages.tar.gz -C .tools/packages \
      || [ "$(cat .tools/packages/requirements.sha256 2>/dev/null)" != "$want" ]; then  # missing, or not rebuilt yet
    rm -rf .tools/packages .tools/packages.tar.gz; return 1
  fi
  rm -f .tools/packages.tar.gz
  # the name model, from spaCy's own releases on GitHub (only the one in use; kept in .tools/models for updates)
  local mw="$m-$SPACY_MODELS_VERSION-py3-none-any.whl"
  mkdir -p .tools/models
  if [ ! -s ".tools/models/$mw" ]; then
    pget "https://github.com/explosion/spacy-models/releases/download/$m-$SPACY_MODELS_VERSION/$mw" ".tools/models/$mw" \
      "Downloading the name model" 0.70 0.25 || { rm -rf .tools/packages; return 1; }
  fi
  progress 0.97 "Installing…"
  local rc=0
  "$UV" venv -q --seed --relocatable --python "$py" .venv.new >/dev/null 2>&1 \
    && "$UV" pip install -q --python .venv.new/bin/python --no-index --find-links .tools/packages --find-links .tools/models -r requirements.txt "$m" \
    && .venv.new/bin/python -c "import fitz, spacy, fastapi, $m" >/dev/null 2>&1 || rc=1
  rm -rf .tools/packages
  if [ $rc != 0 ]; then rm -rf .venv.new; return 1; fi
  rm -rf .venv.old; [ -d .venv ] && mv .venv .venv.old
  mv .venv.new .venv && rm -rf .venv.old  # relocatable environment: it works under its new name
  echo "$want" > .tools/packages.done
}

# 3. Private Python environment (.venv) with the app's packages and the name model.
do_packages() {
  step 3/6 "Packages (first time: a few minutes)"
  local m; m="$(model_choice)"
  if bundle_install "$m"; then ok "Installed in .venv"; return 0; fi
  if [ ! -x .venv/bin/python ]; then
    find_python || do_python
    "$PY" -m venv .venv || fail "Could not create .venv. On Debian/Ubuntu: sudo apt install python3-venv"
  fi
  local wheel="https://github.com/explosion/spacy-models/releases/download/$m-$SPACY_MODELS_VERSION/$m-$SPACY_MODELS_VERSION-py3-none-any.whl"
  local extra=""; .venv/bin/python -c "import $m" 2>/dev/null || extra="$wheel"
  if find_uv && UV_CACHE_DIR="$PWD/.tools/cache" "$UV" pip install -q --python .venv/bin/python -r requirements.txt $extra; then
    ok "Installed in .venv"
    return 0
  fi
  warn "Fast install not available; using pip (slower)"
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt $extra || fail "Package install failed."
  ok "Installed in .venv"
}

# 4. Name-detection model; the choice is saved in .env for start.sh.
do_model() {
  step 4/6 "Name model"
  MODEL="$(model_choice)"
  if ! .venv/bin/python -c "import $MODEL" 2>/dev/null; then  # normally installed with the packages already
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
