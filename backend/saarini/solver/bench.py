"""Benchmarks on the synthetic scales (spec 10.7, 17.4): build a term from the synthetic
workbook in a throw-away data folder, solve it, and check the result with the validator.

Usage: `saarini bench --scale dept --budget 30`. Depends on: config, db, services.{demo,
model_loader,startup}, solver.build, domain.validator. Prints one JSON line per run.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

from saarini.config import AppConfig
from saarini.db.engine import Database
from saarini.db.models import Term, TimeTemplate
from saarini.domain.timegrid import default_period_dicts
from saarini.domain.validator import validate
from saarini.services.demo import load_demo
from saarini.services.model_loader import load_model
from saarini.services.startup import prepare_database
from saarini.solver.build import SolveRequest, solve


def bench(
    scale: str = "dept", budget: float = 30.0, seed: int = 1, workers: int = 8
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        config = AppConfig(data_dir=Path(tmp), static_dir=None)
        config.ensure_dirs()
        db = Database(config.db_path)
        prepare_database(config, db)
        with db.session() as s:
            term = Term(
                name="Bench",
                parity="odd",
                start_month=7,
                start_year=2026,
                end_month=12,
                end_year=2026,
            )
            s.add(term)
            s.flush()
            s.add(TimeTemplate(term_id=term.id, periods=default_period_dicts()))
            s.flush()
            load_demo(s, term.id, scale, None)
            term_id = term.id
        with db.session() as s:
            t0 = time.perf_counter()
            model = load_model(s, term_id)
            load_s = time.perf_counter() - t0
        db.dispose()
    res = solve(model, SolveRequest(time_limit=budget, seed=seed, workers=workers))
    report = validate(model, res.placements)
    return {
        "scale": scale,
        "budget": budget,
        "status": res.status,
        "sessions": len(model.sessions),
        "placed": len(res.placements),
        "unplaced": len(res.unplaced),
        "clashes": sum(1 for i in report.issues if i.severity == "clash" and i.type != "unplaced"),
        "warnings": report.warnings,
        "score": report.score,
        "objective": res.objective,
        "bound": res.bound,
        "seconds": round(res.elapsed, 1),
        "load_seconds": round(load_s, 2),
        "solutions": res.solutions,
        **{k: v for k, v in res.stats.items() if k != "conflicts"},
    }


def main(scale: str, budget: float, seed: int, workers: int) -> int:
    out = bench(scale, budget, seed, workers)
    print(json.dumps(out))
    return 0 if out["clashes"] == 0 else 1
