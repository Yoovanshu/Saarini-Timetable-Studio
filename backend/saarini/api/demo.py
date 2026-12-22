"""Demo data endpoints: is there demo data, load a synthetic department, remove it.

Depends on: services.demo, services.backups, api.deps, services.audit.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.db.models import Term, User
from saarini.services import audit, backups, demo

router = APIRouter(prefix="/demo", tags=["demo"])


class DemoStatus(BaseModel):
    has_demo: bool


class LoadIn(BaseModel):
    term_id: int
    scale: Literal["tiny", "small", "dept", "mcom"] = "small"


class LoadOut(BaseModel):
    sheets: list[dict[str, Any]]
    marked: int


class RemoveOut(BaseModel):
    removed: int


@router.get("", response_model=DemoStatus)
def status(_: User = Depends(require_viewer), session: Session = DB) -> DemoStatus:
    return DemoStatus(has_demo=demo.has_demo(session))


@router.post("/load", response_model=LoadOut)
def load(
    body: LoadIn, request: Request, actor: User = Depends(require_editor), session: Session = DB
) -> LoadOut:
    get_or_404(session, Term, body.term_id, "term")
    cfg = request.app.state.config
    session.commit()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")
    out = demo.load_demo(session, body.term_id, body.scale, actor.id)
    audit.record(session, actor, "demo_load", "demo", None, f"{body.scale} demo data")
    return LoadOut(**out)


@router.delete("/{term_id}", response_model=RemoveOut)
def remove(
    term_id: int, request: Request, actor: User = Depends(require_editor), session: Session = DB
) -> RemoveOut:
    cfg = request.app.state.config
    session.commit()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")
    n = demo.remove_demo(session, term_id)
    audit.record(session, actor, "demo_remove", "demo", None, f"{n} demo records removed")
    return RemoveOut(removed=n)
