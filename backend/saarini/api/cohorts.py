"""Classes (cohorts) and their students: sections, group sets, groups, elective options,
combinations (check codes, save, derive from a student-choice sheet) and audience compiling.

Depends on: db.models, domain.{students,combos}, services.{term_compile,session_sync,audit},
api.{crud,deps,errors}. Any change to the student structure refreshes session headcounts.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, bad_request, duplicate, not_found
from saarini.api.schemas import ORM, Ok
from saarini.db.models import Cohort, Course, ElectiveOption, Group, GroupSet, Programme, Term, User
from saarini.db.models import Section as SectionRow
from saarini.domain.combos import (
    ChoiceRow,
    CodeError,
    derive,
    keep_students,
    make_code,
    parse_code,
    resolve_track,
)
from saarini.domain.students import TooManyUnits, describe, evaluate
from saarini.services import audit
from saarini.services.other_colleges import codes_outside_by_section, fit_outside
from saarini.services.session_sync import sync_term
from saarini.services.term_compile import cohort_name, unit_index

router = APIRouter(tags=["classes"])
Kind = Literal[
    "practical", "tutorial", "elective_basket", "combinations", "track", "other", "local_split"
]
Scope = Literal["per_section", "whole_class"]
COMBO_SET_NAME = "Elective combinations"


# ------------------------------------------------------------------ schemas
class SectionOut(ORM):
    id: int
    name: str
    strength: int
    outside_strength: int = 0  # of strength, students of other colleges (lectures only)
    is_hidden: bool


class GroupOut(ORM):
    id: int
    rev: int
    name: str
    section_id: int | None
    strength: int | None
    outside_strength: int = 0  # of strength, students of other colleges (lectures only)
    electives: list[str]
    track: str | None = None


class GroupSetOut(ORM):
    id: int
    rev: int
    name: str
    kind: str
    scope: str
    is_hidden: bool
    applies_to: dict[str, Any] | None
    groups: list[GroupOut] = Field(default_factory=list)


class OptionOut(ORM):
    id: int
    key: str
    course_id: int
    label: str
    course_name: str = ""
    course_code: str = ""
    enrolled: int | None = None


class CohortOut(ORM):
    id: int
    rev: int
    term_id: int
    programme_id: int
    semester: int
    display_name: str
    strength: int
    home_halls: list[int]
    time_window: dict[str, Any] | None
    max_periods_day: int | None
    max_consecutive: int | None
    needs_review: bool
    notes: str
    tutorial_halls: list[int] = Field(default_factory=list)
    tutorial_cabin_allowed: bool = True
    track_rules: dict[str, Any] | None = None
    lectures_with: int | None = None
    sections: list[SectionOut] = Field(default_factory=list)
    group_set_count: int = 0
    combination_count: int = 0
    option_count: int = 0
    unit_count: int = 0


class CohortDetail(CohortOut):
    group_sets: list[GroupSetOut] = Field(default_factory=list)
    options: list[OptionOut] = Field(default_factory=list)


class SectionIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=32)
    strength: int = Field(ge=0, le=5000)
    # None keeps what is stored (a client that does not know the field never resets it)
    outside_strength: int | None = Field(default=None, ge=0, le=5000)


class CohortIn(BaseModel):
    programme_id: int
    semester: int = Field(ge=1, le=12)
    strength: int = Field(default=0, ge=0, le=5000)
    sections: list[SectionIn] = Field(default_factory=list)
    notes: str = ""


class CohortUpdate(BaseModel):
    rev: int
    semester: int | None = Field(default=None, ge=1, le=12)
    display_name: str | None = Field(default=None, max_length=120)
    strength: int | None = Field(default=None, ge=0, le=5000)
    home_halls: list[int] | None = None
    time_window: dict[str, Any] | None = None
    max_periods_day: int | None = Field(default=None, ge=1, le=16)
    max_consecutive: int | None = Field(default=None, ge=1, le=16)
    needs_review: bool | None = None
    notes: str | None = None
    tutorial_halls: list[int] | None = None
    tutorial_cabin_allowed: bool | None = None
    track_rules: dict[str, Any] | None = None
    lectures_with: int | None = None


class SectionsIn(BaseModel):
    sections: list[SectionIn]


class GroupSetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Kind
    scope: Scope = "per_section"
    applies_to: dict[str, Any] | None = None


class GroupSetUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Kind | None = None
    scope: Scope | None = None
    applies_to: dict[str, Any] | None = None


class GroupIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=64)
    section_id: int | None = None
    strength: int | None = Field(default=None, ge=0, le=5000)
    electives: list[str] = Field(default_factory=list)


class GroupsIn(BaseModel):
    groups: list[GroupIn]


class OptionIn(BaseModel):
    id: int | None = None
    key: str = Field(min_length=1, max_length=16)
    course_id: int
    label: str = Field(default="", max_length=120)
    enrolled: int | None = Field(default=None, ge=0, le=5000)


class OptionsIn(BaseModel):
    options: list[OptionIn]


class ComboRow(BaseModel):
    section: str = ""
    code: str = ""
    electives: list[str] = Field(default_factory=list)
    strength: int | None = Field(default=None, ge=0, le=5000)
    # of strength, students of other colleges; None keeps the stored number (0 for a new code)
    outside: int | None = Field(default=None, ge=0, le=5000)
    track: str | None = None


class CombosIn(BaseModel):
    rows: list[ComboRow]


class ComboCheckRow(BaseModel):
    index: int
    section: str
    code: str
    electives: list[str]
    strength: int | None
    outside: int | None = None
    error: str = ""
    track: str | None = None


class ComboCheckOut(BaseModel):
    rows: list[ComboCheckRow]
    section_totals: dict[str, int]
    warnings: list[str]


class ChoiceIn(BaseModel):
    section: str
    electives: list[str]
    practical_group: str = ""
    # a student of another college: counted apart (lectures only). None: not known (the sheet has
    # no college information), so the numbers already stored are kept
    other_college: bool | None = None


class DeriveIn(BaseModel):
    rows: list[ChoiceIn] = Field(max_length=10_000)
    apply: bool = False


class DeriveOut(BaseModel):
    combinations: list[ComboCheckRow]
    practical_groups: list[dict[str, Any]]
    section_strengths: dict[str, int]
    section_outside: dict[str, int] = Field(default_factory=dict)
    warnings: list[str]


class AudienceIn(BaseModel):
    term_id: int
    audience: dict[str, Any]


class AudienceOut(BaseModel):
    unit_count: int
    headcount: int
    estimated: bool
    sections: list[str]
    combinations: list[str]
    cohorts: list[int]


# ------------------------------------------------------------------ helpers
def _cohort(session: Session, cohort_id: int) -> Cohort:
    return get_or_404(session, Cohort, cohort_id, "class")


def _refresh(session: Session, cohort: Cohort) -> None:
    """Recompute strength from sections and refresh the term's session headcounts."""
    secs = list(session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id)))
    if secs:
        cohort.strength = sum(s.strength for s in secs)
    session.flush()
    try:
        sync_term(session, unit_index(session, cohort.term_id), cohort.term_id)
    except TooManyUnits as exc:
        raise bad_request(str(exc)) from exc


def _summaries(session: Session, term_id: int, cohorts: list[Cohort]) -> list[CohortOut]:
    ids = [c.id for c in cohorts] or [-1]
    sections = list(
        session.scalars(
            select(SectionRow)
            .where(SectionRow.cohort_id.in_(ids))
            .order_by(SectionRow.sort_order, SectionRow.id)
        )
    )
    sets = list(session.scalars(select(GroupSet).where(GroupSet.cohort_id.in_(ids))))
    combo_sets = {s.id: s.cohort_id for s in sets if s.kind == "combinations"}
    combo_counts: dict[int, int] = {}
    if combo_sets:
        for set_id, n in session.execute(
            select(Group.group_set_id, func.count(Group.id))
            .where(Group.group_set_id.in_(combo_sets))
            .group_by(Group.group_set_id)
        ):
            combo_counts[combo_sets[set_id]] = combo_counts.get(combo_sets[set_id], 0) + n
    opt_counts = dict(
        session.execute(
            select(ElectiveOption.cohort_id, func.count(ElectiveOption.id))
            .where(ElectiveOption.cohort_id.in_(ids))
            .group_by(ElectiveOption.cohort_id)
        ).all()
    )
    try:
        idx = unit_index(session, term_id)
        unit_counts: dict[int, int] = {}
        for u in idx.units:
            unit_counts[u.cohort_id] = unit_counts.get(u.cohort_id, 0) + 1
    except TooManyUnits:
        unit_counts = {}
    out = []
    for c in cohorts:
        o = CohortOut.model_validate(c)
        o.sections = [SectionOut.model_validate(s) for s in sections if s.cohort_id == c.id]
        o.group_set_count = sum(1 for s in sets if s.cohort_id == c.id and not s.is_hidden)
        o.combination_count = combo_counts.get(c.id, 0)
        o.option_count = int(opt_counts.get(c.id, 0))
        o.unit_count = unit_counts.get(c.id, 0)
        out.append(o)
    return out


def _detail(session: Session, cohort: Cohort) -> CohortDetail:
    base = _summaries(session, cohort.term_id, [cohort])[0]
    d = CohortDetail(**base.model_dump())
    sets = list(
        session.scalars(
            select(GroupSet)
            .where(GroupSet.cohort_id == cohort.id)
            .order_by(GroupSet.sort_order, GroupSet.id)
        )
    )
    for gs in sets:
        gout = GroupSetOut.model_validate(gs)
        gout.groups = [
            GroupOut.model_validate(g)
            for g in session.scalars(
                select(Group)
                .where(Group.group_set_id == gs.id)
                .order_by(Group.sort_order, Group.id)
            )
        ]
        d.group_sets.append(gout)
    for opt in session.scalars(
        select(ElectiveOption)
        .where(ElectiveOption.cohort_id == cohort.id)
        .order_by(ElectiveOption.key)
    ):
        course = session.get(Course, opt.course_id)
        oo = OptionOut.model_validate(opt)
        oo.course_name = course.name if course else ""
        oo.course_code = (course.code or "") if course else ""
        d.options.append(oo)
    return d


def replace_sections(session: Session, cohort: Cohort, rows: list[SectionIn], actor: User) -> None:
    existing = {
        s.id: s
        for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id))
    }
    names = [r.name.strip().upper() for r in rows]
    if len(set(names)) != len(names):
        raise bad_request("Each section needs its own name.")
    if not rows:
        hidden = [s for s in existing.values() if s.is_hidden]
        if hidden:
            hidden[0].strength = cohort.strength
            for s in existing.values():
                if s is not hidden[0]:
                    session.delete(s)
        else:
            for s in existing.values():
                session.delete(s)
            session.flush()
            session.add(
                SectionRow(
                    cohort_id=cohort.id,
                    name="All",
                    strength=cohort.strength,
                    is_hidden=True,
                    updated_by=actor.id,
                )
            )
        return
    keep: set[int] = set()
    for order, r in enumerate(rows):
        row = existing.get(r.id) if r.id else None
        if row is None:
            row = next(
                (s for s in existing.values() if s.name.upper() == r.name.strip().upper()), None
            )
        if row is None:
            row = SectionRow(cohort_id=cohort.id)
            session.add(row)
        row.name, row.strength, row.sort_order, row.is_hidden = (
            r.name.strip(),
            r.strength,
            order,
            False,
        )
        if r.outside_strength is not None:
            if r.outside_strength > r.strength:
                raise bad_request(
                    f"Section {row.name}: students of other colleges cannot be more than its "
                    "students."
                )
            row.outside_strength = r.outside_strength
        else:  # a client that does not know the number: what is stored follows a lowered strength
            row.outside_strength = fit_outside(row.outside_strength, r.strength)
        row.updated_by = actor.id
        session.flush()
        keep.add(row.id)
    for sid, s in existing.items():
        if sid not in keep:
            session.delete(s)


def combo_set(session: Session, cohort: Cohort, actor: User) -> GroupSet:
    gs = session.scalar(
        select(GroupSet).where(GroupSet.cohort_id == cohort.id, GroupSet.kind == "combinations")
    )
    if gs is None:
        gs = GroupSet(
            cohort_id=cohort.id,
            name=COMBO_SET_NAME,
            kind="combinations",
            scope="per_section",
            sort_order=0,
            updated_by=actor.id,
        )
        session.add(gs)
        session.flush()
    return gs


def check_combos(session: Session, cohort: Cohort, rows: list[ComboRow]) -> ComboCheckOut:
    sections = list(session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id)))
    sec_names = [s.name for s in sections]
    options = list(
        session.scalars(select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id))
    )
    keys = [o.key for o in options]
    skill_keys = {
        o.key
        for o in options
        if (c := session.get(Course, o.course_id)) is not None and c.type == "skill"
    }
    rules = cohort.track_rules or {}
    out: list[ComboCheckRow] = []
    seen: set[str] = set()
    totals: dict[str, int] = {}
    for i, r in enumerate(rows):
        res = ComboCheckRow(
            index=i,
            section=r.section.strip(),
            code=r.code.strip(),
            electives=r.electives,
            strength=r.strength,
            outside=r.outside,
            track=None,
        )
        try:
            if r.code.strip() and not r.electives:
                parsed = parse_code(r.code, sec_names, keys)
                res.electives = list(parsed.electives)
                if res.section and res.section.upper() != parsed.section.upper():
                    raise CodeError(
                        f"The code starts with section {parsed.section}, but the row says {res.section}."
                    )
                res.section = parsed.section
            unknown = [e for e in res.electives if e not in keys]
            if unknown:
                raise CodeError(
                    f"{', '.join(unknown)} is not an elective option of this class. Add it under Electives first."
                )
            if res.section.upper() not in {s.upper() for s in sec_names}:
                raise CodeError(f"There is no section {res.section or '(blank)'} in this class.")
            res.section = next(s for s in sec_names if s.upper() == res.section.upper())
            _set_track(res, r.track, rules, sec_names, skill_keys)
            if not res.code:
                res.code = res.section + "".join(res.electives)
            if res.code.upper() in seen:
                raise CodeError(f"{res.code} appears twice.")
            seen.add(res.code.upper())
            if res.strength is None:
                raise CodeError("Give the number of students.")
            if (res.outside or 0) > res.strength:
                raise CodeError(
                    "The students of other colleges cannot be more than the students of the code."
                )
            totals[res.section] = totals.get(res.section, 0) + res.strength
        except CodeError as exc:
            res.error = str(exc)
        out.append(res)
    warnings = []
    for s in sections:
        if s.name in totals and totals[s.name] != s.strength:
            warnings.append(
                f"Combinations in section {s.name} add up to {totals[s.name]}, but the section has {s.strength} students."
            )
    return ComboCheckOut(rows=out, section_totals=totals, warnings=warnings)


def _set_track(
    res: ComboCheckRow,
    given: str | None,
    rules: dict[str, Any],
    sec_names: list[str],
    skill_keys: set[str],
) -> None:
    """Fill `res.track` from the given value or by inference, and move research students to
    the section their track rule names (they may be listed under A, B or C in the office's sheet)."""
    track, section = resolve_track(given, rules, res.section, res.electives, sec_names, skill_keys)
    res.track = track
    if section != res.section:
        res.section = section
        res.code = make_code(section, res.electives, [])  # natural order, as the office writes it


def save_combos(session: Session, cohort: Cohort, checked: ComboCheckOut, actor: User) -> None:
    gs = combo_set(session, cohort, actor)
    secs = {
        s.name: s.id
        for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id))
    }
    existing = {
        g.name.upper(): g for g in session.scalars(select(Group).where(Group.group_set_id == gs.id))
    }
    keep = set()
    for order, r in enumerate(checked.rows):
        g = existing.get(r.code.upper())
        if g is None:
            g = Group(group_set_id=gs.id)
            session.add(g)
        g.name, g.section_id, g.strength, g.electives, g.sort_order = (
            r.code,
            secs[r.section],
            r.strength,
            r.electives,
            order,
        )
        g.track = r.track
        if r.outside is not None:
            g.outside_strength = r.outside
        else:  # not said: the stored number stays, but never above a lowered strength
            g.outside_strength = fit_outside(g.outside_strength, r.strength)
        g.updated_by = actor.id
        keep.add(r.code.upper())
    for code, g in existing.items():
        if code not in keep:
            session.delete(g)
    session.flush()
    sync_section_outside(session, cohort)


def sync_section_outside(session: Session, cohort: Cohort) -> None:
    """A section that has codes takes its number of other colleges' students from them (a class
    with none is left exactly as it was: every sum is 0 and so is every stored number)."""
    by_section = codes_outside_by_section(session, cohort.id)
    for sec in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id)):
        if sec.id in by_section and (sec.outside_strength or 0) != by_section[sec.id]:
            sec.outside_strength = by_section[sec.id]
    session.flush()


def replace_options(session: Session, cohort: Cohort, options: list[OptionIn], actor: User) -> None:
    """Make `options` the class's elective options: keys are unique, courses must exist, options
    not listed are removed. Shared by the Elective options screen and the term's standard setup."""
    keys = [o.key.strip().upper() for o in options]
    if len(set(keys)) != len(keys):
        raise bad_request("Each elective needs its own key.")
    for o in options:
        if session.get(Course, o.course_id) is None:
            raise not_found("course")
    existing = {
        o.id: o
        for o in session.scalars(
            select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)
        )
    }
    by_key = {o.key.upper(): o for o in existing.values()}
    keep = set()
    for o in options:
        row = existing.get(o.id) if o.id else by_key.get(o.key.strip().upper())
        if row is None:
            row = ElectiveOption(cohort_id=cohort.id)
            session.add(row)
        row.key, row.course_id, row.label = o.key.strip(), o.course_id, o.label.strip()
        row.enrolled = o.enrolled
        row.updated_by = actor.id
        session.flush()
        keep.add(row.id)
    for oid, row in existing.items():
        if oid not in keep:
            session.delete(row)
    session.flush()


# ------------------------------------------------------------------ classes
@router.get("/terms/{term_id}/cohorts", response_model=list[CohortOut])
def list_cohorts(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[CohortOut]:
    get_or_404(session, Term, term_id, "term")
    cohorts = list(
        session.scalars(
            select(Cohort)
            .where(Cohort.term_id == term_id)
            .order_by(Cohort.programme_id, Cohort.semester)
        )
    )
    return _summaries(session, term_id, cohorts)


def create_cohort(
    session: Session, term_id: int, body: CohortIn, actor: User, is_demo: bool = False
) -> Cohort:
    prog = session.get(Programme, body.programme_id)
    if prog is None:
        raise not_found("programme")
    if session.scalar(
        select(Cohort.id).where(
            Cohort.term_id == term_id,
            Cohort.programme_id == prog.id,
            Cohort.semester == body.semester,
        )
    ):
        raise duplicate(
            "semester", f"{cohort_name(prog.code, body.semester)} already exists in this term."
        )
    strength = sum(s.strength for s in body.sections) if body.sections else body.strength
    c = Cohort(
        term_id=term_id,
        programme_id=prog.id,
        semester=body.semester,
        display_name=cohort_name(prog.code, body.semester),
        strength=strength,
        notes=body.notes,
        updated_by=actor.id,
        is_demo=is_demo,
    )
    session.add(c)
    session.flush()
    replace_sections(session, c, body.sections, actor)
    session.flush()
    audit.record(session, actor, "create", "class", c.id, c.display_name)
    return c


@router.post("/terms/{term_id}/cohorts", response_model=CohortDetail, status_code=201)
def create(
    term_id: int, body: CohortIn, actor: User = Depends(require_editor), session: Session = DB
) -> CohortDetail:
    get_or_404(session, Term, term_id, "term")
    c = create_cohort(session, term_id, body, actor)
    return _detail(session, c)


@router.get("/cohorts/{cohort_id}", response_model=CohortDetail)
def read(cohort_id: int, _: User = Depends(require_viewer), session: Session = DB) -> CohortDetail:
    return _detail(session, _cohort(session, cohort_id))


@router.patch("/cohorts/{cohort_id}", response_model=CohortDetail)
def update(
    cohort_id: int, body: CohortUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> CohortDetail:
    c = _cohort(session, cohort_id)
    check_rev(c, body.rev)
    data = body.model_dump(exclude_unset=True)
    has_sections = any(
        not s.is_hidden
        for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id))
    )
    if "strength" in data and has_sections:
        data.pop("strength")  # strength comes from the sections
    lw = data.get("lectures_with")
    if lw is not None:
        other = session.get(Cohort, lw)
        if other is None or other.term_id != c.term_id or other.id == c.id:
            raise bad_request("Choose another class of this term to attend lectures with.")
    if "semester" in data:
        prog = session.get(Programme, c.programme_id)
        data.setdefault("display_name", cohort_name(prog.code if prog else "", data["semester"]))
    if data.get("track_rules"):  # keep each track's student number unless the caller gives one
        data["track_rules"] = keep_students(c.track_rules, data["track_rules"])
    diff = apply_changes(c, data, actor.id)
    if "strength" in data and not has_sections:
        for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id)):
            s.strength = c.strength
    _refresh(session, c)
    if diff:
        audit.record(session, actor, "update", "class", c.id, c.display_name, diff)
    return _detail(session, c)


@router.delete("/cohorts/{cohort_id}", response_model=Ok)
def remove(cohort_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    c = _cohort(session, cohort_id)
    term_id = c.term_id
    audit.record(session, actor, "delete", "class", c.id, c.display_name)
    session.delete(c)
    session.flush()
    sync_term(session, unit_index(session, term_id), term_id)
    return Ok()


@router.put("/cohorts/{cohort_id}/sections", response_model=CohortDetail)
def put_sections(
    cohort_id: int, body: SectionsIn, actor: User = Depends(require_editor), session: Session = DB
) -> CohortDetail:
    c = _cohort(session, cohort_id)
    replace_sections(session, c, body.sections, actor)
    _refresh(session, c)
    audit.record(session, actor, "update", "class", c.id, f"{c.display_name}: sections")
    return _detail(session, c)


# ------------------------------------------------------------------ groups
@router.post("/cohorts/{cohort_id}/group-sets", response_model=GroupSetOut, status_code=201)
def create_group_set(
    cohort_id: int, body: GroupSetIn, actor: User = Depends(require_editor), session: Session = DB
) -> GroupSetOut:
    c = _cohort(session, cohort_id)
    if body.kind == "combinations" and session.scalar(
        select(GroupSet.id).where(GroupSet.cohort_id == c.id, GroupSet.kind == "combinations")
    ):
        raise bad_request("This class already has a combinations list. Edit it under Electives.")
    order = (
        session.scalar(select(func.max(GroupSet.sort_order)).where(GroupSet.cohort_id == c.id)) or 0
    ) + 1
    gs = GroupSet(
        cohort_id=c.id,
        name=body.name.strip(),
        kind=body.kind,
        scope=body.scope,
        applies_to=body.applies_to,
        is_hidden=body.kind == "local_split",
        sort_order=order,
        updated_by=actor.id,
    )
    session.add(gs)
    session.flush()
    audit.record(session, actor, "create", "group_set", gs.id, f"{c.display_name}: {gs.name}")
    return GroupSetOut.model_validate(gs)


@router.patch("/group-sets/{set_id}", response_model=GroupSetOut)
def update_group_set(
    set_id: int, body: GroupSetUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> GroupSetOut:
    gs = get_or_404(session, GroupSet, set_id, "group set")
    check_rev(gs, body.rev)
    apply_changes(gs, body.model_dump(exclude_unset=True), actor.id)
    _refresh(session, _cohort(session, gs.cohort_id))
    out = GroupSetOut.model_validate(gs)
    out.groups = [
        GroupOut.model_validate(g)
        for g in session.scalars(select(Group).where(Group.group_set_id == gs.id))
    ]
    return out


@router.delete("/group-sets/{set_id}", response_model=Ok)
def delete_group_set(
    set_id: int, actor: User = Depends(require_editor), session: Session = DB
) -> Ok:
    gs = get_or_404(session, GroupSet, set_id, "group set")
    c = _cohort(session, gs.cohort_id)
    audit.record(session, actor, "delete", "group_set", gs.id, f"{c.display_name}: {gs.name}")
    session.delete(gs)
    session.flush()
    _refresh(session, c)
    return Ok()


@router.put("/group-sets/{set_id}/groups", response_model=GroupSetOut)
def put_groups(
    set_id: int, body: GroupsIn, actor: User = Depends(require_editor), session: Session = DB
) -> GroupSetOut:
    gs = get_or_404(session, GroupSet, set_id, "group set")
    c = _cohort(session, gs.cohort_id)
    sec_ids = {
        s.id for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id))
    }
    seen: set[tuple[int | None, str]] = set()
    for g in body.groups:
        if gs.scope == "per_section" and g.section_id not in sec_ids:
            raise bad_request(f"Choose a section for {g.name}.")
        key = (g.section_id if gs.scope == "per_section" else None, g.name.strip().upper())
        if key in seen:
            raise bad_request(f"{g.name} appears twice.")
        seen.add(key)
    existing = {g.id: g for g in session.scalars(select(Group).where(Group.group_set_id == gs.id))}
    keep = set()
    for order, g in enumerate(body.groups):
        row = existing.get(g.id) if g.id else None
        if row is None:
            row = Group(group_set_id=gs.id)
            session.add(row)
        row.name, row.strength, row.electives, row.sort_order = (
            g.name.strip(),
            g.strength,
            g.electives,
            order,
        )
        row.section_id = g.section_id if gs.scope == "per_section" else None
        row.outside_strength = fit_outside(row.outside_strength, g.strength)
        row.updated_by = actor.id
        session.flush()
        keep.add(row.id)
    for gid, row in existing.items():
        if gid not in keep:
            session.delete(row)
    session.flush()
    if gs.kind == "combinations":
        sync_section_outside(session, c)
    _refresh(session, c)
    audit.record(
        session, actor, "update", "group_set", gs.id, f"{c.display_name}: {gs.name} groups"
    )
    out = GroupSetOut.model_validate(gs)
    out.groups = [
        GroupOut.model_validate(g)
        for g in session.scalars(
            select(Group).where(Group.group_set_id == gs.id).order_by(Group.sort_order)
        )
    ]
    return out


# ------------------------------------------------------------------ electives
@router.put("/cohorts/{cohort_id}/elective-options", response_model=CohortDetail)
def put_options(
    cohort_id: int, body: OptionsIn, actor: User = Depends(require_editor), session: Session = DB
) -> CohortDetail:
    c = _cohort(session, cohort_id)
    replace_options(session, c, body.options, actor)
    _refresh(session, c)  # a subject's total moves the headcount of its sessions
    audit.record(session, actor, "update", "class", c.id, f"{c.display_name}: elective options")
    return _detail(session, c)


@router.post("/cohorts/{cohort_id}/combinations/check", response_model=ComboCheckOut)
def check_combinations(
    cohort_id: int, body: CombosIn, _: User = Depends(require_viewer), session: Session = DB
) -> ComboCheckOut:
    return check_combos(session, _cohort(session, cohort_id), body.rows)


@router.put("/cohorts/{cohort_id}/combinations", response_model=ComboCheckOut)
def put_combinations(
    cohort_id: int, body: CombosIn, actor: User = Depends(require_editor), session: Session = DB
) -> ComboCheckOut:
    c = _cohort(session, cohort_id)
    checked = check_combos(session, c, body.rows)
    if any(r.error for r in checked.rows):
        raise AppError(
            400,
            "invalid_rows",
            "Some combinations need fixing.",
            {str(r.index): r.error for r in checked.rows if r.error},
        )
    save_combos(session, c, checked, actor)
    _refresh(session, c)
    audit.record(
        session,
        actor,
        "update",
        "class",
        c.id,
        f"{c.display_name}: {len(checked.rows)} combinations",
    )
    return checked


@router.post("/cohorts/{cohort_id}/derive-combinations", response_model=DeriveOut)
def derive_combinations(
    cohort_id: int, body: DeriveIn, actor: User = Depends(require_editor), session: Session = DB
) -> DeriveOut:
    c = _cohort(session, cohort_id)
    keys = [
        o.key
        for o in session.scalars(
            select(ElectiveOption)
            .where(ElectiveOption.cohort_id == c.id)
            .order_by(ElectiveOption.id)
        )
    ]
    derived = derive(
        [
            ChoiceRow(
                r.section.strip(),
                tuple(e.strip() for e in r.electives if e.strip()),
                r.practical_group.strip(),
                outside=r.other_college,
            )
            for r in body.rows
        ],
        keys,
    )
    rows = [
        ComboRow(
            section=s,
            code=code,
            electives=list(el),
            strength=n,
            outside=derived.outside.get(code, 0) if derived.outside_known else None,
        )
        for s, code, el, n in derived.combinations
    ]
    checked = check_combos(session, c, rows)
    warnings = list(checked.warnings)
    if body.apply:
        if any(r.error for r in checked.rows):
            raise AppError(
                400,
                "invalid_rows",
                "Some choices need fixing.",
                {str(r.index): r.error for r in checked.rows if r.error},
            )
        save_combos(session, c, checked, actor)
        if derived.practical_groups:
            secs = {
                s.name: s.id
                for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id))
            }
            gs = session.scalar(
                select(GroupSet).where(GroupSet.cohort_id == c.id, GroupSet.kind == "practical")
            )
            if gs is None:
                gs = GroupSet(
                    cohort_id=c.id,
                    name="Practical groups",
                    kind="practical",
                    scope="per_section",
                    updated_by=actor.id,
                )
                session.add(gs)
                session.flush()
            session.execute(delete(Group).where(Group.group_set_id == gs.id))
            for (sec, name), n in sorted(derived.practical_groups.items()):
                if sec in secs:
                    session.add(
                        Group(
                            group_set_id=gs.id,
                            section_id=secs[sec],
                            name=name,
                            strength=n,
                            updated_by=actor.id,
                        )
                    )
        for sec_name, n in derived.section_strengths.items():
            row = session.scalar(
                select(SectionRow).where(SectionRow.cohort_id == c.id, SectionRow.name == sec_name)
            )
            if row is not None and row.strength != n:
                warnings.append(
                    f"Section {sec_name} had {row.strength} students; the sheet lists {n}."
                )
        _refresh(session, c)
        audit.record(
            session,
            actor,
            "derive_combinations",
            "class",
            c.id,
            f"{len(body.rows)} students aggregated",
        )
    return DeriveOut(
        combinations=checked.rows,
        practical_groups=[
            {"section": s, "group": g, "strength": n}
            for (s, g), n in sorted(derived.practical_groups.items())
        ],
        section_strengths=derived.section_strengths,
        section_outside=derived.section_outside,
        warnings=warnings,
    )


# ------------------------------------------------------------------ audiences
@router.post("/audience/compile", response_model=AudienceOut)
def compile_audience(
    body: AudienceIn, _: User = Depends(require_viewer), session: Session = DB
) -> AudienceOut:
    try:
        idx = unit_index(session, body.term_id)
    except TooManyUnits as exc:
        raise bad_request(str(exc)) from exc
    return AudienceOut(**describe(idx, evaluate(idx, body.audience)))
