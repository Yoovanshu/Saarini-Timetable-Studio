"""Explain why a session isn't placed (spec 10.5): try every slot it could ever use against
the current timetable and count what blocks each one.

PURE (domain.model, domain.options Occupancy, domain.validator wording helpers, messages).
Each slot is counted once, by its first blocker: a busy teacher, then busy students, then no
free hall big enough. The sentence names the top three, e.g. "Couldn't place. In all 38
possible slots, either Dr X is busy (14), MBA-BA Sem III is busy (18) or no free hall has
90+ seats (6)."
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from saarini.domain.model import TimetableModel
from saarini.domain.options import Occupancy
from saarini.domain.teacher_runs import hard_mask, run_lengths
from saarini.domain.validator import Placed, cohort_names, overlap_units, teacher_name
from saarini.messages import msg


@dataclass
class Explanation:
    session_id: int
    sentence: str
    slots: int
    free_slots: int
    blockers: dict[str, int] = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)


def explain(
    model: TimetableModel, placements: Iterable[Placed] | Occupancy, session_id: int
) -> Explanation:
    s = model.sessions[session_id]
    occ = placements if isinstance(placements, Occupancy) else Occupancy(model, placements)
    halls = model.candidate_halls(s)
    starts = model.candidate_starts(s, halls)
    if s.needs_hall and not s.hall_optional and not halls:
        biggest = max((h.capacity for h in model.halls.values() if not h.reserved), default=0)
        key = "x_no_hall_size" if s.headcount > biggest else "x_no_hall_features"
        return Explanation(
            s.id,
            msg(key, n=s.headcount, seats=biggest, features=", ".join(sorted(s.required_features))),
            0,
            0,
            actions=["capacity_tolerance", "edit_offering"],
        )
    if not starts:
        return Explanation(
            s.id,
            msg("x_no_time", n=s.duration),
            0,
            0,
            actions=["widen_window", "edit_availability"],
        )
    counts: Counter[str] = Counter()
    free = 0
    # loads for Must limits (teachers per day and week, classes per day)
    t_day: Counter[tuple[int, int]] = Counter()
    t_week: Counter[int] = Counter()
    t_bits: Counter[tuple[int, int]] = Counter()  # occupied period bits, for the run cap
    for o_id, op in occ.placed.items():
        if o_id == s.id:
            continue
        o = model.sessions[o_id]
        for t in o.teacher_ids:
            t_day[(t, op.day)] += o.duration
            t_week[t] += o.duration
            t_bits[(t, op.day)] |= ((1 << o.duration) - 1) << op.start
    run_max = model.teacher_run_max
    lunch = hard_mask(model, False) if run_max else 0
    need = int(s.headcount * (1 - model.capacity_tolerance))
    teachers = set(s.teacher_ids)
    for d, p in starts:
        cells = model.cells_of(d, p, s.duration)
        blocker = None
        for c in cells:
            for o_id in occ.by_cell.get(c, ()):
                if o_id == s.id:
                    continue
                o = model.sessions[o_id]
                shared = teachers & set(o.teacher_ids)
                if shared:
                    blocker = msg("x_teacher_busy", teacher=teacher_name(model, min(shared)))
                    break
                if s.mask & o.mask:
                    _, names = cohort_names(model, overlap_units(s.mask, o.mask))
                    blocker = msg("x_students_busy", cohorts=names)
                    break
            if blocker:
                break
        if blocker is None:
            for t in s.teacher_ids:
                info = model.teachers.get(t)
                if info is None:
                    continue
                if (
                    info.max_day_must
                    and info.max_day is not None
                    and t_day[(t, d)] + s.duration > info.max_day
                ):
                    blocker = msg("x_teacher_day_limit", teacher=info.name, n=info.max_day)
                elif (
                    info.max_week_must
                    and info.max_week is not None
                    and t_week[t] + s.duration > info.max_week
                ):
                    blocker = msg("x_teacher_week_limit", teacher=info.name, n=info.max_week)
                elif run_max and (
                    max(run_lengths(t_bits[(t, d)] | (((1 << s.duration) - 1) << p), lunch))
                    > run_max
                ):
                    blocker = msg("x_teacher_run_limit", teacher=info.name, n=run_max)
                if blocker:
                    break
        if blocker is None and s.needs_hall and not s.hall_optional:
            pool = [s.pin.hall_id] if s.pin and s.pin.hall_id else halls
            if not any(
                h in model.halls
                and not any(
                    c in model.halls[h].unavailable or occ.hall_at.get((c, h)) for c in cells
                )
                for h in pool
            ):
                blocker = msg("x_no_free_hall", n=need)
        if blocker is None:
            free += 1
        else:
            counts[blocker] += 1
    top = counts.most_common(3)
    if free:
        sentence = msg("x_free_now_one" if free == 1 else "x_free_now", n=free)
    elif not top:
        sentence = msg("x_unknown")
    else:
        parts = [f"{name} ({n})" for name, n in top]
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]
        sentence = msg("x_blocked", slots=len(starts), reasons=joined)
    actions = ["drag_in"]
    if any("hall" in k for k in counts):
        actions.append("capacity_tolerance")
    if counts:
        actions.append("unlock_blocking")
    return Explanation(s.id, sentence, len(starts), free, dict(counts), actions)
