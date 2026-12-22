"""Entry point of the solver child process. PURE: solver.build and the standard library.

The parent passes the compiled model and request; progress and the final result go back on a
queue as plain tuples. Setting `stop` asks the search to stop and keep its best solution.
"""

from __future__ import annotations

import traceback
from dataclasses import asdict
from typing import Any

from saarini.domain.model import TimetableModel
from saarini.solver.build import Progress, SolveRequest, solve


def run_job(model: TimetableModel, req: SolveRequest, queue: Any, stop: Any) -> None:
    try:

        def on_progress(p: Progress) -> None:
            queue.put(("progress", asdict(p)))

        res = solve(model, req, on_progress, stop.is_set)
        queue.put(
            (
                "done",
                {
                    "status": res.status,
                    "placements": [
                        (p.session_id, p.day, p.start, p.hall_id, p.locked) for p in res.placements
                    ],
                    "unplaced": res.unplaced,
                    "objective": res.objective,
                    "bound": res.bound,
                    "elapsed": res.elapsed,
                    "solutions": res.solutions,
                    "stats": res.stats,
                },
            )
        )
    except Exception:
        queue.put(("error", traceback.format_exc(limit=5)))
