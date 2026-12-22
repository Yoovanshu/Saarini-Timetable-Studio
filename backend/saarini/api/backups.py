"""Backups: list, back up now, download, upload, restore.

Depends on: services.backups, services.startup, db.migrate, api.deps, services.audit.
Restore always takes a 'pre-restore' backup first and requires typing RESTORE.
"""

from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_admin
from saarini.api.errors import bad_request, not_found
from saarini.api.schemas import Ok
from saarini.config import AppConfig
from saarini.db import migrate
from saarini.db.engine import Database
from saarini.db.models import User
from saarini.messages import msg
from saarini.services import audit, backups
from saarini.services.defaults import seed_defaults

router = APIRouter(prefix="/backups", tags=["backups"])
MAX_UPLOAD = 500 * 1024 * 1024


class BackupOut(BaseModel):
    name: str
    created: datetime
    reason: str
    size_bytes: int


class RestoreIn(BaseModel):
    confirm: str


def _cfg(request: Request) -> AppConfig:
    return request.app.state.config


@router.get("", response_model=list[BackupOut])
def list_all(request: Request, _: User = Depends(require_admin)) -> list[BackupOut]:
    return [BackupOut(**b.__dict__) for b in backups.list_backups(_cfg(request).backups_dir)]


@router.post("", response_model=BackupOut, status_code=201)
def back_up_now(
    request: Request, actor: User = Depends(require_admin), session: Session = DB
) -> BackupOut:
    cfg = _cfg(request)
    session.commit()
    path = backups.create_backup(cfg.db_path, cfg.backups_dir, "manual")
    audit.record(session, actor, "backup", "backup", None, path.name)
    info = next(b for b in backups.list_backups(cfg.backups_dir) if b.name == path.name)
    return BackupOut(**info.__dict__)


@router.get("/{name}/download")
def download(name: str, request: Request, _: User = Depends(require_admin)) -> FileResponse:
    try:
        path = backups.resolve(_cfg(request).backups_dir, name)
    except FileNotFoundError as exc:
        raise not_found("backup") from exc
    return FileResponse(path, filename=name, media_type="application/octet-stream")


@router.post("/upload", response_model=BackupOut, status_code=201)
async def upload(
    file: UploadFile, request: Request, actor: User = Depends(require_admin), session: Session = DB
) -> BackupOut:
    cfg = _cfg(request)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise bad_request(msg("backup_invalid"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / "upload.db"
        tmp_path.write_bytes(data)
        if not backups.is_valid_database(tmp_path):
            raise bad_request(msg("backup_invalid"))
        path = backups.create_backup(tmp_path, cfg.backups_dir, "uploaded")
    audit.record(session, actor, "backup_upload", "backup", None, path.name)
    info = next(b for b in backups.list_backups(cfg.backups_dir) if b.name == path.name)
    return BackupOut(**info.__dict__)


@router.post("/{name}/restore", response_model=Ok)
def restore(
    name: str,
    body: RestoreIn,
    request: Request,
    actor: User = Depends(require_admin),
    session: Session = DB,
) -> Ok:
    if body.confirm.strip() != "RESTORE":
        raise bad_request(msg("restore_confirm"), {"confirm": msg("restore_confirm")})
    cfg = _cfg(request)
    db: Database = request.app.state.db
    try:
        source = backups.resolve(cfg.backups_dir, name)
    except FileNotFoundError as exc:
        raise not_found("backup") from exc
    if not backups.is_valid_database(source):
        raise bad_request(msg("backup_invalid"))
    actor_name, actor_id = actor.username, actor.id
    session.commit()
    session.close()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-restore")
    db.dispose()
    backups.restore_into(source, cfg.db_path)
    migrate.upgrade(db.engine)
    with db.session() as s:
        seed_defaults(s)
        audit.record(
            s, None, "restore", "backup", None, f"{name} restored by {actor_name} (#{actor_id})"
        )
    return Ok()
