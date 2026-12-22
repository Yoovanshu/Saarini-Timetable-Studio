"""Start Saarini like an installed app (double-click): one copy only, a free port, the browser,
and a tray icon. Also the `--smoke-test` used to prove a packaged build works.

Depends on: config, main (app factory), tray, smoke, uvicorn. `packaging/launcher.py` is a thin
shim around `main()` so this logic can be tested like any other module.

Saarini always listens on 127.0.0.1 (this computer only); it is never shared over the network.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from saarini.config import DEFAULT_PORT, AppConfig

log = logging.getLogger(__name__)
LOCK_FILE = "running.json"


def health(port: int, timeout: float = 1.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            return data if data.get("app") == "saarini" else None
    except (OSError, ValueError):
        return None


def port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
        except OSError:
            return False
        return True


def pick_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 50):
        if port_free(host, port):
            return port
    raise RuntimeError(f"No free port found between {preferred} and {preferred + 49}")


def running_instance(config: AppConfig) -> int | None:
    """The port of a Saarini already running on this data folder (its lock file), if it answers."""
    try:
        port = int(json.loads((config.data_dir / LOCK_FILE).read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError):
        return None  # no lock file: not running (a stale lock fails the health check below)
    return port if health(port) else None


def _quiet_stdio() -> None:
    """A windowed Windows app has no console: give print() somewhere harmless to write."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def main(argv: list[str] | None = None) -> int:
    _quiet_stdio()
    parser = argparse.ArgumentParser(prog="Saarini")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--smoke-test", action="store_true", help="start, test, and exit 0 or 1")
    parser.add_argument("--smoke-out", default="", help="write the smoke test report to this file")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)

    if args.smoke_test and not os.environ.get("SAARINI_DATA_DIR"):
        # the self-test makes demo data: never in the real data folder
        os.environ["SAARINI_DATA_DIR"] = tempfile.mkdtemp(prefix="saarini-smoke-")
    base = AppConfig()
    base.ensure_dirs()
    if not args.smoke_test:
        existing = running_instance(base)
        if existing:
            webbrowser.open(f"http://127.0.0.1:{existing}/")
            return 0

    import uvicorn

    from saarini.main import create_app

    host = base.host
    port = pick_port(host, args.port)
    config = AppConfig(host=host, port=port)
    server = uvicorn.Server(
        uvicorn.Config(create_app(config), host=host, port=port, log_config=None)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 90
    while time.time() < deadline and not health(port):
        time.sleep(0.2)
    if not health(port):
        message = "Saarini could not start. See the log in the data folder."
        print(message, file=sys.stderr)
        log.error(message)
        return 1

    url = f"http://127.0.0.1:{port}/"
    if args.smoke_test:
        from saarini import smoke

        report = smoke.run(url)
        server.should_exit = True
        thread.join(timeout=10)
        text = json.dumps(report, indent=2)
        print(text)
        if args.smoke_out:
            Path(args.smoke_out).write_text(text, encoding="utf-8")
        return 0 if report["ok"] else 1

    lock = config.data_dir / LOCK_FILE
    lock.write_text(json.dumps({"pid": os.getpid(), "port": port, "host": host}), encoding="utf-8")

    def quit_server() -> None:
        server.should_exit = True

    try:
        if not args.no_browser:
            webbrowser.open(url)
        shown = False
        if not args.no_tray:
            from saarini.tray import run_tray

            shown = run_tray(url, config, quit_server, lambda: not thread.is_alive())
        if not shown:
            print(f"Saarini is running at {url}  (close this window to stop)")
            while thread.is_alive():
                thread.join(timeout=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        with contextlib.suppress(OSError):
            lock.unlink()
    return 0
