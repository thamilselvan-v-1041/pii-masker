#!/usr/bin/env bash
# Remove the PII Masker install in this folder completely.
#
#   ./uninstall.sh         asks before deleting anything
#   ./uninstall.sh --yes   no question
#
# Removes the running app, the Claude Code plugin and its marketplace, this install's encryption keys
# in the system keychain, ~/.pii-masker, and this whole folder including the vault (data/) and masked
# files (workspace/). Results masked with this install can never be unmasked afterwards.

main() {
  set -u
  local YES=0 arg
  for arg in "$@"; do
    case "$arg" in
      -y|--yes) YES=1 ;;
      -h|--help) sed -n '2,9p' "$0"; return 0 ;;
      *) echo "Unknown option: $arg (see --help)" >&2; return 2 ;;
    esac
  done

  step() { printf '\n\033[1m[%s] %s\033[0m\n' "$1" "$2"; }
  ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
  warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }

  local APP_DIR NAME
  APP_DIR="$(cd "$(dirname "$0")" && pwd -P)"
  NAME="$(basename "$APP_DIR")"
  # Safety: only ever delete a PII Masker folder.
  if [ ! -d "$APP_DIR/pii_masker" ] || [ ! -f "$APP_DIR/install.sh" ] || [ "$APP_DIR" = "$HOME" ] || [ "$APP_DIR" = "/" ]; then
    echo "This does not look like a PII Masker folder. Nothing was removed." >&2
    return 1
  fi
  # A git working copy is a developer's clone, not an install: never delete it.
  if [ -e "$APP_DIR/.git" ]; then
    echo "./$NAME is a git working copy, not an install. Nothing was removed." >&2
    return 1
  fi

  printf '\033[1mThis removes PII Masker from this computer:\033[0m\n'
  echo "  - the app running from ./$NAME"
  echo "  - the Claude Code plugin pii-masker"
  echo "  - this install's encryption keys in the keychain"
  echo "  - ~/.pii-masker and the folder ./$NAME, with your vault and masked files"
  printf '\033[31mResults masked with this install can never be unmasked afterwards.\033[0m\n'
  if [ "$YES" != 1 ]; then
    local answer=""
    printf 'Type "yes" to continue: '
    read -r answer < /dev/tty || true
    [ "$answer" = "yes" ] || { echo "Cancelled. Nothing was removed."; return 1; }
  fi

  step 1/5 "Stop the app"
  if [ -x "$APP_DIR/stop.sh" ]; then "$APP_DIR/stop.sh" | sed 's/^/  /'; else warn "stop.sh missing; stop the app with Ctrl+C"; fi

  step 2/5 "Claude Code plugin"
  if [ -x "$APP_DIR/plugin.sh" ]; then
    local msg rc=0; msg="$("$APP_DIR/plugin.sh" remove)" || rc=$?
    case $rc in 0) ok "$msg" ;; 3) ok "Claude Code not found; nothing to remove" ;; *) warn "$msg" ;; esac
  else
    warn "plugin.sh missing; remove the plugin in Claude Code with /plugin uninstall pii-masker@pii-masker"
  fi

  step 3/5 "Encryption keys"
  # One keychain entry per project, named after the project's folder in data/projects.
  local pid n=0 left=0
  for pid in $(ls -1 "$APP_DIR/data/projects" 2>/dev/null); do
    if [ -x "$APP_DIR/.venv/bin/python" ] && "$APP_DIR/.venv/bin/python" -c \
         "import sys, keyring; keyring.delete_password('pii-masker', sys.argv[1])" "$pid" 2>/dev/null; then
      n=$((n + 1))
    elif command -v security >/dev/null 2>&1 && security delete-generic-password -s pii-masker -a "$pid" >/dev/null 2>&1; then
      n=$((n + 1))
    elif command -v secret-tool >/dev/null 2>&1 && secret-tool clear service pii-masker username "$pid" 2>/dev/null; then
      n=$((n + 1))
    else
      left=$((left + 1))   # no keychain entry (for example --keystore file, kept in data/.keys)
    fi
  done
  ok "$n key(s) removed from the keychain"
  [ "$left" -gt 0 ] && ok "$left project(s) had no keychain entry (their key files go with the folder)"

  step 4/5 "Plugin connection"
  rm -rf "$HOME/.pii-masker"
  ok "~/.pii-masker removed"

  step 5/5 "App folder"
  cd "$APP_DIR/.." || return 1
  rm -rf "$APP_DIR"
  ok "./$NAME deleted"

  printf '\n\033[1mPII Masker is uninstalled.\033[0m Restart Claude Code so it drops the plugin.\n'
}

# main() is read in full before anything is deleted, so removing this file mid-run is safe.
main "$@"
exit $?
