"""The validator (spec 10.6): one pure function that checks placements against every rule.

PURE (depends on domain.model and messages only). `validate(model, placements)` returns every
clash (hard rules 9.1, plus "must" limits), warning and note (soft goals 9.3), each with a
stable key, the sessions and entities involved, suggested fixes and a cost. The UI, the
issues API and the solver's final check all use this, so there is one source of truth.

Speed: placements are indexed by cell; student clashes are one AND of unit bitsets per pair of
sessions sharing a cell; per-unit and per-teacher day profiles are built once.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from saarini.domain.model import (
    HIGH,
    MEDIUM,
    Cell,
    SessionInfo,
    TeacherInfo,
    TimetableModel,
    hall_fit_cost,
    priority_cost,
)
from saarini.domain.teacher_runs import break_after, hard_mask, run_lengths, soft_runs_on
from saarini.messages import msg

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
AVOID_COST = (
    5  # spec 9.3: an Avoid cell costs 5, a Neutral cell 1 (if the teacher marked Preferred)
)


@dataclass(frozen=True)
class Placed:
    session_id: int
    day: int
    start: int
    hall_id: int | None = None
    locked: bool = False


@dataclass
class Issue:
    key: str
    severity: str  # clash | warning | info
    type: str
    message: str
    session_ids: tuple[int, ...]
    teacher_ids: tuple[int, ...] = ()
    hall_ids: tuple[int, ...] = ()
    cohort_ids: tuple[int, ...] = ()
    cells: tuple[Cell, ...] = ()
    fixes: tuple[str, ...] = ()
    cost: int = 0


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    placed: int = 0
    unplaced: int = 0
    clashes: int = 0
    warnings: int = 0
    infos: int = 0
    score: int = 0  # total cost; lower is better


# ------------------------------------------------------------------------------ wording helpers
def when(model: TimetableModel, day: int, period: int, duration: int = 1) -> str:
    name = DAY_NAMES[day] if 0 <= day < len(DAY_NAMES) else f"Day {day + 1}"
    first = model.period_labels.get(period, f"P{period}")
    if duration <= 1:
        return f"{name} {first}"
    last = model.period_labels.get(period + duration - 1, f"P{period + duration - 1}")
    return f"{name} {first}-{last}"


def day_name(day: int) -> str:
    return DAY_NAMES[day] if 0 <= day < len(DAY_NAMES) else f"Day {day + 1}"


def _plural(n: int) -> str:
    return "period" if n == 1 else "periods"


def _join(names: Iterable[str]) -> str:
    items = sorted(set(names))
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _soft_severity(weight: int) -> str:
    """Important goals show as warnings; low-importance ones as notes."""
    return "warning" if weight >= MEDIUM else "info"


def teacher_name(model: TimetableModel, t: int) -> str:
    info = model.teachers.get(t)
    return info.name if info else "A teacher"


def hall_name(model: TimetableModel, h: int | None) -> str:
    info = model.halls.get(h) if h is not None else None
    return info.name if info else "an unknown hall"


def cohort_names(model: TimetableModel, units: Iterable[int]) -> tuple[tuple[int, ...], str]:
    ids = sorted({model.unit_cohort[u] for u in units if u < len(model.unit_cohort)})
    return tuple(ids), _join(model.cohort_names.get(c, "A class") for c in ids)


def overlap_units(a: int, b: int) -> list[int]:
    m = a & b
    bits = bin(m)[:1:-1]
    return [i for i, ch in enumerate(bits) if ch == "1"]


def _runs(bits: int, model: TimetableModel) -> int:
    """Longest run of occupied periods; lunch (a hard boundary) breaks a run."""
    best = run = 0
    prev: int | None = None
    for p in model.periods:
        if bits >> p & 1:
            if prev is not None and prev == p - 1 and model.boundary_after.get(prev) != "hard":
                run += 1
            else:
                run = 1
            best = max(best, run)
            prev = p
        else:
            prev = None
            run = 0
    return best


def _gaps(bits: int) -> int:
    """Empty periods between the first and last occupied period of a day."""
    if not bits:
        return 0
    low = (bits & -bits).bit_length() - 1
    high = bits.bit_length() - 1
    return (high - low + 1) - bin(bits).count("1")


def _longest_wait(bits: int) -> int:
    """The longest run of empty periods between two occupied periods of a day."""
    best = run = 0
    started = False
    while bits:
        if bits & 1:
            best = max(best, run)
            run = 0
            started = True
        elif started:
            run += 1
        bits >>= 1
    return best


def _span_bits(start: int, duration: int) -> int:
    return ((1 << duration) - 1) << start


# ------------------------------------------------------------------------------ the validator
class _Collector:
    def __init__(self, model: TimetableModel) -> None:
        self.model = model
        self.issues: dict[str, Issue] = {}
        self.extra_cost = 0  # costs with no issue (e.g. neutral teacher cells)

    def add(self, issue: Issue) -> None:
        old = self.issues.get(issue.key)
        if old is None:
            self.issues[issue.key] = issue
        else:
            old.cost += issue.cost


def validate(model: TimetableModel, placements: Iterable[Placed]) -> Report:
    """Check placements against every rule. Unknown sessions in `placements` are ignored."""
    out = _Collector(model)
    placed: dict[int, Placed] = {}
    for p in placements:
        if p.session_id in model.sessions:
            placed[p.session_id] = p

    # ---- H1: every session placed
    for s in model.sessions.values():
        if s.id not in placed:
            out.add(
                Issue(
                    f"unplaced:{s.id}",
                    "clash",
                    "unplaced",
                    msg("v_unplaced", session=s.label),
                    (s.id,),
                    s.teacher_ids,
                    cohort_ids=s.cohort_ids,
                    fixes=("place", "auto_place"),
                    cost=s.unplaced_per_period * s.duration,
                )
            )

    by_cell: dict[Cell, list[int]] = defaultdict(list)
    for p in placed.values():
        s = model.sessions[p.session_id]
        for c in model.cells_of(p.day, p.start, s.duration):
            by_cell[c].append(s.id)

    # ---- per-session rules
    for p in placed.values():
        _session_checks(model, out, model.sessions[p.session_id], p)

    # ---- H2, H3, H4: pairs sharing a cell
    seen: set[str] = set()
    for cell, ids in by_cell.items():
        if len(ids) < 2:
            continue
        ids.sort()
        for i, a_id in enumerate(ids):
            a = model.sessions[a_id]
            pa = placed[a_id]
            for b_id in ids[i + 1 :]:
                b = model.sessions[b_id]
                pb = placed[b_id]
                _pair_checks(model, out, seen, cell, a, pa, b, pb)

    # ---- group rules
    _batch_checks(model, out, placed)
    _tutorial_teacher_checks(model, out, placed)
    _teacher_checks(model, out, placed)
    _class_checks(model, out, placed)
    _class_goal_checks(model, out, placed)
    _sync_checks(model, out, placed)

    report = Report(issues=sorted(out.issues.values(), key=_order))
    report.placed = len(placed)
    report.unplaced = len(model.sessions) - len(placed)
    for issue in report.issues:
        if issue.severity == "clash":
            report.clashes += 1
        elif issue.severity == "warning":
            report.warnings += 1
        else:
            report.infos += 1
    report.score = sum(i.cost for i in report.issues) + out.extra_cost
    return report


SEVERITY_ORDER = {"clash": 0, "warning": 1, "info": 2}


def _order(i: Issue) -> tuple[int, str, str]:
    return (SEVERITY_ORDER.get(i.severity, 3), i.type, i.key)


def _session_checks(model: TimetableModel, out: _Collector, s: SessionInfo, p: Placed) -> None:
    w = model.weights
    at = when(model, p.day, p.start, s.duration)
    cells = model.cells_of(p.day, p.start, s.duration)
    if s.max_group_size and s.headcount > s.max_group_size:
        out.add(
            Issue(
                f"group-size:{s.id}",
                "clash",
                "group_size",
                msg("v_group_size", session=s.label, n=s.headcount, max=s.max_group_size),
                (s.id,),
                cohort_ids=s.cohort_ids,
                fixes=("edit_offering",),
            )
        )
    if p.day not in model.days:
        out.add(
            Issue(
                f"bad-time:{s.id}",
                "clash",
                "bad_time",
                msg("v_bad_day", session=s.label, day=day_name(p.day)),
                (s.id,),
                fixes=("move",),
            )
        )
    elif not model.span_ok(p.start, s.duration):
        out.add(
            Issue(
                f"bad-time:{s.id}",
                "clash",
                "bad_time",
                msg("v_bad_span", session=s.label, when=at),
                (s.id,),
                cells=tuple(cells),
                fixes=("move",),
            )
        )
    elif model.crosses_soft(p.start, s.duration):
        out.add(
            Issue(
                f"period-pair:{s.id}",
                _soft_severity(w["period_pairs"]),
                "period_pair",
                msg("v_period_pair", session=s.label, when=at),
                (s.id,),
                cells=tuple(cells),
                fixes=("move",),
                cost=w["period_pairs"],
            )
        )

    # pins and hall locks (H9)
    if s.pin and (s.pin.day, s.pin.start) != (p.day, p.start):
        out.add(
            Issue(
                f"pin:{s.id}",
                "clash",
                "pin",
                msg(
                    "v_pin",
                    session=s.label,
                    fixed=when(model, s.pin.day, s.pin.start, s.duration),
                    when=at,
                ),
                (s.id,),
                fixes=("move_to_pin",),
            )
        )
    fixed_hall = s.hall_lock if s.hall_lock is not None else (s.pin.hall_id if s.pin else None)
    if (
        s.needs_hall
        and fixed_hall is not None
        and p.hall_id is not None
        and p.hall_id != fixed_hall
    ):
        out.add(
            Issue(
                f"hall-lock:{s.id}",
                "clash",
                "hall_lock",
                msg(
                    "v_hall_lock",
                    session=s.label,
                    fixed=hall_name(model, fixed_hall),
                    hall=hall_name(model, p.hall_id),
                ),
                (s.id,),
                hall_ids=(p.hall_id, fixed_hall),
                fixes=("change_hall",),
            )
        )

    # unavailable cells (H8)
    if any(c in model.department_unavailable for c in cells):
        out.add(
            Issue(
                f"dept-unavailable:{s.id}",
                "clash",
                "unavailable",
                msg("v_dept_unavailable", session=s.label, when=at),
                (s.id,),
                cells=tuple(c for c in cells if c in model.department_unavailable),
                fixes=("move",),
            )
        )
    blocked_units = [
        u
        for u in model.session_units(s)
        if any(c in model.unit_unavailable.get(u, frozenset()) for c in cells)
    ]
    if blocked_units:
        cids, names = cohort_names(model, blocked_units)
        out.add(
            Issue(
                f"class-unavailable:{s.id}",
                "clash",
                "unavailable",
                msg("v_class_unavailable", cohorts=names, session=s.label, when=at),
                (s.id,),
                cohort_ids=cids,
                fixes=("move",),
            )
        )
    for t in s.teacher_ids:
        info = model.teachers.get(t)
        if info is None:
            continue
        bad = [c for c in cells if c in info.unavailable]
        if bad:
            wish = info.important and all(c in info.hard for c in bad)
            out.add(
                Issue(
                    f"teacher-unavailable:{s.id}:{t}",
                    "clash",
                    "unavailable",
                    msg(
                        "v_teacher_important" if wish else "v_teacher_unavailable",
                        teacher=info.name,
                        when=at,
                        session=s.label,
                    ),
                    (s.id,),
                    (t,),
                    cells=tuple(bad),
                    fixes=("move",),
                )
            )
        weight = w["teacher_preferences"]
        unit = priority_cost(info.priority, weight, model.rank_teachers)
        avoided = [c for c in cells if c in info.avoid]
        if avoided:
            out.add(
                Issue(
                    f"teacher-avoid:{s.id}:{t}",
                    _soft_severity(weight),
                    "preference",
                    msg("v_teacher_avoid", teacher=info.name, when=at, session=s.label),
                    (s.id,),
                    (t,),
                    cells=tuple(avoided),
                    fixes=("move",),
                    cost=AVOID_COST * len(avoided) * unit,
                )
            )
        if info.preferred:
            neutral = sum(1 for c in cells if c not in info.preferred and c not in info.avoid)
            out.extra_cost += neutral * unit

    # rule cells (Prefer rules; Must rules are already unavailable cells)
    avoid = model.session_avoid(s)
    if avoid:
        by_rule: dict[int, tuple[int, int]] = {}
        for c in cells:
            hit = avoid.get(c)
            if hit:
                wgt, rid = hit
                n, best = by_rule.get(rid, (0, 0))
                by_rule[rid] = (n + 1, max(best, wgt))
        for rid, (n, wgt) in by_rule.items():
            out.add(
                Issue(
                    f"rule:{s.id}:{rid}",
                    _soft_severity(wgt),
                    "rule",
                    msg("v_rule", session=s.label, when=at, rule=model.rule_labels.get(rid, "")),
                    (s.id,),
                    cohort_ids=s.cohort_ids,
                    fixes=("move",),
                    cost=wgt * n,
                )
            )

    # class time windows
    for cid in s.cohort_ids:
        ci = model.cohorts.get(cid)
        if ci is None or (ci.earliest is None and ci.latest is None):
            continue
        end = p.start + s.duration - 1
        outside = 0
        if ci.earliest is not None and p.start < ci.earliest:
            outside += min(s.duration, ci.earliest - p.start)
        if ci.latest is not None and end > ci.latest:
            outside += min(s.duration, end - ci.latest)
        if not outside:
            continue
        first = model.period_labels.get(ci.earliest or model.periods[0], "")
        last = model.period_labels.get(ci.latest or model.periods[-1], "")
        weight = w["class_window"]
        # a Must window is a clash, except on cells a senior teacher's own wishes free
        # (`window_exempt`): there it is a soft window, a warning at the class-window cost
        hard = model.window_hard(ci, s, p.day, p.start)
        out.add(
            Issue(
                f"window:{s.id}:{cid}",
                "clash" if hard else _soft_severity(weight),
                "window",
                msg(
                    "v_window_must" if hard else "v_window",
                    cohorts=ci.name,
                    first=first,
                    last=last,
                    session=s.label,
                    when=at,
                ),
                (s.id,),
                cohort_ids=(cid,),
                fixes=("move",),
                cost=0 if hard else weight * outside,
            )
        )

    # halls (H4 single-session parts, H6, H7)
    if not s.needs_hall:
        return
    if p.hall_id is None and s.hall_optional:
        # A faculty cabin is not a room: nothing to check except the grey size.
        if s.headcount > model.cabin_usual:
            out.add(
                Issue(
                    f"cabin-grey:{s.id}",
                    "info",
                    "cabin",
                    msg("v_cabin_grey", session=s.label, n=s.headcount),
                    (s.id,),
                    fixes=("change_hall",),
                )
            )
        return
    if p.hall_id is None or p.hall_id not in model.halls:
        out.add(
            Issue(
                f"no-hall:{s.id}",
                "warning",
                "no_hall",
                msg("v_no_hall", session=s.label),
                (s.id,),
                fixes=("change_hall",),
                cost=MEDIUM,
            )
        )
        return
    hall = model.halls[p.hall_id]
    need = s.headcount * (1 - model.capacity_tolerance)
    if hall.capacity < need:
        out.add(
            Issue(
                f"capacity:{s.id}",
                "clash",
                "capacity",
                msg(
                    "v_capacity",
                    session=s.label,
                    n=s.headcount,
                    hall=hall.name,
                    seats=hall.capacity,
                ),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
            )
        )
    elif hall.capacity < s.headcount:
        # inside the tolerance: allowed, but visible and a little costly (soft)
        out.add(
            Issue(
                f"hall-over:{s.id}",
                _soft_severity(w["hall_fit"]),
                "hall_over",
                msg(
                    "v_hall_over",
                    session=s.label,
                    n=s.headcount,
                    hall=hall.name,
                    seats=hall.capacity,
                ),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
                cost=hall_fit_cost(w["hall_fit"], s.headcount, hall.capacity),
            )
        )
    elif (
        s.headcount
        and hall.capacity > 2 * s.headcount
        and not (s.auto_group and hall.id in s.preferred_halls)
    ):
        out.add(
            Issue(
                f"hall-fit:{s.id}",
                _soft_severity(w["hall_fit"]),
                "hall_fit",
                msg(
                    "v_hall_fit",
                    session=s.label,
                    n=s.headcount,
                    hall=hall.name,
                    seats=hall.capacity,
                ),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
                cost=w["hall_fit"],
            )
        )
    missing = s.required_features - hall.features
    if missing:
        out.add(
            Issue(
                f"features:{s.id}",
                "clash",
                "features",
                msg(
                    "v_features",
                    session=s.label,
                    features=_join(f.replace("_", " ") for f in missing),
                    hall=hall.name,
                ),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
            )
        )
    bad = [c for c in cells if c in hall.unavailable]
    if bad:
        out.add(
            Issue(
                f"hall-unavailable:{s.id}",
                "clash",
                "unavailable",
                msg("v_hall_unavailable", hall=hall.name, when=at, session=s.label),
                (s.id,),
                hall_ids=(hall.id,),
                cells=tuple(bad),
                fixes=("change_hall", "move"),
            )
        )
    if hall.tutorial_only and not (s.kind == "tutorial" and s.auto_group):
        # Lectures, practicals and every other class do not belong in a hall kept for tutorials.
        # A hall that is only kept by a 1-year class's list stays a soft, high-cost issue (the old
        # annexe rule); a hall ticked "reserved" on the hall itself is a clash.
        out.add(
            Issue(
                f"reserved-hall:{s.id}",
                "clash" if hall.reserved else _soft_severity(HIGH),
                "reserved_hall",
                msg("v_reserved_hall", hall=hall.name, session=s.label),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
                cost=0 if hall.reserved else HIGH,
            )
        )
    elif hall.reserved and not s.extra_tutorial:
        # A hall reserved on the hall itself: only tutorials of the 1-year class
        out.add(
            Issue(
                f"reserved-hall:{s.id}",
                "clash",
                "reserved_hall",
                msg("v_reserved_class", hall=hall.name, session=s.label),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
            )
        )
    if hall.reserved:
        if not s.teacher_ids and s.kind == "tutorial" and s.auto_group and s.extra_tutorial:
            # "TBA" must not slip into the reserved hall: only ticked teachers teach there
            out.add(
                Issue(
                    f"reserved-teacher:{s.id}:none",
                    "clash",
                    "reserved_teacher",
                    msg("v_reserved_no_teacher", hall=hall.name, session=s.label),
                    (s.id,),
                    hall_ids=(hall.id,),
                    fixes=("change_hall",),
                )
            )
        for t in s.teacher_ids:
            info = model.teachers.get(t)
            if info is not None and not info.reserved_ok:
                out.add(
                    Issue(
                        f"reserved-teacher:{s.id}:{t}",
                        "clash",
                        "reserved_teacher",
                        msg(
                            "v_reserved_teacher",
                            teacher=info.name,
                            hall=hall.name,
                            session=s.label,
                        ),
                        (s.id,),
                        hall_ids=(hall.id,),
                        fixes=("change_hall",),
                    )
                )
    kept = [c for c in cells if c in hall.keep_free]
    if kept:
        weight = w["activity_halls"]
        out.add(
            Issue(
                f"activity-hall:{s.id}",
                _soft_severity(weight),
                "activity_hall",
                msg("v_activity_hall", hall=hall.name, when=at, session=s.label),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall", "move"),
                cost=weight * s.duration,
            )
        )
    preferred = preferred_halls(model, s)
    if preferred and fixed_hall is None and hall.id not in preferred:
        weight = s.hall_pref_weight or w["preferred_halls"]
        out.add(
            Issue(
                f"preferred-hall:{s.id}",
                _soft_severity(weight),
                "preferred_hall",
                msg("v_preferred_hall", session=s.label, hall=hall.name),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
                cost=weight,
            )
        )
    if (
        s.preferred_buildings
        and fixed_hall is None
        and hall.building_id not in s.preferred_buildings
    ):
        weight = s.hall_pref_weight or w["preferred_halls"]
        out.add(
            Issue(
                f"building:{s.id}",
                _soft_severity(weight),
                "preferred_hall",
                msg("v_building", session=s.label, hall=hall.name),
                (s.id,),
                hall_ids=(hall.id,),
                fixes=("change_hall",),
                cost=weight,
            )
        )


def preferred_halls(model: TimetableModel, s: SessionInfo) -> set[int]:
    if s.preferred_halls:
        return set(s.preferred_halls)
    out: set[int] = set()
    for cid in s.cohort_ids:
        ci = model.cohorts.get(cid)
        if ci:
            out.update(ci.home_halls)
    return out


def _pair_checks(
    model: TimetableModel,
    out: _Collector,
    seen: set[str],
    cell: Cell,
    a: SessionInfo,
    pa: Placed,
    b: SessionInfo,
    pb: Placed,
) -> None:
    at = when(model, *cell)
    la, lb = a.label, b.label
    if la == lb:  # two sessions of one batch: say which
        la, lb = f"{la} (session {a.index + 1})", f"{lb} (session {b.index + 1})"
    for t in set(a.teacher_ids) & set(b.teacher_ids):
        key = f"teacher:{t}:{a.id}:{b.id}"
        if key not in seen:
            seen.add(key)
            out.add(
                Issue(
                    key,
                    "clash",
                    "teacher",
                    msg(
                        "v_teacher",
                        teacher=teacher_name(model, t),
                        a=la,
                        b=lb,
                        when=at,
                    ),
                    (a.id, b.id),
                    (t,),
                    cells=(cell,),
                    fixes=("move", "swap"),
                )
            )
    if a.mask & b.mask:
        key = f"students:{a.id}:{b.id}"
        if key not in seen:
            seen.add(key)
            units = overlap_units(a.mask, b.mask)
            cids, names = cohort_names(model, units)
            # a stand-in copies its unit's size, so count real units whenever the two share any
            counted = [u for u in units if not model.is_echo(u)] or units
            n = round(sum(model.unit_sizes[u] for u in counted if u < len(model.unit_sizes)))
            out.add(
                Issue(
                    key,
                    "clash",
                    "students",
                    msg("v_students", cohorts=names, a=la, b=lb, when=at, n=max(n, 1)),
                    (a.id, b.id),
                    cohort_ids=cids,
                    cells=(cell,),
                    fixes=("move", "swap"),
                )
            )
    if (
        a.needs_hall
        and b.needs_hall
        and pa.hall_id is not None
        and pa.hall_id == pb.hall_id
        and pa.hall_id in model.halls
    ):
        key = f"hall:{pa.hall_id}:{a.id}:{b.id}"
        if key not in seen:
            seen.add(key)
            out.add(
                Issue(
                    key,
                    "clash",
                    "hall",
                    msg(
                        "v_hall",
                        hall=hall_name(model, pa.hall_id),
                        a=la,
                        b=lb,
                        when=at,
                    ),
                    (a.id, b.id),
                    hall_ids=(pa.hall_id,),
                    cells=(cell,),
                    fixes=("change_hall", "move"),
                )
            )


def _batch_checks(model: TimetableModel, out: _Collector, placed: dict[int, Placed]) -> None:
    w = model.weights
    by_batch: dict[int, list[SessionInfo]] = defaultdict(list)
    chains: dict[tuple[int, str, int], list[SessionInfo]] = defaultdict(list)
    for sid in placed:
        s = model.sessions[sid]
        by_batch[s.batch_id].append(s)
        if s.chain:
            chains[(s.component_id, s.chain_group, s.index)].append(s)

    for batch_id, ss in by_batch.items():
        name = _batch_label(ss[0])
        per_day: dict[int, list[int]] = defaultdict(list)
        for s in ss:
            per_day[placed[s.id].day].append(s.id)
        for day, ids in per_day.items():
            if len(ids) > 1:
                weight = w["spread"]
                out.add(
                    Issue(
                        f"spread:{batch_id}:{day}",
                        _soft_severity(weight),
                        "spread",
                        msg("v_spread", batch=name, n=len(ids), day=day_name(day)),
                        tuple(sorted(ids)),
                        fixes=("move",),
                        cost=weight * (len(ids) - 1),
                    )
                )
        halls = {
            placed[s.id].hall_id for s in ss if s.needs_hall and placed[s.id].hall_id is not None
        }
        if len(halls) > 1:
            weight = w["same_hall"]
            out.add(
                Issue(
                    f"same-hall:{batch_id}",
                    _soft_severity(weight),
                    "same_hall",
                    msg("v_same_hall", batch=name, n=len(halls)),
                    tuple(sorted(s.id for s in ss)),
                    hall_ids=tuple(sorted(h for h in halls if h is not None)),
                    fixes=("change_hall",),
                    cost=weight * (len(halls) - 1),
                )
            )

    for (component_id, chain_group, index), ss in chains.items():
        if len({s.batch_id for s in ss}) < 2:
            continue
        ps = sorted((placed[s.id] for s in ss), key=lambda p: (p.day, p.start))
        weight = w["chains"]
        label = ss[0].label.rsplit(" ", 1)[0] if " " in ss[0].label else ss[0].label
        days = {p.day for p in ps}
        if len(days) > 1:
            message = msg("v_chain_split", label=label)
        else:
            ok = len({p.hall_id for p in ps}) == 1
            for prev, nxt in itertools.pairwise(ps):
                if nxt.start != prev.start + model.sessions[prev.session_id].duration:
                    ok = False
            if ok:
                continue
            message = msg("v_chain", label=label, day=day_name(ps[0].day))
        out.add(
            Issue(
                f"chain:{component_id}:{index}"
                if not chain_group
                else f"chain:{component_id}:{chain_group}:{index}",
                _soft_severity(weight),
                "chain",
                message,
                tuple(sorted(s.id for s in ss)),
                fixes=("move",),
                cost=weight,
            )
        )


def _tutorial_teacher_checks(
    model: TimetableModel, out: _Collector, placed: dict[int, Placed]
) -> None:
    """S1: an automatic tutorial's teacher should differ from the lecture teacher of the same
    students. Only a note, since it is allowed when there is no other way."""
    lectures: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        if s.kind == "lecture" and s.teacher_ids:
            lectures[s.course_id].append(s)
    for sid in placed:
        s = model.sessions[sid]
        if not (s.auto_group and s.kind == "tutorial" and s.teacher_ids):
            continue
        mine = set(s.teacher_ids)
        if any(mine & set(lec.teacher_ids) and lec.mask & s.mask for lec in lectures[s.course_id]):
            out.add(
                Issue(
                    f"tutorial-teacher:{s.id}",
                    "info",
                    "tutorial_teacher",
                    msg("v_tutorial_teacher", session=s.label),
                    (s.id,),
                    tuple(s.teacher_ids),
                    fixes=("edit_offering",),
                )
            )


def _batch_label(s: SessionInfo) -> str:
    return s.label


def _teacher_limit(
    model: TimetableModel,
    out: _Collector,
    key: str,
    kind: str,
    t: int,
    ids: tuple[int, ...],
    n: int,
    mx: int | None,
    must: bool,
    day: int | None = None,
) -> None:
    if mx is None or n <= mx:
        return
    weight = model.weights["teacher_limits"]
    out.add(
        Issue(
            key,
            "clash" if must else _soft_severity(weight),
            "teacher_limit",
            msg(
                f"v_teacher_{kind}" + ("_must" if must else ""),
                teacher=teacher_name(model, t),
                n=n,
                max=mx,
                day=day_name(day) if day is not None else "",
            ),
            ids,
            (t,),
            fixes=("move", "edit_teacher"),
            cost=0 if must else weight * (n - mx),
        )
    )


def _teacher_checks(model: TimetableModel, out: _Collector, placed: dict[int, Placed]) -> None:
    w = model.weights
    days_bits: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    per_day_load: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    order: dict[int, dict[int, list[Placed]]] = defaultdict(lambda: defaultdict(list))
    for p in placed.values():
        s = model.sessions[p.session_id]
        for t in s.teacher_ids:
            days_bits[t][p.day] |= _span_bits(p.start, s.duration)
            per_day_load[t][p.day] += s.duration
            order[t][p.day].append(p)

    for t, by_day in days_bits.items():
        info = model.teachers.get(t)
        if info is None:
            continue
        week_ids = _ids(p for ps in order[t].values() for p in ps)
        week = sum(per_day_load[t].values())
        _teacher_limit(
            model,
            out,
            f"teacher-week:{t}",
            "week",
            t,
            week_ids,
            week,
            info.max_week,
            info.max_week_must,
        )
        _teacher_limit(
            model,
            out,
            f"teacher-days:{t}",
            "days",
            t,
            week_ids,
            len(by_day),
            info.max_days,
            info.max_days_must,
        )
        for day, bits in by_day.items():
            day_ids = _ids(order[t][day])
            _teacher_limit(
                model,
                out,
                f"teacher-day:{t}:{day}",
                "day",
                t,
                day_ids,
                per_day_load[t][day],
                info.max_day,
                info.max_day_must,
                day,
            )
            _teacher_limit(
                model,
                out,
                f"teacher-run:{t}:{day}",
                "run",
                t,
                day_ids,
                _runs(bits, model),
                info.max_consecutive,
                info.max_consecutive_must,
                day,
            )
            _teacher_run_rules(model, out, t, info, day, bits, per_day_load[t][day], day_ids)
            gap = _gaps(bits)
            if gap:
                weight = w["teacher_gaps"]
                out.add(
                    Issue(
                        f"teacher-gap:{t}:{day}",
                        _soft_severity(weight),
                        "gap",
                        msg(
                            "v_teacher_gap",
                            teacher=info.name,
                            n=gap,
                            periods=_plural(gap),
                            day=day_name(day),
                        ),
                        day_ids,
                        (t,),
                        fixes=("move",),
                        cost=weight * gap,
                    )
                )
            tlimit = model.max_teacher_gap
            if tlimit:
                wait = _longest_wait(bits)
                if wait > tlimit:
                    weight = w["teacher_waits"]
                    out.add(
                        Issue(
                            f"teacher-wait:{t}:{day}",
                            _soft_severity(weight),
                            "gap",
                            msg(
                                "v_teacher_wait",
                                teacher=info.name,
                                n=wait,
                                periods=_plural(wait),
                                day=day_name(day),
                                max=tlimit,
                            ),
                            day_ids,
                            (t,),
                            fixes=("move",),
                            cost=weight * (wait - tlimit),
                        )
                    )
            _building_changes(
                model, out, order[t][day], day, f"teacher-building:{t}:{day}", info.name, (t,), ()
            )


def _teacher_run_rules(
    model: TimetableModel,
    out: _Collector,
    t: int,
    info: TeacherInfo,
    day: int,
    bits: int,
    load: int,
    ids: tuple[int, ...],
) -> None:
    """The department's rules on a teacher's day (`domain/teacher_runs.py`, all off at 0): a run of
    periods above `teacher_run_max` is a clash; above `teacher_break_after` is a warning that costs
    `teacher_runs` per extra period; more than `teacher_day_soft` periods in the day costs
    `teacher_limits` per extra one, unless the teacher has a limit of their own (that one governs).
    Lunch ends a run."""
    mx = model.teacher_run_max
    ba = break_after(model)
    if mx or ba:
        runs = run_lengths(bits, hard_mask(model, False))
        longest = max(runs, default=0)
        if mx and longest > mx:
            out.add(
                Issue(
                    f"teacher-runmax:{t}:{day}",
                    "clash",
                    "teacher_limit",
                    msg(
                        "v_teacher_run_hard",
                        teacher=info.name,
                        n=longest,
                        day=day_name(day),
                        max=mx,
                    ),
                    ids,
                    (t,),
                    fixes=("move",),
                )
            )
        if soft_runs_on(model):
            over = sum(r - ba for r in runs if r > ba)
            if over:
                weight = model.weights["teacher_runs"]
                out.add(
                    Issue(
                        f"teacher-break:{t}:{day}",
                        _soft_severity(weight),
                        "teacher_run",
                        msg(
                            "v_teacher_break",
                            teacher=info.name,
                            n=longest,
                            day=day_name(day),
                            max=ba,
                        ),
                        ids,
                        (t,),
                        fixes=("move",),
                        cost=weight * over,
                    )
                )
    cap = model.teacher_day_soft
    if cap and info.max_day is None and load > cap:
        weight = model.weights["teacher_limits"]
        out.add(
            Issue(
                f"teacher-daysoft:{t}:{day}",
                _soft_severity(weight),
                "teacher_limit",
                msg("v_teacher_day_soft", teacher=info.name, n=load, day=day_name(day), max=cap),
                ids,
                (t,),
                fixes=("move",),
                cost=weight * (load - cap),
            )
        )


def _ids(ps: Iterable[Placed]) -> tuple[int, ...]:
    return tuple(sorted(p.session_id for p in ps))


def _building_changes(
    model: TimetableModel,
    out: _Collector,
    ps: list[Placed],
    day: int,
    key_prefix: str,
    who: str,
    teacher_ids: tuple[int, ...],
    cohort_ids: tuple[int, ...],
    cohort_text: str | None = None,
) -> None:
    weight = model.weights["building_changes"]
    seq = sorted(ps, key=lambda p: p.start)
    for prev, nxt in itertools.pairwise(seq):
        prev_s = model.sessions[prev.session_id]
        end = prev.start + prev_s.duration - 1
        if nxt.start != end + 1 or model.boundary_after.get(end) == "hard":
            continue
        hp = model.halls.get(prev.hall_id) if prev.hall_id is not None else None
        hn = model.halls.get(nxt.hall_id) if nxt.hall_id is not None else None
        if not hp or not hn or hp.building_id is None or hn.building_id is None:
            continue
        if hp.building_id == hn.building_id:
            continue
        key = f"{key_prefix}:{end}"
        if key in out.issues:
            continue
        nxt_s = model.sessions[nxt.session_id]
        text = (
            msg(
                "v_class_building",
                cohorts=cohort_text,
                from_b=hp.name,
                to_b=hn.name,
                a=prev_s.label,
                b=nxt_s.label,
                day=day_name(day),
            )
            if cohort_text is not None
            else msg(
                "v_teacher_building",
                teacher=who,
                from_b=hp.name,
                to_b=hn.name,
                a=prev_s.label,
                b=nxt_s.label,
                day=day_name(day),
            )
        )
        out.add(
            Issue(
                key,
                _soft_severity(weight),
                "building",
                text,
                (prev.session_id, nxt.session_id),
                teacher_ids,
                (hp.id, hn.id),
                cohort_ids,
                fixes=("change_hall", "move"),
                cost=weight,
            )
        )


def _class_checks(model: TimetableModel, out: _Collector, placed: dict[int, Placed]) -> None:
    """Per student unit day profiles, reported once per class and day (the worst unit)."""
    w = model.weights
    unit_day: dict[tuple[int, int], int] = defaultdict(int)
    unit_load: dict[tuple[int, int], int] = defaultdict(int)
    unit_list: dict[tuple[int, int], list[Placed]] = defaultdict(list)
    for p in placed.values():
        s = model.sessions[p.session_id]
        bits = _span_bits(p.start, s.duration)
        for u in model.session_units(s):
            if model.is_echo(u):  # undecided electives are not in any student's day
                continue
            unit_day[(u, p.day)] |= bits
            unit_load[(u, p.day)] += s.duration
            unit_list[(u, p.day)].append(p)

    # worst value per (cohort, day), and an example unit's sessions
    worst_gap: dict[tuple[int, int], tuple[int, int]] = {}
    worst_load: dict[tuple[int, int], tuple[int, int]] = {}
    worst_run: dict[tuple[int, int], tuple[int, int]] = {}
    worst_wait: dict[tuple[int, int], tuple[int, int]] = {}
    limit = model.max_student_gap
    for (u, day), bits in unit_day.items():
        cid = model.unit_cohort[u] if u < len(model.unit_cohort) else -1
        k = (cid, day)
        if limit:
            wait = _longest_wait(bits)
            if wait > limit and wait > worst_wait.get(k, (0, -1))[0]:
                worst_wait[k] = (wait, u)
        gap = _gaps(bits)
        if gap and gap > worst_gap.get(k, (0, -1))[0]:
            worst_gap[k] = (gap, u)
        ci = model.cohorts.get(cid)
        if ci and ci.max_day is not None:
            n = unit_load[(u, day)]
            if n > ci.max_day and n > worst_load.get(k, (0, -1))[0]:
                worst_load[k] = (n, u)
        if ci and ci.max_consecutive is not None:
            n = _runs(bits, model)
            if n > ci.max_consecutive and n > worst_run.get(k, (0, -1))[0]:
                worst_run[k] = (n, u)

    for (cid, day), (gap, u) in worst_gap.items():
        weight = w["student_gaps"]
        name = model.cohort_names.get(cid, "A class")
        out.add(
            Issue(
                f"class-gap:{cid}:{day}",
                _soft_severity(weight),
                "gap",
                msg("v_class_gap", cohorts=name, n=gap, periods=_plural(gap), day=day_name(day)),
                _ids(unit_list[(u, day)]),
                cohort_ids=(cid,),
                fixes=("move",),
                cost=weight * gap,
            )
        )
    for (cid, day), (wait, u) in worst_wait.items():
        weight = w["student_waits"]
        name = model.cohort_names.get(cid, "A class")
        out.add(
            Issue(
                f"class-wait:{cid}:{day}",
                _soft_severity(weight),
                "gap",
                msg(
                    "v_class_wait",
                    cohorts=name,
                    n=wait,
                    periods=_plural(wait),
                    day=day_name(day),
                    max=limit,
                ),
                _ids(unit_list[(u, day)]),
                cohort_ids=(cid,),
                fixes=("move",),
                cost=weight * (wait - limit),
            )
        )
    for kind, worst in (("day", worst_load), ("run", worst_run)):
        for (cid, day), (n, u) in worst.items():
            ci = model.cohorts[cid]
            mx = ci.max_day if kind == "day" else ci.max_consecutive
            must = ci.max_day_must if kind == "day" else ci.max_consecutive_must
            weight = w["class_limits"]
            out.add(
                Issue(
                    f"class-{kind}:{cid}:{day}",
                    "clash" if must else _soft_severity(weight),
                    "class_limit",
                    msg(
                        f"v_class_{kind}" + ("_must" if must else ""),
                        cohorts=ci.name,
                        n=n,
                        max=mx,
                        day=day_name(day),
                    ),
                    _ids(unit_list[(u, day)]),
                    cohort_ids=(cid,),
                    fixes=("move",),
                    cost=0 if must else weight * (n - (mx or 0)),
                )
            )
    # building changes: check every unit, report once per class, day and boundary
    for (u, day), ps in unit_list.items():
        if len(ps) < 2:
            continue
        cid = model.unit_cohort[u] if u < len(model.unit_cohort) else -1
        name = model.cohort_names.get(cid, "A class")
        _building_changes(
            model, out, ps, day, f"class-building:{cid}:{day}", name, (), (cid,), cohort_text=name
        )


def _class_goal_checks(model: TimetableModel, out: _Collector, placed: dict[int, Placed]) -> None:
    """The opt-in class rules `one_hall` and `balance_days` (soft). A class with neither is
    skipped at once, so other classes cost nothing and see nothing."""
    goals = {
        cid: ci for cid, ci in model.cohorts.items() if ci.one_hall_weight or ci.balance_weight
    }
    if not goals:
        return
    # one hall: the halls used by the sessions of that class alone
    for cid, ci in goals.items():
        if not ci.one_hall_weight:
            continue
        own = [
            s
            for s in model.sessions.values()
            if s.cohort_ids == (cid,) and s.needs_hall and s.id in placed
        ]
        halls = {placed[s.id].hall_id for s in own if placed[s.id].hall_id is not None}
        if len(halls) > 1:
            out.add(
                Issue(
                    f"one-hall:{cid}",
                    _soft_severity(ci.one_hall_weight),
                    "one_hall",
                    msg("v_one_hall", cohorts=ci.name, n=len(halls)),
                    tuple(sorted(s.id for s in own)),
                    hall_ids=tuple(sorted(h for h in halls if h is not None)),
                    cohort_ids=(cid,),
                    fixes=("change_hall",),
                    cost=ci.one_hall_weight * (len(halls) - 1),
                )
            )
    # balanced days: per student unit, the floor is at most 70 % of an even spread of its week
    units: dict[int, list[SessionInfo]] = defaultdict(list)
    for s in model.sessions.values():
        for u in model.session_units(s):
            if model.is_echo(u):
                continue
            cid = model.unit_cohort[u] if u < len(model.unit_cohort) else -1
            if cid in goals and goals[cid].balance_weight and goals[cid].balance_min:
                units[u].append(s)
    n_days = max(1, len(model.days))
    worst: dict[tuple[int, int], tuple[int, int, int, tuple[int, ...]]] = {}  # to report
    seen: set[frozenset[int]] = set()
    for u, ss in units.items():
        key = frozenset(s.id for s in ss)
        if key in seen:
            continue
        seen.add(key)
        ci = goals[model.unit_cohort[u]]
        total = sum(s.duration for s in ss)
        floor = min(ci.balance_min, -(-7 * total // (10 * n_days)), total // n_days)
        if floor < 1:
            continue
        for day in model.days:
            n = sum(s.duration for s in ss if s.id in placed and placed[s.id].day == day)
            if n < floor and floor - n > worst.get((ci.id, day), (0, 0, 0, ()))[0]:
                worst[(ci.id, day)] = (floor - n, n, floor, tuple(sorted(key)))
    for (cid, day), (missing, n, floor, ids) in worst.items():
        ci = goals[cid]
        out.add(
            Issue(
                f"class-balance:{cid}:{day}",
                _soft_severity(ci.balance_weight),
                "class_balance",
                msg(
                    "v_balance_days",
                    cohorts=ci.name,
                    n=n,
                    periods=_plural(n),
                    day=day_name(day),
                    min=floor,
                ),
                ids,
                cohort_ids=(cid,),
                fixes=("move",),
                cost=ci.balance_weight * missing,
            )
        )


def _sync_checks(model: TimetableModel, out: _Collector, placed: dict[int, Placed]) -> None:
    """Sessions in a sync group, matched by number, start at the same day and period."""
    for g in model.sync_groups:
        for i, ids in enumerate(g.tuples):
            spots = {(placed[x].day, placed[x].start) for x in ids if x in placed}
            if len(spots) < 2:
                continue
            labels = ", ".join(model.sessions[x].label for x in ids if x in model.sessions)
            out.add(
                Issue(
                    f"sync:{g.id}:{i}",
                    "clash" if g.must else _soft_severity(g.weight),
                    "sync",
                    msg("v_sync_must" if g.must else "v_sync", name=g.name, sessions=labels),
                    tuple(sorted(ids)),
                    fixes=("move",),
                    cost=0 if g.must else g.weight,
                )
            )
