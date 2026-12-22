"""Who teaches what: offerings with nested components and batches, saved as one structure.
Also the term's generated sessions and class load summaries.

Depends on: db.models, domain.{students,sessions,audience_text,availability}, services.
{term_compile,session_sync,audit}, api.{crud,deps,errors}.
Ids of existing components, batches and sessions are kept on update, so placements survive.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saarini.api.crud import check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import bad_request
from saarini.api.schemas import ORM, Ok
from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Course,
    Offering,
    Teacher,
    Term,
    TimeTemplate,
    User,
)
from saarini.db.models import Session as SessionRow
from saarini.domain.audience_text import audience_cohorts, audience_label
from saarini.domain.sessions import parse_pattern
from saarini.domain.students import TooManyUnits, UnitIndex, evaluate
from saarini.services import audit, tutorial_sync
from saarini.services.session_sync import (
    DOC_ONLY_KINDS,
    audience_count,
    delete_offering_sessions,
    sync_offering,
)
from saarini.services.term_compile import unit_index

router = APIRouter(tags=["offerings"])
Kind = Literal["lecture", "tutorial", "practical", "other"]
Mode = Literal["co_teach", "split"]


class AutoGroupIn(BaseModel):
    """How a component's groups are made automatically (stored as JSON on the component)."""

    mode: Literal["max_size", "parts"] = "max_size"
    max_size: int | None = Field(default=None, ge=1, le=500)  # None = the term's tutorial_max
    parts: int | None = Field(default=None, ge=1, le=12)  # groups per lecture class
    scope: Literal["cohort", "lecture_batch"] = "cohort"
    mix_cohorts: bool | None = None  # None: classes that share lectures share groups
    periods: int = Field(default=1, ge=1, le=6)
    block_pattern: str = Field(default="auto", max_length=32)
    cabin: bool = True
    teacher_source: Literal["pool", "lecture"] = "pool"
    teacher_pool: dict[str, list[int]] = Field(default_factory=dict)  # class id -> teacher ids


class Pin(BaseModel):
    day: int = Field(ge=0, le=5)
    start_period: int = Field(ge=1, le=16)
    hall_id: int | None = None


class BatchIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=60)
    audience: dict[str, Any] | None = None
    headcount_override: int | None = Field(default=None, ge=0, le=5000)
    periods_per_week: int = Field(ge=1, le=20)
    block_pattern: str = Field(default="auto", max_length=32)
    teacher_ids: list[int] = Field(default_factory=list)
    teaching_mode: Mode = "co_teach"
    preferred_halls: list[int] = Field(default_factory=list)
    hall_lock: int | None = None
    required_features: list[str] = Field(default_factory=list)
    pins: list[Pin] = Field(default_factory=list)
    is_auto: bool = False
    chain_group: str = Field(default="", max_length=60)


class ComponentIn(BaseModel):
    id: int | None = None
    kind: Kind
    label: str = Field(default="", max_length=60)
    chain_batches: bool = False
    needs_hall: bool = True
    required_features: list[str] = Field(default_factory=list)
    preferred_halls: list[int] = Field(default_factory=list)
    auto_group: AutoGroupIn | None = None
    batches: list[BatchIn] = Field(default_factory=list)


class OfferingIn(BaseModel):
    course_id: int
    audience: dict[str, Any]
    label_override: str = Field(default="", max_length=120)
    colour_override: int | None = Field(default=None, ge=1, le=12)
    needs_review: bool = False
    notes: str = ""
    components: list[ComponentIn] = Field(default_factory=list)


class OfferingUpdate(OfferingIn):
    rev: int


class SessionOut(ORM):
    id: int
    index: int
    duration_periods: int
    teacher_ids: list[int]


class BatchOut(ORM):
    id: int
    name: str
    audience: dict[str, Any] | None
    headcount_override: int | None
    periods_per_week: int
    block_pattern: str
    teaching_mode: str
    preferred_halls: list[int]
    hall_lock: int | None
    required_features: list[str]
    pins: list[dict[str, Any]]
    is_auto: bool = False
    chain_group: str = ""
    teacher_ids: list[int] = Field(default_factory=list)
    headcount: int = 0
    headcount_estimated: bool = False
    audience_label: str = ""
    sessions: list[SessionOut] = Field(default_factory=list)


class ComponentOut(ORM):
    id: int
    kind: str
    label: str
    chain_batches: bool
    needs_hall: bool
    required_features: list[str]
    preferred_halls: list[int]
    auto_group: dict[str, Any] | None = None
    batches: list[BatchOut] = Field(default_factory=list)


class OfferingOut(ORM):
    id: int
    rev: int
    term_id: int
    course_id: int
    course_code: str = ""
    course_name: str = ""
    course_short: str = ""
    audience: dict[str, Any]
    audience_label: str = ""
    cohort_ids: list[int] = Field(default_factory=list)
    headcount: int = 0
    headcount_estimated: bool = False
    label_override: str
    colour_override: int | None
    needs_review: bool
    notes: str
    components: list[ComponentOut] = Field(default_factory=list)
    total_periods: int = 0
    session_count: int = 0
    status: str = "ok"


class OfferingPreview(BaseModel):
    sessions: list[dict[str, Any]]
    headcount: int
    estimated: bool
    audience_label: str
    errors: list[str]


class LoadOut(BaseModel):
    cohort_id: int
    display_name: str
    max_periods: int
    min_periods: int
    available_periods: int
    offering_count: int


# ------------------------------------------------------------------ helpers
def _index(session: Session, term_id: int) -> UnitIndex:
    try:
        return unit_index(session, term_id)
    except TooManyUnits as exc:
        raise bad_request(str(exc)) from exc


def validate(session: Session, term_id: int, body: OfferingIn, index: UnitIndex) -> list[str]:
    """Plain-language problems with an offering structure (empty list = fine)."""
    errors: list[str] = []
    course = session.get(Course, body.course_id)
    if course is None:
        errors.append("Choose a course.")
    cohort_ids = audience_cohorts(body.audience)
    if not cohort_ids:
        errors.append("Choose who attends (at least one class).")
    for cid in cohort_ids:
        c = session.get(Cohort, cid)
        if c is None or c.term_id != term_id:
            errors.append("The audience includes a class that is not in this term.")
    off_mask = evaluate(index, body.audience)
    if cohort_ids and off_mask == 0:
        errors.append(
            "No students match this audience. Check the sections, groups or electives chosen."
        )
    teacher_ids = {t for comp in body.components for b in comp.batches for t in b.teacher_ids}
    if teacher_ids:
        found = set(session.scalars(select(Teacher.id).where(Teacher.id.in_(teacher_ids))))
        if found != teacher_ids:
            errors.append("A chosen teacher no longer exists.")
    for comp in body.components:
        if comp.auto_group is not None and comp.kind not in ("tutorial", "practical"):
            errors.append("Only tutorials and practicals can have automatic groups.")
        for b in comp.batches:
            try:
                blocks = parse_pattern(b.block_pattern, b.periods_per_week)
            except ValueError as exc:
                errors.append(f"{b.name}: {exc}")
                blocks = []
            if b.audience:
                bm = evaluate(index, b.audience)
                if bm & ~off_mask:
                    errors.append(f"{b.name} includes students outside the course's audience.")
                if bm == 0:
                    errors.append(f"{b.name}: no students match its audience.")
            if blocks and len(b.pins) > len(blocks):
                errors.append(f"{b.name} has more fixed times than sessions.")
    return errors


def _save_structure(session: Session, off: Offering, body: OfferingIn, actor: User) -> None:
    comps = {
        c.id: c for c in session.scalars(select(Component).where(Component.offering_id == off.id))
    }
    keep_comps: set[int] = set()
    for ci, cin in enumerate(body.components):
        comp = comps.get(cin.id) if cin.id else None
        if comp is None:
            comp = Component(offering_id=off.id)
            session.add(comp)
        comp.kind, comp.label, comp.chain_batches, comp.needs_hall = (
            cin.kind,
            cin.label,
            cin.chain_batches,
            cin.needs_hall,
        )
        comp.required_features, comp.preferred_halls, comp.sort_order = (
            cin.required_features,
            cin.preferred_halls,
            ci,
        )
        comp.auto_group = cin.auto_group.model_dump() if cin.auto_group else None
        comp.updated_by = actor.id
        session.flush()
        keep_comps.add(comp.id)
        batches = {
            b.id: b for b in session.scalars(select(Batch).where(Batch.component_id == comp.id))
        }
        keep_batches: set[int] = set()
        for bi, bin_ in enumerate(cin.batches):
            b = batches.get(bin_.id) if bin_.id else None
            if b is None:
                b = Batch(
                    component_id=comp.id, name=bin_.name, periods_per_week=bin_.periods_per_week
                )
                session.add(b)
            b.name, b.audience, b.headcount_override = (
                bin_.name,
                bin_.audience,
                bin_.headcount_override,
            )
            b.periods_per_week, b.block_pattern, b.teaching_mode = (
                bin_.periods_per_week,
                bin_.block_pattern,
                bin_.teaching_mode,
            )
            b.preferred_halls, b.hall_lock, b.required_features = (
                bin_.preferred_halls,
                bin_.hall_lock,
                bin_.required_features,
            )
            b.pins, b.sort_order, b.updated_by = [p.model_dump() for p in bin_.pins], bi, actor.id
            b.is_auto = bin_.is_auto and cin.auto_group is not None
            b.chain_group = bin_.chain_group
            session.flush()
            keep_batches.add(b.id)
            session.execute(delete(BatchTeacher).where(BatchTeacher.batch_id == b.id))
            for pos, tid in enumerate(dict.fromkeys(bin_.teacher_ids)):
                session.add(BatchTeacher(batch_id=b.id, teacher_id=tid, position=pos))
        for bid, b in batches.items():
            if bid not in keep_batches:
                session.delete(b)
    for cid, comp in comps.items():
        if cid not in keep_comps:
            session.delete(comp)
    session.flush()


def _regroup(session: Session, off: Offering, body: OfferingIn, index: UnitIndex) -> UnitIndex:
    """Make this offering's automatic groups. Cutting a big code changes the student units, so
    the index is rebuilt for the caller."""
    if not any(c.auto_group is not None for c in body.components):
        return index
    tutorial_sync.sync_offering(session, off)
    return _index(session, off.term_id)


def offering_out(session: Session, off: Offering, index: UnitIndex) -> OfferingOut:
    course = session.get(Course, off.course_id)
    out = OfferingOut.model_validate(off)
    out.course_code = (course.code or "") if course else ""
    out.course_name = course.name if course else ""
    out.course_short = (course.short_name or "") if course else ""
    out.audience_label = audience_label(index, off.audience)
    out.cohort_ids = audience_cohorts(off.audience)
    out.headcount, out.headcount_estimated = audience_count(index, off.audience)
    tba = False
    for comp in session.scalars(
        select(Component).where(Component.offering_id == off.id).order_by(Component.sort_order)
    ):
        cout = ComponentOut.model_validate(comp)
        for b in session.scalars(
            select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order)
        ):
            bout = BatchOut.model_validate(b)
            bout.teacher_ids = [
                t.teacher_id
                for t in session.scalars(
                    select(BatchTeacher)
                    .where(BatchTeacher.batch_id == b.id)
                    .order_by(BatchTeacher.position)
                )
            ]
            tba = tba or not bout.teacher_ids
            bout.headcount, bout.headcount_estimated = audience_count(
                index,
                b.audience or off.audience,
                b.headcount_override,
                doc=comp.kind in DOC_ONLY_KINDS,
            )
            bout.audience_label = (
                audience_label(index, b.audience) if b.audience else out.audience_label
            )
            bout.sessions = [
                SessionOut.model_validate(s)
                for s in session.scalars(
                    select(SessionRow).where(SessionRow.batch_id == b.id).order_by(SessionRow.index)
                )
            ]
            out.total_periods += b.periods_per_week
            out.session_count += len(bout.sessions)
            cout.batches.append(bout)
        out.components.append(cout)
    if off.needs_review:
        out.status = "needs_review"
    elif not any(c.batches for c in out.components):
        out.status = "no_batches"
    elif tba:
        out.status = "tba"
    return out


# ------------------------------------------------------------------ routes
@router.get("/terms/{term_id}/offerings", response_model=list[OfferingOut])
def list_offerings(
    term_id: int,
    cohort_id: int | None = None,
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> list[OfferingOut]:
    get_or_404(session, Term, term_id, "term")
    index = _index(session, term_id)
    offs = list(
        session.scalars(select(Offering).where(Offering.term_id == term_id).order_by(Offering.id))
    )
    if cohort_id is not None:
        cmask = index.cohort_mask(cohort_id)
        offs = [
            o
            for o in offs
            if evaluate(index, o.audience) & cmask or cohort_id in audience_cohorts(o.audience)
        ]
    return [offering_out(session, o, index) for o in offs]


def create_offering(
    session: Session,
    term_id: int,
    body: OfferingIn,
    actor: User,
    index: UnitIndex,
    is_demo: bool = False,
) -> Offering:
    errors = validate(session, term_id, body, index)
    if errors:
        raise bad_request(errors[0], {str(i): e for i, e in enumerate(errors)})
    off = Offering(
        term_id=term_id,
        course_id=body.course_id,
        audience=body.audience,
        label_override=body.label_override,
        colour_override=body.colour_override,
        needs_review=body.needs_review,
        notes=body.notes,
        updated_by=actor.id,
        is_demo=is_demo,
    )
    session.add(off)
    session.flush()
    _save_structure(session, off, body, actor)
    index = _regroup(session, off, body, index)
    sync_offering(session, index, off)
    return off


@router.post("/terms/{term_id}/offerings", response_model=OfferingOut, status_code=201)
def create(
    term_id: int, body: OfferingIn, actor: User = Depends(require_editor), session: Session = DB
) -> OfferingOut:
    get_or_404(session, Term, term_id, "term")
    index = _index(session, term_id)
    off = create_offering(session, term_id, body, actor, index)
    index = _index(session, term_id)  # automatic groups may have cut codes into parts
    course = session.get(Course, off.course_id)
    audit.record(
        session,
        actor,
        "create",
        "offering",
        off.id,
        f"{course.name if course else ''}: {audience_label(index, off.audience)}",
    )
    return offering_out(session, off, index)


@router.post("/terms/{term_id}/offerings/preview", response_model=OfferingPreview)
def preview(
    term_id: int, body: OfferingIn, _: User = Depends(require_viewer), session: Session = DB
) -> OfferingPreview:
    index = _index(session, term_id)
    errors = validate(session, term_id, body, index)
    hc_count, hc_estimated = audience_count(index, body.audience)
    sessions: list[dict[str, Any]] = []
    for comp in body.components:
        for b in comp.batches:
            try:
                blocks = parse_pattern(b.block_pattern, b.periods_per_week)
            except ValueError:
                continue
            for d in blocks:
                sessions.append({"kind": comp.kind, "batch": b.name, "duration": d})
    return OfferingPreview(
        sessions=sessions,
        headcount=hc_count,
        estimated=hc_estimated,
        audience_label=audience_label(index, body.audience),
        errors=errors,
    )


@router.get("/offerings/{offering_id}", response_model=OfferingOut)
def read(offering_id: int, _: User = Depends(require_viewer), session: Session = DB) -> OfferingOut:
    off = get_or_404(session, Offering, offering_id, "offering")
    return offering_out(session, off, _index(session, off.term_id))


@router.put("/offerings/{offering_id}", response_model=OfferingOut)
def update(
    offering_id: int,
    body: OfferingUpdate,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> OfferingOut:
    off = get_or_404(session, Offering, offering_id, "offering")
    check_rev(off, body.rev)
    index = _index(session, off.term_id)
    errors = validate(session, off.term_id, body, index)
    if errors:
        raise bad_request(errors[0], {str(i): e for i, e in enumerate(errors)})
    off.course_id, off.audience, off.label_override = (
        body.course_id,
        body.audience,
        body.label_override,
    )
    off.colour_override, off.needs_review, off.notes, off.updated_by = (
        body.colour_override,
        body.needs_review,
        body.notes,
        actor.id,
    )
    session.flush()
    _save_structure(session, off, body, actor)
    index = _regroup(session, off, body, index)
    sync_offering(session, index, off)
    audit.record(session, actor, "update", "offering", off.id, audience_label(index, off.audience))
    return offering_out(session, off, index)


@router.delete("/offerings/{offering_id}", response_model=Ok)
def remove(offering_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    off = get_or_404(session, Offering, offering_id, "offering")
    delete_offering_sessions(session, off.id)
    audit.record(session, actor, "delete", "offering", off.id, "")
    session.delete(off)
    return Ok()


@router.get("/terms/{term_id}/class-load", response_model=list[LoadOut])
def class_load(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[LoadOut]:
    """For each class: weekly periods of its busiest and least busy student unit, and the
    periods available (teaching days x periods, minus unavailable cells)."""
    from saarini.services.availability import effective_grid

    term = get_or_404(session, Term, term_id, "term")
    index = _index(session, term_id)
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    n_periods = len(tmpl.periods) if tmpl else 10
    dept = effective_grid(session, "department", 0, term_id)
    load: dict[int, int] = {u.index: 0 for u in index.units}
    offs = {o.id: o for o in session.scalars(select(Offering).where(Offering.term_id == term_id))}
    off_count: dict[int, set[int]] = {}
    rows = session.execute(
        select(Batch, Component.offering_id)
        .join(Component, Batch.component_id == Component.id)
        .where(Component.offering_id.in_(offs or [-1]))
    ).all()
    for batch, offering_id in rows:
        mask = evaluate(index, batch.audience or offs[offering_id].audience)
        for u in index.units_in(mask):
            load[u.index] += batch.periods_per_week
            off_count.setdefault(u.cohort_id, set()).add(offering_id)
    out = []
    for c in session.scalars(
        select(Cohort)
        .where(Cohort.term_id == term_id)
        .order_by(Cohort.programme_id, Cohort.semester)
    ):
        own = effective_grid(session, "cohort", c.id, term_id)
        avail = 0
        for d in term.teaching_days:
            for p in range(1, n_periods + 1):
                blocked = {dept.get(str(d), {}).get(str(p)), own.get(str(d), {}).get(str(p))}
                if "unavailable" not in blocked:
                    avail += 1
        loads = [load[u.index] for u in index.units if u.cohort_id == c.id] or [0]
        out.append(
            LoadOut(
                cohort_id=c.id,
                display_name=c.display_name,
                max_periods=max(loads),
                min_periods=min(loads),
                available_periods=avail,
                offering_count=len(off_count.get(c.id, set())),
            )
        )
    return out


@router.get("/terms/{term_id}/sessions", response_model=list[dict[str, Any]])
def list_sessions(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[dict[str, Any]]:
    get_or_404(session, Term, term_id, "term")
    rows = session.scalars(
        select(SessionRow).where(SessionRow.term_id == term_id).order_by(SessionRow.id)
    )
    return [
        {
            "id": s.id,
            "batch_id": s.batch_id,
            "index": s.index,
            "duration": s.duration_periods,
            "teacher_ids": s.teacher_ids,
            "headcount": s.headcount,
            "estimated": s.headcount_estimated,
        }
        for s in rows
    ]


class CheckOut(BaseModel):
    key: str
    severity: str
    message: str
    fix: str
    session_ids: list[int]


class ReadinessOut(BaseModel):
    checks: list[CheckOut]
    errors: int
    warnings: int
    ready: bool
    counts: dict[str, int]


@router.get("/terms/{term_id}/precheck", response_model=ReadinessOut)
def precheck(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> ReadinessOut:
    from saarini.services.readiness import readiness

    get_or_404(session, Term, term_id, "term")
    return ReadinessOut(**readiness(session, term_id))
