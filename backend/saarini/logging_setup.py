"""Rotating log files in <data>/logs plus console output.

Depends on: config.AppConfig.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys

from saarini.config import AppConfig

_configured = False


def setup_logging(config: AppConfig, level: int = logging.INFO) -> None:
    """Configure the root logger once per process."""
    global _configured
    if _configured:
        return
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        config.logs_dir / "saarini.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(file_handler)
    if sys.stderr is not None:  # windowed builds have no console
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
    _configured = True
