#!/bin/bash
# Put Saarini back after the Mac was wiped: unpack the project, restore your data, start the app.
# Double-click this file. It sits in the Saarini-Safe-Copy folder, next to Saarini-Project.zip.
#
# It only creates a new project folder and Saarini's data folder; it never deletes anything: data
# already on this Mac is renamed and kept. Needs no Python: only tools every Mac has.
# Usage: Restore.command [folder-for-the-project]      default: your Desktop
# Env:   SAARINI_DATA_DIR = data folder to restore into (default: the normal place for this Mac)
#        SAARINI_NO_START=1 = do not start Saarini at the end

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
ZIP="$HERE/Saarini-Project.zip"
DATA_SRC="$HERE/My-Saarini-Data"
DATA_DST="${SAARINI_DATA_DIR:-$HOME/Library/Application Support/Saarini}"
DEST="${1:-$HOME/Desktop}"
STAMP="$(date +%Y-%m-%d_%H%M)"
TMP=""

pause() { if [ -t 0 ]; then printf '\nPress Return to close this window. '; read -r _ || true; fi; }
fail() {
  printf '\nSOMETHING WENT WRONG: %s\n' "$1" >&2
  printf 'Nothing was deleted. Take a photo of this window and send it to the person who maintains Saarini.\n' >&2
  pause
  exit 1
}
cleanup() { if [ -n "$TMP" ]; then rm -rf "$TMP"; fi; }
trap cleanup EXIT
trap 'fail "a step failed (script line $LINENO)"' ERR

step() { printf '\n[%s] %s\n' "$1" "$2"; }

echo "Saarini: putting everything back"

[ -f "$ZIP" ] || fail "Saarini-Project.zip is not next to this file. Keep the whole Saarini-Safe-Copy folder together."
# refuse only if a Saarini is using the data folder we are about to fill (its running.json lock
# names the process; a stale lock whose process is gone or is something else is ignored)
not_running() {
  if [ -f "$1/running.json" ]; then
    pid="$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$1/running.json" | head -1)"
    if [ -n "$pid" ] && [ "$(basename "$(ps -p "$pid" -o comm= 2>/dev/null || true)")" = "Saarini" ]; then
      fail "Saarini is open. Close its window (or press Ctrl+C in it), then run this again."
    fi
  fi
}
not_running "$DATA_DST"

step "1/4" "Checking that nothing was damaged on the way"
if [ -f "$HERE/CHECKSUMS.txt" ]; then
  (cd "$HERE" && shasum -a 256 -c CHECKSUMS.txt >/dev/null 2>&1) \
    || fail "a file in this folder is damaged. Copy the Saarini-Safe-Copy folder from the SSD again."
  echo "   All files are intact."
else
  echo "   (No checksum list found; skipping this check.)"
fi

step "2/4" "Unpacking the project into: $DEST"
mkdir -p "$DEST"
TMP="$(mktemp -d "$DEST/.saarini-unpack.XXXXXX")"
ditto -x -k "$ZIP" "$TMP"
TOP=""
for d in "$TMP"/*; do
  if [ -d "$d" ] && [ "$(basename "$d")" != "__MACOSX" ]; then TOP="$d"; break; fi
done
[ -n "$TOP" ] || fail "the project zip is empty"
FINAL="$DEST/$(basename "$TOP")"
if [ -e "$FINAL" ]; then FINAL="$FINAL (restored $STAMP)"; fi
mv "$TOP" "$FINAL"
rm -rf "$TMP"
TMP=""
xattr -dr com.apple.quarantine "$FINAL" 2>/dev/null || true
# keep the programs runnable (the zip keeps this, but a copy through some drives does not)
find "$FINAL" -maxdepth 6 \( -name '*.command' -o -name '*.sh' \) -exec chmod +x {} + 2>/dev/null || true
for exe in "$FINAL/Saarini.app/Contents/MacOS/Saarini" \
  "$FINAL"/*/packaging/dist/Saarini/Saarini "$FINAL"/*/packaging/dist/Saarini-Tools/Saarini-Tools \
  "$FINAL/packaging/dist/Saarini/Saarini" "$FINAL/packaging/dist/Saarini-Tools/Saarini-Tools"; do
  if [ -f "$exe" ]; then chmod +x "$exe"; fi
done
echo "   Restored to: $FINAL"

# A copy that keeps its own data names its folder on the first line of
# .data-folder in the project folder: the data goes there, not to the usual place.
if [ -z "${SAARINI_DATA_DIR:-}" ]; then
  for f in "$FINAL/.data-folder" "$FINAL"/*/.data-folder; do
    if [ -f "$f" ]; then
      own=""
      IFS= read -r own < "$f" || true
      own="${own%$'\r'}"
      own="${own#"${own%%[![:space:]]*}"}"
      own="${own%"${own##*[![:space:]]}"}"
      case "$own" in "~" | "~/"*) own="$HOME${own#\~}" ;; esac
      [ -n "$own" ] || fail "the data folder setting in $f is empty. Nothing was put back."
      DATA_DST="$own"
      not_running "$DATA_DST"
      break
    fi
  done
fi

step "3/4" "Putting your data back"
if [ -f "$DATA_SRC/saarini.db" ]; then
  if [ -e "$DATA_DST/saarini.db" ]; then
    KEEP="$DATA_DST.before-restore-$STAMP"
    mv "$DATA_DST" "$KEEP"
    echo "   Data already on this Mac was kept as: $KEEP"
  fi
  mkdir -p "$DATA_DST"
  cp "$DATA_SRC/saarini.db" "$DATA_DST/saarini.db"
  for sub in backups exports; do
    if [ -d "$DATA_SRC/$sub" ]; then ditto "$DATA_SRC/$sub" "$DATA_DST/$sub"; fi
  done
  health="$(sqlite3 "$DATA_DST/saarini.db" 'PRAGMA integrity_check;')"
  [ "$health" = "ok" ] || fail "your restored database failed its health check ($health)"
  counts="$(sqlite3 "$DATA_DST/saarini.db" "select (select count(*) from halls)||' halls, '||(select count(*) from courses)||' courses, '||(select count(*) from cohorts)||' classes, '||(select count(*) from versions)||' timetable versions';" 2>/dev/null || echo "(could not count)")"
  echo "   Restored and checked: $counts"
else
  echo "   This safe copy has no data in it. Saarini will start empty."
fi

step "4/4" "Starting Saarini"
START="$(find "$FINAL" -maxdepth 4 -name start_saarini.command 2>/dev/null | head -1)"
if [ "${SAARINI_NO_START:-}" = "1" ]; then
  echo "   (Not starting it, as asked.)"
elif [ -d "$FINAL/Saarini.app" ]; then
  open "$FINAL/Saarini.app" || echo "   Could not start it. Double-click Saarini.app in: $FINAL"
elif [ -n "$START" ] && [ -x "$START" ]; then
  open -a Terminal "$START" || echo "   Could not start it. Double-click: $START"
else
  echo "   Start it later with Saarini.app (or scripts/mac/start_saarini.command in the project folder)."
fi

echo
echo "Everything is back."
echo "Everything is in the folder: $FINAL"
echo "You can move or rename that folder whenever you like. Saarini keeps working."
pause
