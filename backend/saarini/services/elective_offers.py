"""Offer electives: tick which electives (and skill courses) a class runs this term, type how many
students each has, and check the numbers against the class's own track rules.

Depends on: services.term_setup (the candidate rule, the option key rule), services.
course_plan_screen (read_plan, run_plan: one code path with "Add subjects for a class"),
services.course_plan_removals (pins), api.cohorts (replace_options: one code path with the
Electives tab), api.offerings' delete path (session_sync), db.models. Nothing here is hard-coded
about a programme: how many electives a student takes comes from the class's `track_rules`
(`T1=3; T2=2+6` or `all=2`), which the Structure tab edits.

`read_offers` reads (no writes). `apply_offers` adds, updates and removes ONLY the courses named,
all or nothing: the caller saves or rolls back the session, and `before_write` (the backup) runs
once, after every check has passed and before the first write. A course is offered when it is an
option of the class; offering it adds the option and its subject, un-offering removes both, but
never a subject with placed classes, locked classes or pinned slots (that refuses the whole save).
A track's student number is kept inside that track's rule as `students`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.cohorts import OptionIn, replace_options
from saarini.api.crud import apply_changes
from saarini.api.errors import AppError, bad_request, not_found
from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    Group,
    GroupSet,
    Offering,
    Placement,
    Section,
    SyncGroup,
    Term,
    User,
    Version,
)
from saarini.db.models import Session as SessionRow
from saarini.domain.course_plan import (
    GroupChoice,
    draft_items,
    fit_cap,
    group_choices,
    grouping_fits,
    hall_limit,
    one_per_section,
    suggested_split,
)
from saarini.domain.students import TooManyUnits
from saarini.io.importing.course_plan_import import (
    _auto_config,
    _program_inputs,
    capacity_tolerance,
    largest_hall,
)
from saarini.io.importing.engine import ImportBlocked
from saarini.services import audit
from saarini.services import course_plan_screen as screen
from saarini.services.session_sync import delete_offering_sessions, sync_term
from saarini.services.term_compile import unit_index
from saarini.services.term_setup import (
    _error_text,
    _hints,
    _options_for,
    has_classes,
    option_key,
    pool_programmes,
)

# the letter in a DSE code (DSEF03) as a plain word for the screen's group headings
GROUP_WORDS = {
    "A": "Accounting",
    "F": "Finance",
    "G": "General",
    "H": "Human resource",
    "I": "International business",
    "M": "Marketing",
}
_DSE = re.compile(r"^DSE([A-Z])\d+$", re.IGNORECASE)
KIND_ORDER = {"elective": 0, "skill": 1, "open_elective": 2, "generic": 3, "other": 4}
SEAT_KINDS = {
    "elective",
    "open_elective",
    "generic",
}  # skill is counted on its own; other not at all
MAX_STUDENTS = 5000


@dataclass
class GroupOption:
    """One way to group a class's sections into lecture groups for an elective."""

    groups: list[str]  # like ["A+B", "C"]
    label: str  # "A+B | C"
    sizes: list[int]  # estimated headcount of each group
    fits: bool  # every estimate is within what the biggest hall seats (with the tolerance)
    suggested: bool  # what the draft would make for this number


@dataclass
class SectionInfo:
    name: str
    students: int


@dataclass
class Candidate:
    course_id: int
    code: str | None
    name: str
    kind: str  # elective | skill | open_elective | generic | other
    group: str
    lecture: int | None
    tutorial: int | None
    practical: int | None
    offered: bool
    key: str | None
    enrolled: int | None
    has_subject: bool
    placed: bool
    no_classes: bool
    has_lecture: bool = True  # False: no lecture to share out (practical or tutorial only)
    group_options: list[GroupOption] = field(default_factory=list)
    lecture_groups: list[str] | None = None  # the subject's groups now, like ["A+B", "C"]


@dataclass
class TrackInfo:
    track: str
    electives: int
    extra_credits: int
    students: int | None


@dataclass
class Check:
    seats_expected: int | None = None
    seats_offered: int = 0
    skill_expected: int | None = None
    skill_offered: int = 0
    lines: list[str] = field(default_factory=list)


@dataclass
class OfferState:
    cohort_id: int
    label: str
    strength: int
    semester: int
    term_parity: str
    candidates: list[Candidate]
    tracks: list[TrackInfo]
    per_student: int | None
    check: Check
    sections: list[SectionInfo] = field(default_factory=list)
    largest_hall: int | None = None
    group_limit: int | None = None  # the most students one lecture may have (hall + tolerance)


@dataclass
class Offer:
    course_id: int
    offered: bool
    enrolled: int | None = None
    enrolled_given: bool = False  # False: leave the number as it is
    lecture_groups: list[str] | None = None  # None: leave them (or let the draft choose)


def group_word(code: str | None) -> str:
    m = _DSE.match((code or "").strip())
    return GROUP_WORDS.get(m.group(1).upper(), "") if m else ""


# ---------------------------------------------------------------------------- reading
def _kind(course: Course, hints: list[tuple[int, int | None]], pid: int) -> str:
    """How the screen names a course the office added by hand: its type, except that an open
    elective with no semester is generic. A core, research or untyped course is "other": it stays
    visible and can be un-offered, but it is never counted as elective seats."""
    if course.type in ("elective", "skill"):
        return course.type
    if course.type == "open_elective":
        return "generic" if (pid, None) in hints else "open_elective"
    return "other"


def _candidate_courses(
    session: Session, cohort: Cohort, options: list[ElectiveOption]
) -> list[tuple[Course, str]]:
    """The courses the class may offer, each once, with the kind the screen shows."""
    courses = list(session.scalars(select(Course).where(Course.is_active.is_(True))))
    hints = {c.id: _hints(c) for c in courses}
    pool = pool_programmes(courses, hints)
    pid, sem = cohort.programme_id, cohort.semester
    out: dict[int, tuple[Course, str]] = {}
    for c in _options_for(courses, hints, pool, pid, sem):
        out[c.id] = (c, c.type)
    for c in courses:  # generic electives: open electives hinted for the programme, no semester
        if c.type == "open_elective" and (pid, None) in hints[c.id] and c.id not in out:
            out[c.id] = (c, "generic")
    for o in options:  # whatever the office already added by hand stays on the screen
        if o.course_id not in out and (c := session.get(Course, o.course_id)) is not None:
            out[c.id] = (c, _kind(c, _hints(c), pid))
    return list(out.values())


def _subject_map(
    session: Session, cohort: Cohort
) -> dict[tuple[int, str], list[tuple[Offering, bool]]]:
    """(course id, option key lower-cased) -> the offerings whose audience names that option of
    this class, each with whether it is ONLY that option of this class (so it may be removed)."""
    out: dict[tuple[int, str], list[tuple[Offering, bool]]] = {}
    for off in session.scalars(select(Offering).where(Offering.term_id == cohort.term_id)):
        terms = (off.audience or {}).get("any") or []
        mine = [t for t in terms if t.get("cohort") == cohort.id and t.get("electives")]
        keys = {str(e).lower() for t in mine for e in t["electives"]}
        exclusive = len(mine) == len(terms) and len(keys) == 1
        for k in keys:
            out.setdefault((off.course_id, k), []).append((off, exclusive))
    return out


def _placed_ids(session: Session, offering_ids: set[int]) -> tuple[set[int], set[int]]:
    """Of `offering_ids`: (those with a placement in a draft timetable or with pinned slots, those
    placed only in published or archived timetables, which can not be edited)."""
    if not offering_ids:
        return set(), set()
    openn: set[int] = set()
    fixed: set[int] = set()
    for oid, status in session.execute(
        select(Component.offering_id, Version.status)
        .join(Batch, Batch.component_id == Component.id)
        .join(SessionRow, SessionRow.batch_id == Batch.id)
        .join(Placement, Placement.session_id == SessionRow.id)
        .join(Version, Version.id == Placement.version_id)
        .where(Component.offering_id.in_(offering_ids))
    ).all():
        (openn if status == "draft" else fixed).add(oid)
    for oid, pins in session.execute(
        select(Component.offering_id, Batch.pins)
        .join(Batch, Batch.component_id == Component.id)
        .where(Component.offering_id.in_(offering_ids))
    ).all():
        if pins:
            openn.add(oid)
    return openn, fixed - openn


def _covering(session: Session, cohort: Cohort) -> set[int]:
    """The courses that already have a subject (under any audience) for this class's set."""
    ids = {c.id for c in screen.class_set(session, cohort.term_id, cohort.id)} or {cohort.id}
    out: set[int] = set()
    for off in session.scalars(select(Offering).where(Offering.term_id == cohort.term_id)):
        terms = (off.audience or {}).get("any") or []
        if any(t.get("cohort") in ids for t in terms):
            out.add(off.course_id)
    return out


def _code_counts(session: Session, cohort: Cohort) -> dict[str, int]:
    """Option key (lower-cased) -> how many of the class's combination groups use it."""
    out: dict[str, int] = {}
    for electives in session.scalars(
        select(Group.electives)
        .join(GroupSet, Group.group_set_id == GroupSet.id)
        .where(GroupSet.cohort_id == cohort.id, GroupSet.kind == "combinations")
    ):
        for key in {str(e).lower() for e in electives or []}:
            out[key] = out.get(key, 0) + 1
    return out


def _options(session: Session, cohort: Cohort) -> list[ElectiveOption]:
    return list(
        session.scalars(
            select(ElectiveOption)
            .where(ElectiveOption.cohort_id == cohort.id)
            .order_by(ElectiveOption.key, ElectiveOption.id)
        )
    )


def class_sections(session: Session, cohort: Cohort) -> list[tuple[str, int]]:
    """The class's visible sections that have students, in the class's order: (name, students)."""
    return [
        (s.name, s.strength)
        for s in session.scalars(
            select(Section).where(Section.cohort_id == cohort.id).order_by(Section.sort_order)
        )
        if not s.is_hidden and (s.strength or 0) > 0
    ]


def _limit(session: Session, cohort: Cohort) -> tuple[int | None, float]:
    """(the biggest hall, the most students one lecture may have). No hall: no limit."""
    hall = largest_hall(session)
    if not hall:
        return hall, math.inf
    return hall, hall_limit(hall, capacity_tolerance(session, cohort.term_id))


def _text(groups: tuple[tuple[str, ...], ...]) -> list[str]:
    return ["+".join(g) for g in groups]


def _option(choice: GroupChoice, suggested: bool) -> GroupOption:
    return GroupOption(
        groups=_text(choice.groups),
        label=choice.label,
        sizes=list(choice.sizes),
        fits=choice.fits,
        suggested=suggested,
    )


def group_options(
    students: int, sections: list[tuple[str, int]], limit: float
) -> list[GroupOption]:
    """The ways to group the sections for an elective of `students`, the suggested one flagged and
    first, the others best first. Every way for up to 4 sections; for more, only the suggested
    one and one lecture per section."""
    if len(sections) < 2:
        return []
    best = suggested_split(students, sections, limit)
    if len(sections) <= 4:
        out = [
            _option(c, c.groups == best.groups) for c in group_choices(students, sections, limit)
        ]
        out.sort(key=lambda o: not o.suggested)  # stable: the rest stay best first
        return out
    one_each = one_per_section(students, sections, limit)
    out = [_option(best, True)]
    if one_each.groups != best.groups:
        out.append(_option(one_each, False))
    return out


def check_lecture_groups(groups: list[str], sections: list[tuple[str, int]]) -> list[str]:
    """The groups as text for the plan (sections in the class's order, groups by their first
    section; one group with every section is []). Raises a 400 for a section that is not the
    class's, or a section left out or repeated."""
    names = [n for n, _s in sections]
    lower = {n.lower(): n for n in names}
    seen: list[str] = []
    parts: list[list[str]] = []
    for g in groups:
        part: list[str] = []
        for raw in g.split("+"):
            x = raw.strip().removeprefix("Section ").strip()
            if not x:
                continue
            if x.lower() not in lower:
                raise bad_request(f"{x} is not a section of this class.")
            part.append(lower[x.lower()])
        if part:
            parts.append(part)
            seen += part
    if parts and sorted(seen) != sorted(names):
        raise bad_request("Each section must be in exactly one lecture group.")
    if not parts and names:
        return []
    order = {n: i for i, n in enumerate(names)}
    parts = sorted((sorted(p, key=order.__getitem__) for p in parts), key=lambda p: order[p[0]])
    return [] if len(parts) <= 1 else ["+".join(p) for p in parts]


def _as_text(groups: list[str], sections: list[tuple[str, int]]) -> list[str]:
    """Existing groups in the screen's form: no group text means one group with every section."""
    try:
        norm = check_lecture_groups(groups, sections)
    except AppError:
        norm = list(groups)
    return norm or ["+".join(n for n, _s in sections)]


def _existing_groups(
    session: Session, cohort: Cohort, offering_ids: set[int]
) -> dict[int, list[str]]:
    """Offering id -> the lecture groups the plan shows for it (only subjects the plan can write
    again exactly)."""
    if not offering_ids:
        return {}
    view = screen.read_plan(session, cohort.term_id, cohort.id)
    return {
        r.offering_id: list(r.lecture_groups)
        for r in view.rows
        if r.offering_id in offering_ids and r.state == screen.EXISTING
    }


def _lecture_offerings(session: Session, offering_ids: set[int]) -> set[int]:
    """Of `offering_ids`: those that have a lecture (a lecture component with a group)."""
    if not offering_ids:
        return set()
    return set(
        session.scalars(
            select(Component.offering_id)
            .join(Batch, Batch.component_id == Component.id)
            .where(Component.offering_id.in_(offering_ids), Component.kind == "lecture")
        )
    )


def _has_lecture(session: Session, course: Course, offerings: list[Offering]) -> bool:
    """A subject has a lecture when it has a lecture group; before it is made, when the course
    has lecture periods. A practical-only or tutorial-only course never has lecture groups."""
    if offerings:
        return bool(_lecture_offerings(session, {o.id for o in offerings}))
    return (course.default_lecture_periods or 0) > 0


def read_offers(session: Session, cohort: Cohort) -> OfferState:
    term = session.get(Term, cohort.term_id)
    options = _options(session, cohort)
    by_course: dict[int, ElectiveOption] = {}
    for o in options:
        by_course.setdefault(o.course_id, o)
    subjects = _subject_map(session, cohort)
    open_ids, fixed_ids = _placed_ids(session, {off.id for v in subjects.values() for off, _x in v})
    placed = open_ids | fixed_ids
    sections = class_sections(session, cohort)
    _hall, limit = _limit(session, cohort)
    current = (
        _existing_groups(session, cohort, {off.id for v in subjects.values() for off, _x in v})
        if len(sections) >= 2
        else {}
    )
    lectured = _lecture_offerings(session, {off.id for v in subjects.values() for off, _x in v})
    cands: list[Candidate] = []
    for course, kind in _candidate_courses(session, cohort, options):
        opt = by_course.get(course.id)
        offs = subjects.get((course.id, opt.key.lower()), []) if opt else []
        has_lecture = (
            any(off.id in lectured for off, _x in offs)
            if offs
            else (course.default_lecture_periods or 0) > 0
        )
        shown = None
        if has_lecture and opt is not None and len(offs) == 1 and offs[0][0].id in current:
            shown = _as_text(current[offs[0][0].id], sections)
        cands.append(
            Candidate(
                course_id=course.id,
                code=course.code,
                name=course.name,
                kind=kind,
                group=group_word(course.code),
                lecture=course.default_lecture_periods,
                tutorial=course.default_tutorial_periods,
                practical=course.default_practical_periods,
                offered=opt is not None,
                key=opt.key if opt else None,
                enrolled=opt.enrolled if opt else None,
                has_subject=bool(offs),
                placed=any(off.id in placed for off, _x in offs),
                no_classes=not has_classes(course),
                has_lecture=has_lecture,
                group_options=group_options(opt.enrolled, sections, limit)
                if has_lecture and opt is not None and opt.enrolled is not None
                else [],
                lecture_groups=shown,
            )
        )
    cands.sort(
        key=lambda c: (KIND_ORDER[c.kind], c.group or "~", c.code or "", c.name, c.course_id)
    )
    rules = cohort.track_rules or {}
    tracks = [
        TrackInfo(
            track=name,
            electives=int(e.get("electives") or 0),
            extra_credits=int(e.get("extra_credits") or 0),
            students=e.get("students"),
        )
        for name, e in sorted((rules.get("tracks") or {}).items())
    ]
    per_student = int(rules["electives"]) if "electives" in rules and not tracks else None
    return OfferState(
        cohort_id=cohort.id,
        label=cohort.display_name,
        strength=cohort.strength,
        semester=cohort.semester,
        term_parity="odd" if term is not None and term.parity == "odd" else "even",
        candidates=cands,
        tracks=tracks,
        per_student=per_student,
        check=make_check(cohort.strength, cands, tracks, per_student),
        sections=[SectionInfo(n, k) for n, k in sections],
        largest_hall=_hall,
        group_limit=None if math.isinf(limit) else int(fit_cap(limit)),
    )


# ---------------------------------------------------------------------------- the check
def _short(n: int) -> str:
    return f"{n} short" if n > 0 else f"{-n} extra"


def _names(cands: list[Candidate]) -> str:
    names = [c.code or c.name for c in cands]
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(names[:5]) + more


def make_check(
    strength: int, cands: list[Candidate], tracks: list[TrackInfo], per_student: int | None
) -> Check:
    """Compare the seats offered with the seats the class's own rules ask for."""
    offered = [c for c in cands if c.offered]
    seat_cands = [c for c in offered if c.kind in SEAT_KINDS]
    skill_cands = [c for c in offered if c.kind == "skill"]
    out = Check(
        seats_offered=sum(c.enrolled or 0 for c in seat_cands),
        skill_offered=sum(c.enrolled or 0 for c in skill_cands),
    )
    lines = out.lines
    seats_ready = all(c.enrolled is not None for c in seat_cands)
    skill_ready = all(c.enrolled is not None for c in skill_cands)
    terms: list[str] = []
    blank_tracks = False
    if tracks:
        needed = [t for t in tracks if t.electives > 0]
        given = [t for t in needed if t.students is not None]
        if given:
            out.seats_expected = sum(t.electives * (t.students or 0) for t in given)
        for t in needed:
            if t.students is None:
                blank_tracks = True
                lines.append(f"Track {t.track[1:]} has no student number yet.")
        terms = [f"{t.electives} x {t.students}" for t in given]
    elif per_student is not None and strength > 0:
        out.seats_expected = strength * per_student
        out.skill_expected = strength if any(c.kind == "skill" for c in cands) else None
        terms = [f"{per_student} x {strength}"]
    missing = [c for c in offered if c.enrolled is None and c.kind != "other"]
    if missing:
        one = len(missing) == 1
        lines.append(
            f"{len(missing)} offered {'course has' if one else 'courses have'} no student number "
            f"yet: {_names(missing)}."
        )
    if out.seats_expected is not None and seats_ready and not blank_tracks:
        diff = out.seats_expected - out.seats_offered
        if diff:
            lines.append(
                f"Students need about {out.seats_expected} elective seats ({' + '.join(terms)}) "
                f"but {out.seats_offered} are offered: {_short(diff)}."
            )
    if out.skill_expected is not None and skill_ready:
        diff = out.skill_expected - out.skill_offered
        if diff:
            lines.append(
                f"Students need about {out.skill_expected} skill-course seats but "
                f"{out.skill_offered} are offered: {_short(diff)}."
            )
    if out.seats_expected is None and not tracks:
        lines.append(
            "This class has no rule for how many electives each student takes, so the seats "
            "can not be checked. Add one under Structure."
        )
    elif not lines:
        lines.append("The numbers add up.")
    return out


# ---------------------------------------------------------------------------- writing
def _plain_list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def apply_offers(
    session: Session,
    cohort: Cohort,
    offers: list[Offer],
    track_students: dict[str, int | None],
    actor: User,
    *,
    before_write: Callable[[], None] | None = None,
) -> list[str]:
    """Add, update and remove only the named courses. Raises AppError (400, 404 or 409) and
    writes nothing when anything is refused; the caller rolls the session back on any error.
    Returns plain notes for the response (a subject whose lecture groups could not be redrawn)."""
    if len({o.course_id for o in offers}) != len(offers):
        raise bad_request("Each course can be named only once.")
    for value in track_students.values():
        if value is not None and not 0 <= value <= MAX_STUDENTS:
            raise bad_request(f"A track's students must be between 0 and {MAX_STUDENTS}.")
    options = _options(session, cohort)
    by_course: dict[int, list[ElectiveOption]] = {}
    for o in options:
        by_course.setdefault(o.course_id, []).append(o)
    allowed = {c.id for c, _k in _candidate_courses(session, cohort, options)}
    subjects = _subject_map(session, cohort)
    members = screen.class_set(session, cohort.term_id, cohort.id)
    leader = members[0] if members and members[0].id != cohort.id else None

    adds: list[tuple[Course, Offer]] = []
    updates: list[tuple[ElectiveOption, Offer]] = []
    removes: list[ElectiveOption] = []
    sections = class_sections(session, cohort)
    explicit: dict[int, list[str]] = {}  # course id -> the lecture groups the office chose
    for offer in offers:
        course = session.get(Course, offer.course_id)
        if course is None:
            raise not_found("course")
        if offer.offered and offer.lecture_groups is not None:
            explicit[course.id] = check_lecture_groups(offer.lecture_groups, sections)
        have = by_course.get(course.id, [])
        if offer.offered and not have:
            if leader is not None:
                raise bad_request(
                    f"This class attends lectures with {leader.display_name}. "
                    "Offer its electives from that class."
                )
            if course.id not in allowed:
                raise bad_request(
                    f"{course.name} is not one of the electives this class can offer."
                )
            if not has_classes(course):
                raise bad_request(
                    f"{course.name} has no lecture, tutorial or practical periods, so it can not "
                    "be offered. Give it periods under Courses first."
                )
            adds.append((course, offer))
        elif offer.offered:
            updates.append((have[0], offer))
        else:
            removes.extend(have)

    for cid in list(explicit):  # a practical-only or tutorial-only course has no lecture to share
        have = by_course.get(cid)
        found = subjects.get((cid, have[0].key.lower()), []) if have else []
        course = session.get(Course, cid)
        if course is None or not _has_lecture(session, course, [off for off, _x in found]):
            del explicit[cid]

    # a subject can go only when nothing is placed, locked or pinned, it is only this option's,
    # and no student code still uses the option
    removing: dict[int, list[Offering]] = {}  # option id -> its subjects
    blocked: list[str] = []
    published: list[str] = []
    shared: list[str] = []
    in_codes: list[tuple[str, int]] = []
    names = {c.id: c.name for c in session.scalars(select(Course))}
    open_ids, fixed_ids = _placed_ids(
        session,
        {off.id for o in removes for off, _x in subjects.get((o.course_id, o.key.lower()), [])},
    )
    codes = _code_counts(session, cohort)
    for o in removes:
        found = subjects.get((o.course_id, o.key.lower()), [])
        name = names.get(o.course_id, o.label)
        if any(off.id in open_ids for off, _x in found):
            blocked.append(name)
        elif any(off.id in fixed_ids for off, _x in found):
            published.append(name)
        elif any(not exclusive for _off, exclusive in found):
            shared.append(name)
        elif codes.get(o.key.lower()):
            in_codes.append((name, codes[o.key.lower()]))
        else:
            removing[o.id] = [off for off, _x in found]
    if blocked:
        many = len(blocked) > 1
        raise AppError(
            409,
            "elective_placed",
            f"{_plain_list(blocked)} already {'have' if many else 'has'} classes placed. "
            "Remove them from the timetable first.",
        )
    if published:
        many = len(published) > 1
        raise AppError(
            409,
            "elective_published",
            f"{_plain_list(published)} {'are' if many else 'is'} in a published timetable, "
            f"so {'they' if many else 'it'} can not be removed.",
        )
    if shared:
        raise AppError(
            409,
            "elective_shared",
            f"{_plain_list(shared)} is also taught to other students. "
            "Remove it under Who teaches what instead.",
        )
    if in_codes:
        used = " ".join(
            f"{n} is still used by {c} student {'code' if c == 1 else 'codes'}."
            for n, c in in_codes
        )
        raise AppError(
            409, "elective_in_codes", f"{used} Remove those codes under Combinations first."
        )

    rules = deepcopy(cohort.track_rules) if cohort.track_rules else None
    track_change = False
    if rules and rules.get("tracks"):
        for name, number in track_students.items():
            entry = rules["tracks"].get(name)
            if entry is None:
                continue  # an unknown track is ignored
            if number is None:
                track_change = track_change or "students" in entry
                entry.pop("students", None)
            else:
                track_change = track_change or entry.get("students") != number
                entry["students"] = number
    opt_before = {o.id: o.enrolled for o in options}
    enrol_change = any(
        offer.enrolled_given and offer.enrolled != opt.enrolled for opt, offer in updates
    )
    group_change = False  # an existing subject whose groups differ from the ones chosen
    if explicit:
        mine = [(opt, subjects.get((opt.course_id, opt.key.lower()), [])) for opt, _o in updates]
        current = _existing_groups(
            session,
            cohort,
            {f[0][0].id for opt, f in mine if opt.course_id in explicit and len(f) == 1},
        )
        for opt, found in mine:
            if opt.course_id not in explicit or not found:
                continue
            if len(found) == 1 and found[0][0].id in current:
                now = _as_text(current[found[0][0].id], sections)
                want = explicit[opt.course_id] or ["+".join(n for n, _s in sections)]
                group_change = group_change or now != want
            else:
                group_change = True  # not rewritable by the plan: a note says so
    covered = _covering(session, cohort)
    late = [  # an option with no subject at all for this class set (any audience) gets one
        opt
        for opt, _o in updates
        if leader is None
        and opt.course_id not in covered
        and (c := session.get(Course, opt.course_id)) is not None
        and has_classes(c)
    ]
    if not (adds or removes or enrol_change or track_change or late or group_change):
        return []
    if before_write is not None:
        before_write()

    # ---- writes
    for offs in removing.values():
        for off in offs:
            delete_offering_sessions(session, off.id)
            audit.record(session, actor, "delete", "offering", off.id, "elective un-offered")
            session.delete(off)
    session.flush()
    gone = {o.id for o in removes}
    taken = {o.key.upper() for o in options if o.id not in gone}
    wanted: list[OptionIn] = []
    for o in options:
        if o.id in gone:
            continue
        enrolled = o.enrolled
        for opt, offer in updates:
            if opt.id == o.id and offer.enrolled_given:
                enrolled = offer.enrolled
        wanted.append(
            OptionIn(id=o.id, key=o.key, course_id=o.course_id, label=o.label, enrolled=enrolled)
        )
    new_keys: list[tuple[str, Course]] = []
    for course, offer in adds:
        key = option_key(course.code, taken, course.id)
        taken.add(key.upper())
        wanted.append(
            OptionIn(key=key, course_id=course.id, label=course.name[:120], enrolled=offer.enrolled)
        )
        new_keys.append((key, course))
    replace_options(session, cohort, wanted, actor)
    new_keys += [(opt.key, c) for opt in late if (c := session.get(Course, opt.course_id))]
    notes: list[str] = []
    for opt, offer in updates:  # a chosen split, or a changed number, may need other groups
        chosen = explicit.get(opt.course_id)
        if chosen is not None or (offer.enrolled_given and offer.enrolled != opt_before[opt.id]):
            again = _regroup(
                session,
                cohort,
                opt,
                subjects,
                names,
                actor,
                notes,
                chosen,
                sections,
                offer.enrolled if offer.enrolled_given else opt.enrolled,
            )
            if again is not None:
                new_keys.append(again)
    by_key = {key: explicit[course.id] for key, course in new_keys if course.id in explicit}
    if new_keys:
        _add_subjects(session, cohort, new_keys, actor, by_key)
    notes += _hall_advice(session, cohort, new_keys, by_key, sections, adds, updates, names)
    if track_change and rules is not None:
        apply_changes(cohort, {"track_rules": rules}, actor.id)
    audit.record(
        session, actor, "update", "class", cohort.id, f"{cohort.display_name}: electives offered"
    )
    session.flush()
    try:  # headcounts follow the new numbers and options (and "no choices yet" can flip)
        sync_term(session, unit_index(session, cohort.term_id), cohort.term_id)
    except TooManyUnits as exc:
        raise bad_request(str(exc)) from exc
    return notes


def _plain(course: str, why: str) -> str:
    return (
        f"{course}: its lecture groups were not changed because {why}. "
        "Adjust them under Who teaches what."
    )


def _is_pristine(session: Session, off: Offering, course: Course) -> bool:
    """True when the subject holds nothing but what the plan writes for this course from its own
    periods, so that making it again loses nothing: no notes, label, colour or review flag; every
    component with the course's default periods and the automatic group settings the plan would
    write (no teacher list, limits or switches changed); every group with no hall, hall wish,
    headcount, feature, mode, sync or session teacher set by hand."""
    if off.notes or off.label_override or off.colour_override is not None or off.needs_review:
        return False
    got = screen.resolve_periods(screen._defaults_of(course), None, None, None, None)
    expected = {"tutorial": got.tutorial, "practical": got.practical}
    batch_ids: set[int] = set()
    for comp in session.scalars(select(Component).where(Component.offering_id == off.id)):
        if comp.required_features or comp.preferred_halls:
            return False
        if comp.kind == "lecture":
            if comp.auto_group:
                return False
        elif comp.kind in expected:
            want = _auto_config(comp.kind, expected[comp.kind], got.practical_groups, None)
            if comp.auto_group != want:
                return False
        else:
            return False
        for b in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
            batch_ids.add(b.id)
            if (
                b.hall_lock is not None
                or b.preferred_halls
                or b.headcount_override is not None
                or b.required_features
                or b.teaching_mode != "co_teach"
                or b.sync_group_id is not None
            ):
                return False
            if comp.kind == "lecture" and (
                b.periods_per_week != got.lecture or b.block_pattern not in ("auto", "")
            ):
                return False
    if not batch_ids:
        return True
    for teacher_override, teacher_ids in session.execute(
        select(SessionRow.teacher_override, SessionRow.teacher_ids).where(
            SessionRow.batch_id.in_(batch_ids)
        )
    ):
        if teacher_override or teacher_ids:
            return False
    for sg in session.scalars(select(SyncGroup).where(SyncGroup.term_id == off.term_id)):
        if batch_ids & {int(i) for i in sg.batch_ids or []}:
            return False
    return True


def _regroup(
    session: Session,
    cohort: Cohort,
    opt: ElectiveOption,
    subjects: dict[tuple[int, str], list[tuple[Offering, bool]]],
    names: dict[int, str],
    actor: User,
    notes: list[str],
    chosen: list[str] | None = None,
    sections: list[tuple[str, int]] | None = None,
    students: int | None = None,
) -> tuple[str, Course] | None:
    """An existing elective's lecture groups may need to change: the office chose them (`chosen`),
    or its number changed and the groups it has no longer fit the biggest hall (then the draft's
    groups for the new number are used; a number that still fits leaves the groups, and the
    office's choice, alone). If they differ from the subject's and it is safe, the subject is
    removed so that it is made again as a new one (returns the key and course to make). Safe means
    no placements or pins in any version, no teacher on any of its groups, only this option of
    this class, and nothing set by hand (`_is_pristine`). Otherwise the subject is left alone and
    a note says why (an unsafe subject; for a chosen split also one the plan can not write
    again). A course with no lecture is never touched."""
    sections = sections or []
    found = subjects.get((opt.course_id, opt.key.lower()), [])
    course = session.get(Course, opt.course_id)
    name = names.get(opt.course_id, opt.label)
    if not found or course is None or not _has_lecture(session, course, [f[0] for f in found]):
        return None
    ids = {c.id for c in screen.class_set(session, cohort.term_id, cohort.id)}
    view = screen.read_plan(session, cohort.term_id, cohort.id)
    now = None
    if len(found) == 1:
        now = next((r for r in view.rows if r.offering_id == found[0][0].id), None)
    if now is None or now.state != screen.EXISTING:
        if chosen is not None:
            notes.append(_plain(name, "it was set up by hand"))
        return None
    off, exclusive = found[0]
    if chosen is not None:
        every = ["+".join(n for n, _s in sections)]
        if _as_text(now.lecture_groups, sections) == (chosen or every):
            return None
    else:
        _hall, limit = _limit(session, cohort)
        have = _as_text(now.lecture_groups, sections)
        if not students or grouping_fits(students, sections, [g.split("+") for g in have], limit):
            return None  # still fits: what is there (and what the office chose) stays
        want = next(
            (
                d
                for d in draft_items(_program_inputs(session, cohort.term_id))
                if set(d.class_ids) == ids and d.who == now.who and d.course_id == opt.course_id
            ),
            None,
        )
        if want is None or list(want.lecture_groups) == list(now.lecture_groups):
            return None
    if len(now.class_ids) > 1 or not exclusive:
        if chosen is not None:
            notes.append(_plain(name, "it is shared with another class"))
        return None
    open_ids, fixed_ids = _placed_ids(session, {off.id})
    taught = session.scalar(
        select(BatchTeacher.id)
        .join(Batch, BatchTeacher.batch_id == Batch.id)
        .join(Component, Batch.component_id == Component.id)
        .where(Component.offering_id == off.id)
        .limit(1)
    )
    if open_ids or fixed_ids or taught is not None:
        notes.append(_plain(name, "it already has teachers or placed classes"))
        return None
    if not _is_pristine(session, off, course):
        notes.append(_plain(name, "it has settings you made (teachers, halls or periods)"))
        return None
    delete_offering_sessions(session, off.id)
    audit.record(session, actor, "delete", "offering", off.id, "elective regrouped")
    session.delete(off)
    session.flush()
    return (opt.key, course)


def _add_subjects(
    session: Session,
    cohort: Cohort,
    new_keys: list[tuple[str, Course]],
    actor: User,
    chosen: dict[str, list[str]] | None = None,
) -> None:
    """A subject for each new option, through "Add subjects for a class" (who = "Elective <key>").
    `chosen` holds the lecture groups the office picked, by option key; the others get the draft's."""
    view = screen.read_plan(session, cohort.term_id, cohort.id)
    suggested = {
        r.who: r for r in view.rows if r.state == screen.SUGGESTED and r.course_id is not None
    }
    rows: list[screen.RowIn] = []
    courses: list[Course] = []
    for key, course in new_keys:
        r = suggested.get(f"Elective {key}")
        if r is None or r.course_id != course.id:
            raise bad_request(
                f"{course.name} could not be added: it already has classes in this class's plan "
                "under another audience. Check it under Who teaches what."
            )
        rows.append(
            screen.RowIn(
                course_id=r.course_id,
                class_ids=list(r.class_ids),
                who=r.who,
                lecture_groups=list(chosen[key] if chosen and key in chosen else r.lecture_groups),
                block_pattern=r.block_pattern,
            )
        )
        courses.append(course)
    try:
        dry = screen.run_plan(
            session, cohort.term_id, cohort.id, rows, False, actor.id, commit=False
        )
        for rep in dry.rows:
            if rep.status == "error":
                raise bad_request(
                    f"{courses[rep.index].name} could not be added: {_error_text(rep.errors)}."
                )
        screen.run_plan(session, cohort.term_id, cohort.id, rows, False, actor.id, commit=True)
    except ImportBlocked as exc:
        raise bad_request(str(exc)) from exc


def _hall_advice(
    session: Session,
    cohort: Cohort,
    made: list[tuple[str, Course]],
    chosen: dict[str, list[str]],
    sections: list[tuple[str, int]],
    adds: list[tuple[Course, Offer]],
    updates: list[tuple[ElectiveOption, Offer]],
    names: dict[int, str],
) -> list[str]:
    """Plain advice (never a refusal) for a lecture group the office chose that is bigger than the
    biggest hall seats, once the subject has been made with it."""
    hall, limit = _limit(session, cohort)
    total = sum(n for _name, n in sections)
    if not hall or not total or not chosen:
        return []
    students: dict[int, int | None] = {c.id: o.enrolled for c, o in adds}
    for opt, offer in updates:
        students[opt.course_id] = offer.enrolled if offer.enrolled_given else opt.enrolled
    lines: list[str] = []
    for key, course in made:
        groups = chosen.get(key)
        enrolled = students.get(course.id)
        if groups is None or not enrolled:
            continue
        for text in groups or ["+".join(n for n, _s in sections)]:
            size = dict(sections)
            mine = sum(size.get(x.strip(), 0) for x in text.split("+"))
            est = enrolled * mine / total
            if est > fit_cap(limit):
                lines.append(
                    f"{names.get(course.id, course.name)}: the group {text} has about "
                    f"{round(est)} students, more than the biggest hall seats ({hall}). "
                    "Split it further."
                )
    return lines
