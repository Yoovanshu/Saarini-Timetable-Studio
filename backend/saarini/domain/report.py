"""Summary numbers for a timetable: how many teacher preferences are met.

PURE. A teacher's preference cells are those they marked Avoid or Preferred. A taught cell
counts as met if it isn't an Avoid cell and, when the teacher marked Preferred cells, is one.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from saarini.domain.model import TimetableModel
from saarini.domain.validator import Placed


def preferences_met(model: TimetableModel, placements: Iterable[Placed]) -> float | None:
    total = met = 0
    for p in placements:
        s = model.sessions.get(p.session_id)
        if s is None:
            continue
        for t in s.teacher_ids:
            info = model.teachers.get(t)
            if info is None or not (info.avoid or info.preferred):
                continue
            for c in model.cells_of(p.day, p.start, s.duration):
                total += 1
                if c not in info.avoid and (not info.preferred or c in info.preferred):
                    met += 1
    return round(100 * met / total, 1) if total else None


# ------------------------------------------------------------------ reports (spec 11.4)
@dataclass
class TeacherLoad:
    teacher_id: int
    name: str
    priority: str
    periods: int
    sessions: int
    days: int
    max_week: int | None
    busiest_day: int


def workload(model: TimetableModel, placements: Iterable[Placed]) -> list[TeacherLoad]:
    periods: dict[int, int] = defaultdict(int)
    sessions: dict[int, int] = defaultdict(int)
    per_day: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for p in placements:
        s = model.sessions.get(p.session_id)
        if s is None:
            continue
        for t in s.teacher_ids:
            periods[t] += s.duration
            sessions[t] += 1
            per_day[t][p.day] += s.duration
    out = []
    for t, info in model.teachers.items():
        if t not in periods and not any(t in s.teacher_ids for s in model.sessions.values()):
            continue
        out.append(
            TeacherLoad(
                t,
                info.name,
                info.priority,
                periods[t],
                sessions[t],
                len(per_day[t]),
                info.max_week,
                max(per_day[t].values(), default=0),
            )
        )
    return sorted(out, key=lambda x: (-x.periods, x.name))


def utilisation(
    model: TimetableModel, placements: Iterable[Placed]
) -> tuple[dict[int, dict[tuple[int, int], int]], dict[tuple[int, int], int]]:
    """Per hall: cells in use (1); and for every (day, period) how many halls are busy."""
    cells: dict[int, dict[tuple[int, int], int]] = defaultdict(dict)
    busy: dict[tuple[int, int], int] = defaultdict(int)
    for p in placements:
        s = model.sessions.get(p.session_id)
        if s is None or not s.needs_hall or p.hall_id is None:
            continue
        for c in model.cells_of(p.day, p.start, s.duration):
            if c not in cells[p.hall_id]:
                cells[p.hall_id][c] = 1
                busy[c] += 1
    return cells, busy


def class_daily_load(
    model: TimetableModel, placements: Iterable[Placed]
) -> dict[int, dict[int, int]]:
    """Periods per day for each class: the busiest student group in it, per day."""
    unit_day: dict[tuple[int, int], int] = defaultdict(int)
    for p in placements:
        s = model.sessions.get(p.session_id)
        if s is None:
            continue
        for u in model.session_units(s):
            unit_day[(u, p.day)] += s.duration
    out: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for (u, day), n in unit_day.items():
        cid = model.unit_cohort[u] if u < len(model.unit_cohort) else -1
        out[cid][day] = max(out[cid][day], n)
    return {c: dict(d) for c, d in out.items()}


@dataclass
class TeacherPrefs:
    teacher_id: int
    name: str
    priority: str
    marked: int  # cells taught that fall in a cell they marked
    met: int
    avoided: int  # taught cells they asked to avoid


def preferences(model: TimetableModel, placements: Iterable[Placed]) -> list[TeacherPrefs]:
    taught: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for p in placements:
        s = model.sessions.get(p.session_id)
        if s is None:
            continue
        for t in s.teacher_ids:
            taught[t].extend(model.cells_of(p.day, p.start, s.duration))
    out = []
    for t, cells in taught.items():
        info = model.teachers.get(t)
        if info is None or not (info.avoid or info.preferred):
            continue
        avoided = sum(1 for c in cells if c in info.avoid)
        met = sum(
            1 for c in cells if c not in info.avoid and (not info.preferred or c in info.preferred)
        )
        out.append(TeacherPrefs(t, info.name, info.priority, len(cells), met, avoided))
    return sorted(out, key=lambda x: (x.met / x.marked if x.marked else 1, x.name))


def free_halls(
    model: TimetableModel,
    placements: Iterable[Placed],
    day: int,
    periods: list[int],
    min_seats: int = 0,
    features: frozenset[str] = frozenset(),
) -> list[int]:
    """Halls free (not used, not unavailable) in every one of `periods` on `day`."""
    cells, _ = utilisation(model, placements)
    want = [(day, p) for p in periods]
    out = []
    for h in model.halls.values():
        if h.capacity < min_seats or not features <= h.features:
            continue
        if any(c in h.unavailable or c in cells.get(h.id, {}) for c in want):
            continue
        out.append(h.id)
    return sorted(out, key=lambda i: (model.halls[i].capacity, model.halls[i].name))
