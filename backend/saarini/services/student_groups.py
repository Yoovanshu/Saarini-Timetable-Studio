"""Student groups for a saved timetable: read a student sheet, find each student's class and code
the way the "Student choices" import does, and hand everything to `domain/student_groups`.

Depends on: db.models, domain.{student_groups,combos,timegrid}, io.tables, io.importing.{columns,
mapping,structure_import} (the same elective and section reading as the import), services.
term_compile. READ-ONLY: it never writes to the database, and the student rows (names, roll
numbers) live only in memory for the length of the call: the app never stores them.

The sheet needs a Section column and, for a class with student codes, the electives (one column
with all of them, or Elective 1..6, or a Skill course column). Programme and Semester columns say
which class a row belongs to; without them the caller names the class. Roll no., Name, College and
Track are used when present.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    GroupSet,
    Offering,
    Placement,
    Programme,
    SolverSettings,
    TimeTemplate,
    Version,
)
from saarini.db.models import Section as SectionRow
from saarini.db.models import Session as SessionRow
from saarini.domain.colleges import college_sheets, college_verdict, rows_from_header
from saarini.domain.combos import CodeError, resolve_track
from saarini.domain.elective_match import (
    BLANK_SECTION,
    NEAR_SPELLING,
    SECTION_NOT_IN_CLASS,
    Offered,
    match_cell,
)
from saarini.domain.group_labels import member_sections
from saarini.domain.student_groups import (
    BatchRec,
    ClassInput,
    Reject,
    Report,
    SessionRec,
    StudentRow,
    blank_roll,
    build_report,
)
from saarini.domain.students import evaluate
from saarini.domain.timegrid import DAY_SHORT, build_periods, default_period_dicts
from saarini.io import tables
from saarini.io.importing.columns import Column
from saarini.io.importing.refs import norm
from saarini.io.importing.structure_import import (
    _clean_section,
    _offered,
    _when,
    map_choice_headers,
    not_offered_text,
    problem_reason,
)
from saarini.messages import msg
from saarini.services.model_cache import get_compiled
from saarini.services.term_compile import ROMAN, cohort_defs

SHEET_COLS = [
    Column("programme", "Programme", synonyms=("programme code", "program", "course of study")),
    Column("semester", "Semester", synonyms=("sem",)),
    Column(
        "roll",
        "Roll no.",
        synonyms=(
            "roll",
            "roll number",
            "exam roll",
            "enrolment",
            "enrollment",
            "enrolment number",
        ),
    ),
    Column(
        "name",
        "Name",
        synonyms=("student name", "full name", "name of the student", "name of student"),
    ),
    Column(
        "college",
        "College",
        synonyms=(
            "college enrolled",
            "college name",
            "name of college",
            "college of enrolment",
            "college of enrollment",
        ),
    ),
    Column("timestamp", "Timestamp", synonyms=("submitted at", "submission time", "time stamp")),
    Column("section", "Section", True, synonyms=("sec", "your section")),
    *[
        Column(
            f"e{i}",
            f"Elective {i}",
            synonyms=(
                f"elective{i}",
                f"choice {i}",
                f"dse {i}",
                f"dse pref {i}",
                f"dse preference {i}",
                f"subject {i}",
                f"course {i}",
            ),
        )
        for i in range(1, 7)
    ],
    Column(
        "electives",
        "Electives",
        synonyms=("courses", "subjects", "your electives", "choices", "selected electives", "dse"),
    ),
    Column(
        "skill",
        "Skill course",
        synonyms=(
            "skill",
            "skill enhancement course",
            "skill based course",
            "sbc",
            "sbc subject",
            "skill courses",
        ),
    ),
    Column("track", "Track", synonyms=("track of study", "structure")),
    Column("practical", "Practical group", synonyms=("practical",)),
]


class StudentGroupsError(ValueError):
    """A plain sentence for the person who chose the timetable or the sheet."""


@dataclass
class SheetData:
    headers: list[str]
    rows: list[list[str]]


def read_sheet(filename: str, data: bytes) -> SheetData:
    """The first sheet of the file that has a Section column (empty or title rows above its headings
    are skipped); a workbook with one worksheet per college (the title is the college) is joined
    into one table with a College column."""
    try:
        sheets = tables.read_any(filename, data)
    except ValueError as exc:
        raise StudentGroupsError(str(exc)) from exc
    sheets = [s for s in sheets if s.rows]
    if not sheets:
        raise StudentGroupsError(msg("sg_empty"))
    joined = college_sheets([(s.name, s.rows) for s in sheets])  # one worksheet per college
    if joined is not None:
        return SheetData(*joined)
    for s in sheets:
        rows = rows_from_header(s.rows)
        if "section" in map_choice_headers(rows[0], SHEET_COLS).values():
            return SheetData(rows[0], rows[1:])
    raise StudentGroupsError(msg("sg_no_section"))


def _semester(text: str) -> int | None:
    t = re.sub(r"^(semester|sem)\.?\s*", "", text.strip(), flags=re.IGNORECASE).upper()
    if t.isdigit():
        return int(t)
    return ROMAN.index(t) if t in ROMAN[1:] else None


def _class_of(
    text_prog: str, text_sem: str, cohorts: list[Cohort], progs: dict[int, Programme]
) -> Cohort | None:
    sem = _semester(text_sem)
    want = norm(text_prog)
    for c in cohorts:
        p = progs.get(c.programme_id)
        if p is not None and want in (norm(p.code), norm(p.name)) and c.semester == sem:
            return c
    return None


@dataclass
class _Answer:
    when: tuple[float, int]
    has_time: bool
    section: str
    keys: tuple[str, ...]
    practical: str
    track: str | None
    ref: int
    roll: str
    name: str
    college: str
    raw_section: str
    raw_electives: str
    bad: str = ""  # why the row cannot be used (the section or an elective is not the class's)
    cause: str = ""  # the counted reason for `bad`
    notes: tuple[str, ...] = ()  # near spellings used for this row


def _student_key(roll: str, college: str, row: int) -> tuple[str, str]:
    """Two rows are one student only when the roll number AND the college are the same; a blank,
    NA, N/A, - or 0 roll number is nobody's: such a row is always a student of its own."""
    if blank_roll(roll):
        return ("row", str(row))
    return (norm(roll), "doc" if college_verdict(college) == "doc" else norm(college))


def resolve_students(
    session: Session, term_id: int, sheet: SheetData, class_id: int | None
) -> tuple[list[StudentRow], list[Reject], list[Cohort], int]:
    """The sheet's students resolved to classes, sections, electives and tracks (the same reading
    as the Student choices import, including "the latest answer of a student wins"), the rows that
    could not be used or were replaced by another row of the same student, and the number of rows
    of the sheet that were read (so that the totals add up)."""
    cohorts = list(session.scalars(select(Cohort).where(Cohort.term_id == term_id)))
    progs = {p.id: p for p in session.scalars(select(Programme))}
    by_id = {c.id: c for c in cohorts}
    only = by_id.get(class_id) if class_id is not None else None
    if class_id is not None and only is None:
        raise StudentGroupsError(msg("sg_bad_class"))
    mapping = map_choice_headers(sheet.headers, SHEET_COLS)
    index = {key: i for i, key in mapping.items()}
    if "section" not in index:
        raise StudentGroupsError(msg("sg_no_section"))
    has_class_cols = "programme" in index and "semester" in index
    if only is None and not has_class_cols:
        raise StudentGroupsError(msg("sg_choose_class"))

    def cell(cells: list[str], key: str) -> str:
        i = index.get(key)
        return cells[i].strip() if i is not None and i < len(cells) else ""

    names_cache: dict[int, tuple[list[Offered], dict[str, str], set[str]]] = {}

    def info(c: Cohort) -> tuple[list[Offered], dict[str, str], set[str]]:
        if c.id not in names_cache:
            secs = {
                s.name: s.name
                for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id))
            }
            skill = {
                o.key
                for o in session.scalars(
                    select(ElectiveOption).where(ElectiveOption.cohort_id == c.id)
                )
                if (k := session.get(Course, o.course_id)) is not None and k.type == "skill"
            }
            names_cache[c.id] = (_offered(session, c), secs, skill)
        return names_cache[c.id]

    # which classes have student codes (only those need the electives read)
    coded = {
        gs.cohort_id
        for gs in session.scalars(select(GroupSet).where(GroupSet.kind == "combinations"))
    }
    rejects: list[Reject] = []
    per_class: dict[int, dict[tuple[str, str], list[_Answer]]] = defaultdict(
        lambda: defaultdict(list)
    )
    used: dict[int, Cohort] = {}
    rows_read = 0
    for n, cells in enumerate(sheet.rows):
        if not any(c.strip() for c in cells):
            continue
        roll, name, college = cell(cells, "roll"), cell(cells, "name"), cell(cells, "college")
        raw_section = cell(cells, "section")
        raw_el = "; ".join(
            x
            for x in (
                cell(cells, k) for k in (*(f"e{i}" for i in range(1, 7)), "electives", "skill")
            )
            if x
        )

        ident = (n, roll, name, college)
        raw = (raw_section, raw_el)
        cohort = only
        if cohort is not None and has_class_cols:
            found = _class_of(cell(cells, "programme"), cell(cells, "semester"), cohorts, progs)
            if found is not None and only is not None and found.id != only.id:
                continue  # a row of another class: not this run's business
        rows_read += 1
        if cohort is None:
            cohort = _class_of(cell(cells, "programme"), cell(cells, "semester"), cohorts, progs)
            if cohort is None:
                why = msg("sg_no_class", prog=cell(cells, "programme"), sem=cell(cells, "semester"))
                rejects.append(Reject(*ident, "", *raw, why))
                continue
        used[cohort.id] = cohort
        offered, secs, _skill = info(cohort)
        section = next((s for s in secs if s.upper() == _clean_section(raw_section)), None)
        if section is None and not raw_section and len(secs) == 1:
            section = next(iter(secs))
        keys: list[str] = []
        bad = ""
        cause = ""
        notes: list[str] = []
        if section is None:
            bad = msg("sg_no_section_in", cls=cohort.display_name, section=raw_section)
            cause = SECTION_NOT_IN_CLASS if raw_section.strip() else BLANK_SECTION
        elif cohort.id in coded:
            for col in (*(f"e{i}" for i in range(1, 7)), "electives", "skill"):
                text = cell(cells, col)
                if not text:
                    continue
                found = match_cell(text, offered)
                notes += found.notes
                if found.problems:
                    bad = msg(
                        "sg_not_offered", cls=cohort.display_name, text=not_offered_text(found)
                    )
                    cause = problem_reason(found)
                keys += [k for k in found.keys if k not in keys]
        # an unreadable row is kept with the answers of its student: if it is the latest one the
        # older answers are not used in its place
        per_class[cohort.id][_student_key(roll, college, n)].append(
            _Answer(
                _when(cell(cells, "timestamp"), n),
                bool(cell(cells, "timestamp")),
                section or "",
                () if bad else tuple(keys),
                cell(cells, "practical"),
                cell(cells, "track") or None,
                n,
                roll,
                name,
                college,
                raw_section,
                raw_el,
                bad,
                cause,
                tuple(notes),
            )
        )
    students: list[StudentRow] = []

    def listed(
        cohort: Cohort, a: _Answer, why: str, kind: str = "not_matched", cause: str = ""
    ) -> None:
        rejects.append(
            Reject(
                a.ref,
                a.roll,
                a.name,
                a.college,
                cohort.display_name,
                a.raw_section,
                a.raw_electives,
                why,
                kind,
                cause,
            )
        )

    def noted(cohort: Cohort, a: _Answer) -> None:
        """A student who is kept, with the near spellings that were used for the row."""
        for note in a.notes:
            listed(cohort, a, note, "note", NEAR_SPELLING)

    for cid, slot in per_class.items():
        cohort = by_id[cid]
        _names, secs, skill = info(cohort)
        section_names = list(secs)
        for answers in slot.values():
            if len(answers) > 1 and all(a.has_time for a in answers):
                answers.sort(key=lambda a: a.when)
                head = answers[-1]
                if head.bad:  # the latest answer cannot be read: no older answer stands in for it
                    listed(cohort, head, head.bad, cause=head.cause)
                    for a in answers[:-1]:
                        listed(cohort, a, msg("sg_replaced_unreadable"), "replaced")
                    continue
                for a in answers[:-1]:
                    listed(cohort, a, msg("sg_replaced"), "replaced")
                noted(cohort, head)
                section, keys, practical, given = (
                    head.section,
                    list(head.keys),
                    head.practical,
                    head.track,
                )
            else:
                for a in answers:
                    if a.bad:
                        listed(cohort, a, a.bad, cause=a.cause)
                good = [a for a in answers if not a.bad]
                if not good:
                    continue
                for a in good:
                    noted(cohort, a)
                head = good[0]
                for a in good[1:]:
                    listed(cohort, a, msg("sg_merged"), "replaced")
                section, practical, given = head.section, head.practical, head.track
                keys = []
                for a in good:
                    keys += [k for k in a.keys if k not in keys]
                for a in good:
                    practical = practical or a.practical
                    given = given or a.track
            track: str | None = None
            try:
                track, section = resolve_track(
                    given, cohort.track_rules, section, keys, section_names, skill
                )
            except CodeError as exc:
                if given:
                    listed(cohort, head, str(exc))
                    continue
                track = None  # no clear track: kept, as the import keeps such a student
            students.append(
                StudentRow(
                    head.ref,
                    head.roll,
                    head.name,
                    head.college,
                    cid,
                    section,
                    tuple(keys),
                    track,
                    practical,
                    head.raw_section,
                    head.raw_electives,
                )
            )
    return students, rejects, [used[c] for c in sorted(used)], rows_read


def _batches(session: Session, term_id: int, version_id: int) -> list[BatchRec]:
    """Every batch of the term that has sessions, with its sessions' places in this timetable."""
    placed = {
        p.session_id: (p.day, p.start_period)
        for p in session.scalars(select(Placement).where(Placement.version_id == version_id))
    }
    rows = session.execute(
        select(SessionRow, Batch, Component, Offering, Course)
        .join(Batch, SessionRow.batch_id == Batch.id)
        .join(Component, Batch.component_id == Component.id)
        .join(Offering, Component.offering_id == Offering.id)
        .join(Course, Offering.course_id == Course.id)
        .where(SessionRow.term_id == term_id)
        .order_by(SessionRow.batch_id, SessionRow.index)
    ).all()
    out: dict[int, tuple[Batch, Component, Offering, Course, list[SessionRec]]] = {}
    for srow, batch, comp, off, course in rows:
        day, start = placed.get(srow.id, (None, None))
        rec = SessionRec(srow.id, srow.duration_periods, srow.headcount, day, start)
        out.setdefault(batch.id, (batch, comp, off, course, []))[4].append(rec)
    # the sections of each group's students come from the whole term's units (the same index the
    # printed timetable uses), so a group is "mixed" here exactly when it is mixed on the page
    _model, index = get_compiled(session, term_id)
    sections = {
        batch.id: member_sections(index, evaluate(index, batch.audience or off.audience))
        for batch, comp, off, _course, _sessions in out.values()
        if comp.kind in ("tutorial", "practical")
    }
    result = []
    for batch, comp, off, course, sessions in out.values():
        label = (
            f"{course.code} {course.short_name or course.name}".strip()
            if course.code
            else (course.short_name or course.name)
        )
        result.append(
            BatchRec(
                batch.id,
                off.id,
                course.id,
                label,
                comp.kind,
                batch.name,
                batch.audience or off.audience or {},
                tuple(sessions),
                comp.id,
                batch.is_auto,
                batch.sort_order,
                sections.get(batch.id, ()),
            )
        )
    return result


def generate(
    session: Session, version_id: int, sheet: SheetData, class_id: int | None = None
) -> Report:
    """The whole report for one saved timetable and one student sheet. Writes nothing."""
    version = session.get(Version, version_id)
    if version is None:
        raise StudentGroupsError(msg("sg_no_version"))
    term_id = version.term_id
    students, rejects, cohorts, rows_read = resolve_students(session, term_id, sheet, class_id)
    if not students and not rejects:
        raise StudentGroupsError(msg("sg_no_students"))
    wanted = {c.id for c in cohorts}
    options: dict[int, dict[str, str]] = defaultdict(dict)
    for o in session.scalars(
        select(ElectiveOption).where(ElectiveOption.cohort_id.in_(wanted or {-1}))
    ):
        course = session.get(Course, o.course_id)
        if course is not None:
            options[o.cohort_id][o.key] = course.name
    defs = {d.id: d for d in cohort_defs(session, term_id)}
    classes = [ClassInput(defs[c.id], options[c.id]) for c in cohorts if c.id in defs]
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    periods = {p.index: p for p in build_periods(tmpl.periods if tmpl else default_period_dicts())}
    settings = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))

    def when(day: int, start: int, duration: int) -> str:
        first = periods.get(start)
        last = periods.get(start + duration - 1, first)
        name = DAY_SHORT[day] if 0 <= day < len(DAY_SHORT) else f"Day {day + 1}"
        if first is None or last is None:
            return f"{name} P{start}"
        return f"{name} {first.start_hhmm}-{last.end_hhmm}"

    return build_report(
        classes,
        _batches(session, term_id, version_id),
        students,
        when,
        settings.tutorial_max if settings else 30,
        rejects,
        [c.display_name for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))],
        rows_read,
    )


def version_label(session: Session, version_id: int) -> str:
    v = session.get(Version, version_id)
    return v.name if v is not None else ""
