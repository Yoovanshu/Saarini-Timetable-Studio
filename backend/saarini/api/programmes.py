"""Programmes (e.g. MBA (Business Analytics)): list, create (auto colour), edit, delete.

Depends on: db.models.Programme, api.crud, api.deps, services.audit.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import duplicate
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Programme, User
from saarini.services import audit

router = APIRouter(prefix="/programmes", tags=["programmes"])
Level = Literal["pg", "phd", "ug", "other"]


class ProgrammeOut(ORM):
    id: int
    rev: int
    name: str
    code: str
    level: str
    duration_semesters: int
    colour: int | None
    default_time_window: dict[str, Any] | None
    is_active: bool
    sort_order: int
    notes: str
    is_demo: bool
    rank_courses: bool = False


class ProgrammeIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    code: str = Field(min_length=1, max_length=32)
    level: Level = "pg"
    duration_semesters: int = Field(default=4, ge=1, le=12)
    colour: int | None = Field(default=None, ge=1, le=12)
    default_time_window: dict[str, Any] | None = None
    is_active: bool = True
    sort_order: int | None = None
    notes: str = ""
    rank_courses: bool = False


class ProgrammeUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=160)
    code: str | None = Field(default=None, min_length=1, max_length=32)
    level: Level | None = None
    duration_semesters: int | None = Field(default=None, ge=1, le=12)
    colour: int | None = Field(default=None, ge=1, le=12)
    default_time_window: dict[str, Any] | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    notes: str | None = None
    rank_courses: bool | None = None


def next_colour(session: Session) -> int:
    used = [c for c in session.scalars(select(Programme.colour)) if c]
    for c in range(1, 13):
        if c not in used:
            return c
    return len(used) % 12 + 1


def unique_code(session: Session, code: str, exclude: int | None = None) -> None:
    q = select(Programme.id).where(func.upper(Programme.code) == code.upper())
    if exclude:
        q = q.where(Programme.id != exclude)
    if session.scalar(q):
        raise duplicate("code", f"Another programme already uses the code {code}.")


def create_programme(session: Session, data: dict, actor: User) -> Programme:
    data["code"] = data["code"].strip()
    unique_code(session, data["code"])
    if not data.get("colour"):
        data["colour"] = next_colour(session)
    if data.get("sort_order") is None:
        data["sort_order"] = (session.scalar(select(func.max(Programme.sort_order))) or 0) + 1
    row = Programme(**data, updated_by=actor.id)
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "programme", row.id, row.name)
    return row


@router.get("", response_model=list[ProgrammeOut])
def list_programmes(_: User = Depends(require_viewer), session: Session = DB) -> list[Programme]:
    return list(session.scalars(select(Programme).order_by(Programme.sort_order, Programme.name)))


@router.post("", response_model=ProgrammeOut, status_code=201)
def create(
    body: ProgrammeIn, actor: User = Depends(require_editor), session: Session = DB
) -> Programme:
    return create_programme(session, body.model_dump(), actor)


@router.patch("/{programme_id}", response_model=ProgrammeOut)
def update(
    programme_id: int,
    body: ProgrammeUpdate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> Programme:
    row = get_or_404(session, Programme, programme_id, "programme")
    check_rev(row, body.rev)
    data = body.model_dump(exclude_unset=True)
    if data.get("code"):
        data["code"] = data["code"].strip()
        unique_code(session, data["code"], row.id)
    diff = apply_changes(row, data, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "programme", row.id, row.name, diff)
    return row


@router.delete("/{programme_id}", response_model=Ok)
def delete(programme_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    row = get_or_404(session, Programme, programme_id, "programme")
    audit.record(session, actor, "delete", "programme", row.id, row.name)
    session.delete(row)
    return Ok()
