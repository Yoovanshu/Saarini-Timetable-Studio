"""Prepare the data folder when the app starts: back up, migrate, seed defaults, daily backup.

Depends on: config.AppConfig, db.engine.Database, db.migrate, services.backups, services.defaults.
Order matters: a backup is taken BEFORE any migration touches an existing database.
"""

from __future__ import annotations

import logging
from datetime import datetime

from saarini.config import AppConfig
from saarini.db import migrate
from saarini.db.engine import Database
from saarini.db.models import Setting
from saarini.services import backups
from saarini.services.defaults import seed_defaults

log = logging.getLogger(__name__)


def prepare_database(config: AppConfig, db: Database) -> None:
    existed = config.db_path.exists() and config.db_path.stat().st_size > 0
    if existed and migrate.needs_upgrade(db.engine):
        path = backups.create_backup(config.db_path, config.backups_dir, "pre-migration")
        log.info("Backed up before migrating: %s", path.name)
    migrate.upgrade(db.engine)
    with db.session() as s:
        seed_defaults(s)
    daily_backup(config, db)


def daily_backup(config: AppConfig, db: Database) -> None:
    """The first launch each day makes a backup, then old automatic backups are pruned."""
    now = datetime.now()
    if not backups.has_backup_on(config.backups_dir, now):
        backups.create_backup(config.db_path, config.backups_dir, "daily", now)
    with db.session() as s:
        settings = s.get(Setting, 1)
        keep = settings.backups_keep if settings else 30
    backups.prune(config.backups_dir, keep)
