"""Compile configurable rules (spec 9.2) into what the model, validator and solver use.

PURE. Time rules become cells per student unit: Must rules make cells unavailable, Prefer
rules make them costly (weight, rule id). Limit rules set class limits. Hall rules set
preferred halls or buildings for classes and courses; `one_hall` and `balance_days` are soft
class goals (weights per class). Rules for "everyone" with Must go to
the department's unavailable cells.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from saarini.domain.model import Cell
from saarini.domain.rules import DEFAULT_BALANCE_MIN, weight

TIME_RULES = ("time_window", "free_period", "avoid_periods")


@dataclass(frozen=True)
class UnitRef:
    index: int
    cohort_id: int
    section_id: int


@dataclass
class Compiled:
    dept_forbid: set[Cell] = field(default_factory=set)
    unit_forbid: dict[int, set[Cell]] = field(default_factory=lambda: defaultdict(set))
    unit_avoid: dict[int, dict[Cell, tuple[int, int]]] = field(
        default_factory=lambda: defaultdict(dict)
    )
    # cohort -> (n, must)
    max_day: dict[int, tuple[int, bool]] = field(default_factory=dict)
    max_consecutive: dict[int, tuple[int, bool]] = field(default_factory=dict)
    cohort_halls: dict[int, tuple[tuple[int, ...], int]] = field(default_factory=dict)
    cohort_buildings: dict[int, tuple[tuple[int, ...], int]] = field(default_factory=dict)
    course_halls: dict[int, tuple[tuple[int, ...], int]] = field(default_factory=dict)
    one_hall: dict[int, int] = field(default_factory=dict)  # cohort -> weight
    balance: dict[int, tuple[int, int]] = field(default_factory=dict)  # cohort -> (min, weight)


def _cells(rule: Mapping[str, Any], days: tuple[int, ...], periods: tuple[int, ...]) -> set[Cell]:
    p = rule.get("params") or {}
    on_days = [d for d in (p.get("days") or days) if d in days]
    if rule["type"] == "time_window":
        first = p.get("earliest") or periods[0]
        last = p.get("latest") or periods[-1]
        return {(d, q) for d in on_days for q in periods if q < first or q > last}
    return {(d, q) for d in on_days for q in (p.get("periods") or []) if q in periods}


def compile_rules(
    rules: Iterable[Mapping[str, Any]],
    units: Iterable[UnitRef],
    cohort_programme: Mapping[int, int],
    days: tuple[int, ...],
    periods: tuple[int, ...],
) -> Compiled:
    out = Compiled()
    units = list(units)
    for r in rules:
        if not r.get("is_enabled", True):
            continue
        scope = r.get("scope") or {}
        kind = scope.get("kind", "everyone")
        ids = {int(i) for i in scope.get("ids") or []}
        must = r.get("strength") == "must"
        w = weight(r.get("strength", "high"))
        rid = int(r.get("id") or 0)
        cohorts = _cohorts(kind, ids, cohort_programme)
        t = r.get("type")
        if t in TIME_RULES:
            cells = _cells(r, days, periods)
            if not cells:
                continue
            if kind in ("everyone", "department") and must:
                out.dept_forbid |= cells
                continue
            for u in _units(kind, ids, units, cohorts):
                if must:
                    out.unit_forbid[u].update(cells)
                else:
                    avoid = out.unit_avoid[u]
                    for c in cells:
                        if c not in avoid or avoid[c][0] < w:
                            avoid[c] = (w, rid)
        elif t in ("max_periods_day", "max_consecutive"):
            n = int((r.get("params") or {}).get("n") or 0)
            target = out.max_day if t == "max_periods_day" else out.max_consecutive
            for c in cohorts:
                old = target.get(c)
                if old is None or n < old[0] or (n == old[0] and must):
                    target[c] = (n, must or (old[1] if old else False))
        elif t == "one_hall":
            for c in cohorts:
                out.one_hall[c] = max(out.one_hall.get(c, 0), w)
        elif t == "balance_days":
            n = int((r.get("params") or {}).get("min") or DEFAULT_BALANCE_MIN)
            for c in cohorts:
                old = out.balance.get(c)
                if old is None or (w, n) > (old[1], old[0]):  # the stronger rule wins
                    out.balance[c] = (n, w)
        elif t == "home_building":
            b = int((r.get("params") or {}).get("building_id") or 0)
            for c in cohorts:
                old = out.cohort_buildings.get(c, ((), 0))
                out.cohort_buildings[c] = (tuple(sorted({*old[0], b})), max(old[1], w))
        elif t == "preferred_halls":
            halls = tuple(sorted({int(h) for h in (r.get("params") or {}).get("hall_ids") or []}))
            if kind == "course":
                for cid in ids:
                    old = out.course_halls.get(cid, ((), 0))
                    out.course_halls[cid] = (tuple(sorted({*old[0], *halls})), max(old[1], w))
            else:
                for c in cohorts:
                    old = out.cohort_halls.get(c, ((), 0))
                    out.cohort_halls[c] = (tuple(sorted({*old[0], *halls})), max(old[1], w))
    return out


def _cohorts(kind: str, ids: set[int], cohort_programme: Mapping[int, int]) -> set[int]:
    if kind in ("everyone", "department"):
        return set(cohort_programme)
    if kind == "programme":
        return {c for c, p in cohort_programme.items() if p in ids}
    if kind == "class":
        return ids & set(cohort_programme)
    return set()


def _units(kind: str, ids: set[int], units: list[UnitRef], cohorts: set[int]) -> list[int]:
    if kind == "section":
        return [u.index for u in units if u.section_id in ids]
    return [u.index for u in units if u.cohort_id in cohorts]
