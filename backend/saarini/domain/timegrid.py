"""The daily time grid: periods, gaps between them, and soft/hard boundaries.

PURE: no web or database imports. Used by terms (defaults and validation), the solver
(which starts are allowed) and exports (column labels).

A gap of `short_break_max` minutes or less is a soft boundary (a double period may cross it,
with a penalty, if allowed). A longer gap (lunch) is a hard boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

DEFAULT_PERIODS: list[tuple[str, str]] = [
    ("08:25", "09:20"),
    ("09:20", "10:15"),
    ("10:25", "11:20"),
    ("11:20", "12:15"),
    ("12:45", "13:40"),
    ("13:40", "14:35"),
    ("14:45", "15:40"),
    ("15:40", "16:35"),
    ("16:45", "17:40"),
    ("17:40", "18:35"),
]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


@dataclass(frozen=True)
class Period:
    index: int  # 1-based
    label: str
    start: int  # minutes after midnight
    end: int

    @property
    def start_hhmm(self) -> str:
        return fmt_hhmm(self.start)

    @property
    def end_hhmm(self) -> str:
        return fmt_hhmm(self.end)


@dataclass(frozen=True)
class Boundary:
    """The gap after period `after` (between it and the next one)."""

    after: int
    minutes: int
    kind: str  # "none" (back to back) | "soft" | "hard"


def parse_hhmm(value: str) -> int:
    """'08:25' -> 505. Raises ValueError on bad input."""
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Time must look like 08:25, got {value!r}")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"Time out of range: {value!r}")
    return h * 60 + m


def fmt_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def fmt_print(minutes: int) -> str:
    """Printed style without a leading zero: 505 -> '8:25'."""
    return f"{minutes // 60}:{minutes % 60:02d}"


def default_period_dicts() -> list[dict[str, object]]:
    return [
        {"index": i, "label": f"P{i}", "start": s, "end": e}
        for i, (s, e) in enumerate(DEFAULT_PERIODS, start=1)
    ]


def build_periods(raw: list[dict[str, object]]) -> list[Period]:
    """Validate and convert stored period dicts. Raises ValueError with a plain message."""
    if not raw:
        raise ValueError("Add at least one period.")
    periods: list[Period] = []
    for i, item in enumerate(raw, start=1):
        start = parse_hhmm(str(item.get("start", "")))
        end = parse_hhmm(str(item.get("end", "")))
        if end <= start:
            raise ValueError(f"Period {i} ends before it starts.")
        label = str(item.get("label") or f"P{i}")
        periods.append(Period(index=i, label=label, start=start, end=end))
    for a, b in pairwise(periods):
        if b.start < a.end:
            raise ValueError(f"{b.label} starts before {a.label} ends.")
    return periods


def boundaries(periods: list[Period], short_break_max: int) -> list[Boundary]:
    out = []
    for a, b in pairwise(periods):
        gap = b.start - a.end
        kind = "none" if gap == 0 else ("soft" if gap <= short_break_max else "hard")
        out.append(Boundary(after=a.index, minutes=gap, kind=kind))
    return out


def natural_pairs(periods: list[Period], short_break_max: int) -> list[tuple[int, int]]:
    """Back-to-back period pairs (P1-2, P3-4, ...): two periods with no gap between them,
    grouped greedily from the start of each block between breaks."""
    pairs: list[tuple[int, int]] = []
    bounds = {b.after: b for b in boundaries(periods, short_break_max)}
    i = 0
    while i < len(periods) - 1:
        p = periods[i]
        if bounds[p.index].kind == "none":
            pairs.append((p.index, periods[i + 1].index))
            i += 2
        else:
            i += 1
    return pairs
