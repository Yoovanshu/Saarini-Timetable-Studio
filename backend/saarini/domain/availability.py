"""Availability grids: day x period states (preferred, neutral, avoid, unavailable).

PURE. Grids are stored sparsely: {"0": {"1": "unavailable"}} (day 0 = Monday, period 1-based);
neutral cells are omitted.
"""

from __future__ import annotations

from typing import Any

STATES = ("preferred", "neutral", "avoid", "unavailable")
MAX_DAY = 5
MAX_PERIOD = 16


def clean_grid(grid: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Validate and normalise a grid. Raises ValueError with a plain message."""
    out: dict[str, dict[str, str]] = {}
    for day, row in (grid or {}).items():
        d = int(day)
        if not 0 <= d <= MAX_DAY:
            raise ValueError(f"Day {day} is outside Monday to Saturday.")
        if not isinstance(row, dict):
            raise ValueError("Each day must list periods.")
        for period, state in row.items():
            p = int(period)
            if not 1 <= p <= MAX_PERIOD:
                raise ValueError(f"Period {period} is out of range.")
            if state not in STATES:
                raise ValueError(f"'{state}' is not an availability state.")
            if state != "neutral":
                out.setdefault(str(d), {})[str(p)] = state
    return out


def state_at(grid: dict[str, dict[str, str]], day: int, period: int) -> str:
    return grid.get(str(day), {}).get(str(period), "neutral")


def counts(grid: dict[str, dict[str, str]]) -> dict[str, int]:
    c = {s: 0 for s in STATES if s != "neutral"}
    for row in grid.values():
        for state in row.values():
            c[state] = c.get(state, 0) + 1
    return c


def parse_period_range(text: str, labels: list[str], times: list[tuple[str, str]]) -> list[int]:
    """'P1-P4', 'P3', '1-4', '08:25-12:15' -> period indexes (1-based). Raises ValueError."""
    t = text.strip().upper().replace("–", "-").replace(" ", "")
    if not t:
        raise ValueError("Give the periods, for example P1-P4.")
    if ":" in t:
        start, _, end = t.partition("-")
        starts = [s for s, _ in times]
        ends = [e for _, e in times]
        s_norm, e_norm = start.zfill(5), (end or "").zfill(5)
        if s_norm not in starts:
            raise ValueError(f"No period starts at {start}.")
        i = starts.index(s_norm) + 1
        j = ends.index(e_norm) + 1 if end else i
        if end and e_norm not in ends:
            raise ValueError(f"No period ends at {end}.")
        return list(range(i, j + 1))
    upper_labels = [lbl.upper() for lbl in labels]

    def one(tok: str) -> int:
        if tok in upper_labels:
            return upper_labels.index(tok) + 1
        num = tok[1:] if tok.startswith("P") else tok
        if num.isdigit() and 1 <= int(num) <= len(labels):
            return int(num)
        raise ValueError(f"'{tok}' is not a period.")

    if "-" in t:
        a, _, b = t.partition("-")
        i, j = one(a), one(b)
        if j < i:
            raise ValueError(f"{text} runs backwards.")
        return list(range(i, j + 1))
    return [one(p) for p in t.split(",")]
