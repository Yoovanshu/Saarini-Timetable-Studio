#!/bin/bash
# Rebuild the built Mac app (packaging/dist/Saarini) from the current source code and test it.
# Run this after changing the program, so Saarini.app starts the new version.
# Needs uv and Node.js. Takes about two minutes.
#   scripts/mac/rebuild_app.sh
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/../.." && pwd -P)"
cd "$PROJECT"
REPORT="$(mktemp "${TMPDIR:-/tmp}/saarini-smoke.XXXXXX")"
LOG="$(mktemp "${TMPDIR:-/tmp}/saarini-build.XXXXXX")"
trap 'rm -f "$REPORT" "$LOG"' EXIT
# run a build step quietly; show its full output only if it fails
quiet() { "$@" >"$LOG" 2>&1 || { echo "FAILED: $*"; cat "$LOG"; exit 1; }; }

echo "[1/4] Checking the workspace"
quiet uv run --no-project python scripts/doctor.py
echo "[2/4] Building the web app"
quiet bash -c 'cd frontend && npm run build'
echo "[3/4] Building the Mac app (about two minutes)"
quiet bash -c 'cd backend && uv run --group build pyinstaller ../packaging/saarini.spec --noconfirm --distpath ../packaging/dist --workpath ../packaging/build'
echo "[4/4] Testing the built app (it signs in, makes a timetable, exports PDF and Excel)"
"$PROJECT/packaging/dist/Saarini/Saarini" --smoke-test --smoke-out "$REPORT" >/dev/null 2>&1 \
  || { echo "The built app FAILED its self-test:"; cat "$REPORT"; exit 1; }
VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$REPORT" | head -1)"
echo "Done. Saarini.app now starts version ${VERSION:-?}."
