"""Automatic tutorial and practical groups: look at them, build or rebuild them, split the ones
that could not be placed, and split one big lecture into groups.

Depends on: db.models, domain.{students,tutorial_groups}, services.{tutorial_sync,session_sync,
model_cache,backups,audit,term_compile}, api.{crud,deps,errors,offerings}. Groups belong to the
term, not to a timetable version.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, bad_request
from saarini.api.offerings import OfferingOut, offering_out
from saarini.db.models import (
    Batch,
    Component,
    Course,
    Offering,
    Setting,
    Term,
    User,
    Version,
)
from saarini.domain.students import evaluate
from saarini.domain.tutorial_groups import split_parts, split_sections
from saarini.messages import msg
from saarini.services import audit, backups, tutorial_regroup, tutorial_sync
from saarini.services.model_cache import get_model
from saarini.services.session_sync import audience_count, sync_batch
from saarini.services.session_sync import sync_offering as sync_sessions
from saarini.services.term_compile import unit_index

router = APIRouter(tags=["tutorial groups"])


class GroupRow(BaseModel):
    batch_id: int
    name: str
    size: int
    codes: list[str]
    teacher_ids: list[int]
    is_auto: bool
    cabin: bool  # True: faculty cabin (no hall needed); False: needs a hall


class ComponentRow(BaseModel):
    offering_id: int
    component_id: int
    kind: str
    course_id: int
    course_code: str
    course_name: str
    classes: list[str]
    mode: str
    groups: list[GroupRow]
    missing: list[str]
    doubled: list[str]
    problems: list[str]
    waiting: list[str]


class GroupsOut(BaseModel):
    components: list[ComponentRow]


class GroupsSyncIn(BaseModel):
    rebuild: bool = False


class GroupsSyncOut(BaseModel):
    groups: int
    created: int
    changed: int
    removed: int
    cut_codes: list[str]
    splits_changed: int
    waiting: list[str]
    problems: list[str]


class SplitOut(BaseModel):
    placed: int
    still_unplaced: int
    new_groups: int
    stuck_codes: list[str]
    messages: list[str]


class RegroupOut(BaseModel):
    groups_changed: int  # 0: nothing could be improved
    students_moved: int
    cost_before: float  # students' waiting cost of the classes looked at (lower is better)
    cost_after: float
    other_drafts: int  # other draft timetables of the term, whose groups changed too


class SplitLectureIn(BaseModel):
    parts: int = Field(default=2, ge=2, le=12)


@router.get("/terms/{term_id}/tutorial-groups", response_model=GroupsOut)
def list_groups(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> GroupsOut:
    get_or_404(session, Term, term_id, "term")
    model = get_model(session, term_id)
    cabin_batches = {s.batch_id for s in model.sessions.values() if s.hall_optional}
    courses = {c.id: c for c in session.scalars(select(Course))}
    rows: list[ComponentRow] = []
    for st in tutorial_sync.inspect_term(session, term_id):
        course = courses.get(st.course_id)
        rows.append(
            ComponentRow(
                offering_id=st.offering_id,
                component_id=st.component_id,
                kind=st.kind,
                course_id=st.course_id,
                course_code=(course.code or "") if course else "",
                course_name=course.name if course else "",
                classes=st.classes,
                mode=st.mode,
                groups=[
                    GroupRow(
                        batch_id=g.batch_id,
                        name=g.name,
                        size=g.size,
                        codes=g.codes,
                        teacher_ids=g.teacher_ids,
                        is_auto=g.is_auto,
                        cabin=g.batch_id in cabin_batches,
                    )
                    for g in st.groups
                ],
                missing=st.missing,
                doubled=st.doubled,
                problems=st.problems,
                waiting=st.waiting,
            )
        )
    return GroupsOut(components=rows)


@router.post("/terms/{term_id}/tutorial-groups/sync", response_model=GroupsSyncOut)
def sync(
    term_id: int, body: GroupsSyncIn, actor: User = Depends(require_editor), session: Session = DB
) -> GroupsSyncOut:
    get_or_404(session, Term, term_id, "term")
    report = tutorial_sync.sync_term(session, term_id, rebuild=body.rebuild)
    if report.touched:
        what = "Rebuilt" if body.rebuild else "Updated"
        audit.record(
            session,
            actor,
            "update",
            "tutorial_groups",
            term_id,
            f"{what} automatic groups: {report.created} new, {report.changed} changed, "
            f"{report.removed} removed",
        )
    return GroupsSyncOut(**report.as_dict())


@router.post("/versions/{version_id}/tutorial-groups/split-unplaced", response_model=SplitOut)
def split_unplaced(
    version_id: int,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> SplitOut:
    v = get_or_404(session, Version, version_id, "timetable")
    if v.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))
    cfg = request.app.state.config
    session.commit()  # the backup should include everything saved so far
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-split")
    row = session.get(Setting, 1)
    backups.prune(cfg.backups_dir, row.backups_keep if row else 30)
    report = tutorial_sync.split_unplaced(session, v, actor)
    if report.placed or report.new_groups:
        audit.record(
            session,
            actor,
            "update",
            "tutorial_groups",
            v.term_id,
            f"Split unplaced tutorial groups: {report.new_groups} new groups, "
            f"{report.placed} placed",
        )
    return SplitOut(
        placed=report.placed,
        still_unplaced=report.still_unplaced,
        new_groups=report.new_groups,
        stuck_codes=report.stuck_codes,
        messages=report.messages,
    )


@router.post("/versions/{version_id}/tutorial-groups/regroup", response_model=RegroupOut)
def regroup(
    version_id: int,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> RegroupOut:
    """Fit the automatic tutorial groups to this timetable: students are exchanged between the
    groups of a course so their tutorials sit closer to their other classes. No class, teacher or
    hall moves. Draft timetables only; backed up first."""
    v = get_or_404(session, Version, version_id, "timetable")
    if v.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))
    cfg = request.app.state.config
    session.commit()  # the backup should include everything saved so far
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-regroup")
    row = session.get(Setting, 1)
    backups.prune(cfg.backups_dir, row.backups_keep if row else 30)
    report = tutorial_regroup.regroup_version(session, v, actor)
    if report.groups_changed:
        audit.record(
            session,
            actor,
            "update",
            "tutorial_groups",
            v.term_id,
            f"Fitted tutorial groups to a timetable: {report.groups_changed} groups changed, "
            f"{report.students_moved} students moved",
        )
    return RegroupOut(**vars(report))


@router.post(
    "/offerings/{offering_id}/components/{component_id}/split-lecture",
    response_model=OfferingOut,
)
def split_lecture(
    offering_id: int,
    component_id: int,
    body: SplitLectureIn,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> OfferingOut:
    """Share a single lecture group between `parts` groups: whole sections where they fit the
    largest hall (the same section letters in every class, so shared classes stay one session),
    otherwise student codes."""
    off = get_or_404(session, Offering, offering_id, "offering")
    comp = get_or_404(session, Component, component_id, "component")
    if comp.offering_id != off.id or comp.kind != "lecture":
        raise bad_request("Choose a lecture component of this offering.")
    batches = list(session.scalars(select(Batch).where(Batch.component_id == comp.id)))
    if len(batches) != 1:
        raise bad_request("Only a lecture with a single group can be split.")
    first = batches[0]
    index = unit_index(session, off.term_id)
    model = get_model(session, off.term_id)
    biggest = max((h.capacity for h in model.halls.values() if not h.reserved), default=0)
    terms = [t for t in (off.audience or {}).get("any") or [] if t.get("cohort") is not None]

    # students per section letter, across every class of the offering
    sizes: dict[str, int] = {}
    for t in terms:
        cohort = index.cohorts.get(int(t["cohort"]))
        if cohort is None:
            continue
        for sec in cohort.sections:
            if t.get("sections") and sec.name.lower() not in {s.lower() for s in t["sections"]}:
                continue
            key = next((k for k in sizes if k.lower() == sec.name.lower()), sec.name)
            n, _est = audience_count(index, {"any": [{**t, "sections": [sec.name]}]})
            sizes[key] = sizes.get(key, 0) + n
    bins = split_sections(sizes, body.parts) if len(sizes) >= 2 else []

    def bin_audience(letters: list[str]) -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        for t in terms:
            cohort = index.cohorts[int(t["cohort"])]
            have = {s.name.lower(): s.name for s in cohort.sections}
            allowed = {s.lower() for s in t.get("sections") or have}
            mine = [have[x.lower()] for x in letters if x.lower() in have and x.lower() in allowed]
            if mine:
                out.append({**t, "sections": mine})
        return {"any": out}

    audiences: list[dict[str, Any]] = []
    names: list[str] = []
    if bins and len(bins) >= 2:
        candidates = [bin_audience(b) for b in bins]
        # the same test as `candidate_halls`: a group a few over the biggest hall still fits
        if all(
            audience_count(index, a)[0] * (1 - model.capacity_tolerance) <= biggest
            for a in candidates
        ):
            audiences = candidates
            names = [
                f"Section {b[0]}" if len(b) == 1 else f"Group {i + 1}" for i, b in enumerate(bins)
            ]
    if not audiences:  # too big for one hall (or one section only): split by student code
        members, table = tutorial_sync.members_in(
            index, evaluate(index, off.audience), everyone=True
        )
        if not members:
            raise bad_request("This lecture cannot be split yet: add the student codes first.")
        groups = split_parts(members, body.parts)
        if len(groups) < 2:
            raise bad_request("This lecture has too few students to split.")
        audiences = [tutorial_sync.audience_of(table, g) for g in groups]
        names = [f"Group {i + 1}" for i in range(len(groups))]

    first.name, first.audience = names[0], audiences[0]
    first.updated_by = actor.id
    session.flush()
    sync_batch(session, index, off, first)
    # the first group keeps its teachers; the new groups start as TBA
    for i, (name, aud) in enumerate(zip(names[1:], audiences[1:], strict=True), start=1):
        b = Batch(
            component_id=comp.id,
            name=name,
            audience=aud,
            periods_per_week=first.periods_per_week,
            block_pattern=first.block_pattern,
            teaching_mode=first.teaching_mode,
            preferred_halls=list(first.preferred_halls or []),
            required_features=list(first.required_features or []),
            sort_order=first.sort_order + i,
            updated_by=actor.id,
        )
        session.add(b)
        session.flush()
        sync_batch(session, index, off, b)
    tutorial_sync.sync_offering(session, off)  # automatic groups follow the new lecture groups
    index = unit_index(session, off.term_id)
    sync_sessions(session, index, off)
    audit.record(
        session, actor, "update", "offering", off.id, f"Split a lecture into {len(names)} groups"
    )
    return offering_out(session, off, index)
