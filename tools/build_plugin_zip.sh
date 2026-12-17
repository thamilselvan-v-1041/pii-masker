#!/usr/bin/env bash
# Rebuild releases/pii-masker-plugin.zip, the file for Claude's "Upload a plugin" page.
# Run after changing anything in claude-plugin/plugins/pii-masker, then commit the zip.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC=claude-plugin/plugins/pii-masker
OUT=releases/pii-masker-plugin.zip
mkdir -p releases
rm -f "$OUT"
(cd "$SRC" && zip -qr -X "../../../$OUT" . -x "*/__pycache__/*" "*.pyc" ".DS_Store")
if command -v claude >/dev/null 2>&1; then claude plugin validate --strict "$SRC"; fi
unzip -l "$OUT" | tail -1
echo "Built $OUT"
