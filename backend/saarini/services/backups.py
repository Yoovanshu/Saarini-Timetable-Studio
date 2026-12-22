"""Backups of the SQLite database: create (online, consistent), list, prune, restore.

Depends on: sqlite3 (stdlib), config.AppConfig paths. Pure file operations; the caller
disposes the engine before a restore and re-runs migrations after it.

File names: saarini-YYYYMMDD-HHMMSS-<reason>.db  (reasons: manual, daily, pre-migration,
pre-import, pre-restore, pre-generate, uploaded)
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

NAME_RE = re.compile(r"^saarini-(\d{8})-(\d{6})-([a-z-]+)\.db$")
KEEP_ALWAYS = {"manual", "uploaded"}


@dataclass(frozen=True)
class BackupInfo:
    name: str
    created: datetime
    reason: str
    size_bytes: int


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%d-%H%M%S")


def create_backup(
    db_path: Path, backups_dir: Path, reason: str, now: datetime | None = None
) -> Path:
    """Copy the live database with SQLite's online backup API (safe while in use)."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    target = backups_dir / f"saarini-{_stamp(now)}-{reason}.db"
    n = 1
    while target.exists():
        n += 1
        target = backups_dir / f"saarini-{_stamp(now)}-{reason}-{n}.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def list_backups(backups_dir: Path) -> list[BackupInfo]:
    out: list[BackupInfo] = []
    if not backups_dir.exists():
        return out
    for p in backups_dir.glob("saarini-*.db"):
        m = NAME_RE.match(p.name)
        if not m:
            continue
        created = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        reason = re.sub(r"-\d+$", "", m.group(3))
        out.append(BackupInfo(p.name, created, reason, p.stat().st_size))
    out.sort(key=lambda b: (b.created, b.name), reverse=True)
    return out


def prune(backups_dir: Path, keep: int) -> list[str]:
    """Delete the oldest automatic backups beyond `keep`. Manual and uploaded ones are kept."""
    automatic = [b for b in list_backups(backups_dir) if b.reason not in KEEP_ALWAYS]
    removed = []
    for b in automatic[keep:]:
        (backups_dir / b.name).unlink(missing_ok=True)
        removed.append(b.name)
    return removed


def has_backup_on(backups_dir: Path, day: datetime) -> bool:
    return any(b.created.date() == day.date() for b in list_backups(backups_dir))


def resolve(backups_dir: Path, name: str) -> Path:
    """Return the path of a backup by name, refusing anything outside the backups folder."""
    if not NAME_RE.match(name):
        raise FileNotFoundError(name)
    path = (backups_dir / name).resolve()
    if path.parent != backups_dir.resolve() or not path.exists():
        raise FileNotFoundError(name)
    return path


def is_valid_database(path: Path) -> bool:
    """True if `path` is a SQLite file that looks like a Saarini database."""
    try:
        conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False
    return ok and {"settings", "users"} <= tables


def restore_into(backup: Path, db_path: Path) -> None:
    """Copy `backup` into the live database through SQLite's backup API.

    This writes pages through SQLite itself, so it works while the file is open (important on
    Windows, where an open file cannot be replaced). Dispose the app's engine pool first.
    """
    src = sqlite3.connect(f"{Path(backup).resolve().as_uri()}?mode=ro", uri=True)
    dst = sqlite3.connect(db_path)
    try:
        src.backup(dst)
        dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        dst.close()
        src.close()
