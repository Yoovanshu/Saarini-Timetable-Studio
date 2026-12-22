"""Runtime configuration: where data lives, where the built web app is, and the port.

Depends on: platformdirs and environment variables only. No other saarini imports,
so every other module can import this safely.

Environment overrides:
  SAARINI_DATA_DIR    folder for saarini.db, backups/, exports/, logs/
  SAARINI_STATIC_DIR  folder containing the built React app (index.html)
  SAARINI_PORT        port (default 8765)
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import platformdirs

APP_NAME = "Saarini"
DEFAULT_PORT = 8765
DEFAULT_HOST = "127.0.0.1"
LOCATION_FILE = "location.json"


def platform_data_dir() -> Path:
    """OS default data folder: %LOCALAPPDATA%\\Saarini or ~/Library/Application Support/Saarini."""
    return Path(platformdirs.user_data_dir(APP_NAME, appauthor=False, roaming=False))


def default_data_dir() -> Path:
    """Resolve the data folder: env var, then the pointer file saved from Settings, then default."""
    env = os.environ.get("SAARINI_DATA_DIR")
    if env:
        return Path(env).expanduser()
    pointer = platform_data_dir() / LOCATION_FILE
    if pointer.exists():
        try:
            target = json.loads(pointer.read_text(encoding="utf-8")).get("data_dir")
            if target:
                return Path(target).expanduser()
        except (OSError, ValueError):
            pass
    return platform_data_dir()


def bundle_root() -> Path | None:
    """Folder of a PyInstaller bundle, or None when running from source."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else None


def default_static_dir() -> Path | None:
    """Find the built React app: env var, then the bundle, then frontend/dist in the repo."""
    env = os.environ.get("SAARINI_STATIC_DIR")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    root = bundle_root()
    if root:
        candidates.append(root / "web")
    candidates.append(Path(__file__).resolve().parents[2] / "frontend" / "dist")
    for c in candidates:
        if (c / "index.html").exists():
            return c
    return None


@dataclass(frozen=True)
class AppConfig:
    """Everything the app factory needs to start."""

    data_dir: Path = field(default_factory=default_data_dir)
    static_dir: Path | None = field(default_factory=default_static_dir)
    host: str = DEFAULT_HOST  # always this computer only; there is no network sharing
    port: int = field(default_factory=lambda: int(os.environ.get("SAARINI_PORT", DEFAULT_PORT)))
    run_startup_tasks: bool = True

    @property
    def db_path(self) -> Path:
        return self.data_dir / "saarini.db"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.backups_dir, self.exports_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)
