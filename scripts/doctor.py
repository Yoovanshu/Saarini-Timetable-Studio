"""Check this copy of the project and repair what a move, a rename or a new computer breaks.

    python3 scripts/doctor.py           check, and rebuild the Python environment if it is stale
    python3 scripts/doctor.py --check   only report; change nothing (exit code 1 if a problem)
    python3 scripts/doctor.py --build-web   also build the web app (frontend/dist) if it is missing

The Python environment in backend/.venv is the one thing tied to the folder it was built in:
its launchers (pytest, pyright, uvicorn, ...) hold the folder's full path, so a moved or renamed
folder leaves them pointing at nothing. This rebuilds it from uv.lock (about a minute, from uv's
cache). The packaged app, the web app (node_modules) and the data do not care where the folder
is. Also called by scripts/dev.py before the dev servers start.
Depends on: uv and npm on PATH for repairs. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = BACKEND / ".venv"
BIN = VENV / ("Scripts" if os.name == "nt" else "bin")
MARKER = VENV / ".saarini-root"  # the folder the environment was last built in
LAUNCHERS = ("uvicorn", "pytest", "pyright")  # scripts uv writes with the folder path inside
_POLYGLOT = re.compile(r"^'''exec' '([^']+)'")  # uv's launcher when the path contains spaces


def launcher_target(script: Path) -> str | None:
    """The python a uv-written launcher script runs, or None if it is not such a script."""
    try:
        lines = script.read_text(encoding="utf-8").splitlines()[:3]
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        found = _POLYGLOT.match(line)
        if found:
            return found.group(1)
    if lines and lines[0].startswith("#!") and not lines[0].startswith("#!/bin/sh"):
        parts = lines[0][2:].split()
        return parts[0] if parts else None
    return None


def stale_reason() -> str | None:
    """Why backend/.venv cannot be used from this folder, or None when it is fine."""
    if not VENV.is_dir():
        return "it has not been set up here yet"
    python = BIN / ("python.exe" if os.name == "nt" else "python")
    if not python.exists():  # a link to a Python that is gone, e.g. on a new computer
        return "the Python it was built with is missing"
    here = os.path.realpath(BIN)
    probed = False
    for name in LAUNCHERS:
        target = launcher_target(BIN / name)
        if target:
            probed = True
            if os.path.realpath(os.path.dirname(target)) != here:
                return "it was built in a different folder (this folder was moved or renamed)"
    if not probed and MARKER.is_file() and MARKER.read_text(encoding="utf-8").strip() != str(ROOT):
        return "it was built in a different folder (this folder was moved or renamed)"
    return None


def node_missing() -> bool:
    """True when the web app's tools are not installed (or their links are broken)."""
    return not (FRONTEND / "node_modules" / ".bin" / "vite").exists()


def web_app_missing() -> bool:
    """True when the web app has not been built (frontend/dist), which running from source needs."""
    return not (FRONTEND / "dist" / "index.html").exists()


def build_web_app() -> None:
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit(
            "Node.js (npm) is needed to build the web app. Install it from nodejs.org."
        )
    try:
        subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit("The web app could not be built. The messages above say why.") from exc


def rebuild_python_env() -> None:
    """Throw backend/.venv away and build it again from uv.lock."""
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit(
            "uv is not installed, so the Python environment cannot be rebuilt.\n"
            "Install it from https://docs.astral.sh/uv/, then run this again."
        )
    shutil.rmtree(VENV, ignore_errors=True)
    try:
        subprocess.run([uv, "sync", "--locked", "--group", "build"], cwd=BACKEND, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "Rebuilding the Python environment failed. The first time on a new computer it needs "
            "the internet to download the packages. Check the connection and run this again."
        ) from exc
    MARKER.write_text(str(ROOT), encoding="utf-8")


def install_node_modules() -> None:
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit(
            "Node.js (npm) is not installed, so the web app's tools cannot be set up.\n"
            "Install Node.js 24 LTS from https://nodejs.org, then run this again."
        )
    try:
        subprocess.run([npm, "ci"], cwd=FRONTEND, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit("npm could not install the web app's tools. Check the internet.") from exc


def ensure_ready() -> None:
    """Quietly repair the Python environment if the folder moved (used by scripts/dev.py)."""
    why = stale_reason()
    if why:
        print(f"Saarini: rebuilding the Python environment ({why}). This takes a minute.")
        rebuild_python_env()
    if node_missing():
        print("Saarini: installing the web app's tools (npm ci). This takes a minute.")
        install_node_modules()


def _version(tool: str) -> str | None:
    path = shutil.which(tool)
    if not path:
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return "installed"
    return (
        (out.stdout or out.stderr).strip().splitlines()[0] if out.returncode == 0 else "installed"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check and repair this copy of the project.")
    parser.add_argument("--check", action="store_true", help="only report; change nothing")
    parser.add_argument(
        "--build-web", action="store_true", help="also build the web app if it is missing"
    )
    args = parser.parse_args(argv)
    problems = 0

    print(f"Saarini project check\nFolder: {ROOT}\n")
    for tool, needed in (
        ("uv", True),
        ("node", True),
        ("npm", True),
        ("git", False),
        ("gh", False),
    ):
        version = _version(tool)
        if version:
            print(f"[ok]      {tool}: {version}")
        elif needed:
            problems += 1
            print(f"[missing] {tool}: needed to change the program (not to run the app)")
        else:
            print(f"[absent]  {tool}: optional (GitHub and version history)")

    why = stale_reason()
    if why is None:
        print("[ok]      Python environment is ready for this folder")
    elif args.check:
        problems += 1
        print(f"[problem] Python environment: {why}. Run this without --check to rebuild it.")
    else:
        print(f"[fixing]  Python environment: {why}. Rebuilding (about a minute)...")
        rebuild_python_env()
        print("[fixed]   Python environment rebuilt")

    if not node_missing():
        print("[ok]      Web app tools (node_modules) are ready")
    elif args.check:
        problems += 1
        print("[problem] Web app tools are not installed. Run this without --check.")
    else:
        print("[fixing]  Installing the web app's tools (about a minute)...")
        install_node_modules()
        print("[fixed]   Web app tools installed")

    if args.build_web and not args.check and web_app_missing():
        print("[fixing]  Building the web app (about a minute)...")
        build_web_app()
        print("[fixed]   Web app built")

    print("\nThe packaged app and your data do not depend on any of this.")
    return 1 if problems and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
