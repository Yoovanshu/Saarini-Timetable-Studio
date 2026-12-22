"""Development runner: starts the FastAPI server (hot reload) and the Vite dev server together.

Usage (from the repository root):  python scripts/dev.py
Then open http://localhost:5173. Ctrl+C stops both.
Depends on: uv and npm on PATH, scripts/doctor.py (rebuilds backend/.venv first if the folder
was moved or renamed). Uses a separate data folder (.devdata/) so dev never touches real data.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import doctor

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    doctor.ensure_ready()
    env = dict(os.environ)
    env.setdefault("SAARINI_DATA_DIR", str(ROOT / ".devdata"))
    npm = shutil.which("npm") or "npm"
    uv = shutil.which("uv") or "uv"
    backend = subprocess.Popen(
        [uv, "run", "uvicorn", "saarini.main:create_app", "--factory", "--reload",
         "--host", "127.0.0.1", "--port", "8765", "--reload-dir", "saarini"],
        cwd=ROOT / "backend", env=env,
    )
    frontend = subprocess.Popen([npm, "run", "dev"], cwd=ROOT / "frontend", env=env)
    print("\nSaarini dev: open http://localhost:5173  (API on :8765). Ctrl+C to stop.\n")
    procs = [backend, frontend]
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.send_signal(signal.SIGINT if os.name != "nt" else signal.CTRL_BREAK_EVENT)
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
