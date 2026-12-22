"""The small tray icon (system notification area): "Saarini is running" with Open, Open data
folder, Back up now and Quit. Windows and macOS only; returns False when no tray is possible
(no display, missing libraries), so the caller can fall back to waiting quietly.

Depends on: pystray and Pillow (installed in the packaged app), config.AppConfig,
services.backups. Runs on the calling (main) thread: pystray needs that on macOS.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from saarini.config import AppConfig

log = logging.getLogger(__name__)


def open_folder(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def run_tray(
    url: str, config: AppConfig, on_quit: Callable[[], None], stopped: Callable[[], bool]
) -> bool:
    """Show the tray icon until Quit (or until `stopped()` turns true). False if unavailable."""
    try:
        import pystray
        from PIL import Image
    except Exception:
        log.info("Tray icon unavailable (pystray or Pillow missing)")
        return False

    from saarini.services import backups

    icon_path = Path(__file__).parent / "assets" / "icon.png"
    try:
        image = Image.open(icon_path)
    except OSError:
        log.info("Tray icon image not found")
        return False

    def open_app(_icon: object = None, _item: object = None) -> None:
        webbrowser.open(url)

    def backup(icon: Any, _item: object) -> None:
        try:
            path = backups.create_backup(config.db_path, config.backups_dir, "manual")
            icon.notify(f"Backup saved: {path.name}", "Saarini")
        except Exception:
            log.exception("Backup from the tray failed")
            icon.notify("The backup didn't work. Open Saarini > Settings > Data.", "Saarini")

    def quit_app(icon: Any, _item: object) -> None:
        on_quit()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open Saarini", open_app, default=True),
        pystray.MenuItem("Open data folder", lambda *_: open_folder(config.data_dir)),
        pystray.MenuItem("Back up now", backup),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_app),
    )
    icon = pystray.Icon("Saarini", image, "Saarini is running", menu)

    def setup(ic: Any) -> None:
        ic.visible = True

    try:
        icon.run(setup)
    except Exception:
        log.exception("The tray icon could not start")
        return False
    return True
