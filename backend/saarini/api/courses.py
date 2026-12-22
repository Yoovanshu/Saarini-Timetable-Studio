"""Course catalogue: list, create, edit, bulk edit, deactivate, delete (one or many), check duplicates, merge.

Depends on: db.models.Course, domain.names, services.merge, api.crud, api.deps, services.audit.
A course code is unique when given; names are checked for likely duplicates.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import duplicate, not_found
from saarini.api.schemas import ORM, Ok
from saarini.api.teachers import MatchOut, MergeIn, MergeOut
from saarini.db.models import Course, Offering, User
from saarini.domain.names import find_similar
from saarini.services import audit, merge

router = APIRouter(prefix="/courses", tags=["courses"])


class CourseOut(ORM):
    id: int
    rev: int
    code: str | None
    name: str
    short_name: str
    type: str
    credits: float | None
    default_lecture_periods: int | None
    default_tutorial_periods: int | None
    default_practical_periods: int | None
    default_block_pattern: str
    required_features: list[str]
    colour: int | None
    is_active: bool
    notes: str
    programme_hints: list[dict[str, Any]]
    is_demo: bool


class CourseIn(BaseModel):
    code: str | None = Field(default=None, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    short_name: str = Field(default="", max_length=60)
    type: str = Field(default="", max_length=64)
    credits: float | None = Field(default=None, ge=0, le=40)
    default_lecture_periods: int | None = Field(default=None, ge=0, le=20)
    default_tutorial_periods: int | None = Field(default=None, ge=0, le=20)
    default_practical_periods: int | None = Field(default=None, ge=0, le=20)
    default_block_pattern: str = Field(default="auto", max_length=32)
    required_features: list[str] = Field(default_factory=list)
    colour: int | None = Field(default=None, ge=1, le=12)
    is_active: bool = True
    notes: str = ""
    programme_hints: list[dict[str, Any]] = Field(default_factory=list)


class CourseUpdate(BaseModel):
    rev: int
    code: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    short_name: str | None = Field(default=None, max_length=60)
    type: str | None = Field(default=None, max_length=64)
    credits: float | None = Field(default=None, ge=0, le=40)
    default_lecture_periods: int | None = Field(default=None, ge=0, le=20)
    default_tutorial_periods: int | None = Field(default=None, ge=0, le=20)
    default_practical_periods: int | None = Field(default=None, ge=0, le=20)
    default_block_pattern: str | None = Field(default=None, max_length=32)
    required_features: list[str] | None = None
    colour: int | None = Field(default=None, ge=1, le=12)
    is_active: bool | None = None
    notes: str | None = None
    programme_hints: list[dict[str, Any]] | None = None


class BulkPatch(BaseModel):
    type: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1)
    patch: BulkPatch


class BulkDeleteIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=2000)


class BulkDeleteOut(BaseModel):
    deleted: int
    in_use: list[str]  # names of courses kept because a term still offers them


class CourseCheck(BaseModel):
    name: str = Field(default="", max_length=200)
    code: str | None = None
    exclude_id: int | None = None


def normalise_code(code: str | None) -> str | None:
    c = " ".join((code or "").split()).upper()
    return c or None


def unique_code(session: Session, code: str | None, exclude: int | None = None) -> None:
    if not code:
        return
    q = select(Course.id).where(func.upper(Course.code) == code.upper())
    if exclude:
        q = q.where(Course.id != exclude)
    if session.scalar(q):
        raise duplicate("code", f"Another course already uses the code {code}.")


def create_course(session: Session, data: dict, actor: User) -> Course:
    data["code"] = normalise_code(data.get("code"))
    data["name"] = " ".join(data["name"].split())
    unique_code(session, data["code"])
    row = Course(**data, updated_by=actor.id)
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "course", row.id, f"{row.code or ''} {row.name}".strip())
    return row


@router.get("", response_model=list[CourseOut])
def list_courses(_: User = Depends(require_viewer), session: Session = DB) -> list[Course]:
    return list(session.scalars(select(Course).order_by(Course.code, Course.name)))


@router.post("", response_model=CourseOut, status_code=201)
def create(body: CourseIn, actor: User = Depends(require_editor), session: Session = DB) -> Course:
    return create_course(session, body.model_dump(), actor)


@router.post("/check-duplicates", response_model=list[MatchOut])
def check_duplicates(
    body: CourseCheck, _: User = Depends(require_viewer), session: Session = DB
) -> list[MatchOut]:
    rows = [
        r
        for r in session.execute(select(Course.id, Course.code, Course.name)).all()
        if r[0] != body.exclude_id
    ]
    out: list[MatchOut] = []
    code = normalise_code(body.code)
    if code:
        out += [
            MatchOut(id=i, label=f"{c} {n}", score=100.0)
            for i, c, n in rows
            if c and c.upper() == code
        ]
    if body.name.strip():
        seen = {m.id for m in out}
        for m in find_similar(body.name, [(i, n) for i, _, n in rows], person=False, threshold=88):
            if m.id not in seen:
                out.append(MatchOut(**m.__dict__))
    return out[:5]


@router.post("/merge", response_model=MergeOut)
def merge_courses(
    body: MergeIn, actor: User = Depends(require_editor), session: Session = DB
) -> MergeOut:
    keep = get_or_404(session, Course, body.keep_id, "course")
    try:
        n = merge.merge(session, "course", body.keep_id, body.merge_ids)
    except LookupError as exc:
        raise not_found("course") from exc
    audit.record(session, actor, "merge", "course", keep.id, f"{n} merged into {keep.name}")
    return MergeOut(merged=n)


@router.post("/bulk", response_model=list[CourseOut])
def bulk_update(
    body: BulkIn, actor: User = Depends(require_editor), session: Session = DB
) -> list[Course]:
    patch = body.patch.model_dump(exclude_none=True)
    rows = list(session.scalars(select(Course).where(Course.id.in_(body.ids))))
    for row in rows:
        apply_changes(row, patch, actor.id)
    session.flush()
    audit.record(session, actor, "bulk_update", "course", None, f"{len(rows)} courses", patch)
    return rows


@router.post("/bulk-delete", response_model=BulkDeleteOut)
def bulk_delete(
    body: BulkDeleteIn, actor: User = Depends(require_editor), session: Session = DB
) -> BulkDeleteOut:
    """Delete many courses at once. A course that some term still offers is kept (and named in
    the answer), because deleting it would break that term's timetable; switch it off instead."""
    rows = list(session.scalars(select(Course).where(Course.id.in_(set(body.ids)))))
    used = set(
        session.scalars(
            select(Offering.course_id).where(Offering.course_id.in_([r.id for r in rows]))
        )
    )
    deleted = 0
    in_use: list[str] = []
    for row in rows:
        if row.id in used:
            in_use.append(row.name)
            continue
        session.delete(row)
        deleted += 1
    session.flush()
    audit.record(
        session, actor, "bulk_delete", "course", None, f"{deleted} courses", {"kept": len(in_use)}
    )
    return BulkDeleteOut(deleted=deleted, in_use=in_use)


@router.patch("/{course_id}", response_model=CourseOut)
def update(
    course_id: int, body: CourseUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> Course:
    row = get_or_404(session, Course, course_id, "course")
    check_rev(row, body.rev)
    data = body.model_dump(exclude_unset=True)
    if "code" in data:
        data["code"] = normalise_code(data["code"])
        unique_code(session, data["code"], row.id)
    if data.get("name"):
        data["name"] = " ".join(data["name"].split())
    diff = apply_changes(row, data, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "course", row.id, row.name, diff)
    return row


@router.delete("/{course_id}", response_model=Ok)
def delete(course_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    row = get_or_404(session, Course, course_id, "course")
    audit.record(session, actor, "delete", "course", row.id, row.name)
    session.delete(row)
    return Ok()
