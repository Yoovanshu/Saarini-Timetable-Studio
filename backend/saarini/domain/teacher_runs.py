"""A teacher's runs of consecutive periods (the "break after 2 hours" rule), in one place.

PURE (domain.model only). A run is the periods a teacher teaches back to back on one day: period
p and p + 1 are in the same run unless a lunch break (a hard boundary) lies between them; a short
break (soft boundary) does not end a run. Three settings, all 0 = off (`TimetableModel`):
`teacher_break_after` (a run longer than this costs `teacher_runs` per extra period),
`teacher_run_max` (a longer run is not allowed) and `teacher_day_soft` (a soft cap of periods a
day). The exact evaluator, the CP-SAT build, the validator and the greedy start all call these
helpers so they cannot disagree.
"""

from __future__ import annotations

from saarini.domain.model import TimetableModel


def break_after(model: TimetableModel) -> int:
    """The soft run length actually used: `teacher_break_after`, but never above the hard cap."""
    ba, mx = model.teacher_break_after, model.teacher_run_max
    return min(ba, mx) if ba and mx else ba


def soft_runs_on(model: TimetableModel) -> bool:
    return bool(break_after(model) and model.weights["teacher_runs"])


def any_on(model: TimetableModel) -> bool:
    """Is any of the three settings in use (so the extra work is needed at all)?"""
    return bool(model.teacher_break_after or model.teacher_run_max or model.teacher_day_soft)


def hard_mask(model: TimetableModel, positions: bool) -> int:
    """Bit k is set when a lunch break (hard boundary) lies right after bit k's period. With
    `positions` bit k is the k-th period of the day (0-based), otherwise the period number."""
    mask = 0
    for k, p in enumerate(model.periods):
        if model.boundary_after.get(p) == "hard":
            mask |= 1 << (k if positions else p)
    return mask


def segments(model: TimetableModel) -> list[list[int]]:
    """The day cut at every lunch break: lists of period positions (0-based, consecutive)."""
    out: list[list[int]] = [[]]
    for k, p in enumerate(model.periods):
        out[-1].append(k)
        if model.boundary_after.get(p) == "hard" and k < len(model.periods) - 1:
            out.append([])
    return [seg for seg in out if seg]


def run_lengths(bits: int, hard: int) -> list[int]:
    """Lengths of the runs in a day's occupied bits (bit k = period k); `hard` has bit k set
    where a lunch break follows period k, which ends a run."""
    out: list[int] = []
    run = 0
    k = 0
    while bits >> k:
        if bits >> k & 1:
            run += 1
            if hard >> k & 1:
                out.append(run)
                run = 0
        elif run:
            out.append(run)
            run = 0
        k += 1
    if run:
        out.append(run)
    return out


def runs_over(bits: int, hard: int, limit: int) -> int:
    """Sum over the runs of (length - limit) where a run is longer than `limit`."""
    return sum(r - limit for r in run_lengths(bits, hard) if r > limit)
