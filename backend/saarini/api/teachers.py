"""Teachers: list, create (auto display and short names, priority from designation), edit,
deactivate, delete, check for likely duplicates, merge duplicates.

Depends on: db.models.Teacher, domain.names, services.lookups, services.merge, api.crud,
api.deps, services.audit.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import bad_request, not_found
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Teacher, User
from saarini.domain.names import display_name, find_similar, short_teacher_name
from saarini.services import audit, merge
from saarini.services.availability import delete_availability
from saarini.services.lookups import designation_priorities

router = APIRouter(prefix="/teachers", tags=["teachers"])
Priority = Literal["top", "highest", "high", "normal", "low"]
Strength = Literal["must", "low", "medium", "high", "very_high"]
Affiliation = Literal["department", "guest", "other"]


class TeacherOut(ORM):
    id: int
    rev: int
    title: str
    full_name: str
    display_name: str
    short_name: str
    designation: str
    affiliation: str
    email: str
    phone: str
    priority: str
    important: bool = False
    can_use_reserved_halls: bool = False
    max_periods_week: int | None
    max_periods_week_strength: str
    max_periods_day: int | None
    max_periods_day_strength: str
    max_consecutive: int | None
    max_consecutive_strength: str
    max_days_week: int | None
    max_days_week_strength: str
    is_active: bool
    notes: str
    is_demo: bool


class TeacherIn(BaseModel):
    title: str = Field(default="", max_length=32)
    full_name: str = Field(min_length=1, max_length=160)
    display_name: str = Field(default="", max_length=160)
    short_name: str = Field(default="", max_length=32)
    designation: str = Field(default="", max_length=64)
    affiliation: Affiliation = "department"
    email: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    priority: Priority | None = None
    important: bool = False
    can_use_reserved_halls: bool = False
    max_periods_week: int | None = Field(default=None, ge=0, le=60)
    max_periods_week_strength: Strength = "high"
    max_periods_day: int | None = Field(default=None, ge=0, le=16)
    max_periods_day_strength: Strength = "high"
    max_consecutive: int | None = Field(default=None, ge=0, le=16)
    max_consecutive_strength: Strength = "high"
    max_days_week: int | None = Field(default=None, ge=0, le=6)
    max_days_week_strength: Strength = "high"
    is_active: bool = True
    notes: str = ""


class TeacherUpdate(BaseModel):
    rev: int
    title: str | None = Field(default=None, max_length=32)
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    display_name: str | None = Field(default=None, max_length=160)
    short_name: str | None = Field(default=None, max_length=32)
    designation: str | None = Field(default=None, max_length=64)
    affiliation: Affiliation | None = None
    email: str | None = Field(default=None, max_length=160)
    phone: str | None = Field(default=None, max_length=40)
    priority: Priority | None = None
    important: bool | None = None
    can_use_reserved_halls: bool | None = None
    max_periods_week: int | None = Field(default=None, ge=0, le=60)
    max_periods_week_strength: Strength | None = None
    max_periods_day: int | None = Field(default=None, ge=0, le=16)
    max_periods_day_strength: Strength | None = None
    max_consecutive: int | None = Field(default=None, ge=0, le=16)
    max_consecutive_strength: Strength | None = None
    max_days_week: int | None = Field(default=None, ge=0, le=6)
    max_days_week_strength: Strength | None = None
    is_active: bool | None = None
    notes: str | None = None


class DuplicateCheck(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    exclude_id: int | None = None


class MatchOut(BaseModel):
    id: int
    label: str
    score: float


class MergeIn(BaseModel):
    keep_id: int
    merge_ids: list[int] = Field(min_length=1)


class MergeOut(BaseModel):
    merged: int


def fill_teacher_defaults(session: Session, data: dict) -> dict:
    """Display name, short name and priority (from the designation) when not given."""
    data["full_name"] = " ".join(str(data["full_name"]).split())
    if not data.get("display_name"):
        data["display_name"] = display_name(data.get("title", ""), data["full_name"])
    if not data.get("short_name"):
        data["short_name"] = short_teacher_name(data.get("title", ""), data["full_name"])
    if not data.get("priority"):
        data["priority"] = designation_priorities(session).get(
            data.get("designation", ""), "normal"
        )
    return data


def create_teacher(session: Session, data: dict, actor: User) -> Teacher:
    row = Teacher(**fill_teacher_defaults(session, data), updated_by=actor.id)
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "teacher", row.id, row.full_name)
    return row


@router.get("", response_model=list[TeacherOut])
def list_teachers(_: User = Depends(require_viewer), session: Session = DB) -> list[Teacher]:
    return list(session.scalars(select(Teacher).order_by(Teacher.full_name)))


@router.post("", response_model=TeacherOut, status_code=201)
def create(
    body: TeacherIn, actor: User = Depends(require_editor), session: Session = DB
) -> Teacher:
    return create_teacher(session, body.model_dump(), actor)


@router.post("/check-duplicates", response_model=list[MatchOut])
def check_duplicates(
    body: DuplicateCheck, _: User = Depends(require_viewer), session: Session = DB
) -> list[MatchOut]:
    rows = session.execute(select(Teacher.id, Teacher.full_name)).all()
    candidates = [(i, n) for i, n in rows if i != body.exclude_id]
    return [MatchOut(**m.__dict__) for m in find_similar(body.name, candidates, person=True)]


@router.post("/merge", response_model=MergeOut)
def merge_teachers(
    body: MergeIn, actor: User = Depends(require_editor), session: Session = DB
) -> MergeOut:
    keep = get_or_404(session, Teacher, body.keep_id, "teacher")
    names = [
        t.full_name for t in session.scalars(select(Teacher).where(Teacher.id.in_(body.merge_ids)))
    ]
    try:
        n = merge.merge(session, "teacher", body.keep_id, body.merge_ids)
    except LookupError as exc:
        raise not_found("teacher") from exc
    audit.record(
        session, actor, "merge", "teacher", keep.id, f"{', '.join(names)} into {keep.full_name}"
    )
    return MergeOut(merged=n)


@router.patch("/{teacher_id}", response_model=TeacherOut)
def update(
    teacher_id: int,
    body: TeacherUpdate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> Teacher:
    row = get_or_404(session, Teacher, teacher_id, "teacher")
    check_rev(row, body.rev)
    data = body.model_dump(exclude_unset=True)
    if data.get("full_name"):
        data["full_name"] = " ".join(data["full_name"].split())
    if data.get("display_name") == "":
        data["display_name"] = display_name(
            data.get("title", row.title), data.get("full_name", row.full_name)
        )
    if data.get("short_name") == "":
        data["short_name"] = short_teacher_name(
            data.get("title", row.title), data.get("full_name", row.full_name)
        )
    if "priority" in data and data["priority"] is None:
        raise bad_request("Choose a priority.")
    diff = apply_changes(row, data, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "teacher", row.id, row.full_name, diff)
    return row


@router.delete("/{teacher_id}", response_model=Ok)
def delete(teacher_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    row = get_or_404(session, Teacher, teacher_id, "teacher")
    delete_availability(session, "teacher", row.id)
    audit.record(session, actor, "delete", "teacher", row.id, row.full_name)
    session.delete(row)
    return Ok()
