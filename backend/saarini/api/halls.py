"""Halls: list, create, bulk create (first-run wizard), edit, deactivate, delete.

Depends on: db.models (Hall, Building), domain.sizes, services.lookups, api.buildings,
api.crud, api.deps, services.audit. The size class is automatic from capacity unless overridden.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.api.buildings import find_or_create_building
from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import duplicate
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Hall, User
from saarini.domain.sizes import SizeClass, rank_of, size_class_for
from saarini.services import audit
from saarini.services.availability import delete_availability
from saarini.services.lookups import size_classes

router = APIRouter(prefix="/halls", tags=["halls"])


class HallOut(ORM):
    id: int
    rev: int
    name: str
    code: str
    building_id: int | None
    capacity: int
    size_class: str | None
    size_class_effective: str | None = None
    size_rank: int = 0
    features: list[str]
    is_active: bool
    sort_order: int
    colour: int | None
    notes: str
    keep_free: bool = False
    reserved_for_tutorials: bool = False


class HallIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    building_id: int | None = None
    building_name: str | None = Field(default=None, max_length=120)
    capacity: int = Field(ge=1, le=5000)
    size_class: str | None = None
    features: list[str] = Field(default_factory=list)
    is_active: bool = True
    sort_order: int | None = None
    colour: int | None = Field(default=None, ge=1, le=12)
    notes: str = ""
    keep_free: bool = False
    reserved_for_tutorials: bool = False


class HallUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=32)
    building_id: int | None = None
    capacity: int | None = Field(default=None, ge=1, le=5000)
    size_class: str | None = None
    features: list[str] | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    colour: int | None = Field(default=None, ge=1, le=12)
    notes: str | None = None
    keep_free: bool | None = None
    reserved_for_tutorials: bool | None = None


class HallBulk(BaseModel):
    halls: list[HallIn] = Field(min_length=1, max_length=200)


def hall_out(row: Hall, classes: list[SizeClass]) -> HallOut:
    out = HallOut.model_validate(row)
    key = row.size_class or (c.key if (c := size_class_for(row.capacity, classes)) else None)
    out.size_class_effective = key
    out.size_rank = rank_of(key, classes)
    return out


def _unique(session: Session, name: str, exclude: int | None = None) -> None:
    q = select(Hall.id).where(func.lower(Hall.name) == name.strip().lower())
    if exclude:
        q = q.where(Hall.id != exclude)
    if session.scalar(q):
        raise duplicate("name", f"A hall called '{name.strip()}' already exists.")


def _create(session: Session, body: HallIn, actor: User) -> Hall:
    _unique(session, body.name)
    data = body.model_dump(exclude={"building_name"})
    if body.building_name and not body.building_id:
        data["building_id"] = find_or_create_building(session, body.building_name, actor).id
    if data["sort_order"] is None:
        data["sort_order"] = (session.scalar(select(func.max(Hall.sort_order))) or 0) + 1
    row = Hall(**data, updated_by=actor.id)
    row.name = row.name.strip()
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "hall", row.id, row.name)
    return row


@router.get("", response_model=list[HallOut])
def list_halls(_: User = Depends(require_viewer), session: Session = DB) -> list[HallOut]:
    classes = size_classes(session)
    rows = session.scalars(select(Hall).order_by(Hall.sort_order, Hall.name))
    return [hall_out(r, classes) for r in rows]


@router.post("", response_model=HallOut, status_code=201)
def create_hall(
    body: HallIn, actor: User = Depends(require_editor), session: Session = DB
) -> HallOut:
    return hall_out(_create(session, body, actor), size_classes(session))


@router.post("/bulk", response_model=list[HallOut], status_code=201)
def create_halls(
    body: HallBulk, actor: User = Depends(require_editor), session: Session = DB
) -> list[HallOut]:
    classes = size_classes(session)
    return [hall_out(_create(session, h, actor), classes) for h in body.halls]


@router.patch("/{hall_id}", response_model=HallOut)
def update_hall(
    hall_id: int, body: HallUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> HallOut:
    row = get_or_404(session, Hall, hall_id, "hall")
    check_rev(row, body.rev)
    if body.name:
        _unique(session, body.name, row.id)
    diff = apply_changes(row, body.model_dump(exclude_unset=True), actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "hall", row.id, row.name, diff)
    return hall_out(row, size_classes(session))


@router.delete("/{hall_id}", response_model=Ok)
def delete_hall(hall_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    row = get_or_404(session, Hall, hall_id, "hall")
    delete_availability(session, "hall", row.id)
    audit.record(session, actor, "delete", "hall", row.id, row.name)
    session.delete(row)
    return Ok()
