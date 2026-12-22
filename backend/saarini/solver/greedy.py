"""A fast greedy timetable: warm-starts CP-SAT (hints) and, after solving, fills any session
that still fits somewhere clash-free.

PURE. Sessions are placed hardest first (fewest possible starts, longest, biggest), each at
the cheapest start with no teacher, student or hall clash, in the snuggest free hall. Uses
per-cell teacher sets, student-unit bitmasks and hall sets, so it runs in well under a second
at department scale.
"""

from __future__ import annotations

from collections import defaultdict

from saarini.domain.model import (
    Cell,
    SessionInfo,
    TimetableModel,
    hall_fit_order,
    priority_cost,
)
from saarini.domain.teacher_runs import hard_mask, run_lengths
from saarini.domain.validator import AVOID_COST, Placed


def _longest(bits: int, lunch: int) -> int:
    return max(run_lengths(bits, lunch), default=0)


def greedy(model: TimetableModel, fixed: dict[int, Placed]) -> dict[int, Placed]:
    teachers: dict[Cell, set[int]] = defaultdict(set)
    masks: dict[Cell, int] = defaultdict(int)
    halls: dict[Cell, set[int]] = defaultdict(set)
    batch_days: dict[int, set[int]] = defaultdict(set)
    t_day: dict[tuple[int, int], int] = defaultdict(int)
    t_week: dict[int, int] = defaultdict(int)
    t_bits: dict[tuple[int, int], int] = defaultdict(int)  # (teacher, day) -> occupied period bits
    run_max = model.teacher_run_max
    lunch = hard_mask(model, False) if run_max else 0
    out: dict[int, Placed] = {}
    synced = {sid for g in model.sync_groups for ids in g.tuples for sid in ids}
    # lecture groups held to "one session a day" (spread at Very high): a day they already use is
    # skipped, the same rule as the solver's (`TimetableModel.one_lecture_a_day`)
    groups: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        groups[s.batch_id].append(s)
    one_a_day = {bid for bid, ss in groups.items() if model.one_lecture_a_day(ss)}

    def occupy(sid: int, p: Placed) -> None:
        s = model.sessions[sid]
        for c in model.cells_of(p.day, p.start, s.duration):
            teachers[c].update(s.teacher_ids)
            masks[c] |= s.mask
            if p.hall_id is not None:
                halls[c].add(p.hall_id)
        batch_days[s.batch_id].add(p.day)
        for t in s.teacher_ids:
            t_day[(t, p.day)] += s.duration
            t_week[t] += s.duration
            t_bits[(t, p.day)] |= ((1 << s.duration) - 1) << p.start

    for sid, p in fixed.items():
        if sid in model.sessions:
            occupy(sid, p)
            out[sid] = p

    def class_must_limits(s: SessionInfo) -> bool:
        return any(
            (ci := model.cohorts.get(c)) is not None
            and (ci.max_day_must or ci.max_consecutive_must)
            for c in s.cohort_ids
        )

    # Sessions the greedy can't judge safely (sync groups, Must class limits) are left to CP-SAT.
    todo = [
        s
        for s in model.sessions.values()
        if s.id not in fixed and s.id not in synced and not class_must_limits(s)
    ]
    cand_halls = {s.id: model.candidate_halls(s) for s in todo}
    starts = {s.id: model.candidate_starts(s, cand_halls[s.id]) for s in todo}
    todo.sort(key=lambda s: (len(starts[s.id]), -s.duration, -s.headcount, s.id))
    w = model.weights
    for s in todo:
        best: tuple[int, Cell, int | None] | None = None
        tset = set(s.teacher_ids)
        avoid = model.session_avoid(s)
        pool = cand_halls[s.id]
        if s.pin and s.pin.hall_id:
            pool = [s.pin.hall_id]
        week_ok = all(
            not (i := model.teachers.get(t))
            or not i.max_week_must
            or i.max_week is None
            or t_week[t] + s.duration <= i.max_week
            for t in s.teacher_ids
        )
        if not week_ok:
            continue
        for d, p in starts[s.id]:
            if s.batch_id in one_a_day and not s.pin and d in batch_days[s.batch_id]:
                continue
            if any(
                (i := model.teachers.get(t)) is not None
                and i.max_day_must
                and i.max_day is not None
                and t_day[(t, d)] + s.duration > i.max_day
                for t in s.teacher_ids
            ):
                continue
            cells = model.cells_of(d, p, s.duration)
            if any(teachers[c] & tset or masks[c] & s.mask for c in cells):
                continue
            if run_max and any(
                _longest(t_bits[(t, d)] | (((1 << s.duration) - 1) << p), lunch)
                > max(run_max, _longest(t_bits[(t, d)], lunch))
                for t in s.teacher_ids
            ):
                continue  # a run of periods above the department's cap (hard)
            hall: int | None = None
            if s.needs_hall and not s.hall_optional:  # a cabin session takes no hall
                free = [
                    h
                    for h in pool
                    if h in model.halls
                    and not any(h in halls[c] or c in model.halls[h].unavailable for c in cells)
                ]
                if not free:
                    continue
                # a hall that fits first (the smallest that does); a smaller one (inside the
                # tolerance) only as a last resort, and then the largest, nearest the headcount
                hall = min(
                    free,
                    key=lambda h: (*hall_fit_order(model.halls[h].capacity, s.headcount), h),
                )
            cost = 0
            for t in s.teacher_ids:
                info = model.teachers.get(t)
                if info:
                    f = priority_cost(info.priority, 1, model.rank_teachers)
                    cost += sum(AVOID_COST * f for c in cells if c in info.avoid)
            cost += sum(avoid[c][0] for c in cells if c in avoid)
            if d in batch_days[s.batch_id]:
                cost += w["spread"]
            if model.crosses_soft(p, s.duration):
                cost += w["period_pairs"]
            # a window costs when outside it; a Must window never gets here (`candidate_starts`
            # drops its outside cells) except on a senior teacher's own cells (`window_exempt`),
            # which then count as a soft window, like the solver's
            for cid in s.cohort_ids:
                ci = model.cohorts.get(cid)
                if ci and (
                    (ci.earliest and p < ci.earliest)
                    or (ci.latest and p + s.duration - 1 > ci.latest)
                ):
                    cost += w["class_window"]
            if best is None or cost < best[0]:
                best = (cost, (d, p), hall)
                if cost == 0:
                    break
        if best is not None:
            pl = Placed(s.id, best[1][0], best[1][1], best[2])
            occupy(s.id, pl)
            out[s.id] = pl
    return out
