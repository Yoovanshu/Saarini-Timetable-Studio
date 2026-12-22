#!/bin/bash
# Make a safe copy of Saarini: the whole workspace (Saarini.app and the project folder) AND all
# your data, in ONE folder that you can put on an SSD before wiping the Mac. It changes nothing
# in your project or your data, and can be run as often as you like (an older copy is kept,
# never overwritten).
#
# Works wherever the project folder lives and whatever it is called. Needs no Python: only tools
# every Mac has (rsync, ditto, sqlite3, shasum, unzip).
# Usage: make_safe_copy.command [output-folder]      default: Desktop/Saarini-Safe-Copy
# Env:   SAARINI_DATA_DIR = where Saarini keeps its data (default: the normal place for this Mac)

set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/../.." && pwd -P)"   # the project folder (the git repository)
TOP="$PROJECT"                                      # what gets packed: the folder holding Saarini.app,
if [ -d "$(dirname "$PROJECT")/Saarini.app" ]; then TOP="$(dirname "$PROJECT")"; fi   # or the project alone
NAME="$(basename "$TOP")"
STAMP="$(date +%Y-%m-%d_%H%M)"
OUT="${1:-$HOME/Desktop/Saarini-Safe-Copy}"
DATA_DEFAULT="$HOME/Library/Application Support/Saarini"
DATA="${SAARINI_DATA_DIR:-$DATA_DEFAULT}"
# A copy that keeps its own data names the folder on the first line of
# Project-Files/.data-folder; that folder is the one to copy, never the usual one.
OWN_DATA=""
if [ -z "${SAARINI_DATA_DIR:-}" ] && [ -e "$PROJECT/.data-folder" ]; then
  OWN_DATA=""
  IFS= read -r OWN_DATA < "$PROJECT/.data-folder" || true
  OWN_DATA="${OWN_DATA%$'\r'}"
  OWN_DATA="${OWN_DATA#"${OWN_DATA%%[![:space:]]*}"}"
  OWN_DATA="${OWN_DATA%"${OWN_DATA##*[![:space:]]}"}"
  case "$OWN_DATA" in "~" | "~/"*) OWN_DATA="$HOME${OWN_DATA#\~}" ;; esac
  [ -n "$OWN_DATA" ] || { printf 'The data folder setting (Project-Files/.data-folder) is empty.\n' >&2; exit 1; }
  DATA="$OWN_DATA"
fi
# Settings can point Saarini at another data folder (a location.json pointer in the default one)
if [ -z "${SAARINI_DATA_DIR:-}" ] && [ -z "$OWN_DATA" ] && [ -f "$DATA_DEFAULT/location.json" ]; then
  pointed="$(sed -n 's/.*"data_dir" *: *"\([^"]*\)".*/\1/p' "$DATA_DEFAULT/location.json" | head -1)"
  if [ -n "$pointed" ] && [ -f "$pointed/saarini.db" ]; then DATA="$pointed"; fi
fi
STAGE=""

pause() { if [ -t 0 ]; then printf '\nPress Return to close this window. '; read -r _ || true; fi; }
fail() {
  printf '\nSOMETHING WENT WRONG: %s\n' "$1" >&2
  printf 'Nothing in your project or your data was changed or deleted.\n' >&2
  printf 'Take a photo of this window and send it to the person who maintains Saarini.\n' >&2
  pause
  exit 1
}
cleanup() { if [ -n "$STAGE" ]; then rm -rf "$STAGE"; fi; }
trap cleanup EXIT
trap 'fail "a step failed (script line $LINENO)"' ERR

step() { printf '\n[%s] %s\n' "$1" "$2"; }

echo "Saarini: making a safe copy"
echo "Folder being copied: $TOP"
echo "Data being copied:   $DATA"

for tool in rsync ditto sqlite3 shasum unzip; do
  command -v "$tool" >/dev/null || fail "this Mac is missing the tool '$tool'"
done
[ -d "$PROJECT/backend" ] && [ -d "$PROJECT/frontend" ] || fail "this does not look like the Saarini project folder"
case "$OUT" in
  "$TOP" | "$TOP"/*) fail "the safe copy cannot go inside the folder being copied" ;;
esac
OUT_PARENT="$(dirname "$OUT")"
mkdir -p "$OUT_PARENT"
free_kb="$(df -k "$OUT_PARENT" | awk 'NR==2 {print $4}')"
if [ "${free_kb:-0}" -lt 2000000 ]; then fail "less than 2 GB of free space where the copy goes ($OUT_PARENT)"; fi

if [ -e "$OUT" ]; then
  OLD="$OUT (older copy $STAMP)"
  mv "$OUT" "$OLD"
  echo "An earlier safe copy was kept as: $OLD"
fi
mkdir -p "$OUT/My-Saarini-Data"

# ---------------------------------------------------------------- 1. your data
step "1/4" "Copying your data (everything you typed into Saarini)"
COUNTS="no data found on this Mac"
if [ -f "$DATA/saarini.db" ]; then
  # SQLite's own backup: a consistent copy even while Saarini is open or has unsaved side files
  sqlite3 "$DATA/saarini.db" ".backup '$OUT/My-Saarini-Data/saarini.db'"
  # one plain file: no side files (-wal, -shm) to lose or to leave behind
  sqlite3 "$OUT/My-Saarini-Data/saarini.db" "PRAGMA journal_mode=DELETE;" >/dev/null
  rm -f "$OUT/My-Saarini-Data/saarini.db-wal" "$OUT/My-Saarini-Data/saarini.db-shm"
  health="$(sqlite3 "$OUT/My-Saarini-Data/saarini.db" 'PRAGMA integrity_check;')"
  [ "$health" = "ok" ] || fail "the copy of your database failed its health check ($health)"
  COUNTS="$(sqlite3 "$OUT/My-Saarini-Data/saarini.db" "select (select count(*) from halls)||' halls, '||(select count(*) from courses)||' courses, '||(select count(*) from cohorts)||' classes, '||(select count(*) from teachers)||' teachers, '||(select count(*) from versions)||' timetable versions';" 2>/dev/null || echo "(could not count)")"
  for sub in backups exports; do
    if [ -d "$DATA/$sub" ]; then ditto "$DATA/$sub" "$OUT/My-Saarini-Data/$sub"; fi
  done
  echo "   Saved and checked: $COUNTS"
else
  echo "   No Saarini data was found at: $DATA"
  echo "   (Only the program will be copied. If you use a different data folder, tell the person who maintains Saarini.)"
fi

# ---------------------------------------------------------------- 2. the workspace
step "2/4" "Packing the program (the app, the built apps, the guides, all the code)"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/saarini-safe-copy.XXXXXX")"
# left out because they rebuild themselves: tool folders, caches, build leftovers
rsync -a \
  --exclude='.venv' --exclude='node_modules' --exclude='__pycache__' --exclude='*.pyc' \
  --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.hypothesis' \
  --exclude='packaging/build' --exclude='frontend/test-results' \
  --exclude='frontend/playwright-report' --exclude='frontend/e2e-screens' \
  --exclude='.devdata' --exclude='.DS_Store' --exclude='Saarini-Safe-Copy*' \
  "$TOP/" "$STAGE/$NAME/"
ditto -c -k --norsrc --noextattr --noqtn --noacl --keepParent "$STAGE/$NAME" "$OUT/Saarini-Project.zip"
unzip -tq "$OUT/Saarini-Project.zip" >/dev/null || fail "the packed project did not pass its integrity test"
echo "   Packed: $(du -sh "$OUT/Saarini-Project.zip" | awk '{print $1}')"

# ---------------------------------------------------------------- 3. restore tool and notes
step "3/4" "Adding the restore button and the instructions"
cp "$PROJECT/scripts/mac/restore_from_safe_copy.sh" "$OUT/Restore.command"
chmod +x "$OUT/Restore.command"
README="$(cat "$PROJECT/scripts/mac/safe_copy_readme.txt")"
README="${README//@DATE@/$(date '+%d %B %Y, %H:%M')}"
README="${README//@FOLDER@/$NAME}"
README="${README//@COUNTS@/$COUNTS}"
printf '%s\n' "$README" > "$OUT/READ ME FIRST.txt"
FILES=("Saarini-Project.zip")
if [ -f "$OUT/My-Saarini-Data/saarini.db" ]; then FILES+=("My-Saarini-Data/saarini.db"); fi
(cd "$OUT" && shasum -a 256 "${FILES[@]}" > CHECKSUMS.txt)

# ---------------------------------------------------------------- 4. done
step "4/4" "Done"
echo
echo "Your safe copy is ready in this folder:"
echo "   $OUT"
echo "   Size: $(du -sh "$OUT" | awk '{print $1}')   Data: $COUNTS"
echo
echo "NEXT: drag that whole folder (Saarini-Safe-Copy) onto your SSD in Finder, then eject the SSD."
echo "      The file 'READ ME FIRST.txt' inside explains how to put everything back."
if [ -t 0 ]; then open "$OUT" || true; fi
pause
