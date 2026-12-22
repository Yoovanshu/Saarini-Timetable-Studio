"""The on-screen course plan: choose a class's subjects, for any programme and semester.

Depends on: db.models, domain.course_plan, io.importing.{course_plan_import,structure_import,
engine,specs,refs,tracker,structure_base}, services.tutorial_sync, messages. There is one code
path: the screen builds the same text rows the Course plan tab takes and hands them to
`structure_import` (the same checking, the same automatic groups, the same Undo record as an
upload), so the screen and the Excel tab can never disagree. This module only reads the term into
rows for the screen (`read_plan`) and turns the screen's rows back into import rows (`run_plan`).

A row has one of three states. `existing`: an offering the plan can write again exactly, so it can
be edited. `manual`: an offering set up by hand in Who teaches what that the plan cannot write
again; it is shown and never changed (a row that names the same subject is refused). `suggested`:
drafted from the courses' Programme and Semester (and the class's elective options), not saved yet.
Adding and updating only: a subject is removed in Who teaches what.

An `existing` row is edited by its id: only its three period numbers change (a missing one keeps
what the subject has), and the screen's `fingerprint` must still match, or someone changed it
meanwhile. The save is first tried in a savepoint that is rolled back (`_foresee`), which counts
what it would remove (`services.course_plan_removals`): a row that would remove locked or
published classes is an error, one that would remove placed classes needs `confirm_removals`.
A new subject is refused when its course already covers any class of the row.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    Lookup,
    Programme,
    SolverSettings,
)
from saarini.db.models import Section as SectionRow
from saarini.domain.course_plan import (
    PlanPeriods,
    WhoChoice,
    draft_items,
    resolve_periods,
    who_choices,
)
from saarini.io.importing import engine, structure_import
from saarini.io.importing.columns import parse_int
from saarini.io.importing.course_plan_import import (
    COURSE_PLAN,
    FORCED_OFFERINGS,
    PlanItem,
    PlanItemOut,
    _program_inputs,
    _sections_of,
    course_plan_items,
    course_plan_suggestions,
    manual_offering_ids,
    offerings_covering,
    root_cohort,
)
from saarini.io.importing.engine import ImportBlocked, ImportRequest
from saarini.io.importing.refs import norm
from saarini.io.importing.specs import COURSES
from saarini.io.importing.structure_base import _course_index
from saarini.messages import msg
from saarini.services import course_plan_removals as removals
from saarini.services import tutorial_sync
from saarini.services.course_plan_removals import Removes
from saarini.services.session_sync import batch_teacher_ids

PLAN_KEYS = [c.key for c in COURSE_PLAN.columns]
COURSE_KEYS = [
    "code",
    "name",
    "type",
    "programme",
    "semester",
    "lecture",
    "tutorial",
    "practical",
]
EXISTING, MANUAL, SUGGESTED = "existing", "manual", "suggested"


# ---------------------------------------------------------------------------- shapes
@dataclass
class ClassInfo:
    id: int
    name: str
    programme_id: int
    programme_code: str
    semester: int
    is_primary: bool
    sections: list[tuple[str, int]]
    has_tracks: bool


@dataclass
class ResolvedPeriods:
    lecture_periods: int
    tutorial_periods: int
    practical_periods: int
    practical_groups: int
    student_periods: int  # what one student attends in a week


@dataclass
class PlanRow:
    row_id: str
    state: str
    offering_id: int | None
    course_id: int | None
    code: str
    name: str
    class_ids: list[int]
    who: str
    lecture_groups: list[str]
    lecture_periods: int | None
    block_pattern: str
    tutorial_periods: int | None
    practical_periods: int | None
    practical_groups: int | None
    notes: str
    resolved: ResolvedPeriods
    manual_reason: str
    group_problems: list[str] = field(default_factory=list)  # why automatic groups are missing
    fingerprint: str = ""  # existing rows: changes when someone else changes the subject


@dataclass
class PlanView:
    term_id: int
    cohort_id: int
    classes: list[ClassInfo]
    rows: list[PlanRow]
    who_choices: list[WhoChoice]
    auto_defaults: dict[str, dict[str, Any]]
    tutorial_max: int
    uses_tracks: bool


@dataclass
class NewCourse:
    name: str
    code: str | None = None
    type: str = ""
    lecture_periods: int | None = None
    tutorial_periods: int | None = None
    practical_periods: int | None = None


@dataclass
class RowIn:
    course_id: int | None = None
    new_course: NewCourse | None = None
    class_ids: list[int] | None = None
    who: str = "All"
    lecture_groups: list[str] = field(default_factory=list)
    lecture_periods: int | None = None
    block_pattern: str = ""
    tutorial_periods: int | None = None
    practical_periods: int | None = None
    practical_groups: int | None = None
    notes: str = ""
    offering_id: int | None = None  # an edit of this existing subject: only the periods apply
    fingerprint: str | None = None  # what the screen read; must still match


@dataclass
class RowReport:
    index: int
    status: str  # new | update | unchanged | error
    errors: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    course_id: int | None = None
    offering_id: int | None = None
    new_course: bool = False
    resolved: ResolvedPeriods | None = None
    removes: Removes = field(default_factory=Removes)  # what saving would take away


@dataclass
class RunResult:
    rows: list[RowReport]
    summary: dict[str, int]
    undo: dict[str, Any] | None = None  # set by a commit
    wrote: bool = False  # a commit that had something to save


# ---------------------------------------------------------------------------- the class set
def class_set(session: Session, term_id: int, cohort_id: int) -> list[Cohort]:
    """The class and every class that attends lectures with it, the primary first."""
    cohorts = list(
        session.scalars(select(Cohort).where(Cohort.term_id == term_id).order_by(Cohort.id))
    )
    me = next((c for c in cohorts if c.id == cohort_id), None)
    if me is None:
        return []
    root = root_cohort(session, me)
    members = [c for c in cohorts if root_cohort(session, c).id == root.id]
    members.sort(key=lambda c: (c.id != root.id, c.id))
    return members


def _sections(session: Session, cohort: Cohort) -> list[tuple[str, int]]:
    return [
        (s.name, s.strength)
        for s in session.scalars(
            select(SectionRow)
            .where(SectionRow.cohort_id == cohort.id)
            .order_by(SectionRow.sort_order)
        )
        if not s.is_hidden
    ]


def _track_names(cohort: Cohort) -> list[str]:
    rules = ((cohort.track_rules or {}).get("tracks")) or {}
    return [f"Track {k[1:]}" for k in sorted(rules) if str(k)[:1] == "T" and str(k)[1:].isdigit()]


def _research_section(cohort: Cohort) -> str | None:
    rules = ((cohort.track_rules or {}).get("tracks")) or {}
    return next((e.get("section") for e in rules.values() if e.get("section")), None)


def _defaults_of(course: Course) -> tuple[int | None, int | None, int | None]:
    return (
        course.default_lecture_periods,
        course.default_tutorial_periods,
        course.default_practical_periods,
    )


def _resolved(p: PlanPeriods) -> ResolvedPeriods:
    return ResolvedPeriods(p.lecture, p.tutorial, p.practical, p.practical_groups, p.per_student)


def _int(text: str) -> int | None:
    try:
        return parse_int(text)
    except ValueError:
        return None


# ---------------------------------------------------------------------------- read
def read_plan(session: Session, term_id: int, cohort_id: int) -> PlanView:
    members = class_set(session, term_id, cohort_id)
    ids = {c.id for c in members}
    programmes = {p.id: p.code for p in session.scalars(select(Programme))}
    classes = [
        ClassInfo(
            c.id,
            c.display_name,
            c.programme_id,
            programmes.get(c.programme_id, ""),
            c.semester,
            i == 0,
            _sections(session, c),
            bool((c.track_rules or {}).get("tracks")),
        )
        for i, c in enumerate(members)
    ]
    items = course_plan_items(session, term_id)
    mine = [it for it in items if set(it.cohort_ids) & ids]
    rows = [_item_row(session, it, ids) for it in mine]
    problems: dict[int, list[str]] = {}
    for st in tutorial_sync.inspect_term(session, term_id):
        for text in st.problems:
            if text not in problems.setdefault(st.offering_id, []):
                problems[st.offering_id].append(text)
    for r in rows:
        r.group_problems = problems.get(r.offering_id or 0, [])
    drafts = [d for d in draft_items(_program_inputs(session, term_id)) if set(d.class_ids) == ids]
    courses = {c.id: c for c in session.scalars(select(Course))}
    for d in course_plan_suggestions(items, drafts, only_uncovered=False):
        course = courses[d.course_id]
        rows.append(
            PlanRow(
                row_id=f"c{course.id}",
                state=SUGGESTED,
                offering_id=None,
                course_id=course.id,
                code=course.code or "",
                name=course.name,
                class_ids=list(d.class_ids),
                who=d.who,
                lecture_groups=list(d.lecture_groups),
                lecture_periods=None,
                block_pattern="",
                tutorial_periods=None,
                practical_periods=None,
                practical_groups=None,
                notes="",
                resolved=_resolved(resolve_periods(_defaults_of(course), None, None, None, None)),
                manual_reason="",
            )
        )
    options = [
        o
        for c in members
        for o in session.scalars(select(ElectiveOption).where(ElectiveOption.cohort_id == c.id))
    ]
    names = {c.id: c.name for c in courses.values()}
    keyed: dict[str, str] = {}
    for o in sorted(options, key=lambda o: o.key):
        keyed.setdefault(o.key, names.get(o.course_id, ""))
    sections: list[str] = []
    for c in classes:
        sections += [n for n, _s in c.sections if n not in sections]
    tracks: list[str] = []
    for c in members:
        tracks += [t for t in _track_names(c) if t not in tracks]
    settings = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
    return PlanView(
        term_id=term_id,
        cohort_id=cohort_id,
        classes=classes,
        rows=rows,
        who_choices=who_choices(
            sections,
            list(keyed.items()),
            tracks,
            _research_section(members[0]) if members else None,
        ),
        auto_defaults={
            "tutorial": tutorial_sync.default_auto_group("tutorial"),
            "practical": tutorial_sync.default_auto_group("practical"),
        },
        tutorial_max=settings.tutorial_max if settings else 30,
        uses_tracks=bool(tracks),
    )


def fingerprint_of(session: Session, it: PlanItemOut) -> str:
    """A short hash of what the screen shows for a subject and of the revisions behind it: the
    exported row, the subject and its lecture groups (with their teachers). A save made from an
    older reading no longer matches."""
    off = it.offering
    lecture = session.scalar(
        select(Component).where(Component.offering_id == off.id, Component.kind == "lecture")
    )
    groups = [
        [b.id, b.rev, batch_teacher_ids(session, b.id)]
        for b in (
            session.scalars(
                select(Batch)
                .where(Batch.component_id == lecture.id)
                .order_by(Batch.sort_order, Batch.id)
            )
            if lecture
            else []
        )
    ]
    raw = json.dumps([it.row, off.id, off.rev, off.notes, groups], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _item_row(session: Session, it: PlanItemOut, set_ids: set[int]) -> PlanRow:
    """An offering of the set as a row: editable when the plan can write it again exactly."""
    off, course = it.offering, it.course
    outside = not set(it.cohort_ids) <= set_ids
    if it.row is not None and not outside:
        r = it.row
        lp, tp, pp, parts = _int(r[4]), _int(r[6]), _int(r[7]), _int(r[8])
        return PlanRow(
            row_id=f"o{off.id}",
            state=EXISTING,
            offering_id=off.id,
            course_id=course.id,
            code=course.code or "",
            name=course.name,
            class_ids=list(it.cohort_ids),
            who=r[2],
            lecture_groups=[g.strip() for g in r[3].split(";") if g.strip()],
            lecture_periods=lp,
            block_pattern=r[5],
            tutorial_periods=tp,
            practical_periods=pp,
            practical_groups=parts,
            notes=off.notes,
            resolved=_resolved(resolve_periods(_defaults_of(course), lp, tp, pp, parts)),
            manual_reason="",
            fingerprint=fingerprint_of(session, it),
        )
    reason = it.reason or "plan_manual_classes"
    comps = {
        c.kind: c
        for c in session.scalars(
            select(Component).where(Component.offering_id == off.id).order_by(Component.sort_order)
        )
    }
    lp = _batch_periods(session, comps.get("lecture"))
    tp = _batch_periods(session, comps.get("tutorial"))
    pp = _batch_periods(session, comps.get("practical"))
    parts = (comps["practical"].auto_group or {}).get("parts") if "practical" in comps else None
    return PlanRow(
        row_id=f"o{off.id}",
        state=MANUAL,
        offering_id=off.id,
        course_id=course.id,
        code=course.code or "",
        name=course.name,
        class_ids=list(it.cohort_ids),
        who="",
        lecture_groups=[],
        lecture_periods=lp,
        block_pattern="",
        tutorial_periods=tp,
        practical_periods=pp,
        practical_groups=parts,
        notes=off.notes,
        resolved=_resolved(PlanPeriods(lp or 0, tp or 0, pp or 0, parts or 0)),
        manual_reason=msg(reason),
    )


def _batch_periods(session: Session, comp: Component | None) -> int | None:
    if comp is None:
        return None
    if comp.auto_group:
        return int(comp.auto_group.get("periods") or 1)
    first = session.scalar(
        select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order, Batch.id)
    )
    return first.periods_per_week if first else None


# ---------------------------------------------------------------------------- write
def _course_label(course: Course) -> str:
    return course.code or course.name


def _type_key(session: Session, text: str) -> str | None:
    """The course type list entry a typed type means (by key or label), else None."""
    t = norm(text)
    for row in session.scalars(select(Lookup).where(Lookup.kind == "course_type")):
        if norm(row.key) == t or norm(row.label) == t:
            return row.key
    return None


def _plan_text(row: RowIn, label: str, names: list[str]) -> list[str]:
    def n(v: int | None) -> str:
        return "" if v is None else str(v)

    return [
        "; ".join(names),
        label,
        row.who.strip() or "All",
        "; ".join(g.strip() for g in row.lecture_groups if g.strip()),
        n(row.lecture_periods),
        row.block_pattern.strip(),
        n(row.tutorial_periods),
        n(row.practical_periods),
        n(row.practical_groups),
        row.notes,
    ]


def _covers_all(session: Session, who: str, primary: Cohort) -> bool:
    """True when "Who attends" means everyone, or every section, of the primary class."""
    text = who.strip().lower()
    if text in ("", "all"):
        return True
    m = re.match(r"^sections?\s+(.+)$", text)
    if not m:
        return False
    asked = {x for x in re.split(r"[+&,/\s]+", m.group(1)) if x}
    return asked == {name for name in _sections_of(session, primary)}


def _hint_missing(course: Course | None, primary: Cohort) -> bool:
    if course is None:
        return True
    return not any(
        h.get("programme_id") == primary.programme_id and h.get("semester") == primary.semester
        for h in course.programme_hints or []
    )


@dataclass
class _Prepared:
    pre_errors: dict[int, dict[str, str]]
    plan_rows: list[list[str]]  # text rows for the Course plan import
    plan_index: dict[int, int]  # my row index -> import row index
    course_rows: list[list[str]]  # text rows for the Courses import
    course_index: dict[int, int]  # my row index -> Courses import row index
    wanted: dict[int, int]  # import row index -> course id the screen meant
    forced: dict[int, int] = field(default_factory=dict)  # import row index -> offering id (edit)
    hints: set[int] = field(default_factory=set)  # import rows whose course gets the class's hint
    unchanged: dict[int, PlanItemOut] = field(default_factory=dict)  # my row index -> subject
    notes: dict[int, list[str]] = field(default_factory=dict)  # my row index -> warnings made here


def _edit_row(
    session: Session,
    row: RowIn,
    it: PlanItemOut | None,
    by_id: dict[int, Cohort],
) -> tuple[dict[str, str], list[str] | None]:
    """The checks and the text row for an edit of an existing subject: only the three period
    numbers come from the screen (a missing one keeps what the subject has); who attends, lecture
    groups, block pattern, practical groups and notes are the stored ones."""
    errors: dict[str, str] = {}
    if it is None:
        errors["_"] = msg("plan_stale")
    elif it.row is None:
        errors["_"] = msg("plan_manual_guard")
    elif not set(it.cohort_ids) <= set(by_id):
        errors["classes"] = msg("plan_class_outside")
    elif row.fingerprint != fingerprint_of(session, it):
        errors["_"] = msg("plan_stale")
    if errors or it is None or it.row is None:
        return errors, None
    text = list(it.row)
    for cell, value in (
        (4, row.lecture_periods),
        (6, row.tutorial_periods),
        (7, row.practical_periods),
    ):
        if value is not None:
            text[cell] = str(value)
    return errors, text


def _prepare(
    session: Session, members: list[Cohort], rows: list[RowIn], only: set[int]
) -> _Prepared:
    """Check what can be checked without writing and make the text rows. `only` limits it to
    those rows (a commit that skips the rows with problems)."""
    by_id = {c.id: c for c in members}
    order = {c.id: i for i, c in enumerate(members)}
    primary = members[0]
    prog = session.get(Programme, primary.programme_id)
    index = _course_index(session)
    courses = {c.id: c for c in session.scalars(select(Course))}
    items = {it.offering.id: it for it in course_plan_items(session, primary.term_id)}
    prep = _Prepared({}, [], {}, [], {}, {})
    seen_new: set[str] = set()
    for i, row in enumerate(rows):
        if i not in only:
            continue
        if row.offering_id is not None:
            it = items.get(row.offering_id)
            errors, text = _edit_row(session, row, it, by_id)
            if errors or it is None or text is None:
                prep.pre_errors[i] = errors
                continue
            if all(text[c] == it.row[c] for c in (4, 6, 7)):  # type: ignore[index]
                prep.unchanged[i] = it
                continue
            prep.plan_index[i] = len(prep.plan_rows)
            prep.wanted[len(prep.plan_rows)] = it.course.id
            prep.forced[len(prep.plan_rows)] = it.offering.id
            prep.plan_rows.append(text)
            continue
        errors: dict[str, str] = {}
        ids = row.class_ids or [c.id for c in members]
        if any(cid not in by_id for cid in ids):
            errors["classes"] = msg("plan_class_outside")
        marks = primary.id in ids and _covers_all(session, row.who, primary)
        label = ""
        warns: list[str] = []
        course: Course | None = None
        if row.new_course is not None:
            nc = row.new_course
            name = " ".join(nc.name.split())
            code = " ".join((nc.code or "").split()).upper()
            if not name:
                errors["course"] = msg("plan_pick_course")
            elif norm(name) in index or (code and norm(code) in index):
                errors["course"] = msg("plan_new_exists")
            elif norm(name) in seen_new or (code and norm(code) in seen_new):
                errors["course"] = msg("plan_new_repeats")
            ctype = ""
            if nc.type.strip():
                ctype = _type_key(session, nc.type) or ""
                if not ctype:
                    errors["type"] = msg("plan_new_type")
            if not errors:
                seen_new.add(norm(name))
                if code:
                    seen_new.add(norm(code))
                label = code or name
                prep.course_index[i] = len(prep.course_rows)
                prep.course_rows.append(
                    [
                        code,
                        name,
                        ctype,
                        prog.code if prog and marks else "",
                        str(primary.semester) if marks else "",
                        *(
                            "" if v is None else str(v)
                            for v in (nc.lecture_periods, nc.tutorial_periods, nc.practical_periods)
                        ),
                    ]
                )
        elif row.course_id is None:
            errors["course"] = msg("plan_pick_course")
        else:
            course = courses.get(row.course_id)
            if course is None:
                errors["course"] = msg("plan_course_gone")
            else:
                label = _course_label(course)
                if offerings_covering(session, primary.term_id, course.id, set(ids)):
                    errors["course"] = msg("plan_class_has_course")
        if errors:
            prep.pre_errors[i] = errors
            continue
        names = [by_id[cid].display_name for cid in sorted(ids, key=lambda x: order[x])]
        prep.plan_index[i] = len(prep.plan_rows)
        prep.plan_rows.append(_plan_text(row, label, names))
        if row.new_course is None and row.course_id is not None:
            prep.wanted[len(prep.plan_rows) - 1] = row.course_id
        if marks and (row.new_course is not None or _hint_missing(course, primary)):
            if row.new_course is None:
                prep.hints.add(len(prep.plan_rows) - 1)
            warns.append(
                msg(
                    "plan_hint_next", programme=prog.code if prog else "", semester=primary.semester
                )
            )
        if warns:
            prep.notes[i] = warns
    return prep


def _request(
    headers: list[str], rows: list[list[str]], keys: list[str], skip: bool
) -> ImportRequest:
    return ImportRequest(
        headers=headers,
        rows=rows,
        mapping={i: k for i, k in enumerate(keys)},
        mode="upsert",
        skip_errors=skip,
    )


def _guard_for(wanted: dict[int, int], forced: dict[int, int], hints: set[int]) -> Any:
    def guard(session: Session, term_id: int, plan: list[PlanItem]) -> None:
        manual = manual_offering_ids(session, term_id)
        for p in plan:
            idx = p.res.index
            if idx in forced:
                p.keep_shape = True  # the screen changes the periods and nothing else
                if p.placed_warning in p.res.warnings:
                    p.res.warnings.remove(p.placed_warning)  # the screen counts what goes
                if p.existing is None or p.existing.id != forced[idx]:
                    p.res.errors["_"] = msg("plan_stale")
                    p.res.status = "error"
                    continue
            elif p.existing is not None:  # a new subject never lands on an existing one
                p.res.errors["course"] = msg("plan_class_has_course")
                p.res.status = "error"
                continue
            if p.existing is not None and p.existing.id in manual:
                p.res.errors["_"] = msg("plan_manual_guard")
                p.res.status = "error"
            elif idx in wanted and wanted[idx] != p.course.id:
                p.res.errors["course"] = msg("plan_course_mixed")
                p.res.status = "error"
            elif idx in hints:
                p.add_hint = True

    return guard


def _execute(
    session: Session,
    term_id: int,
    members: list[Cohort],
    rows: list[RowIn],
    only: set[int],
    actor_id: int | None,
    write: bool,
) -> tuple[RunResult, _Prepared]:
    """Create the new courses, then check (and when `write`, save) the plan rows. Always run
    inside a savepoint or a request that rolls back when `write` is False."""
    prep = _prepare(session, members, rows, only)
    reports = {i: RowReport(i, "error", errors=dict(e)) for i, e in prep.pre_errors.items()}
    summary = {
        "new": 0,
        "update": 0,
        "unchanged": len(prep.unchanged),
        "skip": 0,
        "error": len(prep.pre_errors),
        "delete": 0,
    }
    for i, it in prep.unchanged.items():
        cells = it.row or []
        got = resolve_periods(
            _defaults_of(it.course), _int(cells[4]), _int(cells[6]), _int(cells[7]), _int(cells[8])
        )
        reports[i] = RowReport(
            i,
            "unchanged",
            course_id=it.course.id,
            offering_id=it.offering.id,
            resolved=_resolved(got),
        )
    undo_parts: list[tuple[str, dict[str, Any]]] = []
    made: set[int] = set()
    if prep.course_rows:
        creq = _request(
            [
                "Code",
                "Name",
                "Type",
                "Programme",
                "Semester",
                "Lecture periods",
                "Tutorial periods",
                "Practical periods",
            ],
            prep.course_rows,
            COURSE_KEYS,
            False,
        )
        creq.mode = "add"
        an = engine.analyse(session, COURSES, creq)
        bad = {r.index for r in an.rows if r.status == "error"}
        if bad:
            for mine, ci in prep.course_index.items():
                if ci in bad:
                    res = next(r for r in an.rows if r.index == ci)
                    reports[mine] = RowReport(mine, "error", errors=dict(res.errors))
                    summary["error"] += 1
                    prep.plan_index.pop(mine)  # this row is not checked or saved
            keep = [(m, ci) for m, ci in prep.course_index.items() if ci not in bad]
            creq.rows = [prep.course_rows[ci] for _m, ci in keep]
            prep.course_index = {m: n for n, (m, _ci) in enumerate(keep)}
        if creq.rows:
            _s, undo = engine.commit(session, COURSES, creq, actor_id)
            undo_parts.append(("courses", undo))
            made = set(prep.course_index)
    # the plan rows still standing, in order
    live = sorted(prep.plan_index.items())
    text = [prep.plan_rows[pi] for _m, pi in live]
    wanted = {n: prep.wanted[pi] for n, (_m, pi) in enumerate(live) if pi in prep.wanted}
    forced = {n: prep.forced[pi] for n, (_m, pi) in enumerate(live) if pi in prep.forced}
    hints = {n for n, (_m, pi) in enumerate(live) if pi in prep.hints}
    mine_of = {n: m for n, (m, _pi) in enumerate(live)}
    req = _request([c.label for c in COURSE_PLAN.columns], text, PLAN_KEYS, False)
    guard = _guard_for(wanted, forced, hints)
    token = FORCED_OFFERINGS.set(forced)
    try:
        a = structure_import.analyse(session, "course_plan", term_id, req, guard)
        plan_by_row = {p.res.index: p for p in a["plan"]}
        for res in a["rows"]:
            m = mine_of[res.index]
            item = plan_by_row.get(res.index)
            status = "error" if res.errors else res.status
            reports[m] = RowReport(
                m,
                status,
                dict(res.errors),
                list(res.warnings),
                item.course.id if item else None,
                res.match_id,
                m in made,
                _resolved(
                    resolve_periods(
                        _defaults_of(item.course),
                        item.rec.get("lecture_periods"),
                        item.rec.get("tutorial_periods"),
                        item.rec.get("practical_periods"),
                        item.rec.get("practical_groups"),
                    )
                )
                if item
                else None,
            )
        for k in ("new", "update", "unchanged", "skip", "error"):
            summary[k] += a["summary"][k]
        summary["courses_new"] = len(made)
        for m, extra in prep.notes.items():
            if m in reports and reports[m].status != "error":
                reports[m].warnings += [w for w in extra if w not in reports[m].warnings]
        result = RunResult([reports[i] for i in sorted(reports)], summary)
        if write and text:
            _s, tracked_undo = structure_import.commit(
                session, "course_plan", term_id, req, actor_id, guard
            )
            undo_parts.append(("course_plan", tracked_undo))
            result.undo = (
                tracked_undo
                if len(undo_parts) == 1
                else {"workbook": True, "parts": undo_parts, "term_id": term_id}
            )
            result.wrote = True
            _fill_offering_ids(session, term_id, result, rows, members)
    finally:
        FORCED_OFFERINGS.reset(token)
    return result, prep


def _fill_offering_ids(
    session: Session, term_id: int, result: RunResult, rows: list[RowIn], members: list[Cohort]
) -> None:
    items = {
        (it.course.id, it.cohort_ids[0] if it.cohort_ids else 0): it.offering.id
        for it in course_plan_items(session, term_id)
    }
    first = members[0].id
    for r in result.rows:
        if r.status in ("error", "unchanged") or r.course_id is None:
            continue
        ids = rows[r.index].class_ids or [c.id for c in members]
        ordered = [c.id for c in members if c.id in ids]
        r.offering_id = items.get((r.course_id, ordered[0] if ordered else first), r.offering_id)


def _foresee(
    session: Session,
    term_id: int,
    members: list[Cohort],
    rows: list[RowIn],
    dry: RunResult,
    actor_id: int | None,
) -> None:
    """Run the save for real inside a savepoint that is rolled back, to say what it would take
    away (placed classes, group teachers) and which groups a new subject cannot get. A row that
    would remove locked or published classes becomes an error; one that would remove placed
    classes gets a warning."""
    ok = {r.index for r in dry.rows if r.status in ("new", "update")}
    if not ok:
        return
    snap = removals.snapshot(session, {o for i in ok if (o := rows[i].offering_id) is not None})
    nested = session.begin_nested()
    try:
        sim, _prep = _execute(session, term_id, members, rows, ok, actor_id, write=True)
        gone = removals.measure(session, snap)
        problems: dict[int, list[str]] = {}
        for st in tutorial_sync.inspect_term(session, term_id):
            problems.setdefault(st.offering_id, []).extend(st.problems)
    finally:
        nested.rollback()
    made = {r.index: r.offering_id for r in sim.rows}
    for r in dry.rows:
        if r.index not in ok:
            continue
        source = rows[r.index]
        if source.offering_id is not None:
            r.removes = gone.get(source.offering_id, Removes())
            if r.removes.locked or r.removes.published:
                r.status = "error"
                r.errors["_"] = msg("plan_removes_locked")
                dry.summary["update"] -= 1
                dry.summary["error"] += 1
            elif r.removes.placed:
                n = r.removes.placed
                r.warnings.append(
                    msg("plan_removes_placed", n=n, classes="class" if n == 1 else "classes")
                )
        else:
            for text in problems.get(made.get(r.index) or 0, []):
                if text not in r.warnings:
                    r.warnings.append(text)


def run_plan(
    session: Session,
    term_id: int,
    cohort_id: int,
    rows: list[RowIn],
    skip_errors: bool,
    actor_id: int | None,
    commit: bool,
    confirm_removals: bool = False,
    before_write: Callable[[], None] | None = None,
) -> RunResult:
    """Preview (nothing is written) or commit the rows of one class set.

    The rows are checked first, then the save is tried inside a savepoint that is rolled back,
    so the report can say what it would remove. A commit with rows that have problems is
    refused unless the caller chose to skip them; one that would remove placed classes is
    refused unless `confirm_removals`. `before_write` runs just before anything is saved (the
    backup), and not at all when nothing would change. The good rows are written through
    `structure_import.commit`, which also rebuilds the automatic groups."""
    members = class_set(session, term_id, cohort_id)
    everything = set(range(len(rows)))
    nested = session.begin_nested()
    try:
        dry, _prep = _execute(session, term_id, members, rows, everything, actor_id, write=False)
    finally:
        nested.rollback()
    _foresee(session, term_id, members, rows, dry, actor_id)
    if not commit:
        return dry
    bad = {r.index for r in dry.rows if r.status == "error"}
    if bad and not skip_errors:
        raise ImportBlocked(msg("plan_blocked"))
    good = everything - bad
    if not good:
        raise ImportBlocked(msg("plan_blocked"))
    writing = [r for r in dry.rows if r.index in good and r.status in ("new", "update")]
    if any(r.removes.placed for r in writing) and not confirm_removals:
        raise ImportBlocked(msg("plan_confirm_removals"))
    if writing and before_write is not None:
        before_write()
    final, _prep = _execute(session, term_id, members, rows, good, actor_id, write=True)
    by_index = {r.index: r for r in final.rows}
    for r in dry.rows:  # what the dry run foresaw stays on the report
        got = by_index.get(r.index)
        if got is not None:
            got.removes = r.removes
            got.warnings += [w for w in r.warnings if w not in got.warnings]
    final.rows = [by_index.get(r.index, r) for r in dry.rows]
    final.summary["error"] = len(bad)
    return final
