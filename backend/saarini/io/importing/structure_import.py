"""Imports for a term's student structure and teaching: classes, groups, elective options,
combinations, student-choice sheets and "who teaches what" (spec section 12).

Depends on: db.models, domain.{combos,sessions,students}, io.importing.{columns,mapping,refs,
engine,tracker}, services.{term_compile,session_sync}. Modes: add only, or add and update.
Undo uses the Tracker (created rows are deleted, changed fields restored).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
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
    Programme,
    Teacher,
    TimeTemplate,
)
from saarini.db.models import Section as SectionRow
from saarini.domain.colleges import is_doc
from saarini.domain.combos import (
    ChoiceRow,
    CodeError,
    derive,
    format_track_rules,
    keep_students,
    make_code,
    normalise_track,
    parse_code,
    parse_track_rules,
    resolve_track,
)
from saarini.domain.elective_match import (
    BLANK_SECTION,
    FREE_TEXT,
    SECTION_NOT_IN_CLASS,
    CellMatch,
    Offered,
    match_cell,
)
from saarini.domain.names import tokens
from saarini.domain.sessions import parse_pattern
from saarini.io.importing.columns import (
    Column,
    enum_parser,
    parse_bool,
    parse_int,
    parse_list,
    parse_text,
)
from saarini.io.importing.course_plan_import import (
    COURSE_PLAN,
    TEACHER_ALLOCATION,
    allocation_rows,
    course_plan_rows,
)
from saarini.io.importing.engine import ImportBlocked, ImportRequest
from saarini.io.importing.mapping import auto_map
from saarini.io.importing.refs import RefContext, norm
from saarini.io.importing.structure_base import (
    PROG,
    SEM,
    ClassFinder,
    StructSpec,
    _course_index,
    _parse_rows,
    course_error,
    parse_audience_text,
)
from saarini.io.importing.tracker import Tracker
from saarini.messages import msg
from saarini.services import tutorial_sync
from saarini.services.other_colleges import codes_outside_by_section, fit_outside
from saarini.services.session_sync import sync_term
from saarini.services.term_compile import cohort_name, unit_index

STRENGTH_ENUM = enum_parser(
    {
        "must": ["Must"],
        "high": ["Prefer", "Prefer high", "High"],
        "medium": ["Prefer medium", "Medium"],
        "low": ["Prefer low", "Low"],
    }
)
KIND_ENUM = enum_parser(
    {
        "practical": ["Practical"],
        "tutorial": ["Tutorial"],
        "elective_basket": ["Elective basket", "Basket"],
        "track": ["Track"],
        "other": ["Other"],
    }
)
COMPONENT_ENUM = enum_parser(
    {
        "lecture": ["Lecture", "L"],
        "tutorial": ["Tutorial", "T", "Tut"],
        "practical": ["Practical", "P", "Prac", "Lab"],
        "other": ["Other", "O"],
    }
)
DAYS = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
}


# ------------------------------------------------------------------ classes
def _parse_sections(text: str) -> list[tuple[str, int | None]]:
    out = []
    for part in re.split(r"[,;]", text or ""):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"([A-Za-z0-9]+)\s*[:=(]?\s*(\d+)?\)?", part)
        if not m:
            raise ValueError(f"“{part}” should look like A:60.")
        out.append((m.group(1), int(m.group(2)) if m.group(2) else None))
    return out


def classes_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    hall_ids = {norm(h.name): h.id for h in session.scalars(select(Hall))}
    known_names = {c.display_name for c in finder.cohorts.values()}
    known_classes = {norm(n) for n in known_names}
    codes = {p.id: p.code for p in session.scalars(select(Programme))}
    for _i, rec, res in rows:  # classes made by this same sheet can be named too
        pid = refs.resolve("programme", rec.get("programme") or "") if not res.errors else None
        if pid and not pid.startswith("create:") and rec.get("semester") and int(pid) in codes:
            name = cohort_name(codes[int(pid)], rec["semester"])
            known_names.add(name)
            known_classes.add(norm(name))
    plan = []
    for _, rec, res in rows:
        if res.errors:
            res.status = "error"
            continue
        prog = refs.resolve("programme", rec["programme"])
        if prog is None:
            res.errors["programme"] = f"Choose what “{rec['programme']}” means."
            res.status = "error"
            continue
        try:
            secs = _parse_sections(rec.get("sections") or "")
        except ValueError as exc:
            res.errors["sections"] = str(exc)
            res.status = "error"
            continue
        if secs and any(n is None for _, n in secs):
            res.errors["sections"] = "Give each section its number of students, like A:60, B:58."
            res.status = "error"
            continue
        try:
            rec["_rules"] = parse_track_rules(rec.get("structure") or "")
        except CodeError as exc:
            res.errors["structure"] = str(exc)
        halls = []
        for hname in rec.get("tutorial_halls") or []:
            hid = hall_ids.get(norm(hname))
            if hid is None:
                res.errors["tutorial_halls"] = f"No hall called “{hname}”."
            else:
                halls.append(hid)
        rec["_halls"] = halls
        if rec.get("lectures_with") and norm(rec["lectures_with"]) not in known_classes:
            names = ", ".join(sorted(known_names))
            res.errors["lectures_with"] = (
                f"No class called “{rec['lectures_with']}”. Known: {names}."
            )
        if res.errors:
            res.status = "error"
            continue
        existing = (
            None if prog.startswith("create:") else finder.cohorts.get((int(prog), rec["semester"]))
        )
        if existing is not None:
            res.match_id, res.match_label = existing.id, existing.display_name
            res.status = "update"
        plan.append((res, rec, prog, secs, existing))
    return plan


def classes_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    made: list[tuple[Any, Cohort]] = []
    for res, rec, prog_ref, secs, existing in plan:
        if res.status == "error" or (existing is not None and mode == "add"):
            continue
        prog = session.get(Programme, int(prog_ref))
        assert prog is not None
        strength = sum(n for _, n in secs if n) if secs else (rec.get("strength") or 0)
        window = None
        if rec.get("earliest") or rec.get("latest"):
            window = {
                "earliest_period": rec.get("earliest"),
                "latest_period": rec.get("latest"),
                "strength": rec.get("window_strength") or "high",
            }
        values = {"strength": strength, "notes": rec.get("notes") or "", "time_window": window}
        if rec.get("_rules") is not None:  # a track keeps the student number typed on its screen
            values["track_rules"] = keep_students(
                existing.track_rules if existing is not None else None, rec["_rules"]
            )
        if rec.get("tutorial_halls"):
            values["tutorial_halls"] = rec["_halls"]
        if rec.get("tutorial_cabins") is not None:
            values["tutorial_cabin_allowed"] = rec["tutorial_cabins"]
        if existing is None:
            c = tr.add(
                session,
                Cohort(
                    term_id=term_id,
                    programme_id=prog.id,
                    semester=rec["semester"],
                    display_name=cohort_name(prog.code, rec["semester"]),
                    updated_by=actor_id,
                    **values,
                ),
            )
        else:
            c = existing
            tr.change(c, values)
        current = {
            s.name.upper(): s
            for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == c.id))
        }
        if secs:
            for order, (name, n) in enumerate(secs):
                row = current.get(name.upper())
                if row is None:
                    tr.add(
                        session,
                        SectionRow(
                            cohort_id=c.id,
                            name=name,
                            strength=n or 0,
                            sort_order=order,
                            updated_by=actor_id,
                        ),
                    )
                else:
                    tr.change(
                        row,
                        {
                            "strength": n or 0,
                            "sort_order": order,
                            "is_hidden": False,
                            # a lowered strength brings the other-college number down with it
                            "outside_strength": fit_outside(row.outside_strength, n or 0),
                        },
                    )
        elif not current:
            tr.add(
                session,
                SectionRow(
                    cohort_id=c.id,
                    name="All",
                    strength=strength,
                    is_hidden=True,
                    updated_by=actor_id,
                ),
            )
        else:
            for row in current.values():
                if row.is_hidden:
                    tr.change(
                        row,
                        {
                            "strength": strength,
                            "outside_strength": fit_outside(row.outside_strength, strength),
                        },
                    )
        made.append((rec, c))
    # "Attends lectures with" names a class that may be made by this same sheet
    by_name = {
        norm(c.display_name): c
        for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
    }
    for rec, c in made:
        if rec.get("lectures_with"):
            other = by_name.get(norm(rec["lectures_with"]))
            if other is not None and other.id != c.id:
                tr.change(c, {"lectures_with": other.id})


CLASSES = StructSpec(
    "classes",
    "Classes",
    [
        PROG,
        SEM,
        Column("strength", "Strength", False, parse_int, synonyms=("students", "size")),
        Column(
            "sections", "Sections", help="For example A:60, B:60, C:58. Blank means one section."
        ),
        Column("earliest", "Earliest period", parse=parse_int),
        Column("latest", "Latest period", parse=parse_int),
        Column(
            "window_strength", "Window strength", parse=STRENGTH_ENUM, choices=("Must", "Prefer")
        ),
        Column("notes", "Notes"),
        Column(
            "lectures_with",
            "Attends lectures with",
            synonyms=("lectures with", "shares lectures with"),
            help="The class whose lectures these students sit in, like the 2-year X year.",
        ),
        Column(
            "tutorial_halls",
            "Tutorial halls",
            parse=lambda v: [p.strip() for p in re.split(r"[;\n]", v) if p.strip()],
            synonyms=("tutorial hall", "tutorials in"),
            help="Halls this class's tutorials prefer, separated by ;",
        ),
        Column(
            "tutorial_cabins",
            "Tutorials in cabins",
            parse=parse_bool,
            choices=("Yes", "No"),
            synonyms=("cabins", "tutorials may use cabins"),
            help="Yes if small tutorials may use a faculty cabin instead of a hall.",
        ),
        Column(
            "structure",
            "Structure",
            synonyms=("track rules", "tracks"),
            help="Credits and electives per track, like credits=22; T1=3; T2=2+6; T3=1+10@S3, "
            "or credits=22; all=2 for a class without tracks.",
        ),
    ],
    [
        "One row per class (a programme's semester). Strength is the sum of the sections when sections are given."
    ],
    [
        ["DMBA", "3", "60", "", "1", "6", "Prefer", "", "", "", "", ""],
        [
            "DMCOM",
            "3",
            "",
            "A:60, B:60, C:58",
            "3",
            "",
            "Prefer",
            "",
            "",
            "",
            "",
            "credits=22; all=2",
        ],
    ],
    classes_analyse,
    classes_apply,
)


# ------------------------------------------------------------------ groups
def groups_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    plan = []
    for _, rec, res in rows:
        cohort = finder.find(rec, res) if not res.errors else None
        if res.errors or cohort is None:
            res.status = "error"
            continue
        section = None
        if rec.get("section"):
            section = session.scalar(
                select(SectionRow).where(
                    SectionRow.cohort_id == cohort.id, SectionRow.name == rec["section"]
                )
            )
            if section is None:
                res.errors["section"] = f"{cohort.display_name} has no section {rec['section']}."
                res.status = "error"
                continue
        gs = session.scalar(
            select(GroupSet).where(
                GroupSet.cohort_id == cohort.id, GroupSet.name == rec["group_set"]
            )
        )
        if gs is not None:
            existing = session.scalar(
                select(Group).where(
                    Group.group_set_id == gs.id,
                    Group.name == rec["group"],
                    Group.section_id == (section.id if section else None),
                )
            )
            if existing is not None:
                res.status, res.match_id, res.match_label = "update", existing.id, existing.name
        plan.append((res, rec, cohort, section))
    return plan


def groups_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for res, rec, cohort, section in plan:
        if res.status == "error" or (res.status == "update" and mode == "add"):
            continue
        gs = session.scalar(
            select(GroupSet).where(
                GroupSet.cohort_id == cohort.id, GroupSet.name == rec["group_set"]
            )
        )
        if gs is None:
            gs = tr.add(
                session,
                GroupSet(
                    cohort_id=cohort.id,
                    name=rec["group_set"],
                    kind=rec.get("kind") or "other",
                    scope="per_section" if section else "whole_class",
                    updated_by=actor_id,
                ),
            )
        sid = section.id if section else None
        g = session.scalar(
            select(Group).where(
                Group.group_set_id == gs.id, Group.name == rec["group"], Group.section_id == sid
            )
        )
        if g is None:
            tr.add(
                session,
                Group(
                    group_set_id=gs.id,
                    section_id=sid,
                    name=rec["group"],
                    strength=rec.get("strength"),
                    updated_by=actor_id,
                ),
            )
        else:
            tr.change(
                g,
                {
                    "strength": rec.get("strength"),
                    "outside_strength": fit_outside(g.outside_strength, rec.get("strength")),
                },
            )


GROUPS = StructSpec(
    "groups",
    "Groups",
    [
        PROG,
        SEM,
        Column("group_set", "Group set", True, synonyms=("set", "split")),
        Column(
            "kind",
            "Kind",
            parse=KIND_ENUM,
            choices=("Practical", "Tutorial", "Elective basket", "Track", "Other"),
        ),
        Column("section", "Section", help="Blank means the group spans all sections."),
        Column("group", "Group", True, synonyms=("group name",)),
        Column("strength", "Strength", parse=parse_int),
    ],
    [
        "One row per group. Groups with a section split that section; groups without one split the whole class."
    ],
    [
        ["DMBA", "3", "Practical groups", "Practical", "", "G1", "30"],
        ["DMBA", "3", "Practical groups", "Practical", "", "G2", "30"],
    ],
    groups_analyse,
    groups_apply,
)


# ------------------------------------------------------------------ elective options
def options_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    courses = _course_index(session)
    plan = []
    for _, rec, res in rows:
        cohort = finder.find(rec, res) if not res.errors else None
        course_id = courses.get(norm(rec.get("course") or ""))
        if rec.get("course") and course_id is None:
            res.errors["course"] = course_error(rec["course"], courses)
        if res.errors or cohort is None:
            res.status = "error"
            continue
        if not rec.get("key"):
            rec["key"] = _derive_key(session, course_id, cohort)
            if not rec["key"]:
                res.errors["key"] = "Give this elective a short key, like F3."
                res.status = "error"
                continue
        existing = session.scalar(
            select(ElectiveOption).where(
                ElectiveOption.cohort_id == cohort.id, ElectiveOption.key == rec["key"]
            )
        )
        if existing is not None:
            res.status, res.match_id, res.match_label = "update", existing.id, existing.key
        plan.append((res, rec, cohort, course_id, existing))
    return plan


def _derive_key(session: Session, course_id: int | None, cohort: Cohort) -> str:
    """A key from the course code when the sheet has none: DSEF03 -> F3 (F in a class whose
    rule is a plain number of electives), COMGE05 -> GE05, COMSBC02 -> SB2."""
    have = session.scalar(
        select(ElectiveOption.key).where(
            ElectiveOption.cohort_id == cohort.id, ElectiveOption.course_id == course_id
        )
    )
    if have:
        return have  # this class already has the course under a key
    course = session.get(Course, course_id) if course_id else None
    code = (course.code or "").upper() if course else ""
    if m := re.fullmatch(r"DSE([A-Z])(\d+)", code):
        plain = bool(cohort.track_rules) and "tracks" not in cohort.track_rules
        return m.group(1) if plain else f"{m.group(1)}{int(m.group(2))}"
    if m := re.fullmatch(r"[A-Z]*GE(\d+)", code):
        return f"GE{m.group(1)}"
    if m := re.fullmatch(r"[A-Z]*SBC(\d+)", code):
        return f"SB{int(m.group(1))}"
    return ""


def options_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for res, rec, cohort, course_id, existing in plan:
        if res.status == "error" or (existing is not None and mode == "add"):
            continue
        if existing is None:
            tr.add(
                session,
                ElectiveOption(
                    cohort_id=cohort.id,
                    key=rec["key"],
                    course_id=course_id,
                    label=rec.get("label") or "",
                    enrolled=rec.get("enrolled"),
                    updated_by=actor_id,
                ),
            )
        else:
            changes: dict[str, Any] = {"course_id": course_id}
            if rec.get("enrolled") is not None:
                changes["enrolled"] = rec["enrolled"]
            tr.change(existing, changes)


OPTIONS = StructSpec(
    "elective_options",
    "Elective options",
    [
        PROG,
        SEM,
        Column(
            "key",
            "Key",
            False,
            synonyms=("elective key", "code letter"),
            help="The short code used in student codes, like F3. Blank: made from the course code.",
        ),
        Column(
            "course",
            "Course",
            True,
            synonyms=("course code", "course name", "subject", "subject name", "elective"),
        ),
        Column(
            "enrolled",
            "Students enrolled",
            False,
            parse_int,
            synonyms=(
                "enrolled",
                "students",
                "no of students",
                "number of students",
                "strength",
                "final numbers",
            ),
            help="The final number of students taking it. Used when full student lists are not in yet.",
        ),
    ],
    [
        "One row per elective a class can choose. The key is the short code used in combination codes, like F3.",
        "Students enrolled is the subject total. With totals only, you get lectures now and tutorials later.",
    ],
    [["DMCOM", "3", "F3", "EL F3", "96"], ["DMCOM", "3", "F5", "EL F5", ""]],
    options_analyse,
    options_apply,
)


# ------------------------------------------------------------------ combinations
def combos_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    plan = []
    for _, rec, res in rows:
        cohort = finder.find(rec, res) if not res.errors else None
        if res.errors or cohort is None:
            res.status = "error"
            continue
        secs = [
            s.name
            for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id))
        ]
        keys = [
            o.key
            for o in session.scalars(
                select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)
            )
        ]
        electives = rec.get("electives") or []
        try:
            if not electives:
                parsed = parse_code(rec["code"], secs, keys)
                electives = list(parsed.electives)
                if rec.get("section") and parsed.section.upper() != rec["section"].upper():
                    raise CodeError(
                        f"The code starts with section {parsed.section}, but the row says {rec['section']}."
                    )
            unknown = [e for e in electives if e not in keys]
            if unknown:
                raise CodeError(
                    f"{', '.join(unknown)} is not an elective option of {cohort.display_name}."
                )
        except CodeError as exc:
            res.errors["code"] = str(exc)
            res.status = "error"
            continue
        section = session.scalar(
            select(SectionRow).where(
                SectionRow.cohort_id == cohort.id, SectionRow.name == rec["section"]
            )
        )
        if section is None:
            res.errors["section"] = f"{cohort.display_name} has no section {rec['section']}."
            res.status = "error"
            continue
        skill = {
            o.key
            for o in session.scalars(
                select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)
            )
            if (c := session.get(Course, o.course_id)) is not None and c.type == "skill"
        }
        try:
            track, sec_name = resolve_track(
                rec.get("track"), cohort.track_rules, section.name, list(electives), secs, skill
            )
        except CodeError as exc:
            res.errors["track"] = str(exc)
            res.status = "error"
            continue
        if sec_name != section.name:  # research students listed under another section
            section = session.scalar(
                select(SectionRow).where(
                    SectionRow.cohort_id == cohort.id, SectionRow.name == sec_name
                )
            )
            assert section is not None
            rec["code"] = make_code(sec_name, list(electives), keys)
        rec["_track"] = track
        if (rec.get("outside") or 0) > (rec.get("strength") or 0):
            res.errors["outside"] = "More students from other colleges than students in the code."
            res.status = "error"
            continue
        gs = session.scalar(
            select(GroupSet).where(GroupSet.cohort_id == cohort.id, GroupSet.kind == "combinations")
        )
        if gs is not None and session.scalar(
            select(Group.id).where(Group.group_set_id == gs.id, Group.name == rec["code"])
        ):
            res.status = "update"
        plan.append((res, rec, cohort, section, electives))
    return plan


def combos_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for res, rec, cohort, section, electives in plan:
        if res.status == "error" or (res.status == "update" and mode == "add"):
            continue
        gs = session.scalar(
            select(GroupSet).where(GroupSet.cohort_id == cohort.id, GroupSet.kind == "combinations")
        )
        if gs is None:
            gs = tr.add(
                session,
                GroupSet(
                    cohort_id=cohort.id,
                    name="Elective combinations",
                    kind="combinations",
                    scope="per_section",
                    updated_by=actor_id,
                ),
            )
        g = session.scalar(
            select(Group).where(Group.group_set_id == gs.id, Group.name == rec["code"])
        )
        if g is None:
            tr.add(
                session,
                Group(
                    group_set_id=gs.id,
                    section_id=section.id,
                    name=rec["code"],
                    strength=rec["strength"],
                    outside_strength=rec.get("outside") or 0,
                    electives=electives,
                    track=rec.get("_track"),
                    updated_by=actor_id,
                ),
            )
        else:
            values = {
                "strength": rec["strength"],
                "electives": electives,
                "section_id": section.id,
                "track": rec.get("_track"),
            }
            if rec.get("outside") is not None:  # a blank or missing column keeps what is stored
                values["outside_strength"] = rec["outside"]
            else:  # ... but never above a lowered strength
                values["outside_strength"] = fit_outside(g.outside_strength, rec["strength"])
            tr.change(g, values)
    for cohort in {item[2].id: item[2] for item in plan if item[0].status != "error"}.values():
        _sync_section_outside(session, cohort, tr)


def _sync_section_outside(session: Session, cohort: Cohort, tr: Tracker) -> None:
    """A section that has codes takes its number of other colleges' students from them (the one
    source, as on the Combinations screen); a section with no code keeps its own number."""
    by_section = codes_outside_by_section(session, cohort.id)
    for sec in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id)):
        if sec.id in by_section:
            tr.change(sec, {"outside_strength": by_section[sec.id]})


COMBOS = StructSpec(
    "combinations",
    "Combinations",
    [
        PROG,
        SEM,
        Column("section", "Section", True),
        Column("code", "Code", True, synonyms=("combination", "combination code")),
        Column(
            "electives",
            "Electives",
            parse=parse_list,
            help="Optional when the code can be read, e.g. BF3F5I5.",
        ),
        Column("strength", "Strength", True, parse_int, synonyms=("students",)),
        Column(
            "track",
            "Track",
            synonyms=("track of study",),
            help="Track 1, 2 or 3. Blank: worked out from the electives and the section.",
        ),
        Column(
            "outside",
            "Other colleges",
            False,
            parse_int,
            synonyms=("of which other colleges", "other college students", "outside students"),
            help=(
                "Of the Strength, how many students are from other colleges. They attend lectures "
                "only and are not put in tutorial or practical groups. Leave out when none."
            ),
        ),
    ],
    ["One row per combination: students of one section who chose the same electives."],
    [
        ["DMCOM", "3", "B", "BF3F5I5", "", "24", ""],
        ["DMCOM", "3", "A", "AF3F5H3", "F3; F5; H3", "18", "Track 1"],
    ],
    combos_analyse,
    combos_apply,
)


# ------------------------------------------------------------------ student choices
CHOICE_COLS = [
    PROG,
    SEM,
    Column(
        "roll",
        "Roll no.",
        False,
        synonyms=(
            "roll",
            "roll number",
            "exam roll",
            "enrolment",
            "enrollment",
            "enrolment number",
            "email address",
            "email",
        ),
        help="Only used to count each student once. Never stored.",
    ),
    Column(
        "timestamp",
        "Timestamp",
        False,
        synonyms=("submitted at", "submission time", "time stamp", "date and time"),
        help="If a student answered twice, the latest answer is used.",
    ),
    Column("section", "Section", True, synonyms=("sec", "your section")),
    *[
        Column(
            f"e{i}",
            f"Elective {i}",
            synonyms=(
                f"elective{i}",
                f"choice {i}",
                f"dse {i}",
                f"subject {i}",
                f"course {i}",
                f"electives {i}",
                f"dse pref {i}",
                f"dse preference {i}",
            ),
        )
        for i in range(1, 7)
    ],
    Column(
        "skill",
        "Skill course",
        False,
        synonyms=(
            "skill",
            "skill enhancement course",
            "skill based course",
            "sbc",
            "sbc subject",
            "skill courses",
        ),
        help="The skill course a student chose (counted with the electives).",
    ),
    Column(
        "electives",
        "Electives",
        False,
        synonyms=("courses", "subjects", "your electives", "choices", "selected electives", "dse"),
        help="One column with all the electives of a student (a tick-box question).",
    ),
    Column("track", "Track", False, synonyms=("track of study", "structure")),
    Column("practical", "Practical group", synonyms=("practical",)),
    Column(
        "college",
        "College",
        False,
        synonyms=(
            "college enrolled",
            "college name",
            "name of college",
            "college of enrolment",
            "college of enrollment",
        ),
        help=(
            "Students of any college other than the Department of Commerce are counted apart: "
            "they attend lectures only and are not put in tutorial or practical groups. "
            "Blank means the Department of Commerce. Never stored by name."
        ),
    ),
]
_TIME_FORMATS = (
    "%Y/%m/%d %I:%M:%S %p",
    "%Y/%m/%d %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%m/%d/%Y %I:%M:%S %p",
    "%Y-%m-%d",
)


def _when(text: str, fallback: int) -> tuple[float, int]:
    """Sortable time of a form submission; unreadable times fall back to the row order."""
    from datetime import datetime

    clean = re.sub(r"\s*(GMT|UTC)?[+-]\d{1,2}(:\d{2})?$", "", (text or "").strip())
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(clean, fmt).timestamp(), fallback
        except ValueError:
            continue
    return 0.0, fallback


def _clean_section(text: str) -> str:
    return re.sub(r"^section\s+", "", (text or "").strip(), flags=re.IGNORECASE).strip().upper()


def _offered(session: Session, cohort: Cohort) -> list[Offered]:
    """The electives a class offers, for the subject matcher (`domain/elective_match`)."""
    out = []
    for o in session.scalars(
        select(ElectiveOption)
        .where(ElectiveOption.cohort_id == cohort.id)
        .order_by(ElectiveOption.id)
    ):
        course = session.get(Course, o.course_id)
        if course is not None:
            out.append(
                Offered(o.key, course.code or "", course.name or "", course.short_name or "")
            )
        else:
            out.append(Offered(o.key))
    return out


def not_offered_text(match: CellMatch) -> str:
    """The sentence for the pieces of a cell that no elective of the class matches, with up to two
    "did you mean" names for each (never a student's name: only the subject text)."""
    parts = []
    for p in match.problems:
        hint = ""
        if p.suggestions:
            hint = " " + msg("did_you_mean", names=" / ".join(f"“{x}”" for x in p.suggestions))
        parts.append(f"{p.text}{hint}")
    return " ".join(parts)


def problem_reason(match: CellMatch) -> str:
    """The reason of a cell with problems: a sentence-like answer counts as free text."""
    causes = {p.cause for p in match.problems}
    return FREE_TEXT if FREE_TEXT in causes else next(iter(causes), "")


_BRACKETS = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_ELECTIVE_HEAD = re.compile(r"\b(discipline specific elective|elective|dse)\b")


def _head_core(header: str) -> str:
    """A heading without its bracket tags: "Skill-Based Course- (Select one)" is "Skill-Based Course"."""
    return re.sub(r"[\s\-:]+$", "", _BRACKETS.sub("", header)).strip()


def map_choice_headers(headers: list[str], columns: list[Column]) -> dict[int, str]:
    """header index -> column key for a student sheet. The usual matching (`auto_map`) first, so a
    sheet that mapped before maps the same; then (1) headings with their bracket tags ("(Select
    one)") dropped, and (2) several columns with the same heading ("Discipline Specific Elective"
    twice) go in order to Elective 1, Elective 2 ... skipping the numbers another heading took."""
    mapping = auto_map(headers, columns)
    cores = [_head_core(h) for h in headers]
    used = set(mapping.values())
    for i, key in auto_map(cores, columns).items():
        if i not in mapping and key not in used:
            mapping[i] = key
            used.add(key)
    groups: dict[str, list[int]] = {}
    for i, core in enumerate(cores):
        n = " ".join(re.sub(r"[^a-z0-9]+", " ", core.lower()).split())
        if n and _ELECTIVE_HEAD.search(n) and "skill" not in n:
            groups.setdefault(n, []).append(i)
    elective_keys = [c.key for c in columns if re.fullmatch(r"e\d", c.key)]
    for idxs in groups.values():
        repeated = len(idxs) > 1
        unmapped_dse = (
            len(idxs) == 1
            and idxs[0] not in mapping
            and "discipline specific" in cores[idxs[0]].lower()
        )
        if not (repeated or unmapped_dse):
            continue
        for i in idxs:  # let go of a guess made for one of the repeated columns
            if mapping.get(i) in (*elective_keys, "electives"):
                del mapping[i]
        used = set(mapping.values())
        free = [k for k in elective_keys if k not in used]
        for i, key in zip(idxs, free, strict=False):
            mapping[i] = key
    return mapping


_NO_ROLL = {"na", "n/a", "n.a.", "n.a", "nil", "none", "null", "-", "--", "?", "x", "tbd"}


def _college_key(college: str) -> str:
    """One key for one college however it is typed; the department (and a blank) is one."""
    if is_doc(college):
        return "doc"
    return " ".join(re.sub(r"[^a-z0-9]+", " ", college.lower()).split())


def choices_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    per_cohort: dict[int, dict[str, Any]] = {}
    cache: dict[int, tuple[list[Offered], list[str], set[str]]] = {}
    for n, (_i, rec, res) in enumerate(rows):
        cohort = finder.find(rec, res) if not res.errors else None
        if res.errors or cohort is None:
            res.status = "error"
            if "section" in res.errors and not str(rec.get("section") or "").strip():
                res.reason = BLANK_SECTION
            continue
        if cohort.id not in cache:
            secs = [
                s.name
                for s in session.scalars(
                    select(SectionRow).where(SectionRow.cohort_id == cohort.id)
                )
            ]
            skill = {
                o.key
                for o in session.scalars(
                    select(ElectiveOption).where(ElectiveOption.cohort_id == cohort.id)
                )
                if (c := session.get(Course, o.course_id)) is not None and c.type == "skill"
            }
            cache[cohort.id] = (_offered(session, cohort), secs, skill)
        offered, secs, _skill = cache[cohort.id]
        section = next((s for s in secs if s.upper() == _clean_section(str(rec["section"]))), None)
        if section is None:
            res.errors["section"] = f"{cohort.display_name} has no section {rec['section']}."
            res.reason = SECTION_NOT_IN_CLASS
        keys: list[str] = []
        for col in ("e1", "e2", "e3", "e4", "e5", "e6", "electives", "skill"):
            cell = str(rec.get(col) or "").strip()
            if not cell:
                continue
            match = match_cell(cell, offered)
            res.warnings.extend(match.notes)  # near spellings used: listed so they can be checked
            if match.problems:
                res.errors[col] = f"Not offered: {not_offered_text(match)}"
                reason = problem_reason(match)
                if reason == FREE_TEXT or not res.reason:
                    res.reason = reason
            keys += [k for k in match.keys if k not in keys]
        try:
            normalise_track(rec.get("track"))
        except CodeError as exc:
            res.errors["track"] = str(exc)
        if res.errors:
            res.status = "error"
            continue
        roll = norm(str(rec.get("roll") or ""))
        if not roll or roll in _NO_ROLL:  # a blank or "NA" roll number never merges two students
            roll = f"row {n}"
        elif "college" in rec:  # the same roll number at two colleges is two students
            roll = f"{roll}|{_college_key(rec.get('college') or '')}"
        slot = per_cohort.setdefault(cohort.id, {"cohort": cohort, "students": {}})
        slot["students"].setdefault(roll, []).append(
            (
                _when(str(rec.get("timestamp") or ""), n),
                bool(rec.get("timestamp")),
                (
                    section,
                    tuple(keys),
                    rec.get("practical") or "",
                    rec.get("track"),
                    # None: no College column, so nothing is known about the colleges
                    (not is_doc(rec.get("college") or "")) if "college" in rec else None,
                ),
                res,
            )
        )
    # one student answering twice: the latest answer wins when there is a timestamp; else the
    # answers merge (one row per student per course). Only then is the track worked out.
    out: dict[int, tuple[Cohort, list[ChoiceRow]]] = {}
    for cid, slot in per_cohort.items():
        cohort = slot["cohort"]
        _offered_list, secs, skill = cache[cid]
        final: list[ChoiceRow] = []
        for answers in slot["students"].values():
            if len(answers) > 1 and all(a[1] for a in answers):
                answers.sort(key=lambda a: a[0])
                for a in answers[:-1]:
                    a[3].warnings.append("Replaced by this student's later answer.")
                section, keys_, practical, given, outside = answers[-1][2]
                keys = list(keys_)
            else:
                section, _k, practical, given, outside = answers[0][2]
                says = [a[2][4] for a in answers if a[2][4] is not None]
                outside = any(says) if says else None  # seen as outside once stays so
                keys = []
                for a in answers:
                    keys += [k for k in a[2][1] if k not in keys]
                for a in answers:
                    practical = practical or a[2][2]
                    given = given or a[2][3]
            try:
                track, section = resolve_track(
                    given, cohort.track_rules, section, keys, secs, skill
                )
            except CodeError as exc:
                if given:  # a track that was asked for but is impossible is the sheet's mistake
                    res = answers[0][3]
                    res.errors["track"] = str(exc)
                    res.status = "error"
                    continue
                # no clear track (for example preferences, not final choices): keep the student;
                # the structure check then says the code does not fit its track
                answers[0][3].warnings.append(str(exc))
                track = None
            final.append(ChoiceRow(section, tuple(keys), practical, track, outside))
        out[cid] = (cohort, final)
    return out


def choices_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for cohort, rows in plan.values():
        keys = [
            o.key
            for o in session.scalars(
                select(ElectiveOption)
                .where(ElectiveOption.cohort_id == cohort.id)
                .order_by(ElectiveOption.id)
            )
        ]
        d = derive(rows, keys)
        secs = {
            s.name: s
            for s in session.scalars(select(SectionRow).where(SectionRow.cohort_id == cohort.id))
        }
        gs = session.scalar(
            select(GroupSet).where(GroupSet.cohort_id == cohort.id, GroupSet.kind == "combinations")
        )
        if gs is None:
            gs = tr.add(
                session,
                GroupSet(
                    cohort_id=cohort.id,
                    name="Elective combinations",
                    kind="combinations",
                    scope="per_section",
                    updated_by=actor_id,
                ),
            )
        seen: set[str] = set()
        for sec, code, el, n in d.combinations:
            if sec not in secs:
                continue
            seen.add(code)
            track = d.tracks.get(code)
            g = session.scalar(select(Group).where(Group.group_set_id == gs.id, Group.name == code))
            # no college information in the sheet: keep the stored number (a new code starts at 0)
            out = (
                d.outside.get(code, 0)
                if d.outside_known
                else fit_outside(g.outside_strength if g is not None else 0, n)
            )
            if g is None:
                tr.add(
                    session,
                    Group(
                        group_set_id=gs.id,
                        section_id=secs[sec].id,
                        name=code,
                        strength=n,
                        outside_strength=out,
                        electives=list(el),
                        track=track,
                        updated_by=actor_id,
                    ),
                )
            else:
                tr.change(
                    g,
                    {"strength": n, "outside_strength": out, "electives": list(el), "track": track},
                )
        # a shorter list must not leave old codes behind with old numbers: they go to 0
        for g in session.scalars(select(Group).where(Group.group_set_id == gs.id)):
            if g.name not in seen and (g.strength or g.outside_strength):
                tr.change(g, {"strength": 0, "outside_strength": 0})
        _sync_section_outside(session, cohort, tr)
        if d.practical_groups:
            ps = session.scalar(
                select(GroupSet).where(
                    GroupSet.cohort_id == cohort.id, GroupSet.kind == "practical"
                )
            )
            if ps is None:
                ps = tr.add(
                    session,
                    GroupSet(
                        cohort_id=cohort.id,
                        name="Practical groups",
                        kind="practical",
                        scope="per_section",
                        updated_by=actor_id,
                    ),
                )
            for (sec, name), n in d.practical_groups.items():
                if sec not in secs:
                    continue
                g = session.scalar(
                    select(Group).where(
                        Group.group_set_id == ps.id,
                        Group.name == name,
                        Group.section_id == secs[sec].id,
                    )
                )
                if g is None:
                    tr.add(
                        session,
                        Group(
                            group_set_id=ps.id,
                            section_id=secs[sec].id,
                            name=name,
                            strength=n,
                            updated_by=actor_id,
                        ),
                    )
                else:
                    tr.change(g, {"strength": n})


CHOICES = StructSpec(
    "student_choices",
    "Student choices",
    CHOICE_COLS,
    [
        "One row per student answer. Saarini counts the rows into combinations (with tracks) and "
        "practical groups, then forgets the rows.",
        "No names are needed or stored; a roll number or e-mail address only stops a student being "
        "counted twice. If a student answered twice, the latest answer (by Timestamp) is used.",
        "Paste a Google Forms results sheet as it is: extra columns are ignored.",
    ],
    [
        ["DMCOM", "3", "26001", "", "B", "F3", "F5", "I5", "", "", "", "", "", "G1"],
        ["DMCOM", "3", "26002", "", "B", "F3", "F5", "I5", "", "", "", "", "", "G2"],
    ],
    choices_analyse,
    choices_apply,
    map_choice_headers,
)


# ------------------------------------------------------------------ offerings
def _batch_name(text: str) -> str:
    t = (text or "").strip()
    if not t or t.lower() in ("all", "whole class", "everyone"):
        return "Whole class"
    return re.sub(r"^(groups?|sections?|electives?)\s+", "", t, flags=re.IGNORECASE)[:60]


def _parse_pins(text: str, labels: list[str]) -> list[dict[str, Any]]:
    pins = []
    for part in [p.strip() for p in re.split(r"[;,]", text or "") if p.strip()]:
        m = re.fullmatch(r"([A-Za-z]+)\s+P?(\d+)(?:\s*-\s*P?(\d+))?", part)
        if not m or m.group(1).lower() not in DAYS:
            raise ValueError(f"“{part}” should look like Mon P1-P2.")
        start = int(m.group(2))
        if not 1 <= start <= len(labels):
            raise ValueError(f"{part}: there is no period {start}.")
        pins.append({"day": DAYS[m.group(1).lower()], "start_period": start, "hall_id": None})
    return pins


def offerings_analyse(session: Session, term_id: int, rows: list, refs: RefContext) -> Any:
    finder = ClassFinder(session, term_id, refs)
    courses = _course_index(session)
    teachers: dict[str, int] = {}
    for t in session.scalars(select(Teacher)):
        teachers[" ".join(tokens(t.full_name))] = t.id
        teachers.setdefault(" ".join(tokens(t.display_name)), t.id)
        if t.short_name:
            teachers.setdefault(norm(t.short_name), t.id)
    halls = {norm(h.name): h.id for h in session.scalars(select(Hall))}
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    labels = [str(p["label"]) for p in (tmpl.periods if tmpl else [])] or [
        f"P{i}" for i in range(1, 11)
    ]
    groups: dict[tuple[int, int], dict[str, Any]] = {}
    seen: set[tuple[int, int, str, str]] = set()
    for _, rec, res in rows:
        cohort = finder.find(rec, res) if not res.errors else None
        course_id = courses.get(norm(rec.get("course") or ""))
        if rec.get("course") and course_id is None:
            res.errors["course"] = course_error(rec["course"], courses)
        if res.errors or cohort is None or course_id is None:
            res.status = "error"
            continue
        try:
            audience = parse_audience_text(rec.get("audience") or "", cohort, session)
        except ValueError as exc:
            res.errors["audience"] = str(exc)
            res.status = "error"
            continue
        tids: list[int] = []
        for name in rec.get("teachers") or []:
            if name.strip().upper() == "TBA":
                continue
            tid = teachers.get(" ".join(tokens(name))) or teachers.get(norm(name))
            if tid is None:
                res.errors["teachers"] = f"No teacher called “{name}”. Import teachers first."
            else:
                tids.append(tid)
        try:
            parse_pattern(rec.get("block_pattern") or "auto", rec["periods"] or 0)
            pins = _parse_pins(rec.get("pin") or "", labels)
        except ValueError as exc:
            res.errors[
                "block_pattern" if "pattern" in str(exc) or "adds up" in str(exc) else "pin"
            ] = str(exc)
            pins = []
        feats = []
        for f in rec.get("features") or []:
            got = refs.resolve("lookup:hall_feature", f)
            if got is None:
                res.errors["features"] = f"Choose what “{f}” means."
            else:
                feats.append(got)
        rec["features_resolved"] = feats
        hall = None
        if rec.get("hall"):
            hall = halls.get(norm(rec["hall"]))
            if hall is None:
                res.errors["hall"] = f"No hall called “{rec['hall']}”."
        name = rec.get("batch") or _batch_name(rec.get("audience") or "")
        key = (cohort.id, course_id, rec["component"], name.lower())
        if key in seen:
            res.errors["_"] = "This course, part and batch appear twice."
        seen.add(key)
        if res.errors:
            res.status = "error"
            continue
        g = groups.setdefault(
            (cohort.id, course_id), {"cohort": cohort, "course_id": course_id, "rows": []}
        )
        g["rows"].append((res, rec, audience, name, tids, pins, hall))
    for (cid, course_id), g in groups.items():
        existing = session.scalar(
            select(Offering).where(
                Offering.term_id == term_id,
                Offering.course_id == course_id,
                Offering.audience["any"][0]["cohort"].as_integer() == cid,
            )
        )
        g["existing"] = existing
        if existing is not None:
            for res, *_ in g["rows"]:
                res.status, res.match_id = "update", existing.id
    return groups


def refs_final(session: Session, value: str) -> str:
    """A feature resolved as 'create:Label' was created on commit; find its key."""
    from saarini.db.models import Lookup

    if not value.startswith("create:"):
        return value
    label = value[len("create:") :]
    row = session.scalar(select(Lookup).where(Lookup.kind == "hall_feature", Lookup.label == label))
    return row.key if row else label


def offerings_apply(
    session: Session, term_id: int, plan: Any, tr: Tracker, actor_id: int | None, mode: str
) -> None:
    for g in plan.values():
        rows = g["rows"]
        if not rows or (g["existing"] is not None and mode == "add"):
            continue
        cohort = g["cohort"]
        whole = {"any": [{"cohort": cohort.id}]}
        audiences = [a for _, _, a, *_ in rows]
        off_audience = (
            whole
            if any(a == whole for a in audiences) or len({str(a) for a in audiences}) > 1
            else audiences[0]
        )
        off = g["existing"]
        if off is None:
            off = tr.add(
                session,
                Offering(
                    term_id=term_id,
                    course_id=g["course_id"],
                    audience=off_audience,
                    updated_by=actor_id,
                ),
            )
        else:
            tr.change(off, {"audience": off_audience})
        for res, rec, audience, name, tids, pins, hall in rows:
            comp = session.scalar(
                select(Component).where(
                    Component.offering_id == off.id, Component.kind == rec["component"]
                )
            )
            if comp is None:
                comp = tr.add(
                    session,
                    Component(
                        offering_id=off.id,
                        kind=rec["component"],
                        updated_by=actor_id,
                        required_features=[],
                    ),
                )
            batch = session.scalar(
                select(Batch).where(Batch.component_id == comp.id, Batch.name == name)
            )
            values = {
                "audience": None if audience == off_audience else audience,
                "periods_per_week": rec["periods"],
                "block_pattern": rec.get("block_pattern") or "auto",
                "pins": pins,
                "preferred_halls": [hall] if hall else [],
                "required_features": [
                    refs_final(session, f) for f in rec.get("features_resolved") or []
                ],
            }
            if batch is None:
                batch = tr.add(
                    session, Batch(component_id=comp.id, name=name, updated_by=actor_id, **values)
                )
            else:
                tr.change(batch, values)
            current = [
                b.teacher_id
                for b in session.scalars(
                    select(BatchTeacher)
                    .where(BatchTeacher.batch_id == batch.id)
                    .order_by(BatchTeacher.position)
                )
            ]
            if current != tids:
                for bt in session.scalars(
                    select(BatchTeacher).where(BatchTeacher.batch_id == batch.id)
                ):
                    session.delete(bt)
                session.flush()
                for pos, tid in enumerate(dict.fromkeys(tids)):
                    tr.add(session, BatchTeacher(batch_id=batch.id, teacher_id=tid, position=pos))
            _ = res


OFFERINGS = StructSpec(
    "offerings",
    "Who teaches what",
    [
        PROG,
        SEM,
        Column("course", "Course", True, synonyms=("course code", "paper")),
        Column(
            "audience",
            "Audience",
            help="All, Section A, Sections A+B, Elective F3, Group G1 or Combos: code; code",
        ),
        Column(
            "component",
            "Component",
            True,
            COMPONENT_ENUM,
            synonyms=("part", "type"),
            choices=("Lecture", "Tutorial", "Practical", "Other"),
        ),
        Column("batch", "Batch", help="A name for this batch; blank uses the audience."),
        Column(
            "teachers",
            "Teacher(s)",
            False,
            parse_list,
            synonyms=("teacher", "teachers", "faculty"),
            help="Separate several with ; Leave blank or write TBA if not decided yet.",
        ),
        Column(
            "periods",
            "Periods/week",
            True,
            parse_int,
            synonyms=("periods", "periods per week", "hours"),
        ),
        Column("block_pattern", "Block pattern", help="For example 2+1. Blank is automatic."),
        Column("hall", "Preferred hall"),
        Column("features", "Required features", parse=parse_list),
        Column(
            "sync_group",
            "Sync group",
            help="Electives that must run at the same time share a name. Used from the next update.",
        ),
        Column("pin", "Pin", help="A fixed time like Mon P1-P2. Separate several with ;"),
        Column("notes", "Notes"),
    ],
    [
        "One row per batch: a course part (lecture, tutorial, practical) for some students with its teachers.",
        "Rows for the same class and course make one offering. Practical groups each get their own row.",
    ],
    [
        [
            "DMBA",
            "3",
            "DC 3.4",
            "All",
            "Lecture",
            "",
            "Dr Demo Teacher 017",
            "3",
            "2+1",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "DMBA",
            "3",
            "DC 3.4",
            "Group G1",
            "Practical",
            "",
            "Dr Demo Teacher 017",
            "2",
            "",
            "",
            "Computer lab",
            "",
            "",
            "",
        ],
        [
            "DMBA",
            "3",
            "DC 3.4",
            "Group G2",
            "Practical",
            "",
            "Dr Demo Teacher 017",
            "2",
            "",
            "",
            "Computer lab",
            "",
            "",
            "",
        ],
    ],
    offerings_analyse,
    offerings_apply,
)

STRUCT_SPECS: dict[str, StructSpec] = {
    s.entity: s
    for s in (
        CLASSES,
        GROUPS,
        OPTIONS,
        COMBOS,
        CHOICES,
        OFFERINGS,
        COURSE_PLAN,
        TEACHER_ALLOCATION,
    )
}


# ------------------------------------------------------------------ engine glue
def analyse(
    session: Session,
    entity: str,
    term_id: int,
    req: ImportRequest,
    guard: Callable[[Session, int, Any], None] | None = None,
) -> dict[str, Any]:
    """Check the rows. `guard` (optional) may mark rows as errors after the spec has analysed
    them: the on-screen course plan uses it to leave hand-made offerings alone."""
    spec = STRUCT_SPECS[entity]
    refs = RefContext(session, resolutions=req.resolutions)
    mapping, missing, rows = _parse_rows(req, spec.columns, spec.mapper)
    plan = spec.analyse(session, term_id, rows, refs)
    if guard is not None:
        guard(session, term_id, plan)
    results = [r for _, _, r in rows]
    for r in results:
        if r.errors and r.status != "error":
            r.status = "error"
        if req.mode == "add" and r.status == "update":
            r.status = "skip"
    summary = {"new": 0, "update": 0, "unchanged": 0, "skip": 0, "error": 0, "delete": 0}
    for r in results:
        summary[r.status] += 1
    if entity == "student_choices":  # why the unreadable rows are unreadable: counts only
        for r in results:
            if r.status == "error" and r.reason:
                summary[f"reason_{r.reason}"] = summary.get(f"reason_{r.reason}", 0) + 1
    return {
        "mapping": mapping,
        "missing": missing,
        "rows": results,
        "plan": plan,
        "refs": refs,
        "summary": summary,
        "columns": spec.columns,
    }


def commit(
    session: Session,
    entity: str,
    term_id: int,
    req: ImportRequest,
    actor_id: int | None,
    guard: Callable[[Session, int, Any], None] | None = None,
) -> tuple[dict[str, int], dict[str, Any]]:
    if req.mode == "replace":
        raise ImportBlocked(
            "This list can only be added to or updated. Delete records in the app instead."
        )
    a = analyse(session, entity, term_id, req, guard)
    if a["missing"]:
        raise ImportBlocked("Match these required columns first: " + ", ".join(a["missing"]))
    if a["summary"]["error"] and not req.skip_errors:
        raise ImportBlocked("Some rows have problems. Fix them, or choose to skip them.")
    tr = Tracker()
    a["refs"].create_pending(actor_id)
    STRUCT_SPECS[entity].apply(session, term_id, a["plan"], tr, actor_id, req.mode)
    session.flush()
    if entity in ("course_plan", "teacher_allocation"):
        tutorial_sync.sync_term(session, term_id)  # groups follow the plan; TBA groups get names
    sync_term(session, unit_index(session, term_id), term_id)
    return a["summary"], {**tr.dump(), "term_id": term_id}


_ = parse_text


# ------------------------------------------------------------------ exports
def _prog_codes(session: Session) -> dict[int, str]:
    return {p.id: p.code for p in session.scalars(select(Programme))}


# Columns that are only written when some row uses them (a class with no student of another
# college sees the same lists as before).
OPTIONAL_LAST = {"combinations": "outside"}


def trim_unused(
    entity: str, cols: list[Column], rows: list[list[str]]
) -> tuple[list[Column], list[list[str]]]:
    """Drop an optional last column (see OPTIONAL_LAST) when no row has a value in it."""
    key = OPTIONAL_LAST.get(entity)
    if key is None or not cols or cols[-1].key != key:
        return cols, rows
    if any(len(r) >= len(cols) and r[len(cols) - 1].strip() not in ("", "0") for r in rows):
        return cols, rows
    return cols[:-1], [r[: len(cols) - 1] for r in rows]


def export_rows(session: Session, entity: str, term_id: int) -> list[list[str]]:
    from saarini.domain.audience_text import audience_cohorts

    codes = _prog_codes(session)
    cohorts = {
        c.id: c
        for c in session.scalars(
            select(Cohort)
            .where(Cohort.term_id == term_id)
            .order_by(Cohort.programme_id, Cohort.semester)
        )
    }
    out: list[list[str]] = []
    hall_names = {h.id: h.name for h in session.scalars(select(Hall))}
    if entity == "classes":
        for c in cohorts.values():
            secs = [
                s
                for s in session.scalars(
                    select(SectionRow)
                    .where(SectionRow.cohort_id == c.id)
                    .order_by(SectionRow.sort_order)
                )
                if not s.is_hidden
            ]
            w = c.time_window or {}
            out.append(
                [
                    codes.get(c.programme_id, ""),
                    str(c.semester),
                    "" if secs else str(c.strength),
                    ", ".join(f"{s.name}:{s.strength}" for s in secs),
                    str(w.get("earliest_period") or ""),
                    str(w.get("latest_period") or ""),
                    {"must": "Must"}.get(w.get("strength", ""), "Prefer") if w else "",
                    c.notes,
                    cohorts[c.lectures_with].display_name if c.lectures_with in cohorts else "",
                    "; ".join(hall_names.get(h, "") for h in c.tutorial_halls if h in hall_names),
                    "Yes" if c.tutorial_cabin_allowed else "No",
                    format_track_rules(c.track_rules),
                ]
            )
    elif entity == "groups":
        for c in cohorts.values():
            for gs in session.scalars(
                select(GroupSet).where(
                    GroupSet.cohort_id == c.id,
                    GroupSet.kind.notin_(["combinations", "local_split"]),
                )
            ):
                for g in session.scalars(
                    select(Group)
                    .where(Group.group_set_id == gs.id)
                    .order_by(Group.sort_order, Group.id)
                ):
                    sec = session.get(SectionRow, g.section_id) if g.section_id else None
                    out.append(
                        [
                            codes.get(c.programme_id, ""),
                            str(c.semester),
                            gs.name,
                            gs.kind.replace("_", " ").capitalize(),
                            sec.name if sec else "",
                            g.name,
                            "" if g.strength is None else str(g.strength),
                        ]
                    )
    elif entity == "elective_options":
        for c in cohorts.values():
            for o in session.scalars(
                select(ElectiveOption)
                .where(ElectiveOption.cohort_id == c.id)
                .order_by(ElectiveOption.key)
            ):
                course = session.get(Course, o.course_id)
                out.append(
                    [
                        codes.get(c.programme_id, ""),
                        str(c.semester),
                        o.key,
                        (course.code or course.name) if course else "",
                        "" if o.enrolled is None else str(o.enrolled),
                    ]
                )
    elif entity == "combinations":
        for c in cohorts.values():
            gs = session.scalar(
                select(GroupSet).where(GroupSet.cohort_id == c.id, GroupSet.kind == "combinations")
            )
            if gs is None:
                continue
            for g in session.scalars(
                select(Group)
                .where(Group.group_set_id == gs.id)
                .order_by(Group.sort_order, Group.id)
            ):
                sec = session.get(SectionRow, g.section_id) if g.section_id else None
                out.append(
                    [
                        codes.get(c.programme_id, ""),
                        str(c.semester),
                        sec.name if sec else "",
                        g.name,
                        "; ".join(g.electives),
                        str(g.strength or 0),
                        f"Track {g.track[1:]}" if g.track else "",
                        str(g.outside_strength) if g.outside_strength else "",
                    ]
                )
    elif entity == "offerings":
        out = _export_offerings(session, term_id, cohorts, codes, audience_cohorts)
    elif entity == "course_plan":
        out = course_plan_rows(session, term_id)
    elif entity == "teacher_allocation":
        out = allocation_rows(session, term_id)
    return out


def audience_to_text(audience: dict[str, Any] | None, session: Session) -> str:
    terms = (audience or {}).get("any") or []
    if not terms:
        return "All"
    t = terms[0]
    parts = []
    if t.get("sections"):
        parts.append(
            ("Section " if len(t["sections"]) == 1 else "Sections ") + "+".join(t["sections"])
        )
    if t.get("tracks"):
        nums = [str(x).upper().removeprefix("T") for x in t["tracks"]]
        parts.append(("Track " if len(nums) == 1 else "Tracks ") + "+".join(nums))
    if t.get("electives"):
        parts.append(
            ("Elective " if len(t["electives"]) == 1 else "Electives ") + "+".join(t["electives"])
        )
    for names in (t.get("groups") or {}).values():
        parts.append(("Group " if len(names) == 1 else "Groups ") + "+".join(names))
    if t.get("combinations"):
        parts.append("Combos: " + "; ".join(t["combinations"]))
    return ", ".join(parts) or "All"


def _export_offerings(
    session: Session,
    term_id: int,
    cohorts: dict[int, Cohort],
    codes: dict[int, str],
    audience_cohorts: Any,
) -> list[list[str]]:
    out = []
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    labels = [str(p["label"]) for p in (tmpl.periods if tmpl else [])]
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    for off in session.scalars(
        select(Offering).where(Offering.term_id == term_id).order_by(Offering.id)
    ):
        cids = audience_cohorts(off.audience)
        if len(cids) != 1 or cids[0] not in cohorts:
            continue  # combined classes are kept in the app, not in this sheet
        c = cohorts[cids[0]]
        course = session.get(Course, off.course_id)
        for comp in session.scalars(
            select(Component).where(Component.offering_id == off.id).order_by(Component.sort_order)
        ):
            if comp.auto_group:
                continue  # automatic groups belong to the Course plan, not to this sheet
            for b in session.scalars(
                select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order)
            ):
                if b.is_auto:
                    continue
                tnames = [
                    session.get(Teacher, bt.teacher_id)
                    for bt in session.scalars(
                        select(BatchTeacher)
                        .where(BatchTeacher.batch_id == b.id)
                        .order_by(BatchTeacher.position)
                    )
                ]
                hall = session.get(Hall, b.preferred_halls[0]) if b.preferred_halls else None
                pins = "; ".join(
                    f"{day_names[p['day']]} {labels[p['start_period'] - 1] if p['start_period'] <= len(labels) else 'P' + str(p['start_period'])}"
                    for p in (b.pins or [])
                )
                out.append(
                    [
                        codes.get(c.programme_id, ""),
                        str(c.semester),
                        (course.code or course.name) if course else "",
                        audience_to_text(b.audience or off.audience, session),
                        comp.kind.capitalize(),
                        b.name,
                        "; ".join(t.full_name for t in tnames if t) or "TBA",
                        str(b.periods_per_week),
                        "" if b.block_pattern == "auto" else b.block_pattern,
                        hall.name if hall else "",
                        "; ".join(b.required_features or []),
                        "",
                        pins,
                        "",
                    ]
                )
    return out
