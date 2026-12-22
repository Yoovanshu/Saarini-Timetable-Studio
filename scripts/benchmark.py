"""Measure the spec's performance budgets (17.4) on synthetic data, through the real API.

Usage:  cd backend && uv run python ../scripts/benchmark.py [--scale dept|tight|small] [--quick 30]

Starts the app on a throw-away data folder, loads synthetic data, generates a timetable (Quick
budget), then times the operations the budgets name. Prints a table and exits 1 if any budget is
missed. Budgets: validator 50 ms (domain, see tests), view data < 150 ms, drag feedback < 50 ms
(server part), save < 200 ms, Quick generate < 45 s (the office accepts about 45 s), exports < 5 s.
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import time
from pathlib import Path

logging.disable(logging.INFO)

from fastapi.testclient import TestClient  # noqa: E402

from saarini.config import AppConfig  # noqa: E402
from saarini.main import create_app  # noqa: E402

BUDGETS_MS = {
    "board (session list for the grids)": 150,
    "placements list": 150,
    "issues (validator, warm)": 150,
    "placement options (drag feedback)": 50,
    "suggestions": 150,
    "save one placement": 200,
    "reports: workload": 500,
    "reports: utilisation": 500,
    "export: hall-wise PDF (all halls)": 5000,
    "export: every view, PDF + Excel": 5000,
}


def timed(fn, repeat: int = 3) -> float:  # noqa: ANN001
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, (time.perf_counter() - t0) * 1000)
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", default="dept")
    ap.add_argument("--quick", type=float, default=40)
    args = ap.parse_args()
    rows: list[tuple[str, float, float]] = []
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(AppConfig(data_dir=Path(tmp), static_dir=None))
        with TestClient(app, base_url="http://127.0.0.1:8765") as c:
            term = c.post("/api/terms", json={"name": "T", "parity": "odd", "start_month": 7, "start_year": 2026, "end_month": 12, "end_year": 2026}).json()["id"]
            c.post("/api/demo/load", json={"term_id": term, "scale": args.scale})
            v = c.post(f"/api/terms/{term}/versions", json={"name": "Bench"}).json()["id"]
            job = c.post("/api/solver/jobs", json={"version_id": v, "budget_seconds": args.quick, "target": "current"}).json()
            t0 = time.perf_counter()
            while c.get(f"/api/solver/jobs/{job['id']}").json()["status"] not in ("done", "stopped", "failed"):
                time.sleep(0.25)
            gen = time.perf_counter() - t0
            s = c.get(f"/api/solver/jobs/{job['id']}").json()["summary"]
            print(f"generated: {s['placed']}/{s['sessions']} placed, {s['clashes']} clashes in {gen:.1f}s")
            rows.append((f"Quick generate ({args.quick:.0f}s search)", gen * 1000, 45_000))

            sess = c.get(f"/api/terms/{term}/sessions").json()
            sid = sess[len(sess) // 2]["id"]
            place = c.get(f"/api/versions/{v}/placements").json()
            p = place[0]
            m = {
                "board (session list for the grids)": lambda: c.get(f"/api/terms/{term}/board"),
                "placements list": lambda: c.get(f"/api/versions/{v}/placements"),
                "issues (validator, warm)": lambda: c.get(f"/api/versions/{v}/issues"),
                "placement options (drag feedback)": lambda: c.get(f"/api/versions/{v}/placement-options", params={"session": sid}),
                "suggestions": lambda: c.get(f"/api/versions/{v}/suggestions", params={"session": sid}),
                "save one placement": lambda: c.patch(f"/api/versions/{v}/placements", json={"ops": [{"session_id": p["session_id"], "note": "x"}]}),
                "reports: workload": lambda: c.get("/api/reports/workload", params={"version": v}),
                "reports: utilisation": lambda: c.get("/api/reports/utilisation", params={"version": v}),
                "export: hall-wise PDF (all halls)": lambda: c.post("/api/exports/timetable", json={"version_id": v, "views": ["hall"], "format": "pdf"}),
                "export: every view, PDF + Excel": lambda: c.post("/api/exports/timetable", json={"version_id": v, "views": ["hall", "day", "class", "teacher", "list", "workload", "utilisation"], "format": "both"}),
            }
            for name, fn in m.items():
                c.get(f"/api/terms/{term}/board")  # keep the compiled model warm
                rows.append((name, timed(fn, 1 if name.startswith("export") else 3), BUDGETS_MS[name]))
    width = max(len(r[0]) for r in rows)
    bad = 0
    for name, ms, budget in rows:
        ok = ms <= budget
        bad += not ok
        print(f"{name:<{width}}  {ms:>9.1f} ms   budget {budget:>6} ms   {'ok' if ok else 'OVER'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
