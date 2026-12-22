"""Exact evaluator of the solver objective for a complete timetable, in plain Python.

`evaluate(model, placements)` gives (total, breakdown by term) and mirrors the CP-SAT model in
`build.py` term for term: the same student groups (the largest `MAX_GAP_UNITS`, made from ALL
sessions), the same teacher lists, the same adjacency rules. A few milliseconds, so the guided
search (`lns.py`) can judge every candidate by the real cost. `analyse(detail=True)` also gives
the cost each session takes part in (`pain`) and the worst (student group, day) and (teacher,
day) pairs, which choose what to free next. Depends on: domain.model, domain.validator,
solver.build (for `static_info`).
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass, field

from saarini.domain.model import (
    ELECTIVE_STACK_WEIGHT,
    SessionInfo,
    TimetableModel,
    hall_fit_cost,
    priority_cost,
)
from saarini.domain.teacher_runs import break_after, hard_mask, runs_over, soft_runs_on
from saarini.domain.validator import AVOID_COST, Placed, preferred_halls
from saarini.solver.build import chain_followers, static_info

TERMS = (
    "unplaced",
    "start_costs",
    "spread",
    "hall_costs",
    "activity",
    "same_hall",
    "chains",
    "blocks",
    "student_gaps",
    "teacher_gaps",
    "limits",
    "teacher_runs",
    "one_hall",
    "balance",
    "stacked",
    "sync",
)


class _Cache:
    """Per-model facts and memo tables (not part of the model, so nothing in it changes)."""

    def __init__(self, model: TimetableModel) -> None:
        self.model = model
        self.st = static_info(model)
        self.start_cost: dict[tuple[int, int, int], int] = {}
        self.hall_cost: dict[tuple[int, int], int] = {}
        self.day_cost: dict[tuple[int, bool], tuple[int, int, int]] = {}
        self.pos = {p: i for i, p in enumerate(model.periods)}
        self.day_pos = {d: i for i, d in enumerate(model.days)}
        self.hard = hard_mask(model, True)  # bit k: lunch follows the k-th period of the day
        self.ba = break_after(model)
        self.runs_cost: dict[int, int] = {}  # day bits -> periods over the soft run length
        # chain pairs
        groups: dict[tuple[int, str, int], list[SessionInfo]] = defaultdict(list)
        for s in model.sessions.values():
            if s.chain:
                groups[(s.component_id, s.chain_group, s.index)].append(s)
        self.chain_pairs: list[tuple[int, int, int]] = []  # (a, c, a.duration)
        for ss in groups.values():
            ss.sort(key=lambda s: s.batch_id)
            for a, c in itertools.pairwise(ss):
                self.chain_pairs.append((a.id, c.id, a.duration))
        # block pairs (tutorial/practical, its single lecture)
        self.block_pairs: list[tuple[int, int]] = []
        followers = chain_followers(model)
        by_off: dict[int, list[SessionInfo]] = defaultdict(list)
        for s in model.sessions.values():
            by_off[s.offering_id].append(s)
        for sessions in by_off.values():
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
                lec = max(mates, key=lambda x: ((x.mask & t.mask).bit_count(), -x.id))
                self.block_pairs.append((t.id, lec.id))
        self.sync_prefer = [
            (
                g.weight,
                [[i for i in ids if self.st.has_var(model, model.sessions[i])] for ids in g.tuples],
            )
            for g in model.sync_groups
            if not g.must and g.weight
        ]
        self.flagged = {h.id for h in model.halls.values() if h.keep_free}


_CACHE: list[_Cache] = []


def _cache(model: TimetableModel) -> _Cache:
    if _CACHE and _CACHE[0].model is model and _CACHE[0].st is static_info(model):
        return _CACHE[0]
    _CACHE.clear()
    _CACHE.append(_Cache(model))
    return _CACHE[0]


def _start_cost(c: _Cache, s: SessionInfo, d: int, p: int) -> int:
    key = (s.id, d, p)
    got = c.start_cost.get(key)
    if got is not None:
        return got
    model = c.model
    w = model.weights
    avoid = model.session_avoid(s)
    cells = model.cells_of(d, p, s.duration)
    cost = 0
    for t in s.teacher_ids:
        info = model.teachers.get(t)
        if info is None:
            continue
        unit = priority_cost(info.priority, w["teacher_preferences"], model.rank_teachers)
        for cell in cells:
            if cell in info.avoid:
                cost += AVOID_COST * unit
            elif info.preferred and cell not in info.preferred:
                cost += unit
    for cell in cells:
        if cell in avoid:
            cost += avoid[cell][0]
    for cid in s.cohort_ids:
        ci = model.cohorts.get(cid)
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
    c.start_cost[key] = cost
    return cost


def _hall_cost(c: _Cache, s: SessionInfo, r: int) -> int:
    key = (s.id, r)
    got = c.hall_cost.get(key)
    if got is not None:
        return got
    model = c.model
    w = model.weights
    h = model.halls[r]
    cost = 0
    pref = preferred_halls(model, s)
    pref_w = s.hall_pref_weight or w["preferred_halls"]
    cost += hall_fit_cost(w["hall_fit"], s.headcount, h.capacity)
    if (pref and r not in pref) or (
        s.preferred_buildings and h.building_id not in s.preferred_buildings
    ):
        cost += pref_w
    c.hall_cost[key] = cost
    return cost


def _day_counts(c: _Cache, bits: int, students: bool, max_wait: int) -> tuple[int, int, int]:
    """(idle periods, separate waits, windows over the limit) of one day given occupied bits
    (bit k = period position k)."""
    key = (bits, students, max_wait)  # type: ignore[assignment]
    got = c.day_cost.get(key)  # type: ignore[call-overload]
    if got is not None:
        return got
    idle = runs = over = 0
    if bits:
        low = (bits & -bits).bit_length() - 1
        high = bits.bit_length() - 1
        run = 0
        for k in range(low, high + 1):
            if bits >> k & 1:
                if run:
                    runs += 1
                    if max_wait and run > max_wait:
                        over += run - max_wait
                run = 0
            else:
                idle += 1
                run += 1
    res = (idle, runs, over)
    c.day_cost[key] = res  # type: ignore[index]
    return res


@dataclass
class Detail:
    total: int
    parts: dict[str, int]
    pain: dict[int, int] = field(default_factory=dict)
    group_days: list[tuple[int, int, int]] = field(default_factory=list)  # (cost, group, day)
    teacher_days: list[tuple[int, int, int]] = field(default_factory=list)  # (cost, teacher, day)


def analyse(model: TimetableModel, placements: dict[int, Placed], detail: bool = False) -> Detail:
    c = _cache(model)
    st = c.st
    w = model.weights
    sess = model.sessions
    parts: dict[str, int] = dict.fromkeys(TERMS, 0)
    pain: dict[int, int] = defaultdict(int)
    n_p = len(model.periods)

    # ---- per session: unplaced, start, hall, activity
    for s in sess.values():
        p = placements.get(s.id)
        var = st.has_var(model, s)
        halls = st.halls_of.get(s.id) if s.needs_hall else None
        if p is None:
            if var:
                parts["unplaced"] += s.unplaced_per_period * s.duration
                if detail:
                    pain[s.id] += s.unplaced_per_period * s.duration
            if var and halls and s.hall_optional and s.headcount > model.cabin_usual:
                parts["hall_costs"] += max(1, w["hall_fit"])
            continue
        sc = _start_cost(c, s, p.day, p.start)
        parts["start_costs"] += sc
        if detail:
            pain[s.id] += sc
        if var and halls:
            if p.hall_id is not None and p.hall_id in model.halls:
                hc = _hall_cost(c, s, p.hall_id)
                parts["hall_costs"] += hc
                if detail:
                    pain[s.id] += hc
                if (
                    w["activity_halls"]
                    and p.hall_id in c.flagged
                    and any(
                        cell in model.halls[p.hall_id].keep_free
                        for cell in model.cells_of(p.day, p.start, s.duration)
                    )
                ):
                    parts["activity"] += w["activity_halls"] * s.duration
            elif s.hall_optional and s.headcount > model.cabin_usual:
                parts["hall_costs"] += max(1, w["hall_fit"])

    # ---- spread and same hall, per batch
    for ss in st.by_batch.values():
        if w["spread"]:
            per_day: dict[int, list[int]] = defaultdict(list)
            for s in ss:
                p = placements.get(s.id)
                if p is not None:
                    per_day[p.day].append(s.id)
            for ids in per_day.values():
                if len(ids) > 1:
                    cost = w["spread"] * (len(ids) - 1)
                    parts["spread"] += cost
                    if detail:
                        for i in ids:
                            pain[i] += cost // len(ids)
        if w["same_hall"]:
            used = {
                placements[s.id].hall_id
                for s in ss
                if s.id in placements
                and s.needs_hall
                and st.has_var(model, s)
                and st.halls_of.get(s.id)
                and placements[s.id].hall_id is not None
            }
            if len(used) > 1:
                parts["same_hall"] += w["same_hall"] * (len(used) - 1)

    # ---- chains
    if w["chains"]:
        for a, cc, dur in c.chain_pairs:
            pa, pc = placements.get(a), placements.get(cc)
            if not (pa and pc and pa.day == pc.day and pc.start == pa.start + dur):
                parts["chains"] += w["chains"]
                if detail:
                    pain[a] += w["chains"] // 2
                    pain[cc] += w["chains"] // 2

    # ---- blocks
    if w["course_blocks"]:
        for t, lec in c.block_pairs:
            pt, pl = placements.get(t), placements.get(lec)
            if pt is None:
                continue
            near = (
                pl is not None
                and pl.day == pt.day
                and abs(pl.start - pt.start) == 1
                and model.span_ok(min(pl.start, pt.start), 2)
            )
            if not near:
                parts["blocks"] += w["course_blocks"]
                if detail:
                    pain[t] += w["course_blocks"] // 2
                    pain[lec] += w["course_blocks"] // 2

    # ---- gaps: day bits per group / teacher
    session_bits: dict[int, tuple[int, int]] = {}
    for sid, p in placements.items():
        s = sess.get(sid)
        if s is None:
            continue
        k0 = c.pos.get(p.start, 0)
        session_bits[sid] = (p.day, ((1 << s.duration) - 1) << k0)

    group_days: list[tuple[int, int, int]] = []
    teacher_days: list[tuple[int, int, int]] = []

    if w["student_gaps"] or (model.max_student_gap and w["student_waits"]):
        limit = model.max_student_gap
        for n, ids in enumerate(st.groups):
            day_bits: dict[int, int] = {}
            for i in ids:
                sb = session_bits.get(i)
                if sb is not None:
                    day_bits[sb[0]] = day_bits.get(sb[0], 0) | sb[1]
            for d, bits in day_bits.items():
                idle, runs, over = _day_counts(c, bits, True, limit)
                cost = w["student_gaps"] * (idle + runs) + (
                    w["student_waits"] * over if limit else 0
                )
                if cost:
                    parts["student_gaps"] += cost
                    if detail:
                        group_days.append((cost, n, d))
                        for i in ids:
                            sb = session_bits.get(i)
                            if sb is not None and sb[0] == d:
                                pain[i] += cost

    if w["teacher_gaps"] or (model.max_teacher_gap and w["teacher_waits"]):
        tl = model.max_teacher_gap
        for t, ids in st.by_teacher.items():
            if len(ids) < 2:
                continue
            day_bits = {}
            for i in ids:
                sb = session_bits.get(i)
                if sb is not None:
                    day_bits[sb[0]] = day_bits.get(sb[0], 0) | sb[1]
            for d, bits in day_bits.items():
                idle, _runs, over = _day_counts(c, bits, False, tl)
                cost = w["teacher_gaps"] * idle + (w["teacher_waits"] * over if tl else 0)
                if cost:
                    parts["teacher_gaps"] += cost
                    if detail:
                        teacher_days.append((cost, t, d))
                        for i in ids:
                            sb = session_bits.get(i)
                            if sb is not None and sb[0] == d:
                                pain[i] += cost

    # ---- teachers' runs of consecutive periods (lunch ends a run; soft part only, the hard cap
    # is a rule the validator reports)
    if soft_runs_on(model):
        for t, ids in st.by_teacher.items():
            if t not in model.teachers:
                continue
            day_bits = {}
            for i in ids:
                sb = session_bits.get(i)
                if sb is not None:
                    day_bits[sb[0]] = day_bits.get(sb[0], 0) | sb[1]
            for d, bits in day_bits.items():
                over = c.runs_cost.get(bits)
                if over is None:
                    over = c.runs_cost[bits] = runs_over(bits, c.hard, c.ba)
                if over:
                    cost = w["teacher_runs"] * over
                    parts["teacher_runs"] += cost
                    if detail:
                        teacher_days.append((cost, t, d))
                        for i in ids:
                            sb = session_bits.get(i)
                            if sb is not None and sb[0] == d:
                                pain[i] += cost

    # ---- limits (soft ones)
    t_day: dict[tuple[int, int], int] = defaultdict(int)
    t_week: dict[int, int] = defaultdict(int)
    for sid, p in placements.items():
        s = sess.get(sid)
        if s is None:
            continue
        for t in s.teacher_ids:
            t_day[(t, p.day)] += s.duration
            t_week[t] += s.duration
    for t in st.by_teacher:
        info = model.teachers.get(t)
        if info is None:
            continue
        if info.max_week is not None and not info.max_week_must:
            parts["limits"] += w["teacher_limits"] * max(0, t_week[t] - info.max_week)
        if info.max_day is not None and not info.max_day_must:
            for d in model.days:
                parts["limits"] += w["teacher_limits"] * max(0, t_day[(t, d)] - info.max_day)
        elif info.max_day is None and model.teacher_day_soft:
            # the department's soft cap of a day; a teacher's own limit (above) governs instead
            for d in model.days:
                parts["limits"] += w["teacher_limits"] * max(
                    0, t_day[(t, d)] - model.teacher_day_soft
                )
    for _unit, key, ci in st.class_limits:
        if ci.max_day_must:
            continue
        load: dict[int, int] = defaultdict(int)
        for i in key:
            p = placements.get(i)
            if p is not None:
                load[p.day] += sess[i].duration
        for d in model.days:
            parts["limits"] += w["class_limits"] * max(0, load[d] - ci.max_day)

    # ---- one hall for a class (opt-in rule): halls used beyond the first
    for weight, ss in st.one_hall:
        used = {
            placements[s.id].hall_id
            for s in ss
            if s.id in placements and placements[s.id].hall_id is not None
        }
        if len(used) > 1:
            parts["one_hall"] += weight * (len(used) - 1)

    # ---- balanced days (opt-in rule): every day should carry at least `floor` periods
    for _unit, key, ci, floor in st.class_balance:
        load = dict.fromkeys(model.days, 0)
        for i in key:
            p = placements.get(i)
            if p is not None:
                load[p.day] += sess[i].duration
        parts["balance"] += ci.balance_weight * sum(max(0, floor - load[d]) for d in model.days)

    # ---- electives with no student data: a period holding several of them costs per extra one
    for ids in st.parallel:
        held: dict[int, list[int]] = defaultdict(list)  # period -> the electives in it
        for i in ids:
            p = placements.get(i)
            if p is not None:
                q0 = c.day_pos[p.day] * n_p + c.pos[p.start]
                for k in range(sess[i].duration):
                    held[q0 + k].append(i)
        for here in held.values():
            if len(here) > 1:
                cost = ELECTIVE_STACK_WEIGHT * (len(here) - 1)
                parts["stacked"] += cost
                if detail:
                    for i in here:
                        pain[i] += cost

    # ---- sync (Prefer groups): cost when the starts differ; an unplaced member counts as 0
    def q_of(i: int) -> int:
        p = placements.get(i)
        return 0 if p is None else c.day_pos[p.day] * n_p + c.pos[p.start]

    for weight, tuples in c.sync_prefer:
        for members in tuples:
            for a, b in itertools.pairwise(members):
                if q_of(a) != q_of(b):
                    parts["sync"] += weight

    total = sum(parts.values())
    res = Detail(total, parts)
    if detail:
        res.pain = dict(pain)
        res.group_days = sorted(group_days, reverse=True)
        res.teacher_days = sorted(teacher_days, reverse=True)
    return res


def evaluate(
    model: TimetableModel, placements: dict[int, Placed], unplaced_ok: bool = True
) -> tuple[int, dict[str, int]]:
    if not unplaced_ok and len(placements) < len(model.sessions):
        raise ValueError("timetable is not complete")
    d = analyse(model, placements)
    return d.total, d.parts


def pain(model: TimetableModel, placements: dict[int, Placed]) -> dict[int, int]:
    return analyse(model, placements, detail=True).pain


def worst_group_days(
    model: TimetableModel, placements: dict[int, Placed], n: int = 20
) -> list[tuple[int, list[int], int]]:
    """(cost, session ids of the group, day), worst first."""
    st = static_info(model)
    d = analyse(model, placements, detail=True)
    return [(cost, st.groups[g], day) for cost, g, day in d.group_days[:n]]


def worst_teacher_days(
    model: TimetableModel, placements: dict[int, Placed], n: int = 20
) -> list[tuple[int, int, int]]:
    """(cost, teacher id, day), worst first."""
    return analyse(model, placements, detail=True).teacher_days[:n]
