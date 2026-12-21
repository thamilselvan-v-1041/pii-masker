#!/usr/bin/env bash
# Builds the PII Masker Mac app (menu bar icon + installer) and packs it into releases/PII-Masker.dmg.
# Usage: macos/build_dmg.sh        (run from anywhere; needs Xcode command line tools)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
BUILD="$ROOT/macos/build"
APP="$BUILD/PII Masker.app"
DMG="$ROOT/releases/PII-Masker.dmg"
VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' claude-plugin/plugins/pii-masker/.claude-plugin/plugin.json | head -1)"
VERSION="${VERSION:-1.0.0}"

rm -rf "$BUILD"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app" "$ROOT/releases"

echo "[1/5] Compiling the app (Apple silicon + Intel)"
# The app's startup code is top-level, which Swift allows only in main.swift when compiling several files.
cp "$ROOT/macos/PIIMasker.swift" "$BUILD/main.swift"
for arch in arm64 x86_64; do
  swiftc -O -swift-version 5 -target "$arch-apple-macos12.0" \
    -o "$BUILD/PIIMasker-$arch" "$BUILD/main.swift" "$ROOT/macos/MaskShape.swift"
done
rm -f "$BUILD/main.swift"
lipo -create -output "$APP/Contents/MacOS/PIIMasker" "$BUILD/PIIMasker-arm64" "$BUILD/PIIMasker-x86_64"
rm -f "$BUILD"/PIIMasker-*

echo "[2/5] Making the app icon"
ICON_SRC="$ROOT/claude-plugin/plugins/pii-masker/.claude-plugin/icon.png"
if [ -f "$ICON_SRC" ]; then
  SET="$BUILD/AppIcon.iconset"; mkdir -p "$SET"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$ICON_SRC" --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$ICON_SRC" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$APP/Contents/Resources/AppIcon.icns"
  rm -rf "$SET"
fi

echo "[3/5] Bundling PII Masker files"
# Only what the installed app needs: git's files (no .venv, data, logs, swap files) minus the Mac build,
# releases, tests, evaluation, samples, dev tools, Windows files and the plugin (Claude Code gets it from GitHub).
git ls-files --cached --others --exclude-standard \
  | grep -vE '^(macos|releases|tests|eval|samples|tools|claude-plugin|\.claude-plugin)/' \
  | grep -vxE '(requirements-dev\.txt|pytest\.ini|install\.ps1|start\.bat|\.gitignore)' \
  | while IFS= read -r f; do [ -f "$f" ] && echo "$f"; done \
  | rsync -a --files-from=- "$ROOT/" "$APP/Contents/Resources/app/"
# Build stamp: when the app is replaced with this one, it sees the install folder has an older stamp and updates it.
echo "$(git rev-parse --short HEAD)-$(date +%Y%m%d%H%M%S)" > "$APP/Contents/Resources/app/.build-id"
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>PII Masker</string>
  <key>CFBundleDisplayName</key><string>PII Masker</string>
  <key>CFBundleIdentifier</key><string>io.github.thamilselvan-v-1041.pii-masker</string>
  <key>CFBundleExecutable</key><string>PIIMasker</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF

echo "[4/5] Signing (ad hoc)"
codesign --force --deep --sign - "$APP" >/dev/null 2>&1

echo "[5/5] Making the DMG"
STAGE="$BUILD/dmg"; mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/How to install.txt" <<'EOF'
1. Drag "PII Masker" onto "Applications".
2. Open PII Masker from Applications. The first time, macOS may say it cannot check the app:
   right-click PII Masker, choose Open, then Open again.
3. The installer sets everything up on this Mac. Then use the mask icon in the menu bar
   to start the server. If the menu bar is full (Macs with a notch), PII Masker shows itself
   in the Dock instead: click it there for the same menu.
4. To update, drag the new PII Masker onto Applications (Replace) and open it. It updates
   your install folder and restarts the server by itself.
5. The server runs only while you are signed in: it stops when the Mac sleeps, locks, logs out
   or shuts down, and starts again when you sign in. Turn this off in the menu:
   "Run server only while signed in".
EOF
rm -f "$DMG"
# hdiutil sometimes fails with "Resource busy" just after a disk image was ejected: try a few times.
for try in 1 2 3 4; do
  if err="$(hdiutil create -quiet -volname "PII Masker" -srcfolder "$STAGE" -ov -format UDZO "$DMG" 2>&1)"; then break; fi
  [ "$try" = 4 ] && { echo "hdiutil failed: $err" >&2; exit 1; }
  echo "  hdiutil: ${err:-failed}; trying again"; sleep 3
done
rm -rf "$STAGE"
echo "Built $DMG ($(du -h "$DMG" | cut -f1 | tr -d ' '))"
# Released time in README.md's Downloads table
python3 "$(dirname "$0")/../tools/stamp_release.py" mac || echo "(README.md release time not updated)"
