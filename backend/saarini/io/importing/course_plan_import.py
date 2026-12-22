"""The Course plan and Teacher allocation tabs.

Depends on: db.models, domain.{combos,sessions,course_plan}, io.importing.{structure_base,
columns,refs,tracker,engine}, services.tutorial_sync. The course plan says, for each course and
set of classes sitting together, who attends, how the lecture is divided, and how many periods of
tutorial and practical it has; tutorials and practicals become automatic groups. Teacher
allocation puts names on lecture groups and tutorial lists without moving anything in the
timetable. Both tabs can be uploaded again and again: they update, they do not duplicate.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import process
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    Group,
    GroupSet,
    Hall,
    Offering,
    Placement,
    Programme,
    SolverSettings,
    Teacher,
)
from saarini.db.models import Section as SectionRow
from saarini.db.models import Session as SessionRow
from saarini.db.models.rules import DEFAULT_CAPACITY_TOLERANCE
from saarini.domain.course_plan import (
    DraftClass,
    DraftCourse,
    DraftInputs,
    DraftItem,
    DraftOption,
    draft_items,
    resolve_periods,
)
from saarini.domain.names import tokens
from saarini.domain.sessions import parse_pattern
from saarini.io.importing.columns import Column, enum_parser, parse_int
from saarini.io.importing.engine import RowResult
from saarini.io.importing.refs import RefContext, norm
from saarini.io.importing.structure_base import (
    StructSpec,
    _course_index,
    course_error,
    parse_audience_text,
)
from saarini.io.importing.tracker import Tracker
from saarini.messages import msg
from saarini.services import tutorial_sync
from saarini.services.term_compile import roman

PART_ENUM = enum_parser(
    {
        "lecture": ["Lecture", "L"],
        "tutorial": ["Tutorial", "T", "Tut"],
        "practical": ["Practical", "P", "Lab"],
    }
)


def _split(text: str | None, sep: str = ";") -> list[str]:
    return [p.strip() for p in re.split(rf"[{sep}\n]", text or "") if p.strip()]


def _parse_names(v: str) -> list[str]:
    return _split(v)


# ------------------------------------------------------------------ classes by name
def class_index(session: Session, term_id: int) -> dict[str, Cohort]:
    """Class names as a spreadsheet writes them: the display name, or the programme code or name
    followed by the semester in Roman or ordinary numbers."""
    progs = {p.id: p for p in session.scalars(select(Programme))}
    out: dict[str, Cohort] = {}
    for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id)):
        out[norm(c.display_name)] = c
        p = progs.get(c.programme_id)
        for label in filter(None, (p.code, p.name) if p else ()):
            for sem in (roman(c.semester), str(c.semester)):
                for word in ("sem", "semester"):
                    out.setdefault(norm(f"{label} {word} {sem}"), c)
                out.setdefault(norm(f"{label} {sem}"), c)
    return out


def _find_classes(
    texts: list[str], index: dict[str, Cohort], res: RowResult, key: str
) -> list[Cohort]:
    found: list[Cohort] = []
    for t in texts:
        c = index.get(norm(t))
        if c is None:
            names = sorted({x.display_name for x in index.values()})
            res.errors[key] = (
                f"No class called “{t}”. This term has: {', '.join(names) or 'no classes yet'}."
            )
            return []
        if c not in found:
            found.append(c)
    return found


# ------------------------------------------------------------------ course plan
@dataclass
class PlanItem:
    res: RowResult
    rec: dict[str, Any]
    cohorts: list[Cohort]
    course: Course
    audience: dict[str, Any]
    lecture: list[tuple[str, dict[str, Any] | None]]  # (batch name, audience or None = whole)
    lecture_periods: int
    block_pattern: str
    tutorial_periods: int
    practical_periods: int
    practical_parts: int
    existing: Offering | None = None
    keep_shape: bool = False  # an edit from the screen: only the three period numbers change
    add_hint: bool = False  # mark the course for the class's programme and semester (screen only)
    placed_warning: str = ""  # the warning added for placed classes (the screen words its own)


# The screen edits a subject by its id: `{row index: offering id}`, set around an analysis by
# `services.course_plan_screen` so the row cannot land on another offering of the same course.
FORCED_OFFERINGS: ContextVar[dict[int, int]] = ContextVar("plan_forced_offerings")


def _covered(off: Offering) -> list[int]:
    return [
        int(t["cohort"])
        for t in (off.audience or {}).get("any") or []
        if t.get("cohort") is not None
    ]


def offerings_covering(
    session: Session, term_id: int, course_id: int, class_ids: set[int]
) -> list[Offering]:
    """The offerings of this course in the term that cover any of these classes, oldest first."""
    return [
        o
        for o in session.scalars(
            select(Offering)
            .where(Offering.term_id == term_id, Offering.course_id == course_id)
            .order_by(Offering.id)
        )
        if class_ids & set(_covered(o))
    ]


def _find_existing(
    session: Session, term_id: int, course_id: int, kept: list[Cohort], forced: int | None
) -> tuple[Offering | None, bool]:
    """(the offering this row updates, ambiguous). Found by course and any class of the row, in
    any order, however the offering was made; an offering that starts with the row's first class
    wins. When several fit and none is clearly the one, nothing is guessed."""
    if forced is not None:
        return session.get(Offering, forced), False
    cover = offerings_covering(session, term_id, course_id, {c.id for c in kept})
    if not cover:
        return None, False
    first = [o for o in cover if _covered(o)[0] == kept[0].id]
    if len(first) == 1:
        return first[0], False
    if not first and len(cover) == 1:
        return cover[0], False
    return None, True


def _placed_count(session: Session, offering_id: int) -> int:
    return (
        session.scalar(
            select(func.count(Placement.id))
            .join(SessionRow, Placement.session_id == SessionRow.id)
            .join(Batch, SessionRow.batch_id == Batch.id)
            .join(Component, Batch.component_id == Component.id)
            .where(Component.offering_id == offering_id)
        )
        or 0
    )


def _sections_of(session: Session, cohort: Cohort) -> dict[str, str]:
    return {
        s.name.lower(): s.name
        for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id))
        if not s.is_hidden
    }


def _class_term(
    session: Session, cohort: Cohort, who: str, res: RowResult
) -> dict[str, Any] | None:
    """The audience term for one class from the Who text; None when it does not apply there."""
    term = parse_audience_text(who, cohort, session)["any"][0]
    if term.get("electives"):
        keys = {
            o.key.lower()
            for o in session.scalars(
                select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)
            )
        }
        have = [e for e in term["electives"] if e.lower() in keys]
        if not have:
            res.warnings.append(
                f"{cohort.display_name} does not offer {', '.join(term['electives'])}."
            )
            return None
        term["electives"] = have
    if term.get("tracks"):
        rules = (cohort.track_rules or {}).get("tracks") or {}
        have = [t for t in term["tracks"] if t in rules]
        if not have:
            res.warnings.append(f"{cohort.display_name} has no such track.")
            return None
        term["tracks"] = have
    if term.get("sections"):
        sections = _sections_of(session, cohort)
        mine = [sections[s.lower()] for s in term["sections"] if s.lower() in sections]
        if not mine:
            res.warnings.append(
                f"{cohort.display_name} has no section {'+'.join(term['sections'])}."
            )
            return None
        term["sections"] = mine
    return term


def course_plan_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    classes = class_index(session, term_id)
    courses = _course_index(session)
    by_id = {c.id: c for c in session.scalars(select(Course))}
    plan: list[PlanItem] = []
    seen: set[tuple[int, int]] = set()
    stored: dict[int, PlanItemOut] = {}  # the rows the term exports as, read when first needed
    for _i, rec, res in rows:
        if res.errors:
            res.status = "error"
            continue
        cohorts = _find_classes(_split(rec["classes"]), classes, res, "classes")
        course_id = courses.get(norm(rec.get("course") or ""))
        if course_id is None:
            res.errors["course"] = course_error(rec.get("course") or "", courses)
        if res.errors or not cohorts or course_id is None:
            res.status = "error"
            continue
        course = by_id[course_id]
        # who attends, per class
        terms: list[dict[str, Any]] = []
        kept: list[Cohort] = []
        try:
            for c in cohorts:
                term = _class_term(session, c, rec.get("who") or "", res)
                if term is not None:
                    terms.append(term)
                    kept.append(c)
        except ValueError as exc:
            res.errors["who"] = str(exc)
        if not terms and "who" not in res.errors:
            res.errors["who"] = "No class in the list matches this Who."
        # lecture groups
        lecture: list[tuple[str, dict[str, Any] | None]] = []
        groups = _split(rec.get("lecture_groups"))
        if groups and terms:
            for gi, g in enumerate(groups, start=1):
                letters = [
                    x.strip().removeprefix("Section ").strip() for x in re.split(r"[+&/]", g)
                ]
                letters = [x for x in letters if x]
                gterms: list[dict[str, Any]] = []
                for term, c in zip(terms, kept, strict=True):
                    have = _sections_of(session, c)
                    asked = {s.lower() for s in term.get("sections") or have.values()}
                    mine = [
                        have[x.lower()] for x in letters if x.lower() in have and x.lower() in asked
                    ]
                    if mine:
                        gterms.append({**term, "sections": mine})
                if not gterms:
                    res.errors["lecture_groups"] = (
                        f"Lecture group “{g}” matches no section of the classes listed."
                    )
                    break
                name = f"Section {letters[0]}" if len(letters) == 1 else f"Group {gi}"
                lecture.append((name, {"any": gterms}))
        else:
            lecture = [("Whole class", None)]
        got = resolve_periods(
            (
                course.default_lecture_periods,
                course.default_tutorial_periods,
                course.default_practical_periods,
            ),
            rec.get("lecture_periods"),
            rec.get("tutorial_periods"),
            rec.get("practical_periods"),
            rec.get("practical_groups"),
        )
        lp, tp, pp, parts = got.lecture, got.tutorial, got.practical, got.practical_groups
        if not got.any:
            res.errors["lecture_periods"] = (
                "This course has no periods. Fill in its periods here or in the Courses tab."
            )
        try:
            if lp:
                parse_pattern(rec.get("block_pattern") or "auto", lp)
        except ValueError as exc:
            res.errors["block_pattern"] = str(exc)
        key = (kept[0].id if kept else 0, course_id)
        if key in seen:
            res.errors["_"] = "This course and first class appear twice."
        seen.add(key)
        if res.errors:
            res.status = "error"
            continue
        audience = {"any": terms}
        existing, ambiguous = _find_existing(
            session, term_id, course_id, kept, FORCED_OFFERINGS.get({}).get(res.index)
        )
        if ambiguous:
            res.errors["course"] = msg("plan_course_twice")
            res.status = "error"
            continue
        if existing is not None:
            res.status, res.match_id, res.match_label = "update", existing.id, course.name
        placed_warning = _placed_warning(session, term_id, existing, rec, got, stored)
        if placed_warning:
            res.warnings.append(placed_warning)
        plan.append(
            PlanItem(
                res,
                rec,
                kept,
                course,
                audience,
                lecture,
                lp,
                rec.get("block_pattern") or "auto",
                tp,
                pp,
                parts,
                existing,
                placed_warning=placed_warning,
            )
        )
    return plan


def _placed_warning(
    session: Session,
    term_id: int,
    existing: Offering | None,
    rec: dict[str, Any],
    got: Any,
    stored: dict[int, PlanItemOut],
) -> str:
    """A sentence for a row that changes a subject with placed classes (the Excel tab's warning;
    the screen counts exactly what would go and words its own)."""
    if existing is None:
        return ""
    n = _placed_count(session, existing.id)
    if n == 0:
        return ""
    if not stored:
        stored.update({it.offering.id: it for it in course_plan_items(session, term_id)})
    it = stored.get(existing.id)
    if it is not None and it.row is not None:
        cells = it.row
        groups = "; ".join(_split(rec.get("lecture_groups")))
        same = (
            groups == cells[3]
            and str(got.lecture) == cells[4]
            and str(got.tutorial) == cells[6]
            and str(got.practical) == cells[7]
            and (not got.practical or str(got.practical_groups) == (cells[8] or "2"))
        )
        if same:
            return ""
    return msg("plan_placed_excel", n=n, classes="class" if n == 1 else "classes")


def _auto_config(
    kind: str, periods: int, parts: int, previous: dict[str, Any] | None
) -> dict[str, Any]:
    cfg = tutorial_sync.default_auto_group(kind)
    if previous:
        cfg.update(previous)  # keep what the office set: teacher lists, limits, switches
    cfg["periods"] = periods
    if kind == "practical":
        cfg["parts"] = parts
    return cfg


def _drop_component(session: Session, comp: Component, tr: Tracker) -> None:
    for b in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
        for bt in session.scalars(select(BatchTeacher).where(BatchTeacher.batch_id == b.id)):
            tr.delete(session, bt)
        tr.delete(session, b)
    tr.delete(session, comp)


def course_plan_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for p in plan:
        if p.res.status == "error" or (p.existing is not None and mode == "add"):
            continue
        off = p.existing
        if p.add_hint:  # only the screen asks for this, only for a new subject
            _ensure_hint(session, p, tr)
        if off is None:
            off = tr.add(
                session,
                Offering(
                    term_id=term_id,
                    course_id=p.course.id,
                    audience=p.audience,
                    notes=p.rec.get("notes") or "",
                    updated_by=actor_id,
                ),
            )
        elif not p.keep_shape:
            tr.change(off, {"audience": p.audience})
        comps = {
            c.kind: c
            for c in session.scalars(
                select(Component)
                .where(Component.offering_id == off.id)
                .order_by(Component.sort_order)
            )
        }
        _apply_lecture(session, off, comps.get("lecture"), p, tr, actor_id)
        for order, kind, periods in (
            (1, "tutorial", p.tutorial_periods),
            (2, "practical", p.practical_periods),
        ):
            comp = comps.get(kind)
            if periods <= 0:
                if comp is not None and comp.auto_group:
                    _drop_component(session, comp, tr)
                continue
            if comp is not None and not comp.auto_group:
                p.res.warnings.append(f"Its {kind} groups are set by hand; left as they are.")
                continue
            cfg = _auto_config(kind, periods, p.practical_parts, comp.auto_group if comp else None)
            if comp is None:
                tr.add(
                    session,
                    Component(
                        offering_id=off.id,
                        kind=kind,
                        chain_batches=kind == "practical",
                        auto_group=cfg,
                        sort_order=order,
                        updated_by=actor_id,
                        required_features=[],
                    ),
                )
            else:
                tr.change(comp, {"auto_group": cfg})


def root_cohort(session: Session, cohort: Cohort) -> Cohort:
    """The class a set of classes sits with: follow "attends lectures with" to its end."""
    seen = {cohort.id}
    while cohort.lectures_with is not None and cohort.lectures_with not in seen:
        nxt = session.get(Cohort, cohort.lectures_with)
        if nxt is None:
            break
        cohort = nxt
        seen.add(cohort.id)
    return cohort


def _ensure_hint(session: Session, p: PlanItem, tr: Tracker) -> None:
    """A course in the plan carries the programme and semester of the class set it is taught to,
    so next term's draft suggests it again. Hints that are already there are kept."""
    primary = root_cohort(session, p.cohorts[0])
    hints = list(p.course.programme_hints or [])
    if any(
        h.get("programme_id") == primary.programme_id and h.get("semester") == primary.semester
        for h in hints
    ):
        return
    hints.append({"programme_id": primary.programme_id, "semester": primary.semester})
    tr.change(p.course, {"programme_hints": hints})


def _apply_lecture(
    session: Session,
    off: Offering,
    comp: Component | None,
    p: PlanItem,
    tr: Tracker,
    actor_id: int | None,
) -> None:
    if p.lecture_periods <= 0:
        if comp is not None:
            _drop_component(session, comp, tr)
        return
    if comp is None:
        comp = tr.add(
            session,
            Component(
                offering_id=off.id,
                kind="lecture",
                sort_order=0,
                updated_by=actor_id,
                required_features=[],
            ),
        )
    assert comp is not None
    have = {
        norm(b.name): b
        for b in session.scalars(
            select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order)
        )
    }
    for order, (name, audience) in enumerate(p.lecture):
        values = {
            "audience": audience,
            "periods_per_week": p.lecture_periods,
            "block_pattern": p.block_pattern,
            "sort_order": order,
        }
        b = have.pop(norm(name), None)
        if b is None:
            b = tr.add(
                session, Batch(component_id=comp.id, name=name, updated_by=actor_id, **values)
            )
        elif p.keep_shape:  # the screen changes the number of periods and nothing else
            tr.change(b, {"periods_per_week": p.lecture_periods})
        else:
            tr.change(b, values)
    if p.keep_shape:
        return
    for b in have.values():  # lecture groups the plan no longer has
        for bt in session.scalars(select(BatchTeacher).where(BatchTeacher.batch_id == b.id)):
            tr.delete(session, bt)
        tr.delete(session, b)


# ------------------------------------------------------------------ export and draft
def largest_hall(session: Session) -> int | None:
    """The capacity of the biggest active hall that lectures can use (None when there is none).
    A hall kept for extra tutorials does not count."""
    caps = [
        h.capacity
        for h in session.scalars(
            select(Hall).where(Hall.is_active.is_(True), Hall.reserved_for_tutorials.is_(False))
        )
    ]
    return max(caps, default=None)


def capacity_tolerance(session: Session, term_id: int) -> float:
    """The term's Rules tolerance for a hall that is a little short (the default when the term
    has no settings yet, as the solver reads it)."""
    row = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
    return row.capacity_tolerance if row else DEFAULT_CAPACITY_TOLERANCE


def _program_inputs(session: Session, term_id: int) -> DraftInputs:
    cohorts = list(
        session.scalars(select(Cohort).where(Cohort.term_id == term_id).order_by(Cohort.id))
    )
    inputs = DraftInputs()
    for c in cohorts:
        secs = tuple(
            (s.name, s.strength)
            for s in session.scalars(
                select(SectionRow)
                .where(SectionRow.cohort_id == c.id)
                .order_by(SectionRow.sort_order)
            )
            if not s.is_hidden
        )
        rules = c.track_rules or {}
        research = next(
            (e.get("section") for e in (rules.get("tracks") or {}).values() if e.get("section")),
            None,
        )
        inputs.classes.append(
            DraftClass(
                c.id,
                c.display_name,
                c.programme_id,
                c.semester,
                secs,
                bool(rules.get("tracks")),
                research,
                c.lectures_with,
            )
        )
        for o in session.scalars(select(ElectiveOption).where(ElectiveOption.cohort_id == c.id)):
            inputs.options.append(DraftOption(c.id, o.key, o.course_id, o.enrolled))
    for course in session.scalars(select(Course).where(Course.is_active.is_(True))):
        hints = tuple(
            (int(h["programme_id"]), h.get("semester"))
            for h in course.programme_hints or []
            if h.get("programme_id") is not None
        )
        inputs.courses.append(
            DraftCourse(
                course.id,
                course.code or "",
                course.name,
                course.type,
                hints,
                course.default_lecture_periods or 0,
            )
        )
    inputs.largest_hall = largest_hall(session)
    inputs.capacity_tolerance = capacity_tolerance(session, term_id)
    # real numbers beat subject totals: sum the codes that take each key
    listed: dict[tuple[int, str], int] = {}
    for gs in session.scalars(
        select(GroupSet)
        .join(Cohort, GroupSet.cohort_id == Cohort.id)
        .where(Cohort.term_id == term_id, GroupSet.kind == "combinations")
    ):
        for g in session.scalars(select(Group).where(Group.group_set_id == gs.id)):
            for e in g.electives or []:
                listed[(gs.cohort_id, e)] = listed.get((gs.cohort_id, e), 0) + (g.strength or 0)
    inputs.options = [
        DraftOption(o.cohort_id, o.key, o.course_id, listed.get((o.cohort_id, o.key)) or o.students)
        for o in inputs.options
    ]
    return inputs


def _terms_without_class(audience: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: v for k, v in t.items() if k != "cohort"} for t in audience.get("any") or []]


def _reproducible(off: Offering, batches: list[Batch]) -> bool:
    """True when the importer would rebuild exactly these lecture groups from the row we would
    export: one whole-class batch, or groups named by their sections (`Section A`, `Group 2`)
    whose students are the offering's own terms narrowed to the same sections in every class."""
    if not batches:
        return True
    if len(batches) == 1 and not batches[0].audience:
        return batches[0].name == "Whole class"
    base = {
        t.get("cohort"): {k: v for k, v in t.items() if k not in ("cohort", "sections")}
        for t in (off.audience or {}).get("any") or []
    }
    for i, b in enumerate(batches, start=1):
        terms = (b.audience or {}).get("any") or []
        letters = [tuple(t.get("sections") or ()) for t in terms]
        if not terms or not letters[0] or len(set(letters)) != 1:
            return False
        if b.name != (f"Section {letters[0][0]}" if len(letters[0]) == 1 else f"Group {i}"):
            return False
        if any(
            {k: v for k, v in t.items() if k not in ("cohort", "sections")}
            != base.get(t.get("cohort"))
            for t in terms
        ):
            return False
    return True


@dataclass
class PlanItemOut:
    """One offering of a term seen from the course plan: the row it exports as, or why it cannot
    (`reason` is a messages.py key; a row the plan cannot rebuild exactly is never changed)."""

    offering: Offering
    course: Course
    cohort_ids: tuple[int, ...]
    row: list[str] | None
    reason: str = ""


def course_plan_items(session: Session, term_id: int) -> list[PlanItemOut]:
    """Every offering of the term that names a class and a course, in offering order."""
    from saarini.io.importing.structure_import import audience_to_text

    names = {
        c.id: c.display_name
        for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
    }
    out: list[PlanItemOut] = []
    for off in session.scalars(
        select(Offering).where(Offering.term_id == term_id).order_by(Offering.id)
    ):
        terms = (off.audience or {}).get("any") or []
        course = session.get(Course, off.course_id)
        if not terms or course is None:
            continue
        ids = tuple(dict.fromkeys(int(t["cohort"]) for t in terms if t.get("cohort") in names))
        if any(t.get("cohort") not in names for t in terms):
            out.append(PlanItemOut(off, course, ids, None, "plan_manual_classes"))
            continue
        shape = _terms_without_class(off.audience)
        if any(s != shape[0] for s in shape):
            out.append(PlanItemOut(off, course, ids, None, "plan_manual_shape"))
            continue
        comps = list(
            session.scalars(
                select(Component)
                .where(Component.offering_id == off.id)
                .order_by(Component.sort_order)
            )
        )
        if any(c.kind in ("tutorial", "practical") and not c.auto_group for c in comps):
            # hand-made groups belong to the Who teaches what tab
            out.append(PlanItemOut(off, course, ids, None, "plan_manual_groups"))
            continue
        lecture = next((c for c in comps if c.kind == "lecture"), None)
        batches = (
            list(
                session.scalars(
                    select(Batch).where(Batch.component_id == lecture.id).order_by(Batch.sort_order)
                )
            )
            if lecture
            else []
        )
        if not _reproducible(off, batches):
            # re-uploading this row would rename or replace its lecture groups
            out.append(PlanItemOut(off, course, ids, None, "plan_manual_lecture"))
            continue
        groups = ""
        if len(batches) > 1 or (batches and batches[0].audience):
            parts = []
            for b in batches:
                secs = ((b.audience or off.audience).get("any") or [{}])[0].get("sections") or []
                if secs:
                    parts.append("+".join(secs))
            groups = "; ".join(parts) if len(parts) == len(batches) else ""
        tut = next((c for c in comps if c.kind == "tutorial"), None)
        prac = next((c for c in comps if c.kind == "practical"), None)
        row = [
            "; ".join(names[t["cohort"]] for t in terms),
            course.code or course.name,
            audience_to_text(
                {"any": [{k: v for k, v in terms[0].items() if k != "cohort"}]}, session
            )
            if len(shape[0]) > 0
            else "All",
            groups,
            str(batches[0].periods_per_week) if batches else "0",
            "" if not batches or batches[0].block_pattern == "auto" else batches[0].block_pattern,
            str((tut.auto_group or {}).get("periods", 1)) if tut else "0",
            str((prac.auto_group or {}).get("periods", 1)) if prac else "0",
            str((prac.auto_group or {}).get("parts") or "") if prac else "",
            "",
        ]
        out.append(PlanItemOut(off, course, ids, row))
    return out


def course_plan_export(session: Session, term_id: int) -> list[list[str]]:
    return [it.row for it in course_plan_items(session, term_id) if it.row is not None]


def course_plan_suggestions(
    items: list[PlanItemOut], drafts: list[DraftItem], only_uncovered: bool
) -> list[DraftItem]:
    """The drafted rows worth showing next to what the term already has. A course that already has
    an offering for one of the set's classes is never suggested again (it is a row, or a manual
    offering the plan leaves alone). With `only_uncovered`, a set that already has plan rows gets
    no suggestions at all (the workbook: a draft only for classes with no plan rows yet)."""
    have = {(it.course.id, cid) for it in items for cid in it.cohort_ids}
    covered = {cid for it in items if it.row is not None for cid in it.cohort_ids}
    out: list[DraftItem] = []
    for d in drafts:
        if any((d.course_id, cid) in have for cid in d.class_ids):
            continue
        if only_uncovered and covered & set(d.class_ids):
            continue
        out.append(d)
    return out


def course_plan_rows(session: Session, term_id: int) -> list[list[str]]:
    """The current plan, then a draft (from the classes, courses and elective options) for every
    set of classes that has no plan rows yet."""
    items = course_plan_items(session, term_id)
    rows = [it.row for it in items if it.row is not None]
    drafts = draft_items(_program_inputs(session, term_id))
    rows += [d.text_row() for d in course_plan_suggestions(items, drafts, only_uncovered=True)]
    return rows


def manual_offering_ids(session: Session, term_id: int) -> set[int]:
    """Offerings the course plan cannot rebuild exactly: it shows them and never changes them."""
    return {it.offering.id for it in course_plan_items(session, term_id) if it.row is None}


COURSE_PLAN = StructSpec(
    "course_plan",
    "Course plan",
    [
        Column("classes", "Classes", True, help="Classes that sit together, separated by ;"),
        Column("course", "Course", True, synonyms=("course code", "paper", "subject")),
        Column(
            "who",
            "Who",
            help="All, Sections A+B+C, Elective F3, Track 1 or Section S3. Applied to each class.",
        ),
        Column(
            "lecture_groups",
            "Lecture groups",
            help="One group per ; each a list of sections, like A; B; C or A+S3; B+C. Blank is one group.",
        ),
        Column(
            "lecture_periods",
            "Lecture periods",
            parse=parse_int,
            help="Blank uses the course. 0 means no lectures.",
        ),
        Column("block_pattern", "Block pattern", help="For example 2+1. Blank is automatic."),
        Column(
            "tutorial_periods",
            "Tutorial periods",
            parse=parse_int,
            help="Blank uses the course. 0 means none.",
        ),
        Column(
            "practical_periods",
            "Practical periods",
            parse=parse_int,
            help="Blank uses the course. 0 means none.",
        ),
        Column(
            "practical_groups",
            "Practical groups",
            parse=parse_int,
            help="Groups per lecture group. Blank is 2.",
        ),
        Column("notes", "Notes"),
    ],
    [
        "One row per course for each set of classes that attend together. Tutorials and practicals "
        "are grouped for you.",
        "A practical period is one class a week for each of Group A and Group B, so 3 lecture "
        "periods and 1 practical period book 5 periods.",
        "Blank periods use the course's own L-T-P from the Courses tab.",
        "Upload it again whenever you change it: rows update, they do not duplicate.",
    ],
    [
        [
            "DMCOM Sem III; DMCOM1Y Sem I",
            "DC 3.1",
            "Elective F3",
            "A; B; C",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
        ["DMCOM Sem I", "DC 1.2", "Sections A+B+C", "A; B; C", "3", "", "1", "", "", ""],
        ["DMBA Sem I", "MB 1.3", "All", "", "3", "", "", "1", "", ""],
        ["DMBA Sem III", "MB 3.4", "Sections A+B", "A; B", "2", "", "1", "2", "", ""],
    ],
    course_plan_analyse,
    course_plan_apply,
)


# ------------------------------------------------------------------ teacher allocation
@dataclass
class AllocItem:
    res: RowResult
    rec: dict[str, Any]
    teachers: list[int]
    part: str
    cohort: Cohort | None
    group: str
    offerings: list[Offering] = field(default_factory=list)


def _teacher_index(session: Session) -> tuple[dict[str, int], dict[int, str]]:
    idx: dict[str, int] = {}
    names: dict[int, str] = {}
    for t in session.scalars(select(Teacher)):
        idx[" ".join(tokens(t.full_name))] = t.id
        idx.setdefault(" ".join(tokens(t.display_name)), t.id)
        if t.short_name:
            idx.setdefault(norm(t.short_name), t.id)
        names[t.id] = t.display_name or t.full_name
    return idx, names


def _teacher_ids(names: list[str], idx: dict[str, int], res: RowResult) -> list[int]:
    out: list[int] = []
    for name in names:
        if name.strip().upper() == "TBA":
            continue
        tid = idx.get(" ".join(tokens(name))) or idx.get(norm(name))
        if tid is None:
            near = (
                process.extractOne(" ".join(tokens(name)), list(idx), score_cutoff=70)
                if idx
                else None
            )
            hint = f" Did you mean “{near[0]}”?" if near else ""
            res.errors["teachers"] = (
                f"No teacher called “{name}”.{hint} Add them in the Teachers tab first."
            )
        elif tid not in out:
            out.append(tid)
    return out


def allocation_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    classes = class_index(session, term_id)
    courses = _course_index(session)
    idx, _names = _teacher_index(session)
    offerings = list(
        session.scalars(select(Offering).where(Offering.term_id == term_id).order_by(Offering.id))
    )
    plan: list[AllocItem] = []
    for _i, rec, res in rows:
        if res.errors:
            res.status = "error"
            continue
        course_id = courses.get(norm(rec.get("course") or ""))
        if course_id is None:
            res.errors["course"] = course_error(rec.get("course") or "", courses)
        tids = _teacher_ids(rec.get("teachers") or [], idx, res)
        cohort = None
        if rec.get("class"):
            found = _find_classes([rec["class"]], classes, res, "class")
            cohort = found[0] if found else None
        part = rec.get("part") or "lecture"
        if res.errors or course_id is None:
            res.status = "error"
            continue
        offs = [
            o
            for o in offerings
            if o.course_id == course_id
            and (
                cohort is None
                or any(t.get("cohort") == cohort.id for t in (o.audience or {}).get("any") or [])
            )
        ]
        if not offs:
            res.errors["course"] = (
                "This course is not in the course plan yet. Upload the Course plan first."
            )
            res.status = "error"
            continue
        item = AllocItem(res, rec, tids, part, cohort, (rec.get("group") or "").strip(), offs)
        problem = _problem(session, item)
        if problem:  # said now, in the preview, not discovered while applying
            res.errors[problem[0]] = problem[1]
            res.status = "error"
            continue
        res.status = "update"
        res.match_id = offs[0].id
        plan.append(item)
    return plan


def _problem(session: Session, it: AllocItem) -> tuple[str, str] | None:
    """What stops this row being applied, as (column, plain sentence); None when it can be."""
    pairs = _batches(session, it.offerings, it.part)
    if it.part == "lecture":
        if it.group and not any(_same_group(b, it.group) for _c, b in pairs):
            return "group", f"No lecture group called “{it.group}”."
    elif it.part == "tutorial":
        if it.group:
            if not any(_same_group(b, it.group) for _c, b in pairs):
                return "group", f"No tutorial group called “{it.group}”."
        elif not pairs:
            return "part", "This course has no tutorials in the course plan."
        elif any(not c.auto_group for c, _b in pairs):
            return "group", "Its tutorial groups are set by hand: give the Group."
    else:
        if it.group:
            pairs = [
                (c, b)
                for c, b in pairs
                if _same_group(b, it.group) or norm(b.chain_group) == norm(it.group)
            ]
        if not pairs:
            return "group", "No practical groups match."
    return None


def _batches(session: Session, offs: list[Offering], kind: str) -> list[tuple[Component, Batch]]:
    out: list[tuple[Component, Batch]] = []
    for o in offs:
        for comp in session.scalars(
            select(Component)
            .where(Component.offering_id == o.id, Component.kind == kind)
            .order_by(Component.sort_order)
        ):
            for b in session.scalars(
                select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order)
            ):
                out.append((comp, b))
    return out


def _set_teachers(session: Session, batch: Batch, tids: list[int], tr: Tracker) -> None:
    have = list(
        session.scalars(
            select(BatchTeacher)
            .where(BatchTeacher.batch_id == batch.id)
            .order_by(BatchTeacher.position)
        )
    )
    if [h.teacher_id for h in have] == tids:
        return
    for h in have:
        tr.delete(session, h)
    for pos, tid in enumerate(tids):
        tr.add(session, BatchTeacher(batch_id=batch.id, teacher_id=tid, position=pos))


def _same_group(batch: Batch, group: str) -> bool:
    def core(s: str) -> str:
        return re.sub(r"^(section|group)\s+", "", norm(s))

    return norm(batch.name) == norm(group) or core(batch.name) == core(group)


def allocation_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for it in plan:
        if it.res.status == "error":
            continue
        if it.part == "lecture":
            _allocate_lecture(session, it, tr)
        elif it.part == "tutorial":
            _allocate_tutorial(session, it, tr)
        else:
            _allocate_practical(session, it, tr)


def _allocate_lecture(session: Session, it: AllocItem, tr: Tracker) -> None:
    pairs = _batches(session, it.offerings, "lecture")
    if it.group:
        pairs = [(c, b) for c, b in pairs if _same_group(b, it.group)]
        for _c, b in pairs:
            _set_teachers(session, b, it.teachers, tr)
        return
    n, t = len(pairs), it.teachers
    if not t or len(t) == 1 or len(t) == n:
        for i, (_c, b) in enumerate(pairs):
            _set_teachers(session, b, [] if not t else ([t[i]] if len(t) == n and n > 1 else t), tr)
        return
    if len(t) > n:
        for _c, b in pairs:
            _set_teachers(session, b, t, tr)
        it.res.warnings.append(
            "More teachers than lecture groups: all of them teach the group. If they run "
            "separately, set Lecture groups in the Course plan."
        )
        return
    for i, (_c, b) in enumerate(pairs):
        _set_teachers(session, b, [t[i % len(t)]], tr)
    it.res.warnings.append(
        "Fewer teachers than lecture groups: teachers take turns across the groups."
    )


def _allocate_tutorial(session: Session, it: AllocItem, tr: Tracker) -> None:
    pairs = _batches(session, it.offerings, "tutorial")
    if it.group:
        hit = [(c, b) for c, b in pairs if _same_group(b, it.group)]
        for comp, b in hit:
            _set_teachers(session, b, it.teachers, tr)
            if comp.auto_group and it.teachers:
                # a hand-picked teacher stays only while on the list, so put them on it
                pool = {k: list(v) for k, v in (comp.auto_group.get("teacher_pool") or {}).items()}
                cohort = ((b.audience or {}).get("any") or [{}])[0].get("cohort")
                key = str(cohort) if str(cohort) in pool or "all" not in pool else "all"
                if not pool:
                    key = "all"
                listed = pool.setdefault(key, [])
                for tid in it.teachers:
                    if tid not in listed:
                        listed.append(tid)
                tr.change(comp, {"auto_group": {**comp.auto_group, "teacher_pool": pool}})
        return
    comps = {c.id: c for c, _b in pairs}
    key = str(it.cohort.id) if it.cohort else "all"
    for comp in comps.values():
        assert comp.auto_group  # checked in _problem
        pool = {k: list(v) for k, v in (comp.auto_group.get("teacher_pool") or {}).items()}
        if it.teachers:
            pool[key] = list(it.teachers)
        else:
            pool.pop(key, None)
        tr.change(comp, {"auto_group": {**comp.auto_group, "teacher_pool": pool}})


def _allocate_practical(session: Session, it: AllocItem, tr: Tracker) -> None:
    pairs = _batches(session, it.offerings, "practical")
    if it.group:
        pairs = [
            (c, b)
            for c, b in pairs
            if _same_group(b, it.group) or norm(b.chain_group) == norm(it.group)
        ]
    lectures = {norm(b.name): b for _c, b in _batches(session, it.offerings, "lecture")}
    for comp, b in pairs:
        if it.teachers:
            _set_teachers(session, b, it.teachers, tr)
            if comp.auto_group and comp.auto_group.get("teacher_source") != "pool":
                tr.change(comp, {"auto_group": {**comp.auto_group, "teacher_source": "pool"}})
        else:  # blank: the same as the lecture
            src = lectures.get(norm(b.chain_group))
            tids = (
                [
                    x.teacher_id
                    for x in session.scalars(
                        select(BatchTeacher)
                        .where(BatchTeacher.batch_id == src.id)
                        .order_by(BatchTeacher.position)
                    )
                ]
                if src
                else []
            )
            _set_teachers(session, b, tids, tr)
            if comp.auto_group and comp.auto_group.get("teacher_source") != "lecture":
                tr.change(comp, {"auto_group": {**comp.auto_group, "teacher_source": "lecture"}})


def allocation_rows(session: Session, term_id: int) -> list[list[str]]:
    """One row per lecture group, one per class for automatic tutorial lists, one per lecture
    group for practicals. Names are filled in where known, so the office only adds the rest."""
    _idx, names = _teacher_index(session)
    cohort_names = {
        c.id: c.display_name
        for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
    }

    def tn(ids: list[int]) -> str:
        return "; ".join(names.get(i, "") for i in ids if i in names)

    def teachers_of(b: Batch) -> list[int]:
        return [
            x.teacher_id
            for x in session.scalars(
                select(BatchTeacher)
                .where(BatchTeacher.batch_id == b.id)
                .order_by(BatchTeacher.position)
            )
        ]

    out: list[list[str]] = []
    for off in session.scalars(
        select(Offering).where(Offering.term_id == term_id).order_by(Offering.id)
    ):
        course = session.get(Course, off.course_id)
        if course is None:
            continue
        label = course.code or course.name
        classes = [
            cohort_names[t["cohort"]]
            for t in (off.audience or {}).get("any") or []
            if t.get("cohort") in cohort_names
        ]
        for comp in session.scalars(
            select(Component).where(Component.offering_id == off.id).order_by(Component.sort_order)
        ):
            batches = list(
                session.scalars(
                    select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order)
                )
            )
            if comp.kind == "lecture":
                for b in batches:
                    out.append(
                        [
                            label,
                            tn(teachers_of(b)),
                            "Lecture",
                            "",
                            "" if b.name == "Whole class" else b.name,
                        ]
                    )
            elif comp.kind == "tutorial" and comp.auto_group and batches:
                # (no groups yet: nobody to give a teacher list to, and the row could not be
                # uploaded: "This course has no tutorials in the course plan")
                pool = comp.auto_group.get("teacher_pool") or {}
                if len(classes) > 1:
                    for t in (off.audience or {}).get("any") or []:
                        cid = t.get("cohort")
                        if cid in cohort_names:
                            ids = pool.get(str(cid)) or pool.get("all") or []
                            out.append([label, tn(list(ids)), "Tutorial", cohort_names[cid], ""])
                else:
                    out.append(
                        [
                            label,
                            tn(list(pool.get("all") or next(iter(pool.values()), []))),
                            "Tutorial",
                            "",
                            "",
                        ]
                    )
            elif comp.kind == "practical" and comp.auto_group:
                seen: set[str] = set()
                for b in batches:
                    if b.chain_group in seen:
                        continue
                    seen.add(b.chain_group)
                    mine = (
                        ""
                        if comp.auto_group.get("teacher_source") == "lecture"
                        else tn(teachers_of(b))
                    )
                    out.append(
                        [
                            label,
                            mine,
                            "Practical",
                            "",
                            "" if b.chain_group == "Whole class" else b.chain_group,
                        ]
                    )
            else:
                for b in batches:
                    out.append([label, tn(teachers_of(b)), comp.kind.capitalize(), "", b.name])
    return out


TEACHER_ALLOCATION = StructSpec(
    "teacher_allocation",
    "Teacher allocation",
    [
        Column("course", "Course", True, synonyms=("course code", "subject", "paper")),
        Column(
            "teachers",
            "Teacher(s)",
            parse=_parse_names,
            synonyms=("teacher", "teachers", "faculty", "allocated to"),
            help="Separate several with ;  Blank or TBA clears.",
        ),
        Column(
            "part",
            "Part",
            parse=PART_ENUM,
            choices=("Lecture", "Tutorial", "Practical"),
            help="Lecture (the default), Tutorial or Practical.",
        ),
        Column(
            "class",
            "Class",
            help="Needed when a course runs for several classes separately, and for tutorial lists per class.",
        ),
        Column("group", "Group", help="A lecture group, or one tutorial group."),
    ],
    [
        "Who teaches each lecture group and which teachers take the tutorials. Nothing moves in the timetable.",
        "Teachers must already be in the Teachers tab.",
    ],
    [
        ["DC 3.1", "Dr Demo 017; Dr Demo 021", "Lecture", "", "Section A"],
        ["DC 3.1", "Dr Demo 030; Dr Demo 031", "Tutorial", "DMCOM Sem III", ""],
    ],
    allocation_analyse,
    allocation_apply,
)
