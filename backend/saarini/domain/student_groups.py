"""Student groups: which tutorial and practical group each named student sits in, and a second-
opinion clash check for every student.

PURE (no FastAPI, no SQLAlchemy). Saarini stores no student identities, only counts per student
code (section + electives + track), so the app itself cannot say which named student is in
"Practical Group 1". This module takes the rows of a student sheet (already read and resolved to a
class by `services/student_groups.py`), the classes' groups and every placed session of one saved
timetable, and works out for each student:

* the student's place in the app's own structure: the section, the combination code, and, where
  the app cut a code or a section into parts (hidden `local_split` sets: `Auto split <code>`,
  `Practical halves`, `Tutorial parts k`), which part. The app only knows the SIZES of the parts, so
  the students of one code (or one section) are put in order of roll number (then name) and the
  first part is filled up to its size, then the second, and so on (`allocate`);
* every session the student attends, found by reading each batch's audience against the student's
  own section, code, electives, track and parts (`covers`: the same meaning as the compiled
  audiences of `domain/students.py`, but written again per student and not using the compiled
  bitsets or the validator, so it is a second opinion);
* a clash check on those sessions (no two placed sessions share a day and period, a session of two
  periods occupies both), a check that the student is in exactly one tutorial and one practical
  group per course that has them, and the printed names of the groups with their day and time.

Students of other colleges (not "Department of Commerce") attend lectures only: they get the
lecture columns and the text "Not applicable (other college)" for tutorials and practicals, and
they never take a seat in a DOC group. Nothing here keeps a student: the result is handed to the
Excel writer (`io/student_groups_xlsx.py`) and then dropped.

Depends on: domain.{students,combos,names,group_labels,colleges,export_doc}, messages.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from saarini.domain.colleges import college_verdict, is_doc
from saarini.domain.combos import make_code
from saarini.domain.elective_match import CAUSES, NEAR_SPELLING, SECTION_NOT_IN_CLASS
from saarini.domain.export_doc import SessionText
from saarini.domain.export_doc import group_text as timetable_group_text
from saarini.domain.group_labels import GroupRow, new_head, plan_numbers
from saarini.domain.names import group_parts
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    Unit,
    UnitIndex,
    compile_units,
)
from saarini.messages import msg

OTHER_COLLEGE = msg("sg_other_college")
KIND_ORDER = {"lecture": 0, "tutorial": 1, "practical": 2, "other": 3}
KIND_WORD = {
    "lecture": "Lecture",
    "tutorial": "Tutorial",
    "practical": "Practical",
    "other": "Other",
}
WHOLE = ("whole class", "all")
# Group sets the sheet can decide for a student; any other kind with groups cannot be read from it.
READABLE_SETS = ("combinations", "local_split", "practical")


# ---------------------------------------------------------------------------- input records
@dataclass(frozen=True)
class StudentRow:
    """One student of the sheet, resolved to a class by the service."""

    ref: int  # position in the sheet (only for ordering)
    roll: str
    name: str
    college: str
    cohort_id: int
    section: str  # the class's own spelling of the section
    electives: tuple[str, ...]  # elective keys of the class
    track: str | None
    practical: str = ""  # a hand-made practical group written in the sheet
    sheet_section: str = ""  # as written, for the "Not matched" sheet
    sheet_electives: str = ""


@dataclass(frozen=True)
class SessionRec:
    id: int
    duration: int
    size: int  # the headcount the app has for it
    day: int | None = None  # None = not placed
    start: int | None = None


@dataclass(frozen=True)
class BatchRec:
    """A lecture group, tutorial group or practical group with its audience and sessions."""

    id: int
    offering_id: int
    course_id: int
    course: str  # "DC 3.1 Demo Core"
    kind: str  # lecture | tutorial | practical | other
    name: str  # the stored batch name
    audience: dict[str, Any]
    sessions: tuple[SessionRec, ...]
    # for the printed name of a tutorial or practical group (`group_labels`): the component it
    # belongs to, whether the app made it, its sort order, and the sections its students come from
    component_id: int = 0
    is_auto: bool = False
    sort_order: int = 0
    sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClassInput:
    cohort: CohortDef
    option_names: dict[str, str] = field(default_factory=dict)  # elective key -> course name


@dataclass(frozen=True)
class Reject:
    """A sheet row that could not even be put in a class (the service found why)."""

    ref: int
    roll: str
    name: str
    college: str
    class_name: str
    sheet_section: str
    sheet_electives: str
    reason: str
    kind: str = (
        "not_matched"  # not_matched | replaced (a superseded answer of a student who is kept)
    )
    cause: str = ""  # blank_section | section_not_in_class | subject_not_recognised | free_text


# ---------------------------------------------------------------------------- output records
@dataclass
class Column:
    key: tuple[int, str]  # (course id, kind)
    course: str
    kind: str


@dataclass
class StudentLine:
    roll: str
    name: str
    college: str
    section: str
    track: str
    electives: str
    elective_names: str
    code: str
    letters: str  # "A", "B", "Differs by course: ...", "" or the other-college text
    clash: str
    group_check: str
    doc: bool
    cells: dict[tuple[int, str], tuple[str, str]] = field(
        default_factory=dict
    )  # key -> group, when


@dataclass
class ClassBlock:
    class_id: int
    name: str
    columns: list[Column]
    lines: list[StudentLine]


@dataclass
class GroupLine:
    class_name: str
    course: str
    kind: str
    group: str
    letter: str
    when: str
    app_size: int
    found: int
    note: str
    over: bool = False  # a tutorial group above the limit


@dataclass
class Difference:
    class_name: str
    what: str
    app_size: int
    doc: int
    other: int
    note: str


@dataclass
class NotMatched:
    roll: str
    name: str
    college: str
    class_name: str
    sheet_section: str
    sheet_electives: str
    reason: str
    # not_matched: no groups for this row; replaced: an answer another row of the same student
    # superseded or was merged with; note: the student was given groups, but see the reason
    kind: str = "not_matched"
    # why a not_matched row is not matched, for the counts: blank_section | section_not_in_class |
    # subject_not_recognised | free_text; "" is any other reason; near_spelling marks a note
    cause: str = ""


@dataclass
class Report:
    blocks: list[ClassBlock] = field(default_factory=list)
    groups: list[GroupLine] = field(default_factory=list)
    differences: list[Difference] = field(default_factory=list)
    not_matched: list[NotMatched] = field(default_factory=list)
    colleges: dict[str, tuple[int, str]] = field(
        default_factory=dict
    )  # spelling -> (students, "doc" | "other" | "unrecognised")
    summary: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------- small helpers
def roll_key(roll: str) -> list[Any]:
    """Numbers inside a roll number sort as numbers (2 before 10); text and digits alternate and
    every piece is a (is a number, number, text) triple, so two keys always compare. A digit that
    Python cannot turn into a number (a superscript) is kept as text."""
    out: list[Any] = []
    for i, part in enumerate(re.split(r"(\d+)", roll.strip().lower())):
        if i % 2:
            try:
                out.append((1, int(part), ""))
                continue
            except ValueError:
                pass
        out.append((0, 0, part))
    return out


def blank_roll(roll: str) -> bool:
    """No usable roll number: blank, "NA", "N/A", "nil", "-" or only zeros. Such students are never
    told apart by roll number, so two of them are never taken for one student."""
    t = " ".join(re.sub(r"[^a-z0-9]+", " ", roll.lower()).split())
    return t in ("", "na", "n a", "nil", "none", "null") or set(t) <= {"0"}


def roll_order(roll: str, ref: int, name: str = "") -> tuple[Any, ...]:
    """Roll-number order; students with no roll number come last, in the order of the sheet."""
    if blank_roll(roll):
        return (1, [], "", ref)
    return (0, roll_key(roll), name.strip().lower(), ref)


def _order(s: StudentRow) -> tuple[Any, ...]:
    return roll_order(s.roll, s.ref, s.name)


def half_up(x: float) -> int:
    """Whole seats: 2.5 is 3 (Python's round() would say 2)."""
    return max(0, math.floor(x + 0.5))


def letter(n: int) -> str:
    return chr(64 + n) if 1 <= n <= 26 else ""


def _section_label(audience: dict[str, Any] | None) -> str:
    """ "Section B" or "Sections A+B" the way the timetable's audience label writes the sections."""
    out: list[str] = []
    for t in (audience or {}).get("any") or []:
        secs = [str(x) for x in t.get("sections") or []]
        if secs:
            out.append(("Section " if len(secs) == 1 else "Sections ") + "+".join(secs))
    return " + ".join(out)


def group_text(
    kind: str,
    batch: str,
    classes: tuple[str, ...] | list[str] = (),
    audience: dict[str, Any] | None = None,
    sections: tuple[str, ...] = (),
    number: int = 0,
) -> tuple[str, str]:
    """(printed group name, letter) exactly as the printed timetable names the group
    (`export_doc.group_text`): "Practical Group 2" and "B", "Section A, Tutorial Group 3"; the
    class name is dropped (whole words only). With `sections` (the section of every class-and-
    section the group's students come from) the section is "Section A" for a group inside one
    section and none for a mixed group, and `number` is the group's number over its course; without
    them the section the group is offered to is added when the stored name has none. A lecture
    group or section keeps its name."""
    name = " ".join(batch.split())
    if kind == "lecture" or kind == "other":
        return ("Whole class" if name.lower() in WHOLE or not name else name), ""
    word = KIND_WORD[kind]
    parts = group_parts(name)
    if parts is None:
        return (name if word.lower() in name.lower() else f"{word} {name}"), ""
    text = SessionText(
        0,
        "",
        "",
        "",
        "P" if kind == "practical" else "T",
        name,
        (),
        (),
        (),
        tuple(classes),
        (),
        "",
        _section_label(audience),
        False,
        0,
        0,
        "",
        sections=tuple(sections),
        group_no=number,
    )
    got = timetable_group_text(text)
    head, printed = got if got is not None else ("", f"{word} Group {number or parts[1]}")
    return (f"{head}, {printed}" if head else printed), (
        letter(number or parts[1]) if kind == "practical" else ""
    )


def group_numbers(batches: list[BatchRec]) -> dict[int, int]:
    """{batch id: its number over its course} for the automatic tutorial and practical groups: the
    same numbering the sync stores and the printed timetable prints (`group_labels.plan_numbers`).
    A hand-named group keeps its own number (and is not in the result)."""
    rows: dict[int, list[GroupRow]] = defaultdict(list)
    held: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for b in batches:
        if b.kind not in ("tutorial", "practical"):
            continue
        parts = group_parts(" ".join(b.name.split()))
        if parts is None:
            continue
        head, number = parts
        if b.is_auto:
            rows[b.component_id].append(
                GroupRow(b.id, head, number, (b.sort_order, b.id), b.sections)
            )
        else:
            held[b.component_id].append((new_head(head, b.sections), number))
    out: dict[int, int] = {}
    for comp, group_rows in rows.items():
        out.update({k: n for k, (_h, n) in plan_numbers(group_rows, held[comp]).items()})
    return out


# ---------------------------------------------------------------------------- who a student is
@dataclass(frozen=True)
class Who:
    """What an audience can ask about a student, as the app's units know it."""

    cohort: int
    section: str
    code: str  # lower case; "" in a class without codes
    electives: frozenset[str]
    track: str
    groups: tuple[tuple[int, str], ...]  # (group set id, group name lower), sorted

    def group(self, set_id: int) -> str | None:
        for s, g in self.groups:
            if s == set_id:
                return g
        return None


def who_of(index: UnitIndex, unit: Unit) -> Who:
    cohort = index.cohorts[unit.cohort_id]
    code, track = "", ""
    electives: set[str] = set()
    for gs in cohort.group_sets:
        gid = unit.group_in(gs.id)
        if gid is None or gs.kind not in ("combinations", "elective_basket"):
            continue
        g = index.groups[gid]
        electives |= {e.lower() for e in g.electives}
        if gs.kind == "combinations":
            code, track = g.name.lower(), (g.track or "").lower()
    groups = tuple(sorted((s, index.groups[g].name.lower()) for s, g in unit.groups))
    return Who(
        unit.cohort_id,
        index.sections[unit.section_id].name.lower(),
        code,
        frozenset(electives),
        track,
        groups,
    )


@dataclass(frozen=True)
class _Term:
    cohort: int
    sections: frozenset[str]
    groups: tuple[tuple[int, frozenset[str]], ...]
    combos: frozenset[str]
    tracks: frozenset[str]
    electives: frozenset[str]


def parse_audience(audience: dict[str, Any] | None) -> tuple[_Term, ...]:
    out: list[_Term] = []
    for t in (audience or {}).get("any") or []:
        if t.get("cohort") is None:
            continue
        out.append(
            _Term(
                int(t["cohort"]),
                frozenset(str(s).lower() for s in t.get("sections") or []),
                tuple(
                    (int(k), frozenset(str(n).lower() for n in v))
                    for k, v in (t.get("groups") or {}).items()
                    if v
                ),
                frozenset(str(c).lower() for c in t.get("combinations") or []),
                frozenset(str(x).lower() for x in t.get("tracks") or []),
                frozenset(str(e).lower() for e in t.get("electives") or []),
            )
        )
    return tuple(out)


def covers(terms: tuple[_Term, ...], who: Who, no_choices: dict[int, bool]) -> bool:
    """Does the audience include this student? A term needs every filter it has to hold (sections,
    group sets, codes, tracks, electives); a student is in if any term holds. A class that has
    subject totals but no student codes yet has its electives kept apart over whole sections, so
    there an elective or track filter does not narrow the section."""
    for t in terms:
        if t.cohort != who.cohort:
            continue
        if t.sections and who.section not in t.sections:
            continue
        if any((who.group(set_id) or "\0") not in names for set_id, names in t.groups):
            continue
        if t.combos and who.code not in t.combos:
            continue
        if not no_choices.get(who.cohort, False):
            if t.tracks and who.track not in t.tracks:
                continue
            if t.electives and not who.electives & t.electives:
                continue
        return True
    return False


# ---------------------------------------------------------------------------- class structure
@dataclass
class _Class:
    inp: ClassInput
    combo: GroupSetDef | None
    practical: GroupSetDef | None
    unsupported: str  # the plain reason the sheet cannot decide this class's groups, or ""
    no_choices: bool
    codes: dict[str, GroupDef]
    sections: dict[str, SectionDef]
    cells: dict[tuple[int, int | None, int | None], list[Unit]]


def _prepare(inp: ClassInput, index: UnitIndex) -> _Class:
    c = inp.cohort
    combo = next((gs for gs in c.group_sets if gs.kind == "combinations" and gs.groups), None)
    practical = [gs for gs in c.group_sets if gs.kind == "practical" and gs.groups]
    odd = [gs.name for gs in c.group_sets if gs.kind not in READABLE_SETS and gs.groups] + [
        gs.name for gs in practical[1:]
    ]
    unsupported = ""
    if odd:
        unsupported = msg("sg_unsupported_sets", cls=c.name, sets=", ".join(odd))
    has_split = any(gs.kind == "local_split" and gs.groups for gs in c.group_sets)
    pset = practical[0] if practical else None
    if pset is not None and has_split and not unsupported:
        unsupported = msg("sg_unsupported_split", cls=c.name)
    no_choices = bool(c.elective_totals) and not any(
        gs.groups for gs in c.group_sets if gs.kind in ("combinations", "elective_basket")
    )
    cells: dict[tuple[int, int | None, int | None], list[Unit]] = defaultdict(list)
    for u in index.units:
        if u.cohort_id != c.id:
            continue
        key = (
            u.section_id,
            u.group_in(combo.id) if combo else None,
            u.group_in(pset.id) if pset else None,
        )
        cells[key].append(u)
    return _Class(
        inp,
        combo,
        pset,
        unsupported,
        no_choices,
        {g.name.lower(): g for g in combo.groups} if combo else {},
        {s.name.lower(): s for s in c.sections},
        dict(cells),
    )


@dataclass
class _Seat:
    student: StudentRow
    unit: Unit | None
    doc: bool
    code: str
    reason: str = ""


def _practical_group(k: _Class, section: SectionDef, text: str) -> GroupDef | None:
    if k.practical is None:
        return None
    want = re.sub(r"^(practical\s+)?group\s+", "", text.strip(), flags=re.IGNORECASE).lower()
    for g in k.practical.groups_for(section.id):
        name = g.name.lower()
        if name in (text.strip().lower(), want) or re.sub(r"^group\s+", "", name) == want:
            return g
    return None


def _spread(n: int, sizes: list[int]) -> list[int]:
    """`n` students over parts of these sizes in proportion to them (largest remainder: the part
    with the biggest fraction left gets the extra student, the earlier part on a tie)."""
    total = sum(sizes)
    if total <= 0:
        return [0] * len(sizes)
    quota = [n * s // total for s in sizes]
    left = n - sum(quota)
    for i in sorted(range(len(sizes)), key=lambda i: (-(n * sizes[i] % total), i))[:left]:
        quota[i] += 1
    return quota


def allocate(
    index: UnitIndex, k: _Class, students: list[StudentRow]
) -> tuple[list[_Seat], list[NotMatched], list[Difference]]:
    """Put every student of one class in a unit of the app's structure.

    Students of one cell (section, code, hand-made practical group) are taken in roll order and
    the cell's units are filled in turn up to the size the app has for each; students of other
    colleges share the first unit but take no seat. A cell that is not cut has one unit and takes
    everyone, so a different count only shows on the Differences sheet; a cut cell has exactly the
    app's seats, and a student without a seat goes to "Not matched" rather than being squeezed in.
    When the sheet has FEWER department students for a cut cell than the app planned, they are
    spread over the parts in proportion to the parts' sizes instead of filling the first part and
    leaving the others empty, and Differences says so. A cell the sheet has nobody for is a
    difference of zero."""
    name = k.inp.cohort.name
    seats: list[_Seat] = []
    bad: list[NotMatched] = []
    cell_students: dict[tuple[int, int | None, int | None], list[StudentRow]] = defaultdict(list)
    cell_code: dict[tuple[int, int | None, int | None], str] = {}

    def reject(s: StudentRow, why: str, cause: str = "") -> None:
        bad.append(
            NotMatched(
                s.roll,
                s.name,
                s.college,
                name,
                s.sheet_section,
                s.sheet_electives,
                why,
                cause=cause,
            )
        )

    for s in sorted(students, key=_order):
        if k.unsupported:
            reject(s, k.unsupported)
            continue
        sec = k.sections.get(s.section.lower())
        if sec is None:
            reject(s, msg("sg_section_missing", cls=name, section=s.section), SECTION_NOT_IN_CLASS)
            continue
        code = ""
        gid: int | None = None
        if k.combo is not None:
            code = make_code(sec.name, list(s.electives), [])
            g = k.codes.get(code.lower())
            if g is None or g.section_id != sec.id:
                reject(
                    s,
                    msg(
                        "sg_code_missing",
                        code=code,
                        cls=name,
                        section=sec.name,
                        electives=(
                            msg("sg_electives_some", electives=" ".join(s.electives))
                            if s.electives
                            else msg("sg_electives_none")
                        ),
                    ),
                )
                continue
            gid = g.id
        pid: int | None = None
        if k.practical is not None:
            pg = _practical_group(k, sec, s.practical)
            if pg is not None:
                pid = pg.id
            elif is_doc(s.college):
                have = ", ".join(g.name for g in k.practical.groups_for(sec.id))
                reject(
                    s,
                    msg(
                        "sg_practical_needed",
                        cls=name,
                        have=have,
                        given=(
                            msg("sg_practical_given", text=s.practical)
                            if s.practical
                            else msg("sg_practical_blank")
                        ),
                    ),
                )
                continue
            else:  # another college: no seat, so any group of the section will do for lectures
                pid = next(
                    (
                        g.id
                        for g in k.practical.groups_for(sec.id)
                        if k.cells.get((sec.id, gid, g.id))
                    ),
                    None,
                )
        key = (sec.id, gid, pid)
        if not k.cells.get(key):
            reject(s, msg("sg_no_group", section=sec.name, cls=name))
            continue
        cell_students[key].append(s)
        cell_code[key] = code
    diffs: list[Difference] = []

    def what_of(key: tuple[int, int | None, int | None], code: str) -> str:
        section_name = next(sec.name for sec in k.sections.values() if sec.id == key[0])
        what = (
            msg("sg_what_code", code=code) if code else msg("sg_what_section", section=section_name)
        )
        if k.practical is not None and key[2] is not None:
            what += f" ({next(g.name for g in k.practical.groups if g.id == key[2])})"
        return what

    for key, rows in cell_students.items():
        units = sorted(k.cells[key], key=lambda u: u.index)
        doc = [s for s in rows if is_doc(s.college)]
        other = [s for s in rows if not is_doc(s.college)]
        code = cell_code[key]
        what = what_of(key, code)
        for s in other:
            seats.append(_Seat(s, units[0], False, code))
        sizes = [half_up(u.doc_size) for u in units]  # seats: DOC students only
        spread = False
        if len(units) == 1:
            for s in doc:
                seats.append(_Seat(s, units[0], True, code))
        else:
            quotas = sizes
            if len(doc) < sum(sizes):
                quotas, spread = _spread(len(doc), sizes), True
            i = 0
            for u, size in zip(units, quotas, strict=True):
                for s in doc[i : i + size]:
                    seats.append(_Seat(s, u, True, code))
                i += size
            for s in doc[i:]:
                reject(
                    s,
                    msg("sg_no_seat", what=what, seats=sum(sizes), cls=name, found=len(doc)),
                )
        exact = k.practical is None and all(float(u.doc_size).is_integer() for u in units)
        app = sum(sizes)
        note = ""
        if exact and len(doc) != app:
            if not any(u.outside for u in units) and len(doc) + len(other) == app and other:
                note = msg("sg_diff_no_outside")
            elif len(doc) > app:
                note = msg("sg_diff_more")
            else:
                note = msg("sg_diff_fewer")
        if spread:
            note = f"{note} {msg('sg_diff_spread')}".strip()
        if note:
            diffs.append(Difference(name, what, app, len(doc), len(other), note))
    if not k.unsupported:
        # a code or section the sheet has nobody for: the app planned students, the sheet has none
        by_id = {g.id: g.name for g in (k.combo.groups if k.combo else ())}
        for key, units in k.cells.items():
            app = sum(half_up(u.doc_size) for u in units)
            if key not in cell_students and app > 0:
                code = by_id.get(key[1], "") if key[1] is not None else ""
                diffs.append(Difference(name, what_of(key, code), app, 0, 0, msg("sg_diff_fewer")))
    return seats, bad, diffs


# ---------------------------------------------------------------------------- one student
@dataclass
class _Attend:
    batches: list[BatchRec]
    clashes: list[str]
    unplaced: int
    unplaced_ids: frozenset[int] = frozenset()


class _Reader:
    """Everything that depends on a student's place only: the batches they attend and their clash
    check, worked out once per distinct place."""

    def __init__(
        self,
        batches: list[BatchRec],
        no_choices: dict[int, bool],
        when: Callable[[int, int, int], str],
        class_names: list[str] | None = None,
    ) -> None:
        self.batches = batches
        self.class_names = sorted({n for n in class_names or [] if n})
        self._printed: dict[int, tuple[str, str]] = {}
        self._numbers = group_numbers(batches)
        self.terms = {b.id: parse_audience(b.audience) for b in batches}
        self.no_choices = no_choices
        self.when = when
        self.cache: dict[tuple[Who, bool], _Attend] = {}
        self.offering_kinds: dict[int, set[str]] = defaultdict(set)
        for b in batches:
            self.offering_kinds[b.offering_id].add(b.kind)

    def attend(self, who: Who, lectures_only: bool) -> _Attend:
        key = (who, lectures_only)
        got = self.cache.get(key)
        if got is not None:
            return got
        mine = [
            b
            for b in self.batches
            if (b.kind == "lecture" or not lectures_only)
            and covers(self.terms[b.id], who, self.no_choices)
        ]
        got = self.cache[key] = self._check(mine)
        return got

    def printed(self, b: BatchRec) -> tuple[str, str]:
        """(group name, letter) as the printed timetable names the group (cached)."""
        got = self._printed.get(b.id)
        if got is None:
            got = self._printed[b.id] = group_text(
                b.kind,
                b.name,
                self.class_names,
                b.audience,
                b.sections,
                self._numbers.get(b.id, 0),
            )
        return got

    def name(self, b: BatchRec) -> str:
        text, _ = self.printed(b)
        return f"{b.course} {KIND_WORD.get(b.kind, b.kind).lower()}" + (
            f" ({text})" if b.kind != "lecture" or text != "Whole class" else ""
        )

    def _check(self, mine: list[BatchRec]) -> _Attend:
        cells: dict[tuple[int, int], tuple[SessionRec, BatchRec]] = {}
        clashes: list[str] = []
        seen: set[tuple[int, int]] = set()
        unplaced: set[int] = set()
        for b in sorted(mine, key=lambda x: (x.course, KIND_ORDER.get(x.kind, 9), x.name)):
            for s in b.sessions:
                if s.day is None or s.start is None:
                    unplaced.add(s.id)
                    continue
                for p in range(s.start, s.start + s.duration):
                    other = cells.get((s.day, p))
                    if other is not None and other[0].id != s.id:
                        pair = (min(s.id, other[0].id), max(s.id, other[0].id))
                        if pair not in seen:
                            seen.add(pair)
                            clashes.append(
                                msg(
                                    "sg_clash_pair",
                                    a=self.name(other[1]),
                                    b=self.name(b),
                                    when=self.when(s.day, p, 1),
                                )
                            )
                    else:
                        cells[(s.day, p)] = (s, b)
        return _Attend(mine, clashes, len(unplaced), frozenset(unplaced))


def _times(b: BatchRec, when: Callable[[int, int, int], str]) -> str:
    placed = sorted(
        (s for s in b.sessions if s.day is not None and s.start is not None),
        key=lambda s: (s.day, s.start),
    )
    text = "; ".join(when(s.day or 0, s.start or 0, s.duration) for s in placed)
    missing = len(b.sessions) - len(placed)
    if missing:
        text += ("; " if text else "") + msg("sg_not_placed", n=missing)
    return text


def _group_check(reader: _Reader, attend: _Attend) -> str:
    """Exactly one tutorial group and one practical group for each course that has them."""
    mine = defaultdict(lambda: defaultdict(list))
    for b in attend.batches:
        mine[b.offering_id][b.kind].append(b)
    problems: list[str] = []
    for off, kinds in mine.items():
        sample = next(iter(kinds.values()))[0]
        for kind in ("tutorial", "practical"):
            if kind not in reader.offering_kinds[off]:
                continue
            got = kinds.get(kind, [])
            if len(got) == 0:
                problems.append(msg("sg_group_none", course=sample.course, kind=kind))
            elif len(got) > 1:
                problems.append(msg("sg_group_many", course=sample.course, kind=kind, n=len(got)))
    return "; ".join(problems) if problems else "OK"


# ---------------------------------------------------------------------------- the report
def build_report(
    classes: list[ClassInput],
    batches: list[BatchRec],
    students: list[StudentRow],
    when: Callable[[int, int, int], str],
    tutorial_max: int = 30,
    rejected: list[Reject] | None = None,
    class_names: list[str] | None = None,
    rows_read: int | None = None,
) -> Report:
    """Everything the Excel file shows. `students` must belong to `classes`; `rejected` are the
    sheet rows the service could not place in a class or that another row of the same student
    replaced (they go to "Not matched" as they are). `rows_read` is the number of rows of the sheet
    (default: the students and the rejected rows), so that the totals add up."""
    report = Report()
    index = compile_units([c.cohort for c in classes])
    prepared = {c.cohort.id: _prepare(c, index) for c in classes}
    no_choices = {cid: k.no_choices for cid, k in prepared.items()}
    reader = _Reader(
        batches, no_choices, when, [*(class_names or []), *(c.cohort.name for c in classes)]
    )
    for r in rejected or []:
        report.not_matched.append(
            NotMatched(
                r.roll,
                r.name,
                r.college,
                r.class_name,
                r.sheet_section,
                r.sheet_electives,
                r.reason,
                r.kind,
                r.cause,
            )
        )
    found: dict[int, int] = defaultdict(int)  # batch id -> DOC students in it
    clash_students = problems = checked = unplaced_students = 0
    unplaced_sessions: set[int] = set()
    unrecognised = 0
    for c in classes:
        k = prepared[c.cohort.id]
        mine = [s for s in students if s.cohort_id == c.cohort.id]
        if not mine:
            continue
        seats, bad, diffs = allocate(index, k, mine)
        report.not_matched.extend(bad)
        report.differences.extend(diffs)
        lines: list[tuple[tuple[Any, ...], StudentLine, _Attend, Who]] = []
        for seat in seats:
            s = seat.student
            if seat.unit is None:
                continue
            who = who_of(index, seat.unit)
            attend = reader.attend(who, lectures_only=not seat.doc)
            checked += 1
            for b in attend.batches:
                if seat.doc:
                    found[b.id] += 1
            clash = (
                "OK" if not attend.clashes else msg("sg_clash", list="; ".join(attend.clashes[:2]))
            )
            if len(attend.clashes) > 2:
                clash += msg("sg_clash_more", n=len(attend.clashes) - 2)
            if attend.unplaced:
                clash += msg("sg_unplaced_cell", n=attend.unplaced)
            if attend.clashes:
                clash_students += 1
            if attend.unplaced:
                unplaced_students += 1
                unplaced_sessions |= attend.unplaced_ids
            check = _group_check(reader, attend) if seat.doc else "Not applicable"
            if check not in ("OK", "Not applicable"):
                problems += 1
            if college_verdict(s.college) == "unrecognised":
                unrecognised += 1
                report.not_matched.append(
                    NotMatched(
                        s.roll,
                        s.name,
                        s.college,
                        c.cohort.name,
                        s.sheet_section,
                        s.sheet_electives,
                        msg("sg_college_unrecognised", college=s.college.strip()),
                        "note",
                    )
                )
            names = ", ".join(c.option_names.get(e, e) for e in s.electives)
            line = StudentLine(
                s.roll,
                s.name,
                s.college,
                k.sections[s.section.lower()].name,
                f"Track {s.track[1:]}" if s.track else "",
                " ".join(s.electives),
                names,
                seat.code,
                "",
                clash,
                check,
                seat.doc,
            )
            sec = k.sections[s.section.lower()].name
            lines.append(((sec, *roll_order(s.roll, s.ref)), line, attend, who))
        block = _fill(c, lines, reader, when)
        report.blocks.append(block)
    # the groups of every class that has students on the sheet
    done = {b.class_id for b in report.blocks}
    report.groups = _group_lines(
        [c for c in classes if c.cohort.id in done],
        index,
        reader,
        found,
        when,
        tutorial_max,
    )
    for s in students:
        label = s.college.strip() or "(blank)"
        n, _v = report.colleges.get(label, (0, ""))
        report.colleges[label] = (n + 1, college_verdict(s.college))
    doc_n = sum(1 for b in report.blocks for ln in b.lines if ln.doc)
    other_n = sum(1 for b in report.blocks for ln in b.lines if not ln.doc)
    over = sum(1 for g in report.groups if g.over)
    kinds = [n.kind for n in report.not_matched]
    report.summary = {
        "students_read": (
            rows_read if rows_read is not None else len(students) + len(rejected or [])
        ),
        "matched": doc_n + other_n,
        "matched_doc": doc_n,
        "matched_other_college": other_n,
        "not_matched": kinds.count("not_matched"),
        "replaced": kinds.count("replaced"),
        "subjects_near": sum(1 for n in report.not_matched if n.cause == NEAR_SPELLING),
        **{
            f"not_matched_{c or 'other'}": sum(
                1 for n in report.not_matched if n.kind == "not_matched" and n.cause == c
            )
            for c in (*CAUSES, "")
        },
        "college_unrecognised": unrecognised,
        "classes": len(report.blocks),
        "students_checked": checked,
        "clashes": clash_students,
        "students_with_unplaced_sessions": unplaced_students,
        "sessions_unplaced": len(unplaced_sessions),
        "group_problems": problems,
        "groups": len(report.groups),
        "groups_over_limit": over,
        "differences": len(report.differences),
    }
    return report


def _fill(
    c: ClassInput,
    lines: list[tuple[tuple[Any, ...], StudentLine, _Attend, Who]],
    reader: _Reader,
    when: Callable[[int, int, int], str],
) -> ClassBlock:
    """Order the students, find the course columns and fill each student's cells."""
    lines.sort(key=lambda x: x[0])
    courses: dict[tuple[int, str], Column] = {}
    for _o, line, attend, _w in lines:
        if not line.doc:
            continue  # other colleges: lectures only, they add no tutorial or practical column
        for b in attend.batches:
            courses.setdefault(
                (b.course_id, b.kind), Column((b.course_id, b.kind), b.course, b.kind)
            )
    for _o, line, attend, _w in lines:
        kinds: dict[tuple[int, str], list[BatchRec]] = defaultdict(list)
        for b in attend.batches:
            kinds[(b.course_id, b.kind)].append(b)
            courses.setdefault(
                (b.course_id, b.kind), Column((b.course_id, b.kind), b.course, b.kind)
            )
        letters: dict[str, set[str]] = defaultdict(set)
        for key, bs in kinds.items():
            groups = [reader.printed(b) for b in bs]
            line.cells[key] = (
                " + ".join(g for g, _ in groups),
                "; ".join(t for t in (_times(b, when) for b in bs) if t),
            )
            if key[1] == "practical":
                letters[bs[0].course].update(lt for _g, lt in groups if lt)
        if not line.doc:
            lecture_courses = {k[0] for k in kinds}
            for cid, kind in courses:
                if kind in ("tutorial", "practical") and cid in lecture_courses:
                    line.cells[(cid, kind)] = (OTHER_COLLEGE, "")
            line.letters = OTHER_COLLEGE
        else:
            every = {lt for v in letters.values() for lt in v}
            if len(every) == 1 and all(len(v) == 1 for v in letters.values()):
                line.letters = next(iter(every))
            elif letters:
                line.letters = msg(
                    "sg_differs",
                    text="; ".join(
                        f"{course}: {'/'.join(sorted(v))}" for course, v in sorted(letters.items())
                    ),
                )
    ordered = sorted(
        courses.values(), key=lambda col: (_natural(col.course), KIND_ORDER.get(col.kind, 9))
    )
    return ClassBlock(c.cohort.id, c.cohort.name, ordered, [x[1] for x in lines])


def _natural(text: str) -> list[Any]:
    return roll_key(text)


def _group_lines(
    classes: list[ClassInput],
    index: UnitIndex,
    reader: _Reader,
    found: dict[int, int],
    when: Callable[[int, int, int], str],
    tutorial_max: int,
) -> list[GroupLine]:
    """Every group the app made for these classes: its size in the app and the students found."""
    out: list[GroupLine] = []
    batch_class: dict[int, str] = {}
    for c in classes:
        for u in index.units:
            if u.cohort_id != c.cohort.id or u.size <= 0:
                continue
            for b in reader.attend(who_of(index, u), False).batches:
                batch_class.setdefault(b.id, c.cohort.name)
    by_id = {b.id: b for b in reader.batches}
    for bid, cls in batch_class.items():
        b = by_id[bid]
        text, lt = reader.printed(b)
        size = max((s.size for s in b.sessions), default=0)
        n = found.get(bid, 0)
        over = b.kind == "tutorial" and max(size, n) > tutorial_max
        note = msg("sg_over_limit", limit=tutorial_max) if over else ""
        out.append(GroupLine(cls, b.course, b.kind, text, lt, _times(b, when), size, n, note, over))
    out.sort(
        key=lambda g: (
            g.class_name,
            _natural(g.course),
            KIND_ORDER.get(g.kind, 9),
            _natural(g.group),
        )
    )
    return out
