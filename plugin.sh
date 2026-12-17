#!/usr/bin/env bash
# Add, remove or check the PII Masker plugin in Claude Code.
#   ./plugin.sh add | remove | status
# Exit codes: 0 done (status: installed), 1 failed (status: not installed), 3 Claude Code not found.
set -u
export PATH="$PATH:$HOME/.local/bin:$HOME/.claude/local:/opt/homebrew/bin:/usr/local/bin"
MARKET="pii-masker"
SOURCE="thamilselvan-v-1041/pii-masker"
PLUGIN="pii-masker@pii-masker"

command -v claude >/dev/null 2>&1 || { echo "Claude Code is not installed."; exit 3; }
has_plugin() { claude plugin list 2>/dev/null | grep -q "$PLUGIN"; }
has_market() { claude plugin marketplace list 2>/dev/null | grep -qE "^[[:space:]]*❯?[[:space:]]*$1[[:space:]]*$"; }

case "${1:-status}" in
  add)
    if has_plugin; then echo "Plugin already installed."; exit 0; fi
    has_market "$MARKET" || claude plugin marketplace add "$SOURCE" >/dev/null 2>&1 || true
    if claude plugin install "$PLUGIN" >/dev/null 2>&1; then echo "Plugin installed. Restart Claude Code to load it."; exit 0; fi
    echo "Could not install the plugin. Inside Claude Code run: /plugin marketplace add $SOURCE, then /plugin install $PLUGIN"
    exit 1 ;;
  remove)
    has_plugin && { claude plugin uninstall "$PLUGIN" >/dev/null 2>&1 || { echo "Could not remove the plugin."; exit 1; }; }
    for m in "$MARKET" pii-masker-local; do has_market "$m" && claude plugin marketplace remove "$m" >/dev/null 2>&1; done
    echo "Plugin removed. Restart Claude Code to drop it."
    exit 0 ;;
  status)
    if has_plugin; then echo "Plugin installed."; exit 0; else echo "Plugin not installed."; exit 1; fi ;;
  *)
    echo "Usage: ./plugin.sh add | remove | status" >&2; exit 2 ;;
esac
