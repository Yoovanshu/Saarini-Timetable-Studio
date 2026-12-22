#!/bin/bash
# Build Saarini.app next to the project folder. Run it again any time; it replaces the app with a fresh one.
#   scripts/mac/make_workspace.sh [folder]     default: the folder that holds the project folder
# Needs only macOS. The app's parts live in packaging/mac/ (launcher/, Saarini.icns).
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/../.." && pwd -P)"
DEST="${1:-$(dirname "$PROJECT")}"
DEST="$(cd "$DEST" && pwd -P)"
SRC="$PROJECT/packaging/mac"
APP="$DEST/Saarini.app"

for f in launcher/Saarini launcher/Info.plist Saarini.icns; do
  [ -f "$SRC/$f" ] || { echo "Missing $SRC/$f" >&2; exit 1; }
done

rm -rf "${APP:?}"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$SRC/launcher/Info.plist" "$APP/Contents/Info.plist"
cp "$SRC/launcher/Saarini" "$APP/Contents/MacOS/Saarini"
cp "$SRC/Saarini.icns" "$APP/Contents/Resources/Saarini.icns"
chmod +x "$APP/Contents/MacOS/Saarini"
# an ad-hoc signature makes the app a well-formed bundle; it needs no developer account
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || echo "(Could not sign the app; it should still open.)"
fi
echo "Built: $APP"
