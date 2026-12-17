#!/usr/bin/env bash
# Re-renders every PII Masker icon from macos/MaskShape.swift (app, plugin, web page, Windows tray).
# Run from anywhere: macos/make_icons.sh   (needs Xcode command line tools)
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
cp macos/make_icons.swift "$T/main.swift"   # top-level code must live in main.swift when compiling two files
swiftc -O macos/MaskShape.swift "$T/main.swift" -o "$T/make_icons"
"$T/make_icons"
