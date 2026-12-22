"""Timetable versions (create, duplicate, rename, delete) and their placements.

Depends on: db.models (Version, Placement, Session, Hall, Term, TimeTemplate), api.{crud,deps,
errors}, services.audit. Placements are changed in batches that apply all-or-nothing; this layer
checks optimistic concurrency (`expect_rev`) and structure (real session, real hall, a teaching day, fits the day). Clash and warning
checks belong to the validator (spec 10.6), which is a separate module.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_admin, require_editor, require_viewer
from saarini.api.errors import AppError, bad_request, conflict
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Hall, Placement, Term, TimeTemplate, User, Version
from saarini.db.models import Session as SessionRow
from saarini.domain.timegrid import build_periods
from saarini.messages import msg
from saarini.services import audit, versioning

router = APIRouter(tags=["versions"])
Source = Literal["solver", "manual", "import", "clone"]


class VersionOut(ORM):
    id: int
    rev: int
    term_id: int
    name: str
    status: str
    based_on: int | None
    notes: str
    published_at: datetime | None = None
    placed: int = 0
    sessions: int = 0
    locked: int = 0


class VersionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = ""


class VersionUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    notes: str | None = None


class DuplicateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)


class PlacementOut(ORM):
    id: int
    rev: int
    session_id: int
    day: int
    start_period: int
    hall_id: int | None
    is_locked: bool
    source: str
    note: str


class PlacementOp(BaseModel):
    """One change. Give day and start_period to place or move; unplace removes the placement;
    is_locked and note can change on their own."""

    session_id: int
    day: int | None = None
    start_period: int | None = Field(default=None, ge=1)
    hall_id: int | None = None
    set_hall: bool = False  # true to apply hall_id (including None) without moving
    unplace: bool = False
    is_locked: bool | None = None
    note: str | None = Field(default=None, max_length=240)
    source: Source = "manual"
    expect_rev: int | None = None  # the placement's rev as the client saw it; 0 = not placed


class PlacementBatch(BaseModel):
    ops: list[PlacementOp] = Field(min_length=1, max_length=500)


def _term_limits(session: Session, term: Term) -> tuple[set[int], int]:
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term.id))
    periods = build_periods(tmpl.periods) if tmpl else []
    return set(term.teaching_days), max((p.index for p in periods), default=0)


def _version_out(session: Session, v: Version) -> VersionOut:
    out = VersionOut.model_validate(v)
    out.sessions = (
        session.scalar(select(func.count(SessionRow.id)).where(SessionRow.term_id == v.term_id))
        or 0
    )
    out.placed = (
        session.scalar(select(func.count(Placement.id)).where(Placement.version_id == v.id)) or 0
    )
    out.locked = (
        session.scalar(
            select(func.count(Placement.id)).where(
                Placement.version_id == v.id, Placement.is_locked.is_(True)
            )
        )
        or 0
    )
    return out


def _unique_name(session: Session, term_id: int, name: str, ignore: int | None = None) -> None:
    q = select(Version.id).where(
        Version.term_id == term_id, func.lower(Version.name) == name.lower()
    )
    if ignore is not None:
        q = q.where(Version.id != ignore)
    if session.scalar(q):
        raise AppError(409, "duplicate", msg("version_name_taken", name=name), {"name": name})


def _editable(v: Version) -> None:
    if v.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))


@router.get("/terms/{term_id}/versions", response_model=list[VersionOut])
def list_versions(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[VersionOut]:
    get_or_404(session, Term, term_id, "term")
    rows = session.scalars(
        select(Version).where(Version.term_id == term_id).order_by(Version.created_at, Version.id)
    ).all()
    return [_version_out(session, v) for v in rows]


@router.post("/terms/{term_id}/versions", response_model=VersionOut, status_code=201)
def create_version(
    term_id: int,
    body: VersionCreate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> VersionOut:
    get_or_404(session, Term, term_id, "term")
    name = body.name.strip()
    _unique_name(session, term_id, name)
    v = Version(term_id=term_id, name=name, notes=body.notes, created_by=actor.id)
    session.add(v)
    session.flush()
    audit.record(session, actor, "create", "version", v.id, f"Created timetable {name}")
    return _version_out(session, v)


class PublishOut(BaseModel):
    version: VersionOut
    archived: str | None = None  # name of the version this replaced


@router.post("/versions/{version_id}/publish", response_model=PublishOut)
def publish_version(
    version_id: int, actor: User = Depends(require_admin), session: Session = DB
) -> PublishOut:
    v = get_or_404(session, Version, version_id, "timetable")
    old = versioning.publish(session, v, actor)
    return PublishOut(version=_version_out(session, v), archived=old.name if old else None)


@router.get("/versions/{version_id}", response_model=VersionOut)
def get_version(
    version_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> VersionOut:
    return _version_out(session, get_or_404(session, Version, version_id, "timetable"))


@router.patch("/versions/{version_id}", response_model=VersionOut)
def update_version(
    version_id: int,
    body: VersionUpdate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> VersionOut:
    v = get_or_404(session, Version, version_id, "timetable")
    check_rev(v, body.rev)
    data = body.model_dump(exclude={"rev"}, exclude_none=True)
    if "name" in data:
        data["name"] = data["name"].strip()
        _unique_name(session, v.term_id, data["name"], ignore=v.id)
    diff = apply_changes(v, data, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "version", v.id, f"Edited timetable {v.name}", diff)
    return _version_out(session, v)


@router.post("/versions/{version_id}/duplicate", response_model=VersionOut, status_code=201)
def duplicate_version(
    version_id: int,
    body: DuplicateIn,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> VersionOut:
    src = get_or_404(session, Version, version_id, "timetable")
    name = (body.name or f"{src.name} (copy)").strip()
    _unique_name(session, src.term_id, name)
    new = Version(
        term_id=src.term_id,
        name=name,
        based_on=src.id,
        notes=src.notes,
        created_by=actor.id,
    )
    session.add(new)
    session.flush()
    for p in session.scalars(select(Placement).where(Placement.version_id == src.id)):
        session.add(
            Placement(
                version_id=new.id,
                session_id=p.session_id,
                day=p.day,
                start_period=p.start_period,
                hall_id=p.hall_id,
                is_locked=p.is_locked,
                source="clone",
                note=p.note,
                updated_by=actor.id,
            )
        )
    session.flush()
    audit.record(session, actor, "create", "version", new.id, f"Duplicated {src.name} as {name}")
    return _version_out(session, new)


@router.delete("/versions/{version_id}", response_model=Ok)
def delete_version(
    version_id: int, actor: User = Depends(require_editor), session: Session = DB
) -> Ok:
    v = get_or_404(session, Version, version_id, "timetable")
    if v.status == "published":
        raise AppError(409, "read_only", msg("version_delete_published"))
    audit.record(session, actor, "delete", "version", v.id, f"Deleted timetable {v.name}")
    session.delete(v)
    return Ok()


@router.get("/versions/{version_id}/placements", response_model=list[PlacementOut])
def list_placements(
    version_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[Placement]:
    get_or_404(session, Version, version_id, "timetable")
    return list(
        session.scalars(
            select(Placement).where(Placement.version_id == version_id).order_by(Placement.id)
        )
    )


@router.patch("/versions/{version_id}/placements", response_model=list[PlacementOut])
def change_placements(
    version_id: int,
    body: PlacementBatch,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> list[Placement]:
    """Apply a batch of moves, locks and removals. Any bad op rejects the whole batch."""
    v = get_or_404(session, Version, version_id, "timetable")
    _editable(v)
    term = get_or_404(session, Term, v.term_id, "term")
    days, last_period = _term_limits(session, term)
    existing = {
        p.session_id: p
        for p in session.scalars(select(Placement).where(Placement.version_id == v.id))
    }
    sessions = {
        s.id: s
        for s in session.scalars(
            select(SessionRow).where(
                SessionRow.id.in_({o.session_id for o in body.ops}), SessionRow.term_id == v.term_id
            )
        )
    }
    hall_ids = {o.hall_id for o in body.ops if o.hall_id is not None}
    known_halls = (
        set(session.scalars(select(Hall.id).where(Hall.id.in_(hall_ids)))) if hall_ids else set()
    )
    seen_rev = {sid: p.rev for sid, p in existing.items()}
    checked: set[int] = set()
    touched: dict[int, Placement] = {}
    for i, op in enumerate(body.ops):
        if op.expect_rev is not None and op.session_id not in checked:
            checked.add(op.session_id)
            if seen_rev.get(op.session_id, 0) != op.expect_rev:
                raise conflict()
        where = {"ops": f"Change {i + 1}"}
        s = sessions.get(op.session_id)
        if s is None:
            raise bad_request(msg("placement_session"), where)
        cur = touched.get(op.session_id) or existing.get(op.session_id)
        if op.hall_id is not None and op.hall_id not in known_halls:
            raise bad_request(msg("placement_hall"), where)
        if op.unplace:
            if cur is not None:
                if cur.is_locked and op.is_locked is not False:
                    raise bad_request(msg("placement_locked"), where)
                session.delete(cur)
                existing.pop(op.session_id, None)
                touched.pop(op.session_id, None)
            continue
        moving = op.day is not None or op.start_period is not None
        if moving:
            if op.day is None or op.start_period is None:
                raise bad_request(msg("placement_period"), where)
            if op.day not in days:
                raise bad_request(msg("placement_day"), where)
            if op.start_period + s.duration_periods - 1 > last_period:
                raise bad_request(msg("placement_period"), where)
            if cur is not None and cur.is_locked and op.is_locked is not False:
                raise bad_request(msg("placement_locked"), where)
        if cur is None:
            if not moving:
                raise bad_request(msg("placement_session"), where)
            cur = Placement(
                version_id=v.id,
                session_id=s.id,
                day=0,
                start_period=1,
                hall_id=None,
                is_locked=False,
            )
            session.add(cur)
        if moving:
            cur.day = op.day  # type: ignore[assignment]
            cur.start_period = op.start_period  # type: ignore[assignment]
            cur.hall_id = op.hall_id
            cur.source = op.source
        elif op.set_hall or op.hall_id is not None:
            cur.hall_id = op.hall_id
        if op.is_locked is not None:
            cur.is_locked = op.is_locked
        if op.note is not None:
            cur.note = op.note
        cur.updated_by = actor.id
        touched[op.session_id] = cur
        existing[op.session_id] = cur
    session.flush()
    return list(
        session.scalars(
            select(Placement).where(Placement.version_id == v.id).order_by(Placement.id)
        )
    )
