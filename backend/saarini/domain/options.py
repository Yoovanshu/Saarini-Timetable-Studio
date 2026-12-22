"""Placement options (spec 10.6): where could one session go, and what would each spot cost?

PURE (domain.model, domain.validator wording helpers, messages). For every (day, start) the
session gets a time status (ok, warning or clash, with reasons), and for every hall a hall
status. The slot status is the time status combined with the best hall. Swap candidates are
sessions it could trade places with cleanly. Powers drag tinting, Suggestions and Auto-place.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from saarini.domain.model import Cell, SessionInfo, TimetableModel
from saarini.domain.validator import (
    Placed,
    cohort_names,
    hall_name,
    overlap_units,
    preferred_halls,
    teacher_name,
    when,
)
from saarini.messages import msg

RANK = {"ok": 0, "warning": 1, "clash": 2}


@dataclass
class Reason:
    severity: str  # warning | clash
    kind: str
    message: str
    session_ids: tuple[int, ...] = ()


@dataclass
class HallOption:
    hall_id: int
    status: str
    reasons: list[Reason] = field(default_factory=list)


@dataclass
class SlotOption:
    day: int
    start: int
    status: str  # combined: time status and the best hall
    time_status: str
    reasons: list[Reason] = field(default_factory=list)
    halls: list[HallOption] = field(default_factory=list)
    best_hall: int | None = None


@dataclass
class Swap:
    session_id: int
    day: int
    start: int
    hall_id: int | None


@dataclass
class Options:
    session_id: int
    slots: list[SlotOption]
    swaps: list[Swap]


def _worst(statuses: Iterable[str]) -> str:
    return max(statuses, key=lambda s: RANK[s], default="ok")


def _status(reasons: list[Reason]) -> str:
    return _worst(r.severity for r in reasons)


class Occupancy:
    """Placed sessions indexed by cell, and halls in use per cell."""

    def __init__(self, model: TimetableModel, placements: Iterable[Placed]) -> None:
        self.model = model
        self.placed: dict[int, Placed] = {}
        self.by_cell: dict[Cell, list[int]] = defaultdict(list)
        self.hall_at: dict[tuple[Cell, int], list[int]] = defaultdict(list)
        self.batch_days: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
        for p in placements:
            if p.session_id in model.sessions:
                self._add(p)

    def _add(self, p: Placed) -> None:
        s = self.model.sessions[p.session_id]
        self.placed[s.id] = p
        self.batch_days[s.batch_id][p.day] += 1
        for c in self.model.cells_of(p.day, p.start, s.duration):
            self.by_cell[c].append(s.id)
            if s.needs_hall and p.hall_id is not None:
                self.hall_at[(c, p.hall_id)].append(s.id)


def time_reasons(
    model: TimetableModel,
    occ: Occupancy,
    s: SessionInfo,
    day: int,
    start: int,
    ignore: frozenset[int] = frozenset(),
) -> list[Reason]:
    """Clashes and warnings for putting `s` at (day, start), ignoring halls."""
    out: list[Reason] = []
    if not model.span_ok(start, s.duration):
        return [Reason("clash", "too_long", msg("o_too_long"))]
    cells = model.cells_of(day, start, s.duration)
    skip = ignore | {s.id}
    teachers = set(s.teacher_ids)
    seen: set[tuple[str, int]] = set()
    for c in cells:
        for o_id in occ.by_cell.get(c, ()):
            if o_id in skip:
                continue
            o = model.sessions[o_id]
            for t in teachers & set(o.teacher_ids):
                if ("t", o_id) not in seen:
                    seen.add(("t", o_id))
                    out.append(
                        Reason(
                            "clash",
                            "teacher_busy",
                            msg("o_teacher_busy", teacher=teacher_name(model, t), other=o.label),
                            (o_id,),
                        )
                    )
            if s.mask & o.mask and ("s", o_id) not in seen:
                seen.add(("s", o_id))
                _, names = cohort_names(model, overlap_units(s.mask, o.mask))
                out.append(
                    Reason(
                        "clash",
                        "students_busy",
                        msg("o_students_busy", cohorts=names, other=o.label),
                        (o_id,),
                    )
                )
    if any(c in model.department_unavailable for c in cells):
        out.append(Reason("clash", "unavailable", msg("o_dept_unavailable")))
    blocked = [
        u
        for u in model.session_units(s)
        if any(c in model.unit_unavailable.get(u, frozenset()) for c in cells)
    ]
    if blocked:
        _, names = cohort_names(model, blocked)
        out.append(Reason("clash", "unavailable", msg("o_class_unavailable", cohorts=names)))
    for t in s.teacher_ids:
        info = model.teachers.get(t)
        if info is None:
            continue
        if any(c in info.unavailable for c in cells):
            out.append(
                Reason("clash", "unavailable", msg("o_teacher_unavailable", teacher=info.name))
            )
        elif any(c in info.avoid for c in cells):
            out.append(Reason("warning", "preference", msg("o_teacher_avoid", teacher=info.name)))
    if s.pin and (s.pin.day, s.pin.start) != (day, start):
        out.append(
            Reason(
                "clash",
                "pin",
                msg("o_pin", fixed=when(model, s.pin.day, s.pin.start, s.duration)),
            )
        )
    end = start + s.duration - 1
    for cid in s.cohort_ids:
        ci = model.cohorts.get(cid)
        if ci is None:
            continue
        if (ci.earliest is not None and start < ci.earliest) or (
            ci.latest is not None and end > ci.latest
        ):
            first = model.period_labels.get(ci.earliest or model.periods[0], "")
            last = model.period_labels.get(ci.latest or model.periods[-1], "")
            # a Must window clashes, except on cells a senior teacher's wishes free (a warning)
            hard = model.window_hard(ci, s, day, start)
            out.append(
                Reason(
                    "clash" if hard else "warning",
                    "window",
                    msg(
                        "o_window_must" if hard else "o_window",
                        cohorts=ci.name,
                        first=first,
                        last=last,
                    ),
                )
            )
    same_day = occ.batch_days.get(s.batch_id, {}).get(day, 0)
    current = occ.placed.get(s.id)
    if current is not None and current.day == day:
        same_day -= 1
    for o_id in ignore:
        o = occ.placed.get(o_id)
        if o and model.sessions[o_id].batch_id == s.batch_id and o.day == day:
            same_day -= 1
    if same_day > 0:
        out.append(Reason("warning", "spread", msg("o_spread")))
    if model.crosses_soft(start, s.duration):
        out.append(Reason("warning", "period_pair", msg("o_period_pair")))
    avoid = model.session_avoid(s)
    rules = {avoid[c][1] for c in cells if c in avoid}
    for rid in sorted(rules):
        out.append(Reason("warning", "rule", msg("o_rule", rule=model.rule_labels.get(rid, ""))))
    for g in model.sync_groups:
        for ids in g.tuples:
            if s.id not in ids:
                continue
            others = [
                occ.placed[x] for x in ids if x != s.id and x in occ.placed and x not in ignore
            ]
            if any((o.day, o.start) != (day, start) for o in others):
                out.append(Reason("clash" if g.must else "warning", "sync", msg("o_sync")))
    return out


def hall_reasons(
    model: TimetableModel,
    occ: Occupancy,
    s: SessionInfo,
    day: int,
    start: int,
    hall_id: int,
    ignore: frozenset[int] = frozenset(),
) -> list[Reason]:
    hall = model.halls[hall_id]
    out: list[Reason] = []
    skip = ignore | {s.id}
    cells = model.cells_of(day, start, s.duration)
    for c in cells:
        for o_id in occ.hall_at.get((c, hall_id), ()):
            if o_id not in skip:
                out.append(
                    Reason(
                        "clash",
                        "hall_busy",
                        msg("o_hall_busy", hall=hall.name, other=model.sessions[o_id].label),
                        (o_id,),
                    )
                )
                break
    if hall.capacity < s.headcount * (1 - model.capacity_tolerance):
        out.append(
            Reason("clash", "capacity", msg("o_capacity", seats=hall.capacity, n=s.headcount))
        )
    elif hall.capacity < s.headcount:
        out.append(
            Reason("warning", "hall_over", msg("o_hall_over", seats=hall.capacity, n=s.headcount))
        )
    missing = s.required_features - hall.features
    if missing:
        out.append(
            Reason(
                "clash",
                "features",
                msg(
                    "o_features",
                    features=", ".join(sorted(f.replace("_", " ") for f in missing)),
                ),
            )
        )
    if any(c in hall.unavailable for c in cells):
        out.append(Reason("clash", "unavailable", msg("o_hall_unavailable", hall=hall.name)))
    if hall.reserved and not model.hall_allowed(s, hall):
        # (a hall kept only by a 1-year class's list stays a soft rule in the validator: no
        # reason here, as before)
        key = "o_reserved_hall"
        if s.extra_tutorial and s.kind == "tutorial" and s.auto_group:
            key = "o_reserved_teacher" if s.teacher_ids else "o_reserved_no_teacher"
        out.append(Reason("clash", "reserved_hall", msg(key, hall=hall.name)))
    fixed = s.hall_lock if s.hall_lock is not None else (s.pin.hall_id if s.pin else None)
    if fixed is not None and fixed != hall_id:
        out.append(Reason("clash", "hall_lock", msg("o_hall_lock", fixed=hall_name(model, fixed))))
    elif fixed is None:
        preferred = preferred_halls(model, s)
        if preferred and hall_id not in preferred:
            out.append(Reason("warning", "preferred_hall", msg("o_not_preferred")))
        elif s.preferred_buildings and hall.building_id not in s.preferred_buildings:
            out.append(Reason("warning", "preferred_hall", msg("o_building")))
    return out


def _pick_hall(model: TimetableModel, s: SessionInfo, halls: list[HallOption]) -> int | None:
    """Best hall: lowest status, then one that fits (a smaller hall, inside the tolerance, only
    after every hall that fits), then the closest capacity to the headcount."""
    if not halls:
        return None
    best = min(
        halls,
        key=lambda h: (
            RANK[h.status],
            model.halls[h.hall_id].capacity < s.headcount,
            abs(model.halls[h.hall_id].capacity - s.headcount),
            h.hall_id,
        ),
    )
    return best.hall_id


def placement_options(
    model: TimetableModel,
    placements: Iterable[Placed] | Occupancy,
    session_id: int,
    with_swaps: bool = True,
) -> Options:
    s = model.sessions[session_id]
    occ = placements if isinstance(placements, Occupancy) else Occupancy(model, placements)
    slots: list[SlotOption] = []
    for day in model.days:
        for start in model.periods:
            reasons = time_reasons(model, occ, s, day, start)
            t_status = _status(reasons)
            slot = SlotOption(day, start, t_status, t_status, reasons)
            if s.needs_hall and not (reasons and reasons[0].kind == "too_long"):
                for h in sorted(model.halls):
                    hr = hall_reasons(model, occ, s, day, start, h)
                    slot.halls.append(HallOption(h, _status(hr), hr))
                slot.best_hall = _pick_hall(model, s, slot.halls)
                best = next((h for h in slot.halls if h.hall_id == slot.best_hall), None)
                slot.status = _worst([t_status, best.status if best else "clash"])
                if (
                    s.hall_optional
                ):  # a cabin needs no hall; the halls stay listed for the inspector
                    slot.best_hall = None
                    slot.status = t_status
            slots.append(slot)
    swaps = _swaps(model, occ, s) if with_swaps else []
    return Options(session_id, slots, swaps)


def _swaps(model: TimetableModel, occ: Occupancy, s: SessionInfo, limit: int = 8) -> list[Swap]:
    """Sessions of the same length that could trade places with `s` with no new clashes."""
    mine = occ.placed.get(s.id)
    if mine is None or s.pin is not None:
        return []
    out: list[Swap] = []
    for o_id, theirs in sorted(occ.placed.items()):
        o = model.sessions[o_id]
        if o_id == s.id or o.duration != s.duration or o.pin is not None or theirs.locked:
            continue
        if (theirs.day, theirs.start) == (mine.day, mine.start):
            continue
        # only worth it if the two share teachers, students or a hall
        related = (
            set(o.teacher_ids) & set(s.teacher_ids)
            or o.mask & s.mask
            or (theirs.hall_id is not None and theirs.hall_id == mine.hall_id)
        )
        if not related:
            continue
        pair = frozenset({s.id, o_id})
        if _clean(model, occ, s, theirs.day, theirs.start, theirs.hall_id, pair) and _clean(
            model, occ, o, mine.day, mine.start, mine.hall_id, pair
        ):
            out.append(Swap(o_id, theirs.day, theirs.start, theirs.hall_id))
            if len(out) >= limit:
                break
    return out


def _clean(
    model: TimetableModel,
    occ: Occupancy,
    s: SessionInfo,
    day: int,
    start: int,
    hall_id: int | None,
    ignore: frozenset[int],
) -> bool:
    if any(r.severity == "clash" for r in time_reasons(model, occ, s, day, start, ignore)):
        return False
    if s.needs_hall and hall_id is not None and hall_id in model.halls:
        return not any(
            r.severity == "clash" for r in hall_reasons(model, occ, s, day, start, hall_id, ignore)
        )
    return True
