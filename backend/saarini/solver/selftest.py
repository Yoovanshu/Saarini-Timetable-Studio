"""A tiny CP-SAT timetable used to prove the solver works on this machine (and when packaged).

PURE: imports only ortools. Used by /api/debug/solver-selftest and packaging smoke tests.

The toy problem: 4 sessions, 2 halls, 3 periods. Sessions 0 and 1 share a teacher,
sessions 1 and 2 share students, so neither pair may overlap. Each hall holds one
session per period. A feasible answer always exists.
"""

from __future__ import annotations

import time
from typing import TypedDict

from ortools.sat.python import cp_model


class SelfTestResult(TypedDict):
    ok: bool
    status: str
    placements: list[dict[str, int]]
    seconds: float
    ortools_version: str


def run_selftest() -> SelfTestResult:
    """Build and solve the toy model. Never raises for solver problems; returns ok=False."""
    import ortools

    started = time.perf_counter()
    sessions, halls, periods = 4, 2, 3
    conflicts = [(0, 1), (1, 2)]
    model = cp_model.CpModel()
    x = {
        (s, h, p): model.new_bool_var(f"x_{s}_{h}_{p}")
        for s in range(sessions)
        for h in range(halls)
        for p in range(periods)
    }
    for s in range(sessions):
        model.add_exactly_one(x[s, h, p] for h in range(halls) for p in range(periods))
    for h in range(halls):
        for p in range(periods):
            model.add_at_most_one(x[s, h, p] for s in range(sessions))
    for a, b in conflicts:
        for p in range(periods):
            model.add_at_most_one(
                [x[a, h, p] for h in range(halls)] + [x[b, h, p] for h in range(halls)]
            )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10
    solver.parameters.num_workers = 2
    status = solver.solve(model)
    ok = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    placements: list[dict[str, int]] = []
    if ok:
        for (s, h, p), var in x.items():
            if solver.value(var):
                placements.append({"session": s, "hall": h, "period": p})
    placements.sort(key=lambda d: d["session"])
    return {
        "ok": ok,
        "status": solver.status_name(status),
        "placements": placements,
        "seconds": round(time.perf_counter() - started, 3),
        "ortools_version": ortools.__version__,
    }
