#!/bin/bash
# Start Saarini. Saarini.app runs this in a Terminal window; you can also double-click it.
#
# 1. If the built Mac app is in packaging/dist, run that: quick, needs no developer tools.
# 2. Otherwise run Saarini from the source code: needs uv and Node.js, and sets the project up
#    by itself the first time (a few minutes, needs the internet once).
# Works wherever the project folder lives and whatever it is called. Extra options go to Saarini:
#   start_saarini.command --no-browser
PROJECT="$(cd "$(dirname "$0")/../.." && pwd -P)"
APP="$PROJECT/packaging/dist/Saarini/Saarini"

pause() { if [ -t 0 ]; then read -r -p "Press Return to close this window. " _ || true; fi; }
stop_with() { echo; echo "$1"; echo; pause; exit 1; }

# Each copy keeps its own data: the folder's
# path is the first line of Project-Files/.data-folder (not tracked by git). It must never fall
# back to the usual data folder by accident, so a missing or empty setting stops the start. An
# explicit SAARINI_DATA_DIR still wins, and --smoke-test makes its own temporary folder.
want_data=1
for arg in "$@"; do if [ "$arg" = "--smoke-test" ]; then want_data=0; fi; done
if [ -z "${SAARINI_DATA_DIR:-}" ] && [ "$want_data" = 1 ]; then
  if [ ! -e "$PROJECT/.data-folder" ]; then
    stop_with "This copy keeps its own data, but its data folder setting is missing. Write the folder's path into Project-Files/.data-folder."
  fi
  folder=""
  IFS= read -r folder < "$PROJECT/.data-folder" || true   # the first line only (works without a final newline)
  folder="${folder%$'\r'}"                                  # a Windows line ending
  folder="${folder#"${folder%%[![:space:]]*}"}"             # blanks before
  folder="${folder%"${folder##*[![:space:]]}"}"             # blanks after
  if [ -z "$folder" ]; then
    stop_with "The data folder setting of this copy is empty (Project-Files/.data-folder has no folder on its first line)."
  fi
  SAARINI_DATA_DIR="$folder"
  export SAARINI_DATA_DIR
  echo "This copy keeps its own data in: $SAARINI_DATA_DIR"
fi

if [ -x "$APP" ]; then
  echo "Starting Saarini. Your web browser will open in a few seconds."
  echo "(The very first start on a Mac can take a minute or two while macOS checks the app.)"
  echo "Keep this window open while you use Saarini. Close it (or press Ctrl+C) to stop Saarini."
  echo
  exec "$APP" "$@"
fi

echo "The built Mac app is not in this folder, so Saarini will run from its source code."
if ! command -v uv >/dev/null 2>&1; then
  echo
  echo "That needs two free tools that are not installed on this Mac yet:"
  echo "  uv       https://docs.astral.sh/uv/"
  echo "  Node.js  https://nodejs.org   (the 24 LTS version)"
  echo "Install them, then open Saarini.app again."
  pause
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo
  echo "Node.js is not installed yet. Get the 24 LTS version from https://nodejs.org,"
  echo "then open Saarini.app again."
  pause
  exit 1
fi

echo "Checking the program's workspace (the first time this takes a few minutes)..."
if ! uv run --no-project python "$PROJECT/scripts/doctor.py" --build-web; then
  echo
  echo "The workspace could not be set up. Check the internet connection and try again."
  pause
  exit 1
fi
echo
echo "Starting Saarini. Your web browser will open in a few seconds."
echo "Keep this window open while you use Saarini. Close it (or press Ctrl+C) to stop Saarini."
echo
cd "$PROJECT/backend"
exec uv run python -c "import sys; from saarini.app_launcher import main; sys.exit(main(sys.argv[1:]))" --no-tray "$@"
