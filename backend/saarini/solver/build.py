"""Build and solve the CP-SAT model (spec 10.4) for a TimetableModel.

PURE: domain.model, domain.validator (Placed), solver.greedy, solver.lns and ortools only. Fixed
sessions (locked, or not allowed to move in this mode) are not variables: they only narrow the
others' choices, so two clashing locks never make the model infeasible (the validator reports
them instead). Every soft term counts the fixed sessions as constants, so for any set of free
sessions the sub-model objective is the full objective minus a constant (the guided search in
`lns.py` relies on this).

Variables per free session s: x[s,t] for each candidate start t, u[s] for "unplaced", the start
S[s], and y[s,r] for each candidate hall r. Teachers and student units are clash cliques
(AtMostOne per absolute period); halls use optional intervals with NoOverlap. Soft goals are a
weighted sum (spec 9.3) minimised by the solver.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from ortools.sat.python import cp_model

from saarini.domain.model import (
    ELECTIVE_STACK_WEIGHT,
    VERY_HIGH,
    Cell,
    SessionInfo,
    TimetableModel,
    hall_fit_cost,
    priority_cost,
)
from saarini.domain.teacher_runs import break_after, segments, soft_runs_on
from saarini.domain.validator import AVOID_COST, Placed
from saarini.solver.greedy import greedy

MODES = ("fresh", "keep_locked", "improve", "repair", "place_selected")
GUIDED_MODES = ("fresh", "keep_locked", "improve")  # modes that end with the guided search
SHARE_B = 0.3  # share of the time left after stage A that the full stage B gets
MAX_GAP_UNITS = (
    400  # student timetables modelled for waits (largest first); 120 left half unmodelled
)


@dataclass
class SolveRequest:
    mode: str = "keep_locked"
    current: dict[int, Placed] = field(default_factory=dict)
    movable: set[int] | None = None  # place_selected / repair on a selection: only these move
    time_limit: float = 30.0
    seed: int = 1
    workers: int = 8
    allow_unplaced: bool = True
    gaps: bool = True
    hint: dict[int, Placed] | None = None  # warm start (set by solve(); callers may pass one)
    # "placement": only unplaced sessions cost; "light": plus per-start costs and spread
    objective: str = "full"
    stage_a_objective: str = "placement"
    keep_placed: set[int] = field(default_factory=set)  # these sessions may not become unplaced
    guided: bool = True  # False: stage B for all the time left, no guided search (comparison)


@dataclass
class Progress:
    stage: str
    elapsed: float
    objective: float
    bound: float
    placed: int
    unplaced: int
    solutions: int


@dataclass
class SolveResult:
    status: str  # optimal | feasible | infeasible | unknown | stopped
    placements: list[Placed]
    unplaced: list[int]
    objective: float = 0.0
    bound: float = 0.0
    elapsed: float = 0.0
    solutions: int = 0
    stats: dict[str, Any] = field(default_factory=dict)


class _Built:
    """Everything the solve and extraction steps need."""

    def __init__(self) -> None:
        self.m = cp_model.CpModel()
        self.x: dict[int, dict[Cell, cp_model.IntVar]] = {}
        self.y: dict[int, dict[int, cp_model.IntVar]] = {}
        self.u: dict[int, cp_model.IntVar] = {}
        self.fixed: dict[int, Placed] = {}
        self.terms: list[tuple[int, Any]] = []  # (coefficient, literal or linear expr)
        self.covers: dict[int, dict[int, list[Any]]] = {}  # session -> period q -> start literals
        self.stats: dict[str, Any] = {}

    def cost(self, coef: int, expr: Any) -> None:
        if coef:
            self.terms.append((coef, expr))


def _fixed_sessions(model: TimetableModel, req: SolveRequest) -> dict[int, Placed]:
    """Placements that stay where they are in this mode."""
    fixed: dict[int, Placed] = {}
    for sid, p in req.current.items():
        if sid not in model.sessions:
            continue
        if p.locked or (req.movable is not None and sid not in req.movable):
            fixed[sid] = p
    return fixed


def chain_followers(model: TimetableModel) -> set[int]:
    """Sessions that are not the FIRST of their back-to-back chain (the second practical group
    and later). Only the first group has to sit next to the course's single lecture period; the
    others follow it in the run (lecture, group A, group B), so `course_blocks` skips them."""
    groups: dict[tuple[int, str, int], list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        if s.chain:
            groups[(s.component_id, s.chain_group, s.index)].append(s)
    out: set[int] = set()
    for ss in groups.values():
        ss.sort(key=lambda s: s.batch_id)
        out.update(s.id for s in ss[1:])
    return out


def _q(model: TimetableModel, day: int, period: int) -> int:
    """Absolute period index: day position x periods per day + period position."""
    return model.days.index(day) * len(model.periods) + model.periods.index(period)


class Static:
    """Facts about the model that do not depend on what is free or fixed (cached per model)."""

    def __init__(self, model: TimetableModel) -> None:
        sess = model.sessions
        self.unit_sets: dict[int, set[int]] = defaultdict(set)
        for s in sess.values():
            for unit in model.session_units(s):
                self.unit_sets[unit].add(s.id)
        self.by_teacher: dict[int, list[int]] = defaultdict(list)
        for s in sess.values():
            for t in s.teacher_ids:
                self.by_teacher[t].append(s.id)
        self.by_batch: dict[int, list[SessionInfo]] = defaultdict(list)
        for s in sess.values():
            self.by_batch[s.batch_id].append(s)
        # student timetables for waits, limits and balance: real students only. The stand-ins of
        # undecided electives (`students.Echo`) clash like students but nobody's day is built on them
        real = {u: v for u, v in self.unit_sets.items() if not model.is_echo(u)}
        # electives with no student data (stand-ins only, no real unit), per class: they may share
        # a period, so the objective prefers them spread (`_stacked`)
        stand_ins: dict[int, list[int]] = defaultdict(list)
        for s in sess.values():
            units = model.session_units(s)
            if units and all(model.is_echo(u) for u in units):
                stand_ins[model.unit_cohort[units[0]]].append(s.id)
        self.parallel: list[list[int]] = [
            sorted(v) for _, v in sorted(stand_ins.items()) if len(v) > 1
        ]
        self.groups: list[list[int]] = [
            sorted(ids)
            for ids in sorted(
                {frozenset(v) for v in real.values() if len(v) > 1},
                key=lambda ids: (-sum(sess[i].headcount for i in ids), sorted(ids)),
            )[:MAX_GAP_UNITS]
        ]
        self.groups_of: dict[int, list[int]] = defaultdict(list)  # session -> group numbers
        for n, ids in enumerate(self.groups):
            for i in ids:
                self.groups_of[i].append(n)
        # distinct student timetables with a class per-day limit (first unit wins)
        self.class_limits: list[tuple[int, frozenset[int], Any]] = []
        seen: set[frozenset[int]] = set()
        for unit, ids in real.items():
            cid = model.unit_cohort[unit] if unit < len(model.unit_cohort) else -1
            ci = model.cohorts.get(cid)
            if not ci or ci.max_day is None:
                continue
            key = frozenset(ids)
            if key in seen:
                continue
            seen.add(key)
            self.class_limits.append((unit, key, ci))
        # distinct student timetables of a class with a "balanced days" rule: the least number of
        # periods a day should carry (never more than 70 % of an even spread of the week)
        self.class_balance: list[tuple[int, frozenset[int], Any, int]] = []
        seen_bal: set[frozenset[int]] = set()
        n_days = max(1, len(model.days))
        for unit, ids in real.items():
            cid = model.unit_cohort[unit] if unit < len(model.unit_cohort) else -1
            ci = model.cohorts.get(cid)
            if not ci or not ci.balance_weight or not ci.balance_min:
                continue
            key = frozenset(ids)
            if key in seen_bal:
                continue
            seen_bal.add(key)
            total = sum(sess[i].duration for i in key)
            floor = min(ci.balance_min, -(-7 * total // (10 * n_days)), total // n_days)
            if floor >= 1:
                self.class_balance.append((unit, key, ci, floor))
        self.halls_of: dict[int, list[int]] = {}
        for s in sess.values():
            if s.needs_hall:
                hs = model.candidate_halls(s)
                self.halls_of[s.id] = (
                    [s.pin.hall_id] if s.pin and s.pin.hall_id in model.halls else hs
                )
        self._has_var: dict[int, bool] = {}
        # classes with a "one hall" rule: (weight, the sessions of that class alone that use a hall)
        self.one_hall: list[tuple[int, list[SessionInfo]]] = []
        for cid, ci in model.cohorts.items():
            if not ci.one_hall_weight:
                continue
            own = [
                s
                for s in sess.values()
                if s.cohort_ids == (cid,)
                and s.needs_hall
                and self.has_var(model, s)
                and self.halls_of.get(s.id)
            ]
            if len(own) > 1:
                self.one_hall.append((ci.one_hall_weight, own))

    def has_var(self, model: TimetableModel, s: SessionInfo) -> bool:
        """Does the session get a start variable (S) in a model with nothing fixed?"""
        got = self._has_var.get(s.id)
        if got is None:
            hs = model.candidate_halls(s)
            xs = model.candidate_starts(s, hs)
            must_hall = s.needs_hall and not s.hall_optional
            got = bool(xs) and not (must_hall and not self.halls_of.get(s.id))
            self._has_var[s.id] = got
        return got


_STATIC: dict[tuple[int, int], tuple[Any, Static]] = {}


def static_info(model: TimetableModel) -> Static:
    key = (id(model), MAX_GAP_UNITS)
    got = _STATIC.get(key)
    if got is None or got[0] is not model:
        got = (model, Static(model))
        _STATIC.clear()
        _STATIC[key] = got
    return got[1]


def build(model: TimetableModel, req: SolveRequest) -> _Built:
    b = _Built()
    m = b.m
    b.fixed = fixed = _fixed_sessions(model, req)
    free = [s for s in model.sessions.values() if s.id not in fixed]
    n_q = len(model.days) * len(model.periods)

    # ---- what the fixed sessions occupy
    f_teacher: dict[Cell, set[int]] = defaultdict(set)
    f_mask: dict[Cell, int] = defaultdict(int)
    f_hall: dict[int, set[Cell]] = defaultdict(set)
    for sid, p in fixed.items():
        s = model.sessions[sid]
        for c in model.cells_of(p.day, p.start, s.duration):
            f_teacher[c].update(s.teacher_ids)
            f_mask[c] |= s.mask
            if s.needs_hall and p.hall_id is not None:
                f_hall[p.hall_id].add(c)

    # ---- candidate starts and halls for free sessions
    starts: dict[int, list[Cell]] = {}
    halls: dict[int, list[int]] = {}
    for s in free:
        hs = model.candidate_halls(s)
        ts = []
        for t in model.candidate_starts(s, hs):
            cells = model.cells_of(t[0], t[1], s.duration)
            if any(f_teacher[c] & set(s.teacher_ids) for c in cells):
                continue
            if any(f_mask[c] & s.mask for c in cells):
                continue
            if s.needs_hall and not s.hall_optional:
                pool = [s.pin.hall_id] if s.pin and s.pin.hall_id else hs
                if not any(
                    not any(c in model.halls[h].unavailable or c in f_hall[h] for c in cells)
                    for h in pool
                    if h in model.halls
                ):
                    continue
            ts.append(t)
        starts[s.id] = ts
        if s.needs_hall:
            halls[s.id] = [s.pin.hall_id] if s.pin and s.pin.hall_id in model.halls else hs

    # ---- variables
    S: dict[int, cp_model.IntVar] = {}
    for s in free:
        u = m.new_bool_var(f"u{s.id}")
        b.u[s.id] = u
        xs = {t: m.new_bool_var(f"x{s.id}_{t[0]}_{t[1]}") for t in starts[s.id]}
        b.x[s.id] = xs
        must_have_hall = s.needs_hall and not s.hall_optional
        if not xs or (must_have_hall and not halls.get(s.id)):
            m.add(u == 1)
            for v in xs.values():
                m.add(v == 0)
            continue
        m.add_exactly_one([*xs.values(), u])
        if s.id in req.keep_placed:
            m.add(u == 0)
        if not req.allow_unplaced:
            m.add(u == 0)
        S[s.id] = m.new_int_var(0, n_q, f"S{s.id}")
        m.add(S[s.id] == sum(_q(model, *t) * v for t, v in xs.items()))
        if s.needs_hall:
            ys = {r: m.new_bool_var(f"y{s.id}_{r}") for r in halls[s.id]}
            b.y[s.id] = ys
            if s.hall_optional:
                # A faculty cabin is not a room: placed with no hall is fine, a hall is a bonus.
                if ys:
                    m.add(sum(ys.values()) <= 1 - u)
            else:
                m.add(sum(ys.values()) == 1 - u)
        b.cost(s.unplaced_per_period * s.duration, u)

    # ---- cover lists: which start literals of s occupy absolute period q
    covers: dict[int, dict[int, list[cp_model.IntVar]]] = {}
    for s in free:
        cv: dict[int, list[cp_model.IntVar]] = defaultdict(list)
        for (d, p), v in b.x[s.id].items():
            q0 = _q(model, d, p)
            for k in range(s.duration):
                cv[q0 + k].append(v)
        covers[s.id] = cv
    b.covers = covers

    def at_most_one_per_period(clique: Iterable[int]) -> None:
        ids = [i for i in clique if i in covers]
        if len(ids) < 2:
            return
        per_q: dict[int, list[cp_model.IntVar]] = defaultdict(list)
        for i in ids:
            for q, lits in covers[i].items():
                per_q[q].extend(lits)
        for lits in per_q.values():
            if len(lits) > 1:
                m.add_at_most_one(lits)

    # teachers
    by_teacher: dict[int, list[int]] = defaultdict(list)
    for s in free:
        for t in s.teacher_ids:
            by_teacher[t].append(s.id)
    for ids in by_teacher.values():
        at_most_one_per_period(ids)

    # student units: one clique per distinct session set, subsets dropped
    unit_sets: dict[int, set[int]] = defaultdict(set)
    for s in free:
        for unit in model.session_units(s):
            unit_sets[unit].add(s.id)
    distinct = {frozenset(v) for v in unit_sets.values() if len(v) > 1}
    cliques = sorted(distinct, key=len, reverse=True)
    kept: list[frozenset[int]] = []
    for c in cliques:
        if not any(c <= k for k in kept):
            kept.append(c)
    for c in kept:
        at_most_one_per_period(c)
    b.stats["student_cliques"] = len(kept)
    b.stats["teacher_cliques"] = sum(1 for v in by_teacher.values() if len(v) > 1)

    # halls: optional intervals, plus fixed blocks for unavailable cells and fixed sessions
    hall_intervals: dict[int, list[Any]] = defaultdict(list)
    for s in free:
        for r, yv in b.y.get(s.id, {}).items():
            hall_intervals[r].append(
                m.new_optional_fixed_size_interval_var(S[s.id], s.duration, yv, f"i{s.id}_{r}")
            )
    for r, info in model.halls.items():
        if not hall_intervals.get(r):
            continue
        blocked = {
            _q(model, d, p)
            for (d, p) in info.unavailable | f_hall[r]
            if d in model.days and p in model.periods
        }
        for q in sorted(blocked):
            hall_intervals[r].append(m.new_fixed_size_interval_var(q, 1, f"blk{r}_{q}"))
        m.add_no_overlap(hall_intervals[r])

    # redundant: sessions needing a hall per period <= halls available then
    hall_free_at = {
        q: sum(
            1
            for r, info in model.halls.items()
            if (model.days[q // len(model.periods)], model.periods[q % len(model.periods)])
            not in info.unavailable | f_hall[r]
        )
        for q in range(n_q)
    }
    per_q_hall: dict[int, list[cp_model.IntVar]] = defaultdict(list)
    for s in free:
        if s.needs_hall and not s.hall_optional:
            for q, lits in covers[s.id].items():
                per_q_hall[q].extend(lits)
    for q, lits in per_q_hall.items():
        if len(lits) > hall_free_at.get(q, 0):
            m.add(sum(lits) <= hall_free_at.get(q, 0))

    # sync groups (Must: equal starts when placed; Prefer: cost when apart). A fixed member has a
    # constant start and pins the free members.
    def _sync_pairs(g: Any, ids: tuple[int, ...]) -> None:
        members = [i for i in ids if i in S or i in fixed]
        for a, c in itertools.pairwise(members):
            if a in fixed and c in fixed:
                continue
            if a in fixed:
                a, c = c, a  # a is the free one
            if c in fixed:
                pc = fixed[c]
                qc = _q(model, pc.day, pc.start)
                if g.must:
                    m.add(S[a] == qc).only_enforce_if(b.u[a].Not())
                else:
                    same = m.new_bool_var(f"sync{a}_{c}")
                    m.add(S[a] == qc).only_enforce_if(same)
                    b.cost(g.weight, same.Not())
            elif g.must:
                m.add(S[a] == S[c]).only_enforce_if([b.u[a].Not(), b.u[c].Not()])
            else:
                same = m.new_bool_var(f"sync{a}_{c}")
                m.add(S[a] == S[c]).only_enforce_if(same)
                b.cost(g.weight, same.Not())

    for g in model.sync_groups:
        for ids in g.tuples:
            _sync_pairs(g, ids)

    # symmetry: identical sessions of a batch are ordered
    by_batch: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in free:
        by_batch[s.batch_id].append(s)
    for ss in by_batch.values():
        ss.sort(key=lambda s: s.index)
        for a, c in itertools.pairwise(ss):
            if (
                a.duration == c.duration
                and a.teacher_ids == c.teacher_ids
                and not a.pin
                and not c.pin
                and a.id in S
                and c.id in S
                and req.mode not in ("repair", "improve")
            ):
                m.add(S[a.id] < S[c.id]).only_enforce_if([b.u[a.id].Not(), b.u[c.id].Not()])
                m.add(b.u[a.id] <= b.u[c.id])

    st = static_info(model)
    _lecture_days(model, b, by_batch, st, fixed)  # a rule, so in every stage (placement too)
    if req.objective in ("full", "light"):
        _soft_x_costs(model, b, free, req)
        _spread(model, b, by_batch, st, fixed)
        _stacked(model, b, st, fixed)
    if req.objective == "full":
        _soft_hall_costs(model, b, free, req, st, fixed)
        _chains(model, b, free, fixed)
        _blocks(model, b, free, st, fixed)
        _one_hall(model, b, st, fixed)
        _balance_days(model, b, st, fixed)
        if req.gaps:
            _gaps(model, b, free, st, fixed)
    _limits(model, b, free, by_teacher, st, fixed, soft=req.objective == "full")
    _teacher_runs(model, b, st, fixed, soft=req.objective == "full" and req.gaps)

    m.minimize(sum(c * e for c, e in b.terms) if b.terms else 0)
    _hints(model, b, req)
    b.stats.update(
        free=len(free),
        fixed=len(fixed),
        x_vars=sum(len(v) for v in b.x.values()),
        y_vars=sum(len(v) for v in b.y.values()),
    )
    return b


def _soft_x_costs(
    model: TimetableModel, b: _Built, free: list[SessionInfo], req: SolveRequest
) -> None:
    w = model.weights
    for s in free:
        avoid = model.session_avoid(s)
        base = req.current.get(s.id) if req.mode == "repair" else None
        for (d, p), v in b.x[s.id].items():
            cells = model.cells_of(d, p, s.duration)
            cost = 0
            for t in s.teacher_ids:
                info = model.teachers.get(t)
                if info is None:
                    continue
                unit = priority_cost(info.priority, w["teacher_preferences"], model.rank_teachers)
                for c in cells:
                    if c in info.avoid:
                        cost += AVOID_COST * unit
                    elif info.preferred and c not in info.preferred:
                        cost += unit
            for c in cells:
                if c in avoid:
                    cost += avoid[c][0]
            for cid in s.cohort_ids:
                ci = model.cohorts.get(cid)
                # a Must window is a rule (no start outside it); on the cells a senior teacher's
                # wishes free (`window_hard`) it counts as a soft window, like a Prefer window
                if ci and not model.window_hard(ci, s, d, p) and (ci.earliest or ci.latest):
                    end = p + s.duration - 1
                    out = 0
                    if ci.earliest and p < ci.earliest:
                        out += min(s.duration, ci.earliest - p)
                    if ci.latest and end > ci.latest:
                        out += min(s.duration, end - ci.latest)
                    cost += out * w["class_window"]
            if model.crosses_soft(p, s.duration):
                cost += w["period_pairs"]
            if base is not None and (base.day, base.start) != (d, p):
                cost += VERY_HIGH
            b.cost(cost, v)


def _soft_hall_costs(
    model: TimetableModel,
    b: _Built,
    free: list[SessionInfo],
    req: SolveRequest,
    st: Static,
    fixed: dict[int, Placed],
) -> None:
    from saarini.domain.validator import preferred_halls

    w = model.weights
    for s in free:
        ys = b.y.get(s.id)
        if not ys:
            continue
        if s.hall_optional and s.headcount > model.cabin_usual:
            # S8: sizes above the usual cabin size are better in a free hall.
            b.cost(max(1, w["hall_fit"]), 1 - sum(ys.values()))
        pref = preferred_halls(model, s)
        pref_w = s.hall_pref_weight or w["preferred_halls"]
        base = req.current.get(s.id) if req.mode == "repair" else None
        for r, v in ys.items():
            h = model.halls[r]
            cost = 0
            cost += hall_fit_cost(w["hall_fit"], s.headcount, h.capacity)
            if (pref and r not in pref) or (
                s.preferred_buildings and h.building_id not in s.preferred_buildings
            ):
                cost += pref_w
            if base is not None and base.hall_id is not None and base.hall_id != r:
                cost += VERY_HIGH // 2
            b.cost(cost, v)
    _activity_halls(model, b, free)
    # hall stability per batch: halls of fixed sessions of the batch count as already used
    by_batch: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in free:
        if s.id in b.y:
            by_batch[s.batch_id].append(s)
    for bid, ss in by_batch.items():
        if not w["same_hall"]:
            continue
        fixed_halls = {
            fixed[x.id].hall_id
            for x in st.by_batch[bid]
            if x.id in fixed and x.needs_hall and fixed[x.id].hall_id is not None
        }
        if len(ss) + len(fixed_halls) < 2:
            continue
        all_halls = sorted({r for s in ss for r in b.y[s.id]} - fixed_halls)
        used = {r: b.m.new_bool_var(f"used{bid}_{r}") for r in all_halls}
        for s in ss:
            for r, v in b.y[s.id].items():
                if r in used:
                    b.m.add_implication(v, used[r])
        n = b.m.new_int_var(0, len(all_halls) + len(fixed_halls), f"nh{bid}")
        b.m.add(n == sum(used.values()) + len(fixed_halls))
        extra = b.m.new_int_var(0, len(all_halls) + len(fixed_halls), f"xh{bid}")
        b.m.add(extra >= n - 1)
        b.cost(w["same_hall"], extra)


def _activity_halls(model: TimetableModel, b: _Built, free: list[SessionInfo]) -> None:
    """Halls kept free for student activities: a session there during the activity time costs
    `activity_halls` per period. Only halls that opted in are looked at, so a department that
    does not use this pays nothing."""
    weight = model.weights["activity_halls"]
    flagged = {h.id for h in model.halls.values() if h.keep_free}
    if not weight or not flagged:
        return
    for s in free:
        ys = b.y.get(s.id)
        if not ys:
            continue
        for r in flagged & set(ys):
            kept = model.halls[r].keep_free
            late = [
                v
                for (d, p), v in b.x[s.id].items()
                if any(c in kept for c in model.cells_of(d, p, s.duration))
            ]
            if not late:
                continue
            both = b.m.new_bool_var(f"act{s.id}_{r}")
            b.m.add(both >= ys[r] + sum(late) - 1)
            b.cost(weight * s.duration, both)


def _day_literals(model: TimetableModel, xs: dict[Cell, Any], day: int) -> list[Any]:
    return [v for (d, _), v in xs.items() if d == day]


def _spread(
    model: TimetableModel,
    b: _Built,
    by_batch: dict[int, list[SessionInfo]],
    st: Static,
    fixed: dict[int, Placed],
) -> None:
    weight = model.weights["spread"]
    if not weight:
        return
    for bid, ss in by_batch.items():
        fixed_n: dict[int, int] = defaultdict(int)
        for x in st.by_batch[bid]:
            if x.id in fixed:
                fixed_n[fixed[x.id].day] += 1
        if len(ss) + sum(fixed_n.values()) < 2:
            continue
        for d in model.days:
            lits = [v for s in ss for v in _day_literals(model, b.x[s.id], d)]
            if not lits or len(lits) + fixed_n[d] < 2:
                continue
            excess = b.m.new_int_var(0, len(st.by_batch[bid]), f"sp{bid}_{d}")
            b.m.add(excess >= sum(lits) + fixed_n[d] - 1)
            b.cost(weight, excess)


def _lecture_days(
    model: TimetableModel,
    b: _Built,
    by_batch: dict[int, list[SessionInfo]],
    st: Static,
    fixed: dict[int, Placed],
) -> None:
    """Spread at Very high is a RULE for a lecture group (`TimetableModel.one_lecture_a_day`): no
    weekday holds two of its sessions. A session already fixed on a day (locked, or outside
    `movable`) or pinned to it counts there, so the free sessions of the group keep off that day;
    a pin is the office's own choice and is never unplaced for this, so two pins on one day simply
    stand (the others still keep off the day). The sessions stay optional (`u`): when no other day
    is free one is left unplaced rather than stacked. The soft `_spread` cost stays as it is for
    every other case (tutorials, practicals, every level under Very high)."""
    for bid, ss in by_batch.items():
        everyone = st.by_batch[bid]
        if not model.one_lecture_a_day(everyone):
            continue
        held: dict[int, int] = defaultdict(int)  # sessions that are already on that day
        for x in everyone:
            if x.id in fixed:
                held[fixed[x.id].day] += 1
            elif x.pin:
                held[x.pin.day] += 1
        for d in model.days:
            lits = [v for s in ss if not s.pin for v in _day_literals(model, b.x[s.id], d)]
            room = max(0, 1 - held[d])
            if len(lits) <= room:
                continue
            if room:
                b.m.add_at_most_one(lits)
            else:
                for v in lits:
                    b.m.add(v == 0)


def _stacked(model: TimetableModel, b: _Built, st: Static, fixed: dict[int, Placed]) -> None:
    """Electives of a class with no student data may share a period (nobody knows which pairs a
    student takes), but each period holding several of them costs `ELECTIVE_STACK_WEIGHT` per extra
    one, so they spread over the week instead of piling into a few slots."""
    for n, ids in enumerate(st.parallel):
        per_q: dict[int, list[Any]] = defaultdict(list)
        fixed_n: dict[int, int] = defaultdict(int)
        for i in ids:
            if i in fixed:
                p = fixed[i]
                q0 = _q(model, p.day, p.start)
                for k in range(model.sessions[i].duration):
                    fixed_n[q0 + k] += 1
            else:
                for q, lits in b.covers.get(i, {}).items():
                    per_q[q].extend(lits)
        for q in sorted(per_q.keys() | fixed_n.keys()):
            lits = per_q.get(q, [])
            if len(lits) + fixed_n.get(q, 0) < 2:
                continue
            extra = b.m.new_int_var(0, len(lits) + fixed_n.get(q, 0), f"stk{n}_{q}")
            b.m.add(extra >= sum(lits) + fixed_n.get(q, 0) - 1)
            b.cost(ELECTIVE_STACK_WEIGHT, extra)


def _load_expr(model: TimetableModel, b: _Built, ids: Iterable[int], day: int | None) -> Any:
    terms = []
    for i in ids:
        s = model.sessions[i]
        for (d, _), v in b.x.get(i, {}).items():
            if day is None or d == day:
                terms.append(s.duration * v)
    return sum(terms) if terms else 0


def _limits(
    model: TimetableModel,
    b: _Built,
    free: list[SessionInfo],
    by_teacher: dict[int, list[int]],
    st: Static,
    fixed: dict[int, Placed],
    soft: bool = True,
) -> None:
    """Teacher and class limits: Must ones as constraints; Prefer ones as costs (if soft)."""
    m, w = b.m, model.weights
    fixed_load: dict[tuple[int, int | None], int] = defaultdict(int)
    for sid, p in fixed.items():
        s = model.sessions[sid]
        for t in s.teacher_ids:
            fixed_load[(t, p.day)] += s.duration
            fixed_load[(t, None)] += s.duration

    def cap(expr: Any, base: int, n: int, must: bool, name: str) -> None:
        if must:
            m.add(expr + base <= n)
        elif soft:
            ex = m.new_int_var(0, 100, name)
            m.add(ex >= expr + base - n)
            b.cost(w["teacher_limits"], ex)

    for t, ids in by_teacher.items():
        info = model.teachers.get(t)
        if info is None:
            continue
        if info.max_week is not None:
            cap(
                _load_expr(model, b, ids, None),
                fixed_load[(t, None)],
                info.max_week,
                info.max_week_must,
                f"tw{t}",
            )
        if info.max_day is not None:
            for d in model.days:
                cap(
                    _load_expr(model, b, ids, d),
                    fixed_load[(t, d)],
                    info.max_day,
                    info.max_day_must,
                    f"td{t}_{d}",
                )
        elif model.teacher_day_soft:
            # the department's soft cap of teaching periods a day (a teacher's own limit governs)
            for d in model.days:
                cap(
                    _load_expr(model, b, ids, d),
                    fixed_load[(t, d)],
                    model.teacher_day_soft,
                    False,
                    f"tds{t}_{d}",
                )
        if info.max_days is not None and info.max_days_must:
            used = []
            for d in model.days:
                lits = [v for i in ids for v in _day_literals(model, b.x.get(i, {}), d)]
                if not lits:
                    continue
                du = m.new_bool_var(f"tdu{t}_{d}")
                for v in lits:
                    m.add_implication(v, du)
                used.append(du)
            if used:
                m.add(sum(used) <= info.max_days)
    # class per-day limits, applied to each distinct student timetable (fixed load counts)
    for unit, key, ci in st.class_limits:
        free_ids = [i for i in sorted(key) if i in b.x]
        if not free_ids:
            continue
        for d in model.days:
            expr = _load_expr(model, b, free_ids, d)
            if isinstance(expr, int):
                continue
            base = sum(model.sessions[i].duration for i in key if i in fixed and fixed[i].day == d)
            if ci.max_day_must:
                m.add(expr + base <= ci.max_day)
            elif soft:
                ex = m.new_int_var(0, 100, f"cd{unit}_{d}")
                m.add(ex >= expr + base - ci.max_day)
                b.cost(w["class_limits"], ex)


def _chains(
    model: TimetableModel, b: _Built, free: list[SessionInfo], fixed: dict[int, Placed]
) -> None:
    weight = model.weights["chains"]
    if not weight:
        return
    groups: dict[tuple[int, str, int], list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        if s.chain:
            groups[(s.component_id, s.chain_group, s.index)].append(s)
    for ss in groups.values():
        ss.sort(key=lambda s: s.batch_id)
        for a, c in itertools.pairwise(ss):
            if a.id in fixed and c.id in fixed:
                continue
            if a.id in fixed:
                pa = fixed[a.id]
                xc = b.x[c.id].get((pa.day, pa.start + a.duration))
                if xc is None:
                    continue  # cannot be adjacent: a constant cost
                b.cost(weight, xc.Not())
                continue
            if c.id in fixed:
                pc = fixed[c.id]
                xa = b.x[a.id].get((pc.day, pc.start - a.duration))
                if xa is None:
                    continue
                b.cost(weight, xa.Not())
                continue
            pairs = []
            for (d, p), xa in b.x[a.id].items():
                nxt = (d, p + a.duration)
                xc = b.x[c.id].get(nxt)
                if xc is None:
                    continue
                both = b.m.new_bool_var(f"ch{a.id}_{c.id}_{d}_{p}")
                b.m.add_implication(both, xa)
                b.m.add_implication(both, xc)
                pairs.append(both)
            adj = b.m.new_bool_var(f"adj{a.id}_{c.id}")
            if pairs:
                b.m.add(sum(pairs) >= adj)
            else:
                b.m.add(adj == 0)
            b.cost(weight, adj.Not())


def _one_hall(model: TimetableModel, b: _Built, st: Static, fixed: dict[int, Placed]) -> None:
    """A class with the rule "stay in one hall": every hall beyond the first that its own sessions
    (those of that class alone) use costs the rule's weight. Same pattern as `same_hall`."""
    for weight, ss in st.one_hall:
        free = [s for s in ss if s.id in b.y]
        if not free:
            continue
        fixed_halls = {
            fixed[s.id].hall_id for s in ss if s.id in fixed and fixed[s.id].hall_id is not None
        }
        all_halls = sorted({r for s in free for r in b.y[s.id]} - fixed_halls)
        if len(free) + len(fixed_halls) < 2:
            continue
        key = f"{ss[0].cohort_ids[0]}"
        used = {r: b.m.new_bool_var(f"oh{key}_{r}") for r in all_halls}
        for s in free:
            for r, v in b.y[s.id].items():
                if r in used:
                    b.m.add_implication(v, used[r])
        n = b.m.new_int_var(0, len(all_halls) + len(fixed_halls), f"ohn{key}")
        b.m.add(n == sum(used.values()) + len(fixed_halls))
        extra = b.m.new_int_var(0, len(all_halls) + len(fixed_halls), f"ohx{key}")
        b.m.add(extra >= n - 1)
        b.cost(weight, extra)


def _balance_days(model: TimetableModel, b: _Built, st: Static, fixed: dict[int, Placed]) -> None:
    """A class with the rule "at least n periods on every teaching day": for each distinct student
    timetable, a day with fewer periods than its floor costs the rule's weight per missing
    period (an empty day costs most). Fixed sessions count as constants."""
    for unit, key, ci, floor in st.class_balance:
        free_ids = [i for i in sorted(key) if i in b.x]
        if not free_ids:
            continue
        for d in model.days:
            base = sum(model.sessions[i].duration for i in key if i in fixed and fixed[i].day == d)
            expr = _load_expr(model, b, free_ids, d)
            if isinstance(expr, int):
                b.cost(ci.balance_weight, max(0, floor - base))  # no free session can reach it
                continue
            short = b.m.new_int_var(0, floor, f"bal{unit}_{d}")
            b.m.add(short >= floor - base - expr)
            b.cost(ci.balance_weight, short)


def _teacher_runs(
    model: TimetableModel, b: _Built, st: Static, fixed: dict[int, Placed], soft: bool
) -> None:
    """A teacher's runs of consecutive periods (`domain/teacher_runs.py`; lunch ends a run).
    Hard: no `teacher_run_max + 1` periods in a row (always applied). Soft: every window of
    `break_after + 1` periods inside one lunch-free stretch that is full costs `teacher_runs`, so a
    run of L periods costs L - break_after, exactly as the evaluator counts. A period taken by a
    fixed session is a constant 1. A window that can no longer hold a free session is skipped
    (a constant), so locked classes never make the model infeasible."""
    hard_max = model.teacher_run_max
    soft_on = soft and soft_runs_on(model)
    ba = break_after(model) if soft_on else 0
    if not hard_max and not ba:
        return
    m = b.m
    n_p = len(model.periods)
    segs = segments(model)
    weight = model.weights["teacher_runs"]
    fixed_bits: dict[int, tuple[int, int]] = {}
    for sid, p in fixed.items():
        s = model.sessions[sid]
        k0 = model.periods.index(p.start) if p.start in model.periods else 0
        fixed_bits[sid] = (p.day, ((1 << s.duration) - 1) << k0)
    for t, ids in st.by_teacher.items():
        if t not in model.teachers:
            continue
        free_ids = [i for i in ids if i in b.covers]
        if not free_ids:
            continue
        for d in model.days:
            di = model.days.index(d)
            fbits = 0
            for i in ids:
                fb = fixed_bits.get(i)
                if fb is not None and fb[0] == d:
                    fbits |= fb[1]
            lists = [
                [v for i in free_ids for v in b.covers[i].get(di * n_p + k, [])] for k in range(n_p)
            ]
            if not any(lists):
                continue
            # one 0/1 per period: a literal (a free class there), 1 (fixed) or None (never busy)
            busy: list[Any] = []
            for k, lits in enumerate(lists):
                if fbits >> k & 1:
                    busy.append(1)
                elif not lits:
                    busy.append(None)
                elif len(lits) == 1:
                    busy.append(lits[0])
                else:
                    bv = m.new_bool_var(f"rb{t}_{d}_{k}")
                    m.add(bv == sum(lits))  # at most one, by the teacher clique
                    busy.append(bv)
            for seg in segs:
                for limit, hard in ((hard_max, True), (ba, False)):
                    if not limit:
                        continue
                    for a in range(len(seg) - limit):
                        window = [busy[k] for k in seg[a : a + limit + 1]]
                        if any(x is None for x in window):
                            continue
                        lits = [x for x in window if not isinstance(x, int)]
                        if not lits:
                            continue
                        const = len(window) - len(lits)
                        if hard:
                            if const <= limit:  # already over with fixed classes alone: leave it
                                m.add(sum(lits) + const <= limit)
                        else:
                            over = m.new_bool_var(f"ro{t}_{d}_{seg[a]}")
                            m.add(over >= sum(lits) + const - limit)
                            b.cost(weight, over)


def _blocks(
    model: TimetableModel,
    b: _Built,
    free: list[SessionInfo],
    st: Static,
    fixed: dict[int, Placed],
) -> None:
    """Courses of 4 periods (2+2, 3+1) sit as two continuous blocks of two on two days: the
    lecture double, then the single lecture period right next to the single tutorial or practical
    period of the same course. A tutorial or practical period that is not next to the single
    lecture period of its students costs `course_blocks`. Fixed sessions are constants."""
    weight = model.weights["course_blocks"]
    if not weight:
        return
    followers = chain_followers(model)
    by_offering: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        by_offering[s.offering_id].append(s)
    for sessions in by_offering.values():
        if all(s.id in fixed for s in sessions):
            continue
        per_batch: dict[int, list[SessionInfo]] = defaultdict(list)
        for s in sessions:
            if s.kind == "lecture":
                per_batch[s.batch_id].append(s)
        singles = [
            one[0]
            for ss in per_batch.values()
            if len(one := [x for x in ss if x.duration == 1]) == 1
        ]
        if not singles:
            continue
        for t in sessions:
            if t.kind not in ("tutorial", "practical") or t.duration != 1:
                continue
            if t.id in followers:
                continue
            mates = [x for x in singles if x.mask & t.mask]
            if not mates:
                continue
            lecture = max(mates, key=lambda x: ((x.mask & t.mask).bit_count(), -x.id))
            if t.id in fixed and lecture.id in fixed:
                continue
            apart = b.m.new_bool_var(f"blk{lecture.id}_{t.id}")
            if t.id in fixed:
                pt = fixed[t.id]
                xl = b.x[lecture.id]
                near = [
                    xl[(pt.day, q)]
                    for q in (pt.start - 1, pt.start + 1)
                    if (pt.day, q) in xl and model.span_ok(min(pt.start, q), 2)
                ]
                b.m.add(sum(near) + apart >= 1)
            elif lecture.id in fixed:
                pl = fixed[lecture.id]
                for (d, p), v in b.x[t.id].items():
                    if (
                        d == pl.day
                        and abs(p - pl.start) == 1
                        and model.span_ok(min(p, pl.start), 2)
                    ):
                        continue
                    b.m.add(apart >= v)
            else:
                xl = b.x[lecture.id]
                for (d, p), v in b.x[t.id].items():
                    near = [
                        xl[(d, q)]
                        for q in (p - 1, p + 1)
                        if (d, q) in xl and model.span_ok(min(p, q), 2)
                    ]
                    b.m.add(sum(near) + apart >= v)
            b.cost(weight, apart)


def _gaps(
    model: TimetableModel,
    b: _Built,
    free: list[SessionInfo],
    st: Static,
    fixed: dict[int, Placed],
) -> None:
    """Idle periods between classes within a day, for teachers and the biggest student groups.
    Groups and teacher lists are made from ALL sessions; a period taken by a fixed session is a
    constant 1; a (group, day) no free session can reach is a constant and left out.
    busy[k] = 1 if the group has a session in period k; gap[k] >= before[k] + after[k] - busy[k] - 1
    where before/after say whether anything happens earlier/later that day."""
    m, w = b.m, model.weights
    n_p = len(model.periods)

    limit = model.max_student_gap
    wait_weight = w["student_waits"]
    teacher_limit = model.max_teacher_gap
    teacher_wait_weight = w["teacher_waits"]

    # fixed busy periods: per session id, day -> bitmask of period positions
    fixed_bits: dict[int, tuple[int, int]] = {}
    for sid, p in fixed.items():
        s = model.sessions[sid]
        k0 = model.periods.index(p.start) if p.start in model.periods else 0
        fixed_bits[sid] = (p.day, ((1 << s.duration) - 1) << k0)

    def val(x: Any) -> Any:
        return 1 if x is True else (0 if x is None else x)

    def add(ids: list[int], tag: str, weight: int, day: int, students: bool = False) -> None:
        di = model.days.index(day)
        free_ids = [i for i in ids if i in b.covers]
        if not free_ids:
            return
        fbits = 0
        for i in ids:
            fb = fixed_bits.get(i)
            if fb is not None and fb[0] == day:
                fbits |= fb[1]
        lists = [
            [v for i in free_ids for v in b.covers[i].get(di * n_p + k, [])] for k in range(n_p)
        ]
        if not any(lists):
            return  # no free session can lie on this day: a constant
        if sum(1 for k, x in enumerate(lists) if x or fbits >> k & 1) < 2:
            return
        busy: list[Any] = []
        for k, lits in enumerate(lists):
            if fbits >> k & 1:
                busy.append(True)
            elif not lits:
                busy.append(None)
            elif len(lits) == 1:
                busy.append(lits[0])
            else:
                bv = m.new_bool_var(f"b{tag}_{k}")
                m.add(bv == sum(lits))  # at most one, by the clique constraints
                busy.append(bv)

        def running(order: range) -> list[Any]:
            seen: list[Any] = [None] * n_p
            acc: Any = None
            for k in order:
                seen[k] = acc
                if busy[k] is not None:
                    if acc is True:
                        pass
                    elif acc is None:
                        acc = busy[k]
                    elif busy[k] is True:
                        acc = True
                    else:
                        v = m.new_bool_var(f"r{tag}_{k}_{order.step}")
                        m.add_max_equality(v, [acc, busy[k]])
                        acc = v
            return seen

        before = running(range(n_p))
        after = running(range(n_p - 1, -1, -1))
        idle: list[Any] = [None] * n_p  # None = never idle, 1 = always idle, or a literal
        for k in range(n_p):
            if before[k] is None or after[k] is None or busy[k] is True:
                continue
            if before[k] is True and after[k] is True and busy[k] is None:
                idle[k] = 1  # constant
                continue
            g = m.new_bool_var(f"g{tag}_{k}")
            m.add(g >= val(before[k]) + val(after[k]) - val(busy[k]) - 1)
            b.cost(weight, g)
            idle[k] = g
        if students:
            # Keep a student's day in one piece. A separate wait costs `weight` once more, so one
            # long wait is better than two short ones.
            for k in range(n_p):
                if idle[k] is None:
                    continue
                prev = None if k == 0 else idle[k - 1]
                if prev is None:
                    if not isinstance(idle[k], int):
                        b.cost(weight, idle[k])
                elif isinstance(prev, int):
                    continue
                elif isinstance(idle[k], int):
                    b.cost(weight, prev.Not())
                else:
                    start = m.new_bool_var(f"s{tag}_{k}")
                    m.add(start >= idle[k] - prev)
                    b.cost(weight, start)
        # A wait of more than `max_wait` free periods costs `over_weight` for every period over
        # the limit (students: Rules "Longest wait between two classes"; teachers: the same,
        # off until chosen).
        max_wait, over_weight = (
            (limit, wait_weight) if students else (teacher_limit, teacher_wait_weight)
        )
        if max_wait and over_weight:
            for k in range(n_p - max_wait):
                window = idle[k : k + max_wait + 1]
                if any(x is None for x in window):
                    continue
                lits = [x for x in window if not isinstance(x, int)]
                if not lits:
                    continue
                over = m.new_bool_var(f"o{tag}_{k}")
                m.add(over >= sum(lits) + (len(window) - len(lits)) - max_wait)
                b.cost(over_weight, over)

    if w["teacher_gaps"] or (teacher_limit and teacher_wait_weight):
        for t, ids in st.by_teacher.items():
            if len(ids) > 1:
                for d in model.days:
                    add(ids, f"t{t}_{d}", w["teacher_gaps"], d)
    if w["student_gaps"] or (model.max_student_gap and w["student_waits"]):
        for n, ids in enumerate(st.groups):
            if not any(i in b.covers for i in ids):
                continue
            for d in model.days:
                add(ids, f"u{n}_{d}", w["student_gaps"], d, students=True)


def _hints(model: TimetableModel, b: _Built, req: SolveRequest) -> None:
    hint = req.hint
    if not hint:
        return
    for sid, xs in b.x.items():
        p = hint.get(sid)
        at = (p.day, p.start) if p else None
        for t, v in xs.items():
            b.m.add_hint(v, 1 if t == at else 0)
        b.m.add_hint(b.u[sid], 0 if at in xs else 1)
        for r, v in b.y.get(sid, {}).items():
            b.m.add_hint(v, 1 if p is not None and r == p.hall_id else 0)


class _Callback(cp_model.CpSolverSolutionCallback):
    def __init__(
        self,
        b: _Built,
        on_progress: Callable[[Progress], None] | None,
        should_stop: Callable[[], bool] | None,
        stage: str = "full",
        offset: float = 0.0,
    ) -> None:
        super().__init__()
        self.b = b
        self.stage = stage
        self.offset = offset
        self.on_progress = on_progress
        self.should_stop = should_stop
        self.count = 0
        self.started = time.perf_counter()

    def on_solution_callback(self) -> None:
        self.count += 1
        if self.on_progress:
            unplaced = sum(1 for u in self.b.u.values() if self.value(u))
            self.on_progress(
                Progress(
                    stage=self.stage,
                    elapsed=self.offset + time.perf_counter() - self.started,
                    objective=self.objective_value,
                    bound=self.best_objective_bound,
                    placed=len(self.b.fixed) + len(self.b.u) - unplaced,
                    unplaced=unplaced,
                    solutions=self.count,
                )
            )
        if self.should_stop and self.should_stop():
            self.stop_search()


def _watch_stop(
    solver: cp_model.CpSolver, should_stop: Callable[[], bool], done: threading.Event
) -> None:
    """Ask the running search to stop soon after `should_stop()` turns true (the solution
    callback only fires on a new solution, which can be seconds apart)."""

    def watch() -> None:
        while not done.wait(0.2):
            if should_stop():
                solver.stop_search()
                return

    threading.Thread(target=watch, daemon=True).start()


def _solve_once(
    model: TimetableModel,
    req: SolveRequest,
    on_progress: Callable[[Progress], None] | None,
    should_stop: Callable[[], bool] | None,
    stage: str,
    offset: float,
) -> SolveResult:
    started = time.perf_counter()
    b = build(model, req)
    build_time = time.perf_counter() - started
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, req.time_limit - build_time)
    solver.parameters.num_workers = max(1, req.workers)
    solver.parameters.random_seed = req.seed
    # Presolve probing costs most of a short budget on these models and rarely pays back.
    solver.parameters.cp_model_probing_level = 0
    cb = _Callback(b, on_progress, should_stop, stage, offset)
    done = threading.Event()
    if should_stop is not None:
        _watch_stop(solver, should_stop, done)
    try:
        status = solver.solve(b.m, cb)
    finally:
        done.set()
    name = {
        cp_model.OPTIMAL: "optimal",
        cp_model.FEASIBLE: "feasible",
        cp_model.INFEASIBLE: "infeasible",
        cp_model.MODEL_INVALID: "invalid",
    }.get(status, "unknown")
    elapsed = time.perf_counter() - started
    if name in ("infeasible", "invalid", "unknown"):
        return SolveResult(name, [], [], elapsed=elapsed, stats=b.stats)
    placements = list(b.fixed.values())
    unplaced: list[int] = []
    for sid, u in b.u.items():
        if solver.value(u):
            unplaced.append(sid)
            continue
        start = next(t for t, v in b.x[sid].items() if solver.value(v))
        hall = next((r for r, v in b.y.get(sid, {}).items() if solver.value(v)), None)
        prev = req.current.get(sid)
        placements.append(Placed(sid, start[0], start[1], hall, bool(prev and prev.locked)))
    return SolveResult(
        status="stopped" if should_stop and should_stop() else name,
        placements=placements,
        unplaced=sorted(unplaced),
        objective=solver.objective_value,
        bound=solver.best_objective_bound,
        elapsed=elapsed,
        solutions=cb.count,
        stats={**b.stats, f"{stage}_build_seconds": round(build_time, 2)},
    )


def solve(
    model: TimetableModel,
    req: SolveRequest,
    on_progress: Callable[[Progress], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> SolveResult:
    """Greedy warm start, then (if the budget allows) stage A without gap terms to place
    everything quickly, then stage B with the full objective, warm-started from stage A. For the
    modes in GUIDED_MODES with 8 s or more, stage B only gets SHARE_B of what is left and the
    guided search (`lns.improve`) spends the rest."""
    started = time.perf_counter()
    fixed = _fixed_sessions(model, req)
    hint = req.hint
    if hint is None:
        base = dict(req.current) if req.mode in ("improve", "repair", "place_selected") else fixed
        hint = greedy(model, base)
    stats: dict[str, Any] = {
        "greedy_placed": len(hint),
        "greedy_seconds": round(time.perf_counter() - started, 2),
    }
    if req.time_limit < 8:
        res = _solve_once(model, replace(req, hint=hint), on_progress, should_stop, "full", 0.0)
        _fill(model, res, stats)
        res.stats.update(stats)
        return res
    budget_a = max(4.0, req.time_limit * 0.45)
    first = _solve_once(
        model,
        replace(req, gaps=False, objective=req.stage_a_objective, hint=hint, time_limit=budget_a),
        on_progress,
        should_stop,
        "place",
        0.0,
    )
    stats["stage_a"] = {
        "status": first.status,
        "unplaced": len(first.unplaced),
        "seconds": round(first.elapsed, 1),
    }
    if first.placements:
        hint = {p.session_id: p for p in first.placements}
    remaining = req.time_limit - (time.perf_counter() - started)
    if (should_stop and should_stop()) or remaining < 2:
        first.stats.update(stats)
        return first
    guided = req.guided and req.mode in GUIDED_MODES
    second = _solve_once(
        model,
        replace(
            req,
            hint=hint,
            time_limit=max(2.0, remaining * SHARE_B) if guided else remaining,
            keep_placed={p.session_id for p in first.placements} if guided else req.keep_placed,
        ),
        on_progress,
        should_stop,
        "polish",
        time.perf_counter() - started,
    )
    stats["stage_b"] = {
        "status": second.status,
        "unplaced": len(second.unplaced),
        "seconds": round(second.elapsed, 1),
    }
    usable = second.status in ("optimal", "feasible", "stopped") and (
        not first.placements or len(second.unplaced) <= len(first.unplaced)
    )
    chosen = second if usable else first
    if guided and chosen.placements and not (should_stop and should_stop()):
        chosen = _guided_search(model, req, chosen, started, on_progress, should_stop, stats)
    _fill(model, chosen, stats)
    if guided and "lns" in stats:
        chosen.objective = float(_evaluate(model, chosen.placements))
    chosen.elapsed = time.perf_counter() - started
    chosen.stats.update(stats)
    return chosen


def _evaluate(model: TimetableModel, placements: list[Placed]) -> int:
    from saarini.solver import objective  # lazy: objective depends on this module

    return objective.evaluate(model, {p.session_id: p for p in placements})[0]


def _guided_search(
    model: TimetableModel,
    req: SolveRequest,
    start: SolveResult,
    started: float,
    on_progress: Callable[[Progress], None] | None,
    should_stop: Callable[[], bool] | None,
    stats: dict[str, Any],
) -> SolveResult:
    """Spend the rest of the budget on `lns.improve`, starting from `start` (stage B's result,
    or stage A's when stage B was no better). Returns `start` untouched when little time is left."""
    from saarini.solver import lns  # lazy: lns depends on this module

    deadline = started + req.time_limit
    if time.perf_counter() >= deadline - 2:
        return start
    cur = {p.session_id: p for p in start.placements}
    cur, lns_stats = lns.improve(
        model,
        req,
        cur,
        deadline,
        on_progress,
        should_stop,
        offset=time.perf_counter() - started,
        bound=start.bound,
    )
    stats["lns"] = lns_stats
    return SolveResult(
        status="stopped" if should_stop and should_stop() else "feasible",
        placements=list(cur.values()),
        unplaced=sorted(s for s in model.sessions if s not in cur),
        objective=float(lns_stats["end_cost"]),
        bound=start.bound,
        solutions=lns_stats["accepted"],
    )


def _fill(model: TimetableModel, res: SolveResult, stats: dict[str, Any]) -> None:
    """Place any still-unplaced session that fits clash-free (the search ran out of time)."""
    if not res.unplaced or not res.placements:
        return
    current = {p.session_id: p for p in res.placements}
    filled = greedy(model, current)
    added = [p for sid, p in filled.items() if sid not in current]
    if added:
        res.placements.extend(added)
        got = {p.session_id for p in added}
        res.unplaced = [sid for sid in res.unplaced if sid not in got]
    stats["filled"] = len(added)


solve_once = _solve_once
