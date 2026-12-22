"""Readiness pre-checks (spec 10.3): fast, deterministic problems to fix before generating.

PURE. Each item has a stable key, a severity ("error" blocks generating unless "place as many
as possible" is on; "warning" does not), a plain sentence and a link target for the Fix button.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from saarini.domain.model import SessionInfo, TimetableModel


@dataclass
class Check:
    key: str
    severity: str  # error | warning | info (a note, counted with the warnings)
    message: str
    fix: str  # page path in the app
    session_ids: list[int] = field(default_factory=list)


def _days(n: int) -> str:
    return f"{n} {'period' if n == 1 else 'periods'}"


def clique_lower_bound(model: TimetableModel) -> tuple[int, list[int]]:
    """Batches that all clash pairwise must sit at different times, so their periods add up.
    Greedy from the 20 biggest batches. Never a false alarm: if this exceeds the week, it cannot
    fit. Returns (periods needed, batch ids)."""
    periods: dict[int, int] = defaultdict(int)
    masks: dict[int, int] = {}
    teachers: dict[int, set[int]] = defaultdict(set)
    for s in model.sessions.values():
        periods[s.batch_id] += s.duration
        masks[s.batch_id] = s.mask
        teachers[s.batch_id].update(s.teacher_ids)
    # a batch whose own sessions could overlap (no students, no teacher) proves nothing
    ids = [b for b in periods if masks[b] or teachers[b]]
    ids.sort(key=lambda b: (-periods[b], b))

    def clash(a: int, b: int) -> bool:
        return bool(masks[a] & masks[b]) or bool(teachers[a] & teachers[b])

    best: tuple[int, list[int]] = (0, [])
    for seed in ids[:20]:
        group = [seed]
        for b in ids:
            if b != seed and all(clash(b, g) for g in group):
                group.append(b)
        need = sum(periods[b] for b in group)
        if need > best[0]:
            best = (need, sorted(group))
    return best


def _week_periods(model: TimetableModel) -> int:
    blocked = {
        c for c in model.department_unavailable if c[0] in model.days and c[1] in model.periods
    }
    return len(model.days) * len(model.periods) - len(blocked)


def run_prechecks(model: TimetableModel) -> list[Check]:
    out: list[Check] = []
    sessions = list(model.sessions.values())
    hall_cache = {s.id: model.candidate_halls(s) for s in sessions}
    for s in sessions:
        halls = hall_cache[s.id]
        if s.needs_hall and not s.hall_optional and not halls:
            biggest = max((h.capacity for h in model.halls.values() if not h.reserved), default=0)
            if s.headcount > biggest:
                msg = f"{s.label} has {s.headcount} students, but the biggest hall seats {biggest}."
            elif s.required_features:
                msg = f"{s.label} needs a hall with {', '.join(sorted(s.required_features))}, and no hall has that."
            else:
                msg = f"{s.label} has no hall it can use."
            out.append(Check(f"no-hall:{s.id}", "error", msg, "/halls", [s.id]))
            continue
        if not model.candidate_starts(s, halls):
            out.append(
                Check(
                    f"no-start:{s.id}",
                    "error",
                    f"{s.label} has no possible time: availability leaves no free {_days(s.duration)} in a row for it.",
                    f"/offerings?offering={s.offering_id}",
                    [s.id],
                )
            )

    slots = len(model.days) * len(model.periods)
    by_teacher: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in sessions:
        for t in s.teacher_ids:
            by_teacher[t].append(s)
    for t_id, ts in by_teacher.items():
        t = model.teachers.get(t_id)
        if t is None:
            continue
        need = sum(s.duration for s in ts)
        free = slots - len([c for c in t.unavailable if c[0] in model.days])
        if need > free:
            out.append(
                Check(
                    f"teacher-time:{t_id}",
                    "error",
                    f"{t.name} teaches {_days(need)} a week but is available for only {free}.",
                    "/teachers",
                    [s.id for s in ts],
                )
            )
        elif t.max_week is not None and t.max_week_must and need > t.max_week:
            out.append(
                Check(
                    f"teacher-max:{t_id}",
                    "error",
                    f"{t.name} teaches {_days(need)} a week, above their limit of {t.max_week}.",
                    "/teachers",
                    [s.id for s in ts],
                )
            )
        if t.max_day is not None and t.max_day_must:
            days_free = len(
                [d for d in model.days if any((d, p) not in t.unavailable for p in model.periods)]
            )
            if need > t.max_day * days_free:
                out.append(
                    Check(
                        f"teacher-day:{t_id}",
                        "error",
                        f"{t.name} needs {_days(need)} a week, but at most {t.max_day} a day on {days_free} days.",
                        "/teachers",
                    )
                )

    unit_load = [0] * model.unit_count
    for s in sessions:
        for u in model.units_of(s.mask):
            unit_load[u] += s.duration
    worst: dict[int, tuple[int, int]] = {}
    for u, load in enumerate(unit_load):
        free = slots - len(
            {
                c
                for c in model.unit_unavailable.get(u, frozenset()) | model.department_unavailable
                if c[0] in model.days
            }
        )
        if load > free:
            cid = model.unit_cohort[u]
            if cid not in worst or load - free > worst[cid][0] - worst[cid][1]:
                worst[cid] = (load, free)
    for cid, (load, free) in worst.items():
        out.append(
            Check(
                f"class-time:{cid}",
                "error",
                f"Some students of {model.cohort_names.get(cid, 'a class')} have {_days(load)} a week but only {free} free periods.",
                f"/classes?class={cid}",
            )
        )

    hall_free = {
        h.id: slots - len([c for c in h.unavailable if c[0] in model.days])
        for h in model.halls.values()
    }
    caps = sorted({h.capacity for h in model.halls.values()})
    # With a hall kept for extra tutorials, the 1-year class's own tutorials may use it and are
    # not counted against the other halls (only then; otherwise nothing changes)
    kept = any(h.reserved for h in model.halls.values())

    def counted(s: SessionInfo) -> bool:
        return not (kept and s.extra_tutorial and s.auto_group)

    for i, cap in enumerate(caps):
        lower = caps[i - 1] if i else 0
        need = sum(
            s.duration
            for s in sessions
            if s.needs_hall
            and not s.hall_optional
            and s.hall_lock is None
            and counted(s)
            and s.headcount * (1 - model.capacity_tolerance) > lower
        )
        supply = sum(
            hall_free[h.id] for h in model.halls.values() if h.capacity >= cap and not h.reserved
        )
        if i and need > supply:
            out.append(
                Check(
                    f"big-halls:{cap}",
                    "error",
                    f"{_days(need)} a week need a hall with more than {lower} seats, but those halls have only {supply} free periods.",
                    "/halls",
                )
            )
    total_need = sum(
        s.duration for s in sessions if s.needs_hall and not s.hall_optional and counted(s)
    )
    total_supply = sum(v for h, v in hall_free.items() if not model.halls[h].reserved)
    if total_need > total_supply:
        out.append(
            Check(
                "halls-total",
                "error",
                f"Classes need {total_need} hall-periods a week, but the halls have {total_supply}.",
                "/halls",
            )
        )
    if kept and not any(s.extra_tutorial and s.auto_group for s in sessions):
        names = ", ".join(sorted(h.name for h in model.halls.values() if h.reserved))
        out.append(
            Check(
                "reserved-halls-empty",
                "info",  # a note, not a problem: shown with the warnings
                f"{names} is kept for extra tutorials of the 1-year class. It stays empty "
                "because this term has no such tutorials (no 1-year class).",
                "/halls",
            )
        )

    over: dict[int, SessionInfo] = {}
    for s in sessions:
        if s.max_group_size and s.headcount > s.max_group_size:
            over.setdefault(s.batch_id, s)
    for batch_id, s in over.items():
        out.append(
            Check(
                f"group-size:{batch_id}",
                "error",
                f"{s.label} has {s.headcount} students, above the limit of {s.max_group_size}. "
                "Open Tutorial groups (Who teaches what) and press Build groups.",
                f"/offerings?offering={s.offering_id}",
                [s.id],
            )
        )

    need, batch_ids = clique_lower_bound(model)
    week = _week_periods(model)
    if need > week:
        out.append(
            Check(
                f"clique:{batch_ids[0]}-{len(batch_ids)}",
                "error",
                f"These {len(batch_ids)} lectures, tutorials or practicals all share students or teachers, so each "
                f"needs its own period: {need} periods in all, but the week has {week}. "
                "Offer fewer electives, or split them by section.",
                "/offerings",
                [s.id for s in sessions if s.batch_id in set(batch_ids)],
            )
        )
    elif week and need * 100 >= week * 85 and any(s.auto_group for s in sessions):
        out.append(
            Check(
                f"clique-tight:{batch_ids[0]}-{len(batch_ids)}",
                "warning",
                f"Very tight: {len(batch_ids)} lectures, tutorials or practicals share students and need "
                f"{need} of the {week} periods in the week. That leaves little room for tutorials. "
                "Consider splitting the electives by section.",
                "/offerings",
                [s.id for s in sessions if s.batch_id in set(batch_ids)],
            )
        )

    pinned = [s for s in sessions if s.pin]
    for i, a in enumerate(pinned):
        for b in pinned[i + 1 :]:
            if a.pin is None or b.pin is None or a.pin.day != b.pin.day:
                continue
            overlap = (
                a.pin.start < b.pin.start + b.duration and b.pin.start < a.pin.start + a.duration
            )
            if not overlap:
                continue
            reason = None
            if set(a.teacher_ids) & set(b.teacher_ids):
                reason = "the same teacher"
            elif a.mask & b.mask:
                reason = "the same students"
            elif a.pin.hall_id and a.pin.hall_id == b.pin.hall_id:
                reason = "the same hall"
            if reason:
                out.append(
                    Check(
                        f"pin-clash:{a.id}:{b.id}",
                        "error",
                        f"{a.label} and {b.label} are both fixed at the same time with {reason}.",
                        "/offerings",
                        [a.id, b.id],
                    )
                )

    tba = [s for s in sessions if not s.teacher_ids]
    if tba:
        out.append(
            Check(
                "tba",
                "warning",
                f"{len({s.batch_id for s in tba})} lectures, tutorials or practicals have no teacher yet. "
                "That is fine for now: they are still placed. Add teachers under Who teaches what "
                "when you know them.",
                "/offerings",
                [s.id for s in tba],
            )
        )
    est = [s for s in sessions if s.estimated]
    if est:
        out.append(
            Check(
                "estimated",
                "warning",
                f"{len({s.batch_id for s in est})} lectures, tutorials or practicals use estimated "
                "student numbers. Enter the exact numbers under Classes & students for better "
                "hall and group choices.",
                "/classes",
                [s.id for s in est],
            )
        )
    for g in model.sync_groups:
        for ids in g.tuples:
            ss = [model.sessions[x] for x in ids if x in model.sessions]
            problem = None
            if len({x.duration for x in ss}) > 1:
                problem = "they have different lengths"
            else:
                for a, b in combinations(ss, 2):
                    if set(a.teacher_ids) & set(b.teacher_ids):
                        problem = "they share a teacher"
                    elif a.mask & b.mask:
                        problem = "they share students"
                    if problem:
                        break
            if problem:
                out.append(
                    Check(
                        f"sync:{g.id}",
                        "error" if g.must else "warning",
                        f"{g.name} can't run together: {problem}.",
                        "/rules",
                        [x.id for x in ss],
                    )
                )
                break
    return out
