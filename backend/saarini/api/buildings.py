"""Buildings: list, create, edit, delete (halls in a deleted building keep no building).

Depends on: db.models.Building, api.crud, api.deps, services.audit.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import duplicate
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Building, User
from saarini.services import audit

router = APIRouter(prefix="/buildings", tags=["buildings"])


class BuildingOut(ORM):
    id: int
    rev: int
    name: str
    code: str
    sort_order: int
    notes: str


class BuildingIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    sort_order: int | None = None
    notes: str = ""


class BuildingUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=32)
    sort_order: int | None = None
    notes: str | None = None


def find_or_create_building(session: Session, name: str, actor: User) -> Building:
    name = name.strip()
    row = session.scalar(select(Building).where(func.lower(Building.name) == name.lower()))
    if row:
        return row
    order = (session.scalar(select(func.max(Building.sort_order))) or 0) + 1
    row = Building(name=name, sort_order=order, updated_by=actor.id)
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "building", row.id, row.name)
    return row


def _unique(session: Session, name: str, exclude: int | None = None) -> None:
    q = select(Building.id).where(func.lower(Building.name) == name.strip().lower())
    if exclude:
        q = q.where(Building.id != exclude)
    if session.scalar(q):
        raise duplicate("name", "A building with this name already exists.")


@router.get("", response_model=list[BuildingOut])
def list_buildings(_: User = Depends(require_viewer), session: Session = DB) -> list[Building]:
    return list(session.scalars(select(Building).order_by(Building.sort_order, Building.name)))


@router.post("", response_model=BuildingOut, status_code=201)
def create_building(
    body: BuildingIn, actor: User = Depends(require_editor), session: Session = DB
) -> Building:
    _unique(session, body.name)
    data = body.model_dump()
    if data["sort_order"] is None:
        data["sort_order"] = (session.scalar(select(func.max(Building.sort_order))) or 0) + 1
    row = Building(**data, updated_by=actor.id)
    row.name = row.name.strip()
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "building", row.id, row.name)
    return row


@router.patch("/{building_id}", response_model=BuildingOut)
def update_building(
    building_id: int,
    body: BuildingUpdate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> Building:
    row = get_or_404(session, Building, building_id, "building")
    check_rev(row, body.rev)
    if body.name:
        _unique(session, body.name, row.id)
    diff = apply_changes(row, body.model_dump(exclude_unset=True), actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "building", row.id, row.name, diff)
    return row


@router.delete("/{building_id}", response_model=Ok)
def delete_building(
    building_id: int, actor: User = Depends(require_editor), session: Session = DB
) -> Ok:
    row = get_or_404(session, Building, building_id, "building")
    audit.record(session, actor, "delete", "building", row.id, row.name)
    session.delete(row)
    return Ok()
