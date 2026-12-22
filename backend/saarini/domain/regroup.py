"""Regroup after placement: swap student codes between automatic tutorial groups to cut waits.

PURE. Works on a finished timetable and moves NO session, teacher or hall. The automatic tutorial
groups of one course are made before anything is placed, so a student can land in a group whose
slot leaves a long hole in the day while another group of the same tutorial meets right beside the
student's lectures. `regroup` exchanges student codes (units) between such groups while that lowers
the cost of students' waits, counted the way the solver counts it (`student_gaps` per free period
and per separate wait, `student_waits` per free period beyond `max_student_gap`).

A code may join another group only when: it is the same tutorial of the same course; the group
already holds students of the code's class (so groups stay as mixed across sections as they were,
and classes that do not share groups stay apart); the students are free at the group's time; the
group stays within its size limit and its hall (a cabin group never grows); the group's teacher
does not teach those students' lecture of the course (unless that was already so); and the class's
"most periods a day" and "most periods in a row" limits are not broken by it.

`apply` returns a copy of the model with the new groups, for validating or solving again.
Found by an experiment; the app calls it from
`services/tutorial_regroup.py` (the "Fit tutorial groups to this timetable" button).
Depends on: domain.model, domain.validator.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace

from saarini.domain.model import SessionInfo, TimetableModel
from saarini.domain.validator import Placed

MAX_PASSES = 20
_EPS = 1e-6


@dataclass(frozen=True)
class Regrouped:
    """What `regroup` decided: the units of every group it looked at, and what changed."""

    groups: dict[int, frozenset[int]]  # batch id -> unit indexes (every group considered)
    moved: tuple[tuple[int, int, int], ...]  # (unit, from batch, to batch), net of all swaps
    students_moved: float
    cost_before: float  # students' wait cost of the units considered, weighted by students
    cost_after: float
    passes: int


def day_cost_table(model: TimetableModel) -> list[int]:
    """Cost of one student-day by its occupancy bits, as the solver counts it."""
    limit = model.max_student_gap
    w_gap = model.weights.get("student_gaps", 0)
    w_wait = model.weights.get("student_waits", 0) if limit else 0
    table: list[int] = []
    for bits in range(1 << (model.periods[-1] + 1)):
        run = best = idle = holes = 0
        seen = False
        b = bits
        while b:
            if b & 1:
                best = max(best, run)
                idle += run
                holes += run > 0
                run = 0
                seen = True
            elif seen:
                run += 1
            b >>= 1
        cost = w_gap * (idle + holes)
        table.append(cost + (w_wait * (best - limit) if best > limit else 0))
    return table


def _bits(start: int, duration: int) -> int:
    return ((1 << duration) - 1) << start


def _longest_run(bits: int, model: TimetableModel) -> int:
    best = run = 0
    for p in model.periods:
        if bits >> p & 1:
            run += 1
            best = max(best, run)
            if model.boundary_after.get(p) == "hard":
                run = 0
        else:
            run = 0
    return best


class _State:
    """The mutable picture of who sits where while groups are being exchanged."""

    def __init__(self, model: TimetableModel, placements: Iterable[Placed]) -> None:
        self.model = model
        self.where = {p.session_id: p for p in placements if p.session_id in model.sessions}
        self.table = day_cost_table(model)
        n_days = max(model.days) + 1
        self.occ: dict[int, list[int]] = defaultdict(lambda: [0] * n_days)
        for sid, p in self.where.items():
            s = model.sessions[sid]
            bits = _bits(p.start, s.duration)
            for u in model.session_units(s):
                self.occ[u][p.day] |= bits

        # groups of one tutorial: (course, component) -> batch -> its sessions, all placed
        rows: dict[tuple[int, int], dict[int, list[SessionInfo]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for s in model.sessions.values():
            if s.kind == "tutorial" and s.auto_group and s.pin is None:
                rows[(s.course_id, s.component_id)][s.batch_id].append(s)
        self.families: list[list[int]] = []
        self.members: dict[int, set[int]] = {}
        self.slots: dict[int, list[tuple[int, int]]] = {}
        self.cap: dict[int, float] = {}
        self.cohorts: dict[int, frozenset[int]] = {}
        self.teachers: dict[int, frozenset[int]] = {}
        self.course: dict[int, int] = {}
        for key in sorted(rows):
            family = []
            for bid in sorted(rows[key]):
                ss = rows[key][bid]
                if any(s.id not in self.where or self.where[s.id].locked for s in ss):
                    continue
                family.append(bid)
                self.members[bid] = set(model.real_units(ss[0]))
                self.slots[bid] = [
                    (self.where[s.id].day, _bits(self.where[s.id].start, s.duration)) for s in ss
                ]
                now = self.size(bid)
                limit = float(ss[0].max_group_size or now)
                for s in ss:
                    hall = self.where[s.id].hall_id
                    if hall is None or hall not in model.halls:  # a cabin: never grow it
                        limit = min(limit, now)
                    else:
                        limit = min(limit, float(model.halls[hall].capacity))
                self.cap[bid] = max(limit, now)
                self.cohorts[bid] = frozenset(ss[0].cohort_ids)
                self.teachers[bid] = frozenset(t for s in ss for t in s.teacher_ids)
                self.course[bid] = key[0]
            if len(family) > 1:
                self.families.append(family)

        # teacher -> units they lecture, per course (for the tutorial-teacher note)
        self.lectured: dict[tuple[int, int], int] = defaultdict(int)
        for s in model.sessions.values():
            if s.kind == "lecture":
                for t in s.teacher_ids:
                    self.lectured[(s.course_id, t)] |= model.real_mask(s.mask)

    # ------------------------------------------------------------------ measures
    def size(self, bid: int) -> float:
        return sum(self.model.doc_size(u) for u in self.members[bid])

    def cost(self, u: int) -> float:
        m = self.model
        total = sum(self.table[b] for b in self.occ[u])
        avoid = m.unit_avoid.get(u)
        if avoid:
            for day, bits in enumerate(self.occ[u]):
                if bits:
                    total += sum(
                        wt for (d, p), (wt, _rule) in avoid.items() if d == day and bits >> p & 1
                    )
        return total * m.doc_size(u)

    def total(self) -> float:
        units = {u for family in self.families for bid in family for u in self.members[bid]}
        return sum(self.cost(u) for u in sorted(units))

    def _teacher_clash(self, u: int, bid: int) -> bool:
        return any(self.lectured.get((self.course[bid], t), 0) >> u & 1 for t in self.teachers[bid])

    # --------------------------------------------------------------------- rules
    def can_sit(self, u: int, src: int, dst: int) -> bool:
        """May unit `u` leave group `src` for group `dst` (sizes are checked by the caller)?"""
        m = self.model
        cid = m.unit_cohort[u]
        if cid not in self.cohorts[dst]:
            return False
        if self._teacher_clash(u, dst) and not self._teacher_clash(u, src):
            return False
        blocked = m.unit_unavailable.get(u)
        days = self.occ[u]
        after: dict[int, int] = {}
        for day, bits in self.slots[src]:
            after[day] = after.get(day, days[day]) & ~bits
        for day, bits in self.slots[dst]:
            mine = after.get(day, days[day])
            if mine & bits:
                return False
            if blocked and any((day, p) in blocked for p in m.periods if bits >> p & 1):
                return False
            after[day] = mine | bits
        ci = m.cohorts.get(cid)
        if ci and (ci.max_day is not None or ci.max_consecutive is not None):
            for day, bits in after.items():
                if bits == days[day]:
                    continue
                if ci.max_day is not None:
                    n = bits.bit_count()
                    if n > ci.max_day and n > days[day].bit_count():
                        return False
                if ci.max_consecutive is not None:
                    n = _longest_run(bits, m)
                    if n > ci.max_consecutive and n > _longest_run(days[day], m):
                        return False
        return True

    def shift(self, u: int, src: int, dst: int) -> None:
        for day, bits in self.slots[src]:
            self.occ[u][day] &= ~bits
        for day, bits in self.slots[dst]:
            self.occ[u][day] |= bits
        self.members[src].discard(u)
        self.members[dst].add(u)


def regroup(model: TimetableModel, placements: Iterable[Placed]) -> Regrouped:
    """Exchange student codes between the automatic tutorial groups of each course.

    Best-improvement local search: for every code, the best single move into a group with room,
    or the best one-for-one swap with a code of another group, is taken while it lowers the
    students' wait cost. Deterministic. Locked or pinned tutorials, and groups with a session
    that is not placed, are left alone."""
    st = _State(model, placements)
    sizes = model.unit_doc_sizes or model.unit_sizes
    start = {bid: frozenset(st.members[bid]) for family in st.families for bid in family}
    before = st.total()
    passes = 0
    improved = True
    while improved and passes < MAX_PASSES:
        improved = False
        passes += 1
        for family in st.families:
            for src in family:
                for u in sorted(st.members[src]):
                    if u not in st.members[src]:
                        continue
                    cost_u = st.cost(u)
                    best: tuple[float, int, int | None] | None = None
                    for dst in family:
                        if dst == src or not st.can_sit(u, src, dst):
                            continue
                        st.shift(u, src, dst)
                        gain_u = cost_u - st.cost(u)
                        st.shift(u, dst, src)
                        room = st.cap[dst] - st.size(dst)
                        # a plain move never empties a group (a swap keeps both groups filled)
                        if gain_u > 0 and sizes[u] <= room + _EPS and len(st.members[src]) > 1:
                            if best is None or gain_u > best[0]:
                                best = (gain_u, dst, None)
                            continue
                        room_src = st.cap[src] - st.size(src)
                        for v in sorted(st.members[dst]):
                            dv = sizes[v] - sizes[u]
                            if -dv > room + _EPS or dv > room_src + _EPS:
                                continue
                            if not st.can_sit(v, dst, src):
                                continue
                            cost_v = st.cost(v)
                            st.shift(u, src, dst)
                            st.shift(v, dst, src)
                            gain = cost_u - st.cost(u) + cost_v - st.cost(v)
                            st.shift(v, src, dst)
                            st.shift(u, dst, src)
                            if gain > 0 and (best is None or gain > best[0]):
                                best = (gain, dst, v)
                    if best is not None:
                        _, dst, v = best
                        st.shift(u, src, dst)
                        if v is not None:
                            st.shift(v, dst, src)
                        improved = True

    # A unit sits in one group per tutorial, so "where it was" is looked up within the tutorial
    # (family) of the group, never across tutorials.
    moved_list: list[tuple[int, int, int]] = []
    for family in st.families:
        home = {u: bid for bid in family for u in start[bid]}
        for bid in sorted(family):
            for u in sorted(st.members[bid]):
                if home.get(u) != bid:
                    moved_list.append((u, home[u], bid))
    moved = tuple(moved_list)
    return Regrouped(
        groups={bid: frozenset(st.members[bid]) for bid in start},
        moved=moved,
        students_moved=sum(sizes[u] for u, _, _ in moved),
        cost_before=before,
        cost_after=st.total(),
        passes=passes,
    )


def apply(model: TimetableModel, result: Regrouped) -> TimetableModel:
    """A copy of the model whose tutorial groups hold the units `regroup` chose."""
    changed = {bid for _, src, dst in result.moved for bid in (src, dst)}
    sessions = dict(model.sessions)
    for s in model.sessions.values():
        if s.batch_id not in changed or not (s.kind == "tutorial" and s.auto_group):
            continue
        units = result.groups[s.batch_id]
        kept = tuple(c for c in s.cohort_ids if any(model.unit_cohort[u] == c for u in units))
        sessions[s.id] = replace(
            s,
            mask=model.expand(sum(1 << u for u in units)),
            headcount=round(sum(model.doc_size(u) for u in units)),
            cohort_ids=kept or s.cohort_ids,
        )
    return replace(model, sessions=sessions, _unit_cache={}, _avoid_cache={}, _start_cache={})
