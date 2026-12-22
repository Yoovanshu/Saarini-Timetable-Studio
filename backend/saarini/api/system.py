"""System information for Settings > Data and About: version, data folder, database size.

Depends on: config.AppConfig (app.state.config), api.deps.
"""

from __future__ import annotations

import platform

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini import __version__, whatsnew
from saarini.api.deps import DB, require_admin, require_viewer
from saarini.api.schemas import Ok
from saarini.db.models import Setting, User
from saarini.services import audit, diagnostics

router = APIRouter(prefix="/system", tags=["system"])


class SystemInfo(BaseModel):
    version: str
    data_dir: str
    db_size_bytes: int
    host: str
    port: int
    platform: str
    python: str


@router.get("/info", response_model=SystemInfo)
def info(request: Request, _: User = Depends(require_viewer), session: Session = DB) -> SystemInfo:
    cfg = request.app.state.config
    size = cfg.db_path.stat().st_size if cfg.db_path.exists() else 0
    return SystemInfo(
        version=__version__,
        data_dir=str(cfg.data_dir),
        db_size_bytes=size,
        host=cfg.host,
        port=cfg.port,
        platform=f"{platform.system()} {platform.release()}",
        python=platform.python_version(),
    )


class WhatsNew(BaseModel):
    version: str
    notes: list[str]
    unseen: bool


@router.get("/whats-new", response_model=WhatsNew)
def whats_new(_: User = Depends(require_viewer), session: Session = DB) -> WhatsNew:
    row = session.get(Setting, 1)
    notes = whatsnew.notes_for(__version__)
    seen = row.whats_new_seen if row else ""
    return WhatsNew(version=__version__, notes=notes, unseen=bool(notes) and seen != __version__)


@router.post("/whats-new/seen", response_model=Ok)
def whats_new_seen(_: User = Depends(require_viewer), session: Session = DB) -> Ok:
    row = session.get(Setting, 1)
    if row is not None:
        row.whats_new_seen = __version__
    return Ok()


@router.get("/diagnostics")
def download_diagnostics(
    request: Request, actor: User = Depends(require_admin), session: Session = DB
) -> Response:
    """A small zip of technical details for support (no timetable or personal data)."""
    audit.record(session, actor, "export", "system", None, "Downloaded diagnostics")
    return Response(
        content=diagnostics.build_zip(request.app.state.config),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="saarini-diagnostics.zip"'},
    )
