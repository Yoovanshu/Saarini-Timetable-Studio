"""A diagnostics bundle for support: versions, folders, free space, database health, row
counts and the last log lines, as one small zip with no personal timetable data.

Depends on: config.AppConfig, sqlite3, saarini.__version__. Safe to send to a maintainer: it
contains counts and technical details only (no names or timetables).
"""

from __future__ import annotations

import io
import json
import platform
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime
from typing import Any

from saarini import __version__
from saarini.config import AppConfig

COUNT_TABLES = (
    "users", "halls", "teachers", "courses", "programmes", "terms", "cohorts", "offerings",
    "batches", "sessions", "versions", "placements", "rules", "solver_runs", "audit_log",
)  # fmt: skip


def collect(config: AppConfig) -> dict[str, Any]:
    info: dict[str, Any] = {
        "saarini": __version__,
        "generated": datetime.now().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "data_dir": str(config.data_dir),
        "host": config.host,
        "port": config.port,
    }
    try:
        usage = shutil.disk_usage(config.data_dir)
        info["disk_free_mb"] = usage.free // 1_000_000
        info["disk_total_mb"] = usage.total // 1_000_000
    except OSError:
        info["disk_free_mb"] = None
    if config.db_path.exists():
        info["database_mb"] = round(config.db_path.stat().st_size / 1_000_000, 2)
        try:
            con = sqlite3.connect(f"{config.db_path.resolve().as_uri()}?mode=ro", uri=True)
            info["integrity"] = con.execute("PRAGMA integrity_check").fetchone()[0]
            info["migration"] = (
                con.execute("SELECT version_num FROM alembic_version").fetchone() or [""]
            )[0]
            counts: dict[str, int] = {}
            for t in COUNT_TABLES:
                try:
                    counts[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                except sqlite3.Error:
                    counts[t] = -1
            info["counts"] = counts
            con.close()
        except sqlite3.Error as exc:
            info["integrity"] = f"could not read: {exc}"
    backups = sorted(config.backups_dir.glob("saarini-*.db")) if config.backups_dir.exists() else []
    info["backups"] = len(backups)
    info["newest_backup"] = backups[-1].name if backups else None
    return info


def tail_log(config: AppConfig, lines: int = 300) -> str:
    log = config.logs_dir / "saarini.log"
    if not log.exists():
        return ""
    try:
        return "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def build_zip(config: AppConfig) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostics.json", json.dumps(collect(config), indent=2))
        z.writestr("saarini-log-tail.txt", tail_log(config))
    return buf.getvalue()
