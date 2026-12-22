"""Set up this term: an odd term brings the classes of semesters 1 and 3, an even term those of
semesters 2 and 4, each with the subjects the catalogue lists for that programme and semester.

Depends on: api.cohorts (create_cohort, replace_options: one code path with the Classes screen),
services.course_plan_screen (read_plan, run_plan: one code path with "Add subjects for a class"),
domain.course_plan (the drafted rows), db.models. It only ADDS: a class the term already has (same
programme and semester) is reported and left exactly as it is, and no class, section, option,
subject or course is ever changed or removed. A new class gets estimated student numbers
(`SAMPLE_CLASS_SIZES`), the elective options the catalogue allows, and one subject for every core
course and every elective option. A preview runs the same code and then rolls everything back.

An open elective becomes an option of a class (programme P, semester s) only when it is hinted
(P, s) itself, or hinted (Q, s) for a "pool" programme Q: one with no core course hinted at all
(such as a programme that only holds open electives). An open elective hinted for an ordinary
programme therefore never leaks into another programme's classes, and one with no semester stays
out. A course with no classes (all its default periods unset or 0, such as a project report or an
internship) is never added as a subject or an option: it is reported in `skipped` instead. The
M.Com 1-year class is never made automatically: such a programme is skipped by name (before the
sample sizes) and reported. A semester of the term's parity that has courses but no
core course is reported too, so a missing class is never silent.

**Standard MBA rules.** When the run creates a class of a programme whose name starts with "MBA", it
also adds three rules scoped to that programme, once, and only the types the term has no rule of
for that programme: `one_hall` (Medium), `balance_days` (at least 4 periods, Medium) and a
`time_window` with the latest period that ends at or before 16:35 (High, a preference), note
"MBA classes end by 4:35". Nothing else (M.Com, any other programme) gets any rule: it is opt-in.
A run that creates no MBA class adds none, so the office can delete one and it does not come back.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.cohorts import CohortIn, OptionIn, SectionIn, create_cohort, replace_options
from saarini.db.models import (
    Cohort,
    Course,
    ElectiveOption,
    Programme,
    Rule,
    Term,
    TimeTemplate,
    User,
)
from saarini.db.models import Section as SectionRow
from saarini.domain.course_plan import CHOSEN_TYPES
from saarini.domain.rules import describe
from saarini.domain.timegrid import Period, build_periods, default_period_dicts, parse_hhmm
from saarini.io.importing.engine import ImportBlocked
from saarini.messages import msg
from saarini.services import audit
from saarini.services import course_plan_screen as screen
from saarini.services.term_compile import roman

# (regex on the programme name, total students, section names and their sizes). These are the
# office's sample numbers (the maximum intake per class per year: IB 100, HR 100, BA 78; real
# admissions are a bit lower), estimates only. The first match wins; a programme matching none gets
# FALLBACK_SIZE and no named section.
SAMPLE_CLASS_SIZES: tuple[tuple[str, int, tuple[tuple[str, int], ...]], ...] = (
    (r"\bm\.?\s*com\b", 400, (("A", 134), ("B", 133), ("C", 133))),
    (r"international business|\bIB\b", 100, ()),
    (r"human resource|\bHR\b", 100, ()),
    (r"business analytics|\bBA\b", 78, ()),
)
FALLBACK_SIZE = 60

NOTE = (
    "Set up from the term's standard list. The student numbers are estimates: "
    "enter the real ones under Classes & students."
)
NO_COURSES = "No courses for this term's semesters in the catalogue"
ONE_YEAR = re.compile(r"\b(1|one)[ -]?year\b", re.IGNORECASE)
ONE_YEAR_REASON = (
    "The 1-year class is not set up automatically: add it by hand when its numbers arrive."
)
# Types that are never a core subject of a class: chosen ones, skill and research courses.
NOT_CORE = CHOSEN_TYPES | {"skill", "research"}
_DSE = re.compile(r"^DSE([A-Z])(\d+)$", re.IGNORECASE)
_SBC = re.compile(r"SBC(\d+)$", re.IGNORECASE)


@dataclass
class ClassPlan:
    programme_id: int
    programme_name: str
    semester: int
    label: str
    exists: bool = False
    created: bool = False
    cohort_id: int | None = None
    strength: int = 0
    sections: list[tuple[str, int]] = field(default_factory=list)
    core_subjects: int = 0
    elective_options: int = 0
    subjects: int = 0


@dataclass
class SetupResult:
    parity: str
    semesters: list[int]
    classes: list[ClassPlan] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (programme name, reason)
    created: int = 0  # classes made
    rules: list[tuple[str, int, str]] = field(default_factory=list)  # (programme, added, sentence)
    rules_added: int = 0  # standard MBA rules made, all programmes


MBA_END = parse_hhmm("16:35")  # MBA classes end by 4:35 pm
MBA_NOTE = "MBA classes end by 4:35"


def is_mba(programme_name: str) -> bool:
    return programme_name.strip().upper().startswith("MBA")


def _grid(session: Session, term_id: int) -> list[Period]:
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    return build_periods(tmpl.periods if tmpl else default_period_dicts())


def _last_period_by(periods: list[Period], end_minute: int) -> int | None:
    """The last period that ends at or before `end_minute` (from the term's time grid)."""
    fits = [p.index for p in periods if p.end <= end_minute]
    return max(fits) if fits else None


def _add_mba_rules(
    session: Session, term_id: int, prog: Programme, actor: User, result: SetupResult
) -> None:
    """The standard rules of an MBA programme, each only if the term has no rule of that type for
    it yet (so it is made once and never doubled). Reported in `result.rules`."""
    existing = list(session.scalars(select(Rule).where(Rule.term_id == term_id)))
    have = {
        r.type
        for r in existing
        if (r.scope or {}).get("kind") == "programme"
        and prog.id in [int(i) for i in (r.scope or {}).get("ids") or []]
    }
    grid = _grid(session, term_id)
    last = _last_period_by(grid, MBA_END)
    wanted: list[tuple[str, dict[str, object], str, str]] = [
        ("one_hall", {}, "high", ""),
        ("balance_days", {"min": 4}, "high", ""),
    ]
    if last is not None:
        wanted.append(("time_window", {"latest": last}, "high", MBA_NOTE))
    order = max((r.sort_order for r in existing), default=0)
    added = 0
    for rtype, params, strength, note in wanted:
        if rtype in have:
            continue
        order += 1
        rule = Rule(
            term_id=term_id,
            type=rtype,
            scope={"kind": "programme", "ids": [prog.id]},
            params=params,
            strength=strength,
            note=note,
            sort_order=order,
            updated_by=actor.id,
        )
        session.add(rule)
        session.flush()
        sentence = describe(
            {"type": rtype, "scope": rule.scope, "params": params, "strength": strength},
            {"programme": {prog.id: prog.code or prog.name}},
            {p.index: p.label for p in grid},
        )
        audit.record(session, actor, "create", "rule", rule.id, sentence)
        added += 1
    text = msg("ts_mba_rules", n=added) if added else msg("ts_mba_rules_have")
    result.rules.append((prog.name, added, text))
    result.rules_added += added


def semesters_of(parity: str) -> list[int]:
    return [1, 3] if parity == "odd" else [2, 4]


def sample_size(programme_name: str) -> tuple[int, tuple[tuple[str, int], ...]]:
    for pattern, total, sections in SAMPLE_CLASS_SIZES:
        if re.search(pattern, programme_name, re.IGNORECASE):
            return total, sections
    return FALLBACK_SIZE, ()


def option_key(code: str | None, taken: set[str], course_id: int) -> str:
    """DSEF03 -> F3, MCSBC01 -> SB1, any other code as it is (16 characters at most). A key
    already used in the class falls back to the code, then to the code with a number."""
    code = (code or "").strip()
    short = ""
    if m := _DSE.match(code):
        short = f"{m.group(1).upper()}{int(m.group(2))}"
    elif m := _SBC.search(code):
        short = f"SB{int(m.group(1))}"
    plain = (code or f"C{course_id}")[:16]
    for key in (short, plain):
        if key and key.upper() not in taken:
            return key
    n = 2
    while True:
        tail = f"-{n}"
        key = plain[: 16 - len(tail)] + tail
        if key.upper() not in taken:
            return key
        n += 1


def has_classes(course: Course) -> bool:
    """A course with no lecture, tutorial or practical period by default (a project report or an
    internship, say) has nothing to timetable: it is never added by "Set up this term"."""
    return any(
        (n or 0) > 0
        for n in (
            course.default_lecture_periods,
            course.default_tutorial_periods,
            course.default_practical_periods,
        )
    )


def no_classes_reason(course: Course) -> str:
    code = f" ({course.code})" if course.code else ""
    return (
        f"{course.name}{code} has no classes in the syllabus, so it is not on the timetable. "
        "Add it by hand in Who teaches what if you need it."
    )


def _hints(course: Course) -> list[tuple[int, int | None]]:
    return [
        (int(h["programme_id"]), h.get("semester"))
        for h in course.programme_hints or []
        if h.get("programme_id") is not None
    ]


def _options_for(
    courses: list[Course],
    hints: dict[int, list[tuple[int, int | None]]],
    pool: set[int],
    pid: int,
    semester: int,
) -> list[Course]:
    """The courses a new class of this programme and semester may offer as elective options.
    `pool` holds the programmes with no core course at all (they only hold open electives)."""
    out = []
    for c in courses:
        h = hints[c.id]
        if c.type == "elective":
            ok = (pid, semester) in h
        elif c.type == "skill":  # same rule as the drafted course plan: this semester or none
            ok = (pid, semester) in h or (pid, None) in h
        elif c.type == "open_elective":  # hinted for this class, or for a pool programme's semester
            ok = (pid, semester) in h or any(s == semester and p in pool for p, s in h)
        else:
            ok = False
        if ok:
            out.append(c)
    return sorted(out, key=lambda c: (c.type, c.code or "", c.name, c.id))


def pool_programmes(
    courses: list[Course], hints: dict[int, list[tuple[int, int | None]]]
) -> set[int]:
    """The programmes with no core course hinted at all: they only hold open electives."""
    pids = {p for h in hints.values() for p, _s in h}
    core_pids = {p for c in courses if c.type not in NOT_CORE for p, _s in hints[c.id]}
    return pids - core_pids


def _live_sections(session: Session, cohort_id: int) -> list[tuple[str, int]]:
    return [
        (s.name, s.strength)
        for s in session.scalars(
            select(SectionRow)
            .where(SectionRow.cohort_id == cohort_id)
            .order_by(SectionRow.sort_order)
        )
        if not s.is_hidden
    ]


def _error_text(errors: dict[str, str]) -> str:
    return "; ".join(v.rstrip(".") for v in errors.values()) or "it has a problem"


def _add_subjects(
    session: Session, term_id: int, cohort: Cohort, plan: ClassPlan, actor: User, skipped: list
) -> None:
    """One subject per core course and per elective option, through "Add subjects for a class"."""
    view = screen.read_plan(session, term_id, cohort.id)
    courses = {c.id: c for c in session.scalars(select(Course))}
    rows: list[screen.RowIn] = []
    kinds: list[str] = []  # "core" | "elective", beside rows
    for r in view.rows:
        if r.state != screen.SUGGESTED or r.course_id is None:
            continue
        elective = r.who.startswith("Elective ")
        if not elective and courses[r.course_id].type in {"skill", "research"}:
            continue  # a skill course is added only as an elective option; never research
        if not has_classes(courses[r.course_id]):
            continue  # nothing to timetable; reported as skipped by set_up_term
        rows.append(
            screen.RowIn(
                course_id=r.course_id,
                class_ids=list(r.class_ids),
                who=r.who,
                lecture_groups=list(r.lecture_groups),
                block_pattern=r.block_pattern,
            )
        )
        kinds.append("elective" if elective else "core")
    ok = [True] * len(rows)
    if rows:
        try:
            result = screen.run_plan(session, term_id, cohort.id, rows, True, actor.id, commit=True)
            reports = {r.index: r for r in result.rows}
            for i, row in enumerate(rows):
                rep = reports.get(i)
                if rep is None or rep.status == "error":
                    ok[i] = False
                    why = _error_text(rep.errors) if rep else "it has a problem"
                    skipped.append(_not_added(plan, courses[row.course_id or 0], why))  # type: ignore[index]
        except ImportBlocked as exc:
            ok = [False] * len(rows)
            for row in rows:
                skipped.append(_not_added(plan, courses[row.course_id or 0], str(exc)))  # type: ignore[index]
    plan.core_subjects = sum(1 for k, g in zip(kinds, ok, strict=True) if g and k == "core")
    plan.subjects = sum(ok)


def _not_added(plan: ClassPlan, course: Course, why: str) -> tuple[str, str]:
    return plan.programme_name, f"{plan.label}: {course.code or course.name} was not added: {why}"


def _existing_counts(session: Session, term_id: int, cohort: Cohort, plan: ClassPlan) -> None:
    """What an existing class has now (read only)."""
    view = screen.read_plan(session, term_id, cohort.id)
    mine = [r for r in view.rows if r.state != screen.SUGGESTED]
    plan.elective_options = len(
        list(session.scalars(select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)))
    )
    plan.subjects = len(mine)
    plan.core_subjects = sum(1 for r in mine if not r.who.startswith("Elective "))


def set_up_term(
    session: Session,
    term_id: int,
    actor: User,
    *,
    before_write: Callable[[], None] | None = None,
) -> SetupResult:
    """Add the term's classes and subjects. Writes through `session`, so the caller decides: a
    preview rolls the session back, a commit lets the request save it. `before_write` runs once,
    just before the first class is made, and not at all when every class already exists."""
    term = session.get(Term, term_id)
    assert term is not None
    sems = semesters_of(term.parity)
    result = SetupResult(parity=term.parity, semesters=sems)
    courses = list(session.scalars(select(Course).where(Course.is_active.is_(True))))
    hints = {c.id: _hints(c) for c in courses}
    pids = {p for h in hints.values() for p, _s in h}
    programmes = list(
        session.scalars(
            select(Programme)
            .where(Programme.id.in_(pids or {-1}), Programme.is_active.is_(True))
            .order_by(Programme.sort_order, Programme.id)
        )
    )
    pool = pool_programmes(courses, hints)
    todo: list[tuple[Programme, int, list[Course]]] = []
    for prog in programmes:
        if ONE_YEAR.search(prog.name):  # checked first: never gets a sample size
            result.skipped.append((prog.name, ONE_YEAR_REASON))
            continue
        found = False
        gaps: list[int] = []  # semesters of this term with courses but no core course
        for sem in sems:
            core = [c for c in courses if c.type not in NOT_CORE and (prog.id, sem) in hints[c.id]]
            if core:
                found = True
                todo.append((prog, sem, core))
            elif any((prog.id, sem) in hints[c.id] for c in courses):
                gaps.append(sem)
        if found:
            for sem in gaps:
                label = f"{prog.name} Sem {roman(sem)}"
                reason = f"{label} has no core courses in the catalogue, so no class was made."
                result.skipped.append((prog.name, reason))
        else:
            mine = [c for c in courses if any(p == prog.id for p, _s in hints[c.id])]
            if any(c.type != "open_elective" for c in mine):  # open-only programmes: quietly
                result.skipped.append((prog.name, NO_COURSES))
    existing = {
        (c.programme_id, c.semester): c
        for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
    }
    if before_write is not None and any((p.id, s) not in existing for p, s, _c in todo):
        before_write()
    mba_done: set[int] = set()  # programmes whose standard rules this run has looked at
    for prog, sem, core in todo:
        plan = ClassPlan(prog.id, prog.name, sem, f"{prog.name} Sem {roman(sem)}")
        result.classes.append(plan)
        options = _options_for(courses, hints, pool, prog.id, sem)
        for course in [*core, *options]:  # reported the same way for new and existing classes
            entry = (prog.name, no_classes_reason(course))
            if not has_classes(course) and entry not in result.skipped:
                result.skipped.append(entry)
        options = [c for c in options if has_classes(c)]
        cohort = existing.get((prog.id, sem))
        if cohort is not None:
            plan.exists, plan.cohort_id = True, cohort.id
            plan.strength = cohort.strength
            plan.sections = _live_sections(session, cohort.id)
            _existing_counts(session, term_id, cohort, plan)
            continue
        total, named = sample_size(prog.name)
        cohort = create_cohort(
            session,
            term_id,
            CohortIn(
                programme_id=prog.id,
                semester=sem,
                strength=total,
                sections=[SectionIn(name=n, strength=s) for n, s in named],
                notes=NOTE,
            ),
            actor,
        )
        taken: set[str] = set()
        opts = []
        for course in options:
            key = option_key(course.code, taken, course.id)
            taken.add(key.upper())
            opts.append(OptionIn(key=key, course_id=course.id, label=course.name[:120]))
        replace_options(session, cohort, opts, actor)
        plan.created, plan.cohort_id = True, cohort.id
        plan.strength = cohort.strength
        plan.sections = _live_sections(session, cohort.id)
        plan.elective_options = len(opts)
        _add_subjects(session, term_id, cohort, plan, actor, result.skipped)
        result.created += 1
        if is_mba(prog.name) and prog.id not in mba_done:
            mba_done.add(prog.id)
            _add_mba_rules(session, term_id, prog, actor, result)
    return result
