"""Draft a course plan for a term: which courses each set of classes sits together for.

PURE. Classes linked by "attends lectures with" form one set (the class others point to is the
primary). For each set the draft lists the core courses of the primary class, the research course
for the research section, every elective and offered skill course from the primary class's
elective options, and the skill course given to a track. (A generic elective given to one track
is added by hand as a row with Who = the track: it has no elective key.) The office checks the
rows, adjusts them and uploads them again. Numbers come from the final student list if there is
one, else from the subject totals; with neither, an elective gets one lecture group.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from saarini.domain.tutorial_groups import split_sections


@dataclass(frozen=True)
class DraftClass:
    id: int
    name: str
    programme_id: int
    semester: int
    sections: tuple[tuple[str, int], ...]  # (name, students)
    has_tracks: bool = False
    research_section: str | None = None  # the section a research track is bound to
    lectures_with: int | None = None


@dataclass(frozen=True)
class DraftCourse:
    id: int
    code: str
    name: str
    type: str
    hints: tuple[tuple[int, int | None], ...] = ()  # (programme id, semester)
    lecture_periods: int | None = None  # the course's own; 0 = no lecture; None = not known


@dataclass(frozen=True)
class DraftOption:
    cohort_id: int
    key: str
    course_id: int
    students: int | None  # final list if there is one, else the subject total


@dataclass
class DraftInputs:
    classes: list[DraftClass] = field(default_factory=list)
    courses: list[DraftCourse] = field(default_factory=list)
    options: list[DraftOption] = field(default_factory=list)
    largest_hall: int | None = None
    capacity_tolerance: float = 0.0  # the term's Rules tolerance: a hall may be this much short


@dataclass(frozen=True)
class DraftItem:
    """One drafted row, with the ids the screen needs (the text row is `DraftItem.text_row`)."""

    class_ids: tuple[int, ...]  # the set of classes, the primary first
    class_names: tuple[str, ...]
    course_id: int
    course_label: str
    who: str
    lecture_groups: tuple[str, ...] = ()

    def text_row(self) -> list[str]:
        """The row in the Course plan column order (without the header)."""
        classes = "; ".join(self.class_names)
        return [classes, self.course_label, self.who, "; ".join(self.lecture_groups)] + [""] * 6


# Types students choose between: never drafted for everyone, only as an elective option row.
CHOSEN_TYPES = frozenset({"elective", "open_elective"})


def _label(c: DraftCourse) -> str:
    return c.code or c.name


def _sets(classes: list[DraftClass]) -> list[list[DraftClass]]:
    """Group classes by the class their lectures point to (the primary comes first)."""
    by_id = {c.id: c for c in classes}

    def root(c: DraftClass) -> DraftClass:
        seen = {c.id}
        while c.lectures_with in by_id and c.lectures_with not in seen:
            c = by_id[c.lectures_with]  # type: ignore[index]
            seen.add(c.id)
        return c

    groups: dict[int, list[DraftClass]] = {}
    for c in classes:
        groups.setdefault(root(c).id, []).append(c)
    out = []
    for rid, members in groups.items():
        members.sort(key=lambda c: (c.id != rid, c.id))
        out.append(members)
    return out


def _hinted(course: DraftCourse, cls: DraftClass) -> bool:
    return any(p == cls.programme_id and s == cls.semester for p, s in course.hints)


def _hinted_programme_any_sem(course: DraftCourse, cls: DraftClass) -> bool:
    return any(p == cls.programme_id and s is None for p, s in course.hints)


def _letters(names: list[str]) -> str:
    return "+".join(names)


def draft_rows(inputs: DraftInputs) -> list[list[str]]:
    """Rows in the Course plan column order (without the header)."""
    return [item.text_row() for item in draft_items(inputs)]


def draft_items(inputs: DraftInputs) -> list[DraftItem]:
    """The drafted rows, set by set, each with its class and course ids."""
    courses = {c.id: c for c in inputs.courses}
    items: list[DraftItem] = []
    for members in _sets(inputs.classes):
        primary = members[0]
        class_ids = tuple(c.id for c in members)
        class_names = tuple(c.name for c in members)
        open_sections = [name for name, _n in primary.sections if name != primary.research_section]

        def row(
            course: DraftCourse,
            who: str,
            groups: tuple[str, ...] = (),
            class_ids: tuple[int, ...] = class_ids,
            class_names: tuple[str, ...] = class_names,
        ) -> None:
            items.append(DraftItem(class_ids, class_names, course.id, _label(course), who, groups))

        options = [o for o in inputs.options if o.cohort_id == primary.id]
        option_courses = {o.course_id for o in options}
        for course in inputs.courses:
            if course.id in option_courses:
                continue
            if course.type == "research":
                if _hinted(course, primary) and primary.research_section:
                    row(course, f"Section {primary.research_section}")
            elif course.type == "skill":
                if _hinted(course, primary) or _hinted_programme_any_sem(course, primary):
                    who = "Track 1" if primary.has_tracks else "All"
                    row(course, who, tuple(open_sections) if len(open_sections) > 1 else ())
            elif course.type not in CHOSEN_TYPES and _hinted(course, primary):  # core and the rest
                if open_sections:
                    row(course, "Sections " + _letters(open_sections), tuple(open_sections))
                else:
                    row(course, "All")
        for o in sorted(options, key=lambda o: o.key):
            course = courses.get(o.course_id)
            if course is None:
                continue
            groups = (
                ""  # nothing to share out: the course has no lecture
                if course.lecture_periods == 0
                else _elective_groups(o, primary, inputs.largest_hall, inputs.capacity_tolerance)
            )
            row(course, f"Elective {o.key}", tuple(groups.split("; ")) if groups else ())
    return items


def _elective_groups(
    o: DraftOption, primary: DraftClass, largest_hall: int | None, tolerance: float = 0.0
) -> str:
    """One lecture group if the students fit the largest hall, else the best split of the sections
    (see `best_split`). Text like "A; B+C" (a group may hold several sections taught together)."""
    if not o.students or not largest_hall:
        return ""
    sizes = [(n, s) for n, s in primary.sections if s > 0]
    choice = suggested_split(o.students, sizes, hall_limit(largest_hall, tolerance))
    return "" if len(choice.groups) < 2 else "; ".join(_letters(list(g)) for g in choice.groups)


# ---------------------------------------------------------------------------- lecture groups
MAX_PARTITION_SECTIONS = 8  # Bell(8) = 4140 ways to group 8 sections; beyond that, share them out
_EPS = 1e-9


def fit_cap(limit: float) -> float:
    """The most students one group may be ESTIMATED at and still fit: the limit rounded down (the
    solver rounds a headcount up, so 111.05 students need 112 seats). No limit stays no limit."""
    return limit if math.isinf(limit) else math.floor(limit + _EPS)


def hall_limit(largest_hall: int, tolerance: float = 0.0) -> float:
    """The most students one lecture may hold: the biggest hall plus the Rules tolerance (a hall
    may seat a group that is `tolerance` bigger than it)."""
    return largest_hall / (1 - tolerance) if 0 <= tolerance < 1 else float(largest_hall)


@dataclass(frozen=True)
class GroupChoice:
    """One way to group the sections of a class into lecture groups for one elective."""

    groups: tuple[tuple[str, ...], ...]  # each group's sections, in the class's order
    sizes: tuple[int, ...]  # estimated headcount of each group
    fits: bool  # every group is within the limit

    @property
    def label(self) -> str:
        return " | ".join(_letters(list(g)) for g in self.groups)


def set_partitions(items: Sequence[int]) -> Iterator[list[list[int]]]:
    """Every way to put `items` into groups (a set partition), each group and the list of groups
    in the order of the items."""
    if not items:
        yield []
        return
    first, rest = items[0], items[1:]
    for part in set_partitions(rest):
        yield [[first], *part]
        for i in range(len(part)):
            yield [*part[:i], [first, *part[i]], *part[i + 1 :]]


def _estimates(
    students: int, sizes: Sequence[tuple[str, int]], parts: Sequence[Sequence[int]]
) -> list[float]:
    total = sum(n for _name, n in sizes) or 1
    return [students * sum(sizes[i][1] for i in g) / total for g in parts]


def _choice(
    sizes: Sequence[tuple[str, int]],
    parts: Sequence[Sequence[int]],
    est: Sequence[float],
    limit: float,
) -> GroupChoice:
    return GroupChoice(
        tuple(tuple(sizes[i][0] for i in g) for g in parts),
        tuple(round(e) for e in est),
        all(e <= fit_cap(limit) for e in est),
    )


def group_choices(
    students: int, sizes: Sequence[tuple[str, int]], limit: float
) -> list[GroupChoice]:
    """EVERY way to group the sections (up to MAX_PARTITION_SECTIONS of them), best first. A group's
    headcount is estimated as the elective's students shared in proportion to the sections' sizes
    (the real split of the elective between sections is not known). Those that fit the limit come
    first, fewest groups first and then the smallest largest group; those that do not fit follow,
    smallest largest group first. Ties keep the class's own order of sections."""
    if len(sizes) > MAX_PARTITION_SECTIONS:
        raise ValueError("too many sections to list every grouping")
    ranked: list[tuple[tuple[int, int, float, list[list[int]]], GroupChoice]] = []
    for part in set_partitions(list(range(len(sizes)))):
        part = sorted(part, key=lambda g: g[0])
        est = _estimates(students, sizes, part)
        choice = _choice(sizes, part, est, limit)
        key = (0 if choice.fits else 1, len(part) if choice.fits else 0, max(est), part)
        ranked.append((key, choice))
    ranked.sort(key=lambda kc: kc[0])
    return [c for _k, c in ranked]


def group_estimates(
    students: int, sizes: Sequence[tuple[str, int]], groups: Sequence[Sequence[str]]
) -> list[float]:
    """The estimated students (unrounded) of groups given by section name."""
    index = {name: i for i, (name, _s) in enumerate(sizes)}
    return _estimates(students, sizes, [[index[n] for n in g if n in index] for g in groups])


def grouping_fits(
    students: int,
    sizes: Sequence[tuple[str, int]],
    groups: Sequence[Sequence[str]],
    limit: float,
) -> bool:
    """True when every group, given by section name, is estimated within what a hall seats."""
    return all(e <= fit_cap(limit) for e in group_estimates(students, sizes, groups))


def one_per_section(students: int, sizes: Sequence[tuple[str, int]], limit: float) -> GroupChoice:
    """Every section its own lecture group."""
    each = [[i] for i in range(len(sizes))]
    return _choice(sizes, each, _estimates(students, sizes, each), limit)


def suggested_split(students: int, sizes: Sequence[tuple[str, int]], limit: float) -> GroupChoice:
    """What the draft makes for an elective: one group (every section together) when it is one
    section or the students fit `limit`, else `best_split`."""
    if len(sizes) < 2 or students <= fit_cap(limit):
        one = [list(range(len(sizes)))]
        return _choice(sizes, one, _estimates(students, sizes, one), limit)
    return best_split(students, sizes, limit)


def best_split(students: int, sizes: Sequence[tuple[str, int]], limit: float) -> GroupChoice:
    """The lecture groups to draft for an elective of `students` that do not fit one hall: the
    fewest groups that each fit `limit`, then the smallest largest group, then the class's own
    order of sections; when no grouping fits, one group per section. Above the partition cap the
    sections are shared out by `split_sections`."""
    if len(sizes) <= MAX_PARTITION_SECTIONS:
        best = group_choices(students, sizes, limit)[0]
        if best.fits:
            return best
        return one_per_section(students, sizes, limit)
    names = dict(sizes)
    need = -(-students // max(1, int(fit_cap(limit))))
    bins = split_sections(names, min(len(names), max(2, need)))
    index = {name: i for i, (name, _s) in enumerate(sizes)}
    parts = [[index[n] for n in b] for b in bins]
    return _choice(sizes, parts, _estimates(students, sizes, parts), limit)


# ---------------------------------------------------------------------------- periods
@dataclass(frozen=True)
class PlanPeriods:
    lecture: int
    tutorial: int
    practical: int
    practical_groups: int

    @property
    def per_student(self) -> int:
        """Periods one student attends in a week (one tutorial group, one practical group)."""
        return self.lecture + self.tutorial + self.practical

    @property
    def any(self) -> bool:
        return bool(self.lecture or self.tutorial or self.practical)


def resolve_periods(
    defaults: tuple[int | None, int | None, int | None],
    lecture: int | None,
    tutorial: int | None,
    practical: int | None,
    groups: int | None,
) -> PlanPeriods:
    """A blank cell uses the course's own periods (its L-T-P); 0 means none. Practical groups
    default to 2 (Group A and Group B), lectures or not; the caller may ask for 1 to 12."""
    lp = defaults[0] if lecture is None else lecture
    tp = defaults[1] if tutorial is None else tutorial
    pp = defaults[2] if practical is None else practical
    lp, tp, pp = lp or 0, tp or 0, pp or 0
    return PlanPeriods(lp, tp, pp, groups or 2)


# ---------------------------------------------------------------------------- who
@dataclass(frozen=True)
class WhoChoice:
    value: str  # exactly what the Course plan "Who" cell takes
    label: str
    kind: str  # all | sections | section | elective | track


def who_choices(
    sections: list[str],
    electives: list[tuple[str, str]],
    tracks: list[str],
    research_section: str | None = None,
) -> list[WhoChoice]:
    """What "Who" may say for a class set: everyone, the sections together and one by one, each
    elective key (key, course name) and, only when the class has track rules, each track."""
    out = [WhoChoice("All", "Everyone in the class", "all")]
    open_sections = [s for s in sections if s != research_section]
    if len(open_sections) > 1 and open_sections != sections:
        out.append(
            WhoChoice(
                "Sections " + _letters(open_sections),
                "Sections " + " + ".join(open_sections),
                "sections",
            )
        )
    if len(sections) > 1:
        out.append(
            WhoChoice(
                "Sections " + _letters(sections),
                "All sections: " + " + ".join(sections),
                "sections",
            )
        )
    out += [WhoChoice(f"Section {s}", f"Section {s} only", "section") for s in sections]
    out += [
        WhoChoice(f"Elective {k}", f"Elective {k}: {name}", "elective") for k, name in electives
    ]
    out += [WhoChoice(t, t, "track") for t in tracks]
    return out
