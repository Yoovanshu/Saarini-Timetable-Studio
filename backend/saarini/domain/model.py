"""The compiled timetabling problem for one term (pure data). Shared by pre-checks, the
validator, placement options and the solver.

PURE. Built from the database by services/model_loader.py. Times are (day, period) with
day 0 = Monday and period 1-based. A session of length d starting at (day, p) occupies
periods p .. p+d-1 on that day.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

Cell = tuple[int, int]  # (day, period)


@dataclass(frozen=True)
class HallInfo:
    id: int
    name: str
    capacity: int
    features: frozenset[str]
    building_id: int | None
    unavailable: frozenset[Cell] = frozenset()
    keep_free: frozenset[Cell] = frozenset()  # soft: kept free for student activities
    tutorial_only: bool = False  # the 1-year class's tutorial halls: only automatic tutorials
    # Set on the hall itself (Pragya Bhawan): extra tutorials of the 1-year class only, taught by
    # teachers with `TeacherInfo.reserved_ok`. Always also `tutorial_only`.
    reserved: bool = False


@dataclass(frozen=True)
class TeacherInfo:
    id: int
    name: str
    short: str
    priority: str = "normal"
    unavailable: frozenset[Cell] = frozenset()
    avoid: frozenset[Cell] = frozenset()
    preferred: frozenset[Cell] = frozenset()
    max_week: int | None = None
    max_week_must: bool = False
    max_day: int | None = None
    max_day_must: bool = False
    max_consecutive: int | None = None
    max_consecutive_must: bool = False
    max_days: int | None = None
    max_days_must: bool = False
    important: bool = False  # timing wishes are hard rules (already folded into `unavailable`)
    hard: frozenset[Cell] = frozenset()  # the cells that are blocked only because of that
    reserved_ok: bool = False  # may teach in a hall kept for extra tutorials (`HallInfo.reserved`)


@dataclass(frozen=True)
class CohortInfo:
    """A class's own limits. Window periods are inclusive; None means no limit."""

    id: int
    name: str
    earliest: int | None = None
    latest: int | None = None
    window_must: bool = False
    max_day: int | None = None
    max_consecutive: int | None = None
    home_halls: tuple[int, ...] = ()
    max_day_must: bool = False
    max_consecutive_must: bool = False
    # Opt-in rules (off at 0): stay in one hall (cost weight); at least `balance_min` periods on
    # every teaching day (cost weight). Compiled from the rules `one_hall` and `balance_days`.
    one_hall_weight: int = 0
    balance_min: int = 0
    balance_weight: int = 0


# Importance -> weight (spec 9.3). Low 1, Medium 5, High 25, Very high 100.
LOW, MEDIUM, HIGH, VERY_HIGH = 1, 5, 25, 100
UNPLACED_PER_PERIOD = 10_000
# Electives of a class with no student data (`students.Echo`) may share a period, but a period
# holding several of them costs this much per extra one, so they spread over the week (soft, low).
ELECTIVE_STACK_WEIGHT = LOW
DEFAULT_WEIGHTS: dict[str, int] = {
    "teacher_preferences": HIGH,
    "student_gaps": MEDIUM,
    "student_waits": VERY_HIGH,
    "teacher_gaps": LOW,
    "teacher_waits": HIGH,
    "teacher_runs": HIGH,
    "spread": HIGH,
    "period_pairs": VERY_HIGH,
    "class_window": HIGH,
    "chains": VERY_HIGH,
    "course_blocks": VERY_HIGH,
    "same_hall": LOW,
    "hall_fit": LOW,
    "building_changes": MEDIUM,
    "teacher_limits": HIGH,
    "class_limits": HIGH,
    "preferred_halls": MEDIUM,
    "activity_halls": MEDIUM,
}
# Seniority of a teacher (five levels): how much their timing wishes weigh, in halves so the lowest
# level can count for less than "normal" while the old three levels keep exactly their old weight.
# top = Level 1 (senior professor) ... low = Level 5 (tutors and guest faculty).
PRIORITY_LEVELS = ("top", "highest", "high", "normal", "low")
PRIORITY_HALVES = {"top": 60, "highest": 20, "high": 6, "normal": 2, "low": 1}
# The levels whose timing wishes outweigh the hard rules "one lecture session a day" and "a Must
# class window" (an Important teacher's wishes do too, whatever the level): `senior_teacher`.
SENIOR_LEVELS = ("top", "highest")


def priority_cost(priority: str, base: int, rank: bool = True) -> int:
    """`base` scaled by the teacher's level; every teacher counts as "normal" when `rank` is off."""
    return base * (PRIORITY_HALVES.get(priority, 2) if rank else 2) // 2


def hall_fit_order(capacity: int, need: int) -> tuple[bool, int]:
    """Sort key for picking a hall: a hall that fits first (the smallest that does), then, when
    none fits, the largest, since that is the nearest to the headcount."""
    return (capacity < need, capacity if capacity >= need else -capacity)


def hall_fit_cost(weight: int, headcount: int, capacity: int) -> int:
    """Cost of seating `headcount` students in a hall of `capacity` seats (integer arithmetic).
    A hall that is bigger than needed costs up to 3 x weight (more the emptier it is). A hall
    that seats fewer than the headcount (allowed only inside the capacity tolerance) costs
    weight x (2 + 8 x the share of students over, rounded down): visible and a little dearer
    than a snug fit, so a hall that fits is preferred but a smaller one may be used. The solver
    build and the exact evaluator both call this, so they always agree."""
    if not headcount or not weight or capacity <= 0:
        return 0
    if capacity >= headcount:
        return weight * ((capacity - headcount) * 4 // capacity)
    return weight * (2 + (headcount - capacity) * 8 // headcount)


# How much a tutorial matters (the Rules page scale, 1 to 5), as a share of an ordinary class.
# Level 1 is a filler: placed only where it costs nothing; level 5 is as firm as a skill course.
TUTORIAL_SHARE = {1: 1, 2: 4, 3: 25, 4: 60, 5: 85}  # percent of UNPLACED_PER_PERIOD
# M.Com course order (programmes that opt in): core, elective, skill; percent of the same base.
# They stay close to 100 so M.Com and MBA sessions still compete on equal terms.
COURSE_SHARE = {"core": 110, "elective": 100, "skill": 90}


@dataclass(frozen=True)
class Pin:
    day: int
    start: int
    hall_id: int | None = None


@dataclass(frozen=True)
class SessionInfo:
    id: int
    batch_id: int
    offering_id: int
    course_id: int
    kind: str
    index: int
    duration: int
    teacher_ids: tuple[int, ...]
    mask: int
    headcount: int
    estimated: bool
    cohort_ids: tuple[int, ...]
    label: str
    required_features: frozenset[str] = frozenset()
    needs_hall: bool = True
    preferred_halls: tuple[int, ...] = ()
    hall_lock: int | None = None
    pin: Pin | None = None
    component_id: int = 0
    chain: bool = False  # the component runs its batches back to back in one hall
    preferred_buildings: tuple[int, ...] = ()
    hall_pref_weight: int = 0  # 0 = use weights["preferred_halls"]
    auto_group: bool = False  # made by the automatic grouping
    hall_optional: bool = False  # may use a faculty cabin (no hall) or a free hall
    unplaced_per_period: int = UNPLACED_PER_PERIOD  # what leaving it out costs, per period
    max_group_size: int | None = None  # hard limit on this group's students
    chain_group: str = ""  # back-to-back pairs are matched inside this name
    # An automatic tutorial held only by classes that attend lectures with another class (the
    # 1-year class): the only kind of session a hall kept for extra tutorials may take.
    extra_tutorial: bool = False


@dataclass(frozen=True)
class SyncInfo:
    """Sessions that must (or should) start together, one tuple per session number."""

    id: int
    name: str
    tuples: tuple[tuple[int, ...], ...]
    must: bool = True
    weight: int = 0


@dataclass
class TimetableModel:
    term_id: int
    days: tuple[int, ...]
    periods: tuple[int, ...]  # period indexes, 1-based
    period_labels: dict[int, str]
    boundary_after: dict[int, str]  # period -> "none" | "soft" | "hard" (gap after it)
    allow_soft_doubles: bool
    halls: dict[int, HallInfo]
    teachers: dict[int, TeacherInfo]
    sessions: dict[int, SessionInfo]
    unit_count: int
    unit_sizes: tuple[float, ...]
    unit_cohort: tuple[int, ...]
    # The department's own students of each unit (what a tutorial or practical group counts);
    # empty means "same as unit_sizes" (no student of another college is recorded).
    unit_doc_sizes: tuple[float, ...] = ()
    unit_unavailable: dict[int, frozenset[Cell]] = field(default_factory=dict)  # unit -> cells
    department_unavailable: frozenset[Cell] = frozenset()
    cohort_names: dict[int, str] = field(default_factory=dict)
    capacity_tolerance: float = 0.0
    cohorts: dict[int, CohortInfo] = field(default_factory=dict)
    weights: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    unit_avoid: dict[int, dict[Cell, tuple[int, int]]] = field(
        default_factory=dict
    )  # (weight, rule)
    rule_labels: dict[int, str] = field(default_factory=dict)
    sync_groups: tuple[SyncInfo, ...] = ()
    allow_unplaced: bool = True
    rank_teachers: bool = True  # a senior teacher's timing wishes weigh more
    max_student_gap: int = 2  # longest wait (free periods) a student should have; 0 = no limit
    max_teacher_gap: int = 0  # the same for a teacher; 0 = no limit (off until chosen)
    # A teacher's run of consecutive periods (a lunch break ends a run; all 0 = off):
    teacher_break_after: int = 0  # a run longer than this costs teacher_runs per extra period
    teacher_run_max: int = 0  # a run longer than this is not allowed (hard)
    teacher_day_soft: int = 0  # soft cap of teaching periods a day (a teacher's own limit wins)
    cabin_usual: int = 12  # a cabin tutorial above this size is a grey area (soft)
    # Stand-in units of the electives of a class with no student data at all (`students.Echo`):
    # unit numbers from `echo_start` on, each standing in for the real unit `echo_real[n - start]`.
    # They carry the real unit's size, class and rules; `echo_start` -1 means there are none.
    echo_start: int = -1
    echo_real: tuple[int, ...] = ()
    echo_bits: dict[int, int] = field(default_factory=dict)  # real unit -> all its stand-in bits
    _unit_cache: dict[int, tuple[int, ...]] = field(default_factory=dict, repr=False)
    _avoid_cache: dict[int, dict[Cell, tuple[int, int]]] = field(default_factory=dict, repr=False)
    _start_cache: dict[int, int] = field(default_factory=dict, repr=False)

    # -------------------------------------------------------------------- helpers
    def doc_size(self, unit: int) -> float:
        """Students of the unit who are in DOC tutorials and practicals (other colleges' students
        attend lectures only). Equal to the unit's size when none is recorded."""
        sizes = self.unit_doc_sizes or self.unit_sizes
        return sizes[unit]

    def cells_of(self, day: int, start: int, duration: int) -> list[Cell]:
        return [(day, p) for p in range(start, start + duration)]

    def span_ok(self, start: int, duration: int) -> bool:
        """The span fits in the day and doesn't cross lunch (or a short break, if not allowed)."""
        if start not in self.periods or start + duration - 1 > self.periods[-1]:
            return False
        for p in range(start, start + duration - 1):
            kind = self.boundary_after.get(p, "none")
            if kind == "hard" or (kind == "soft" and not self.allow_soft_doubles):
                return False
        return True

    def crosses_soft(self, start: int, duration: int) -> bool:
        return any(self.boundary_after.get(p) == "soft" for p in range(start, start + duration - 1))

    def senior_teacher(self, tid: int) -> bool:
        """Do this teacher's timing wishes outweigh the hard rules "one lecture session a day" and
        "a Must class window"? Yes for the top and highest levels and for an Important teacher
        (the office's rule: a senior or Important teacher's wishes come first). With the ranking
        switched off every level counts as normal, so only an Important teacher is senior then.
        One answer, read by every place that holds either rule (see `one_lecture_a_day`,
        `window_exempt`)."""
        info = self.teachers.get(tid)
        if info is None:
            return False
        return info.important or (self.rank_teachers and info.priority in SENIOR_LEVELS)

    def senior_wishes(self, tid: int) -> frozenset[Cell]:
        """The Preferred cells of a senior teacher; empty for anyone else, and for a senior
        teacher with no Preferred cells (she has no wish that could outweigh a rule)."""
        if not self.senior_teacher(tid):
            return frozenset()
        return self.teachers[tid].preferred

    def one_lecture_a_day(self, batch: Sequence[SessionInfo]) -> bool:
        """Is "no two sessions of this batch on one weekday" a RULE here, not just a cost?

        Yes for a lecture group (every session a lecture) when the spread goal is at Very high
        and the group has no more sessions than the week has days (otherwise it could never
        hold), EXCEPT when a teacher of any of its sessions is senior and has Preferred cells
        (`senior_wishes`): the teacher's own wishes outweigh the rule, so that group keeps only
        the cost (`spread`, at the term's weight). The solver (`_lecture_days`), the greedy start
        and the fill read this one answer; the validator and the placement options still show a
        same-day placement as a warning, so a manual placement is never refused."""
        return (
            self.weights["spread"] >= VERY_HIGH
            and 1 < len(batch) <= len(self.days)
            and all(s.kind == "lecture" for s in batch)
            and not any(self.senior_wishes(t) for s in batch for t in s.teacher_ids)
        )

    def units_of(self, mask: int) -> list[int]:
        out = []
        i = 0
        m = mask
        while m:
            if m & 1:
                out.append(i)
            m >>= 1
            i += 1
        return out

    def is_echo(self, unit: int) -> bool:
        """Is this unit number a stand-in (`students.Echo`) and not a real group of students?"""
        return 0 <= self.echo_start <= unit

    def real_mask(self, mask: int) -> int:
        """`mask` with every stand-in turned back into the real unit it stands for."""
        if self.echo_start < 0:
            return mask
        out = mask & ((1 << self.echo_start) - 1)
        for u in self.units_of(mask >> self.echo_start):
            out |= 1 << self.echo_real[u]
        return out

    def expand(self, mask: int) -> int:
        """A mask of real units plus the stand-ins of those units (the clash view of students)."""
        out = mask
        for u, bits in self.echo_bits.items():
            if mask >> u & 1:
                out |= bits
        return out

    def real_units(self, s: SessionInfo) -> tuple[int, ...]:
        """The session's real student units, stand-ins turned back into the units they stand for."""
        if self.echo_start < 0:
            return self.session_units(s)
        return tuple(self.units_of(self.real_mask(s.mask)))

    def session_units(self, s: SessionInfo) -> tuple[int, ...]:
        """Unit indexes of a session (cached; masks can be thousands of bits wide)."""
        got = self._unit_cache.get(s.id)
        if got is None:
            bits = bin(s.mask)[:1:-1]
            got = tuple(i for i, b in enumerate(bits) if b == "1")
            self._unit_cache[s.id] = got
        return got

    def session_avoid(self, s: SessionInfo) -> dict[Cell, tuple[int, int]]:
        """Cells a rule asks this session's students to avoid: cell -> (weight, rule id).
        Several units with the same rule count once (the highest weight wins)."""
        got = self._avoid_cache.get(s.id)
        if got is None:
            got = {}
            if self.unit_avoid:
                for u in self.session_units(s):
                    for cell, (w, rid) in self.unit_avoid.get(u, {}).items():
                        if cell not in got or got[cell][0] < w:
                            got[cell] = (w, rid)
            self._avoid_cache[s.id] = got
        return got

    def valid_start_count(self, s: SessionInfo) -> int:
        """How many (day, start) slots the session could ever use (cached; for tray sorting)."""
        n = self._start_cache.get(s.id)
        if n is None:
            n = len(self.candidate_starts(s))
            self._start_cache[s.id] = n
        return n

    def outside_must_window(self, s: SessionInfo, start: int) -> bool:
        """True if a class's Must time window excludes a session starting at `start`."""
        end = start + s.duration - 1
        for cid in s.cohort_ids:
            ci = self.cohorts.get(cid)
            if not ci or not ci.window_must:
                continue
            if (ci.earliest is not None and start < ci.earliest) or (
                ci.latest is not None and end > ci.latest
            ):
                return True
        return False

    def window_exempt(self, s: SessionInfo, day: int, start: int) -> bool:
        """May the session stand at (day, start) although a class's Must window excludes it?

        Yes when every cell of the session on that day is one of the Preferred cells of at least
        one of its senior teachers (`senior_wishes`): the teacher's own wish put it there, and
        the office's rule is that a senior or Important teacher's wishes come first. Cell by
        cell: one cell short of her wishes is not exempt. Not about the window itself (see
        `outside_must_window`); a window that is only a preference never needs this."""
        cells = self.cells_of(day, start, s.duration)
        for t in s.teacher_ids:
            wishes = self.senior_wishes(t)
            if wishes and all(c in wishes for c in cells):
                return True
        return False

    def window_hard(self, ci: CohortInfo, s: SessionInfo, day: int, start: int) -> bool:
        """Is this class's time window a hard rule for this session at (day, start)? Only a Must
        window is, and not on cells that `window_exempt` frees: there it is a soft window, at the
        class-window cost, in the options, the checker and the solver alike."""
        return ci.window_must and not self.window_exempt(s, day, start)

    def blocked_for_students(self, s: SessionInfo, cell: Cell) -> bool:
        if cell in self.department_unavailable:
            return True
        return any(cell in self.unit_unavailable.get(u, frozenset()) for u in self.units_of(s.mask))

    def reserved_teachers_ok(self, s: SessionInfo) -> bool:
        """The session has a teacher and every one of them may teach in a hall kept for extra
        tutorials. A tutorial with no teacher yet ("TBA") is not allowed there."""
        return bool(s.teacher_ids) and all(
            (i := self.teachers.get(t)) is not None and i.reserved_ok for t in s.teacher_ids
        )

    def hall_allowed(self, s: SessionInfo, h: HallInfo) -> bool:
        """May the solver put the session in this hall? (Not about size, features or time.)

        A hall kept for the 1-year class's tutorials takes automatic tutorials only. A hall
        reserved on the hall itself is stricter: only extra tutorials, and only when every
        teacher of the session is allowed there.
        """
        if not h.tutorial_only:
            return True
        if not (s.kind == "tutorial" and s.auto_group):
            return False
        return not h.reserved or (s.extra_tutorial and self.reserved_teachers_ok(s))

    def candidate_halls(self, s: SessionInfo) -> list[int]:
        if not s.needs_hall:
            return []
        if s.hall_lock is not None:
            return [s.hall_lock] if s.hall_lock in self.halls else []
        need = s.headcount * (1 - self.capacity_tolerance)
        return [
            h.id
            for h in self.halls.values()
            if h.capacity >= need and s.required_features <= h.features and self.hall_allowed(s, h)
        ]

    def candidate_starts(self, s: SessionInfo, halls: list[int] | None = None) -> list[Cell]:
        """Every (day, start) where the session could go, ignoring other sessions."""
        halls = self.candidate_halls(s) if halls is None else halls
        out: list[Cell] = []
        days = (s.pin.day,) if s.pin else self.days
        for d in days:
            starts = (s.pin.start,) if s.pin else self.periods
            for p in starts:
                if not self.span_ok(p, s.duration):
                    continue
                cells = self.cells_of(d, p, s.duration)
                if any(self.blocked_for_students(s, c) for c in cells):
                    continue
                if self.outside_must_window(s, p) and not self.window_exempt(s, d, p):
                    continue
                if any(
                    c in self.teachers[t].unavailable
                    for t in s.teacher_ids
                    if t in self.teachers
                    for c in cells
                ):
                    continue
                if s.needs_hall and not s.hall_optional:
                    pool = [s.pin.hall_id] if s.pin and s.pin.hall_id else halls
                    if not any(
                        h in self.halls and not any(c in self.halls[h].unavailable for c in cells)
                        for h in pool
                    ):
                        continue
                out.append((d, p))
        return out
