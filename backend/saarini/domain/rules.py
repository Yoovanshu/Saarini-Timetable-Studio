"""Configurable rules (spec 9.2): the rule types, their parameters, and a plain sentence for
each rule ("DMBA-BA Sem III must have classes only between P1 and P6 on all days").

PURE. Scope = {"kind": ..., "ids": [...]}; params depend on the type. `RULE_TYPES` says which
scope kinds and params each type takes; the API validates against it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

STRENGTH_WEIGHT = {"low": 1, "medium": 5, "high": 25, "very_high": 100}
STRENGTHS = ("must", *STRENGTH_WEIGHT)
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


@dataclass(frozen=True)
class RuleType:
    key: str
    scopes: tuple[str, ...]
    params: tuple[str, ...]
    default_strength: str


RULE_TYPES: dict[str, RuleType] = {
    t.key: t
    for t in (
        RuleType(
            "time_window", ("class", "programme", "section"), ("earliest", "latest", "days"), "high"
        ),
        RuleType("free_period", ("everyone", "programme", "class"), ("days", "periods"), "must"),
        RuleType("max_periods_day", ("class", "programme"), ("n",), "high"),
        RuleType("max_consecutive", ("class", "programme"), ("n",), "medium"),
        RuleType("home_building", ("class", "programme"), ("building_id",), "medium"),
        RuleType("preferred_halls", ("class", "programme", "course"), ("hall_ids",), "medium"),
        RuleType("avoid_periods", ("everyone", "programme", "class"), ("days", "periods"), "low"),
        # Opt-in goals for a class or a programme (a class that has no such rule is unchanged)
        RuleType("one_hall", ("class", "programme"), (), "medium"),
        RuleType("balance_days", ("class", "programme"), ("min",), "medium"),
    )
}
# Rule types that are only ever a preference: the API refuses the strength "must" for them.
SOFT_ONLY = frozenset({"one_hall", "balance_days"})
DEFAULT_BALANCE_MIN = 4


def weight(strength: str) -> int:
    return STRENGTH_WEIGHT.get(strength, 25)


def _list(names: Mapping[int, str], ids: list[int]) -> str:
    items = [names.get(i, "?") for i in ids]
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _days(days: list[int] | None) -> str:
    if not days:
        return "all days"
    return _list(dict(enumerate(DAY_NAMES)), sorted(days))


def _periods(labels: Mapping[int, str], periods: list[int]) -> str:
    ps = sorted(periods)
    if not ps:
        return "no periods"
    if ps == list(range(ps[0], ps[-1] + 1)) and len(ps) > 1:
        return f"{labels.get(ps[0], f'P{ps[0]}')}-{labels.get(ps[-1], f'P{ps[-1]}')}"
    return ", ".join(labels.get(p, f"P{p}") for p in ps)


def describe(
    rule: Mapping[str, Any],
    names: Mapping[str, Mapping[int, str]],
    period_labels: Mapping[int, str],
) -> str:
    """One sentence for a rule. `names` maps scope kind -> id -> name (also 'building', 'hall')."""
    scope = rule.get("scope") or {}
    kind = scope.get("kind", "everyone")
    ids = [int(i) for i in scope.get("ids") or []]
    who = "Everyone" if kind == "everyone" else _list(names.get(kind, {}), ids) or "Nobody"
    p = rule.get("params") or {}
    must = rule.get("strength") == "must"
    verb = "must" if must else "should"
    t = rule.get("type")
    if t == "time_window":
        first = period_labels.get(int(p.get("earliest") or min(period_labels or {1: ""})), "")
        last = period_labels.get(int(p.get("latest") or max(period_labels or {1: ""})), "")
        return (
            f"{who} {verb} have classes only between {first} and {last} on {_days(p.get('days'))}."
        )
    if t == "free_period":
        return f"{who} {verb} be free on {_days(p.get('days'))}, {_periods(period_labels, p.get('periods') or [])}."
    if t == "avoid_periods":
        return f"{who} {verb} avoid {_periods(period_labels, p.get('periods') or [])} on {_days(p.get('days'))}."
    if t == "max_periods_day":
        return f"{who} {verb} have no more than {p.get('n')} periods a day."
    if t == "max_consecutive":
        return f"{who} {verb} have no more than {p.get('n')} periods in a row."
    if t == "home_building":
        b = names.get("building", {}).get(int(p.get("building_id") or 0), "?")
        return f"{who} {verb} stay in {b}."
    if t == "preferred_halls":
        halls = _list(names.get("hall", {}), [int(h) for h in p.get("hall_ids") or []])
        return f"{who} {verb} use {halls}."
    if t == "one_hall":
        return f"{who} should stay in one hall."
    if t == "balance_days":
        n = int(p.get("min") or DEFAULT_BALANCE_MIN)
        return f"{who} should have at least {n} periods on every teaching day."
    return f"{who}: {t}."
