"""Experiment harness for the guided search (1.5 work): solve a dumped whole-department scenario
and append one JSON line of numbers, or turn such lines into markdown tables.

`--algo guided` is the solver as the app calls it (greedy, stage A, a short full stage B, then the
guided search in `solver/lns.py`). `--algo base` is the earlier flow (stage A, then stage B for all
the time left), reached through the request flag `guided=False`. Same request otherwise: mode
keep_locked, the time limit, the seed, up to 8 workers. Models are the pickles written by
`tests/test_campus_scenarios.py` (`SAARINI_SCENARIO_DUMP=<folder>`), synthetic data only.

Run from `backend/`, one solve at a time (it uses every core):
`uv run python ../scripts/experiment_lns.py <model.pickle> --algo base|guided --seconds 114
--seed 1 [--share-b 0.3] [--sub-limits 4,8,12] [--teacher-limit N] [--regroup] --out rows.jsonl`
`uv run python ../scripts/experiment_lns.py --tables rows.jsonl` prints the tables.

The numbers per run: the exact solver cost and its parts (`solver/objective.py`), the validator
score, unplaced sessions and clashes, students' waits and the 2+2 share (from
`experiment_clustering.measure`), and teachers' waits worked out from the placements.

Depends on: scripts/experiment_clustering.py, saarini.solver.{build,lns,objective}.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
from collections import defaultdict
from typing import Any

import experiment_clustering as ec

from saarini.domain.validator import Placed
from saarini.solver import build, lns, objective

ORDER = {"many-electives-odd": 0, "some-electives-even": 1, "few-electives-odd": 2}


def teacher_numbers(model: Any, placements: list[Placed]) -> dict[str, Any]:
    """Teacher-days and their waits, with the bit logic of `experiment_clustering.waits`."""
    day_bits: dict[tuple[int, int], int] = defaultdict(int)
    for p in placements:
        s = model.sessions[p.session_id]
        for t in s.teacher_ids:
            for k in range(s.duration):
                day_bits[(t, p.day)] |= 1 << (p.start + k)
    days = holes = over2 = idle_total = longest = 0
    for bits in day_bits.values():
        run = best = idle = 0
        seen = False
        while bits:
            if bits & 1:
                best = max(best, run)
                idle += run
                run = 0
                seen = True
            elif seen:
                run += 1
            bits >>= 1
        days += 1
        holes += idle > 0
        over2 += best > 2
        idle_total += idle
        longest = max(longest, best)
    return {
        "teacher_days": days,
        "teacher_days_with_wait": holes,
        "teacher_days_over_2": over2,
        "teacher_days_over_2_share": round(over2 / days, 4) if days else 0,
        "teacher_idle_total": idle_total,
        "teacher_idle_per_day": round(idle_total / days, 3) if days else 0,
        "teacher_longest_wait": longest,
    }


def run_one(args: argparse.Namespace) -> int:
    with open(args.pickle, "rb") as f:
        model = pickle.load(f)["model"]
    if args.teacher_limit:
        model.max_teacher_gap = args.teacher_limit
    build.SHARE_B = args.share_b
    small, day, two = (float(x) for x in args.sub_limits.split(","))
    lns.SUB_LIMIT.update({"small": small, "day": day, "two_days": two})
    row: dict[str, Any] = {
        "scenario": os.path.basename(args.pickle).removesuffix(".pickle"),
        "algo": args.algo,
        "seconds": args.seconds,
        "seed": args.seed,
        "share_b": args.share_b if args.algo == "guided" else None,
        "sub_limits": args.sub_limits if args.algo == "guided" else None,
        "teacher_limit": args.teacher_limit,
        "label": args.label,
    }
    req = build.SolveRequest(
        mode="keep_locked",
        time_limit=args.seconds,
        seed=args.seed,
        workers=min(8, os.cpu_count() or 4),
        allow_unplaced=model.allow_unplaced,
        guided=args.algo == "guided",
    )
    started = time.perf_counter()
    res = build.solve(model, req)
    wall = time.perf_counter() - started
    placements = list(res.placements)
    placed = {p.session_id: p for p in placements}
    total, parts = objective.evaluate(model, placed)
    row.update(
        status=res.status,
        wall_seconds=round(wall, 1),
        solver_objective=res.objective,
        evaluate_total=total,
        evaluate_parts=parts,
        stats=res.stats,
        **ec.measure(model, placements),
        **teacher_numbers(model, placements),
    )
    if args.regroup:
        t0 = time.perf_counter()
        new_model, rstats = ec.regroup(model, placements)
        after = ec.measure(new_model, placements)
        after_total, after_parts = objective.evaluate(new_model, placed)
        rstats["seconds"] = round(time.perf_counter() - t0, 1)
        row["regroup"] = {
            "stats": rstats,
            "evaluate_total": after_total,
            "evaluate_parts": after_parts,
            **after,
        }
    line = json.dumps(row, default=str)
    print(line[:600])
    if args.out:
        with open(args.out, "a") as f:
            f.write(line + "\n")
    return 0


# ------------------------------------------------------------------------------ tables
HEAD = [
    "run",
    "cost",
    "validator score",
    "unplaced",
    "clashes",
    "M.Com days over limit %",
    "M.Com free/day",
    "MBA days over limit %",
    "MBA free/day",
    "teacher-days >2 %",
    "teacher idle/day",
    "longest teacher wait",
    "M.Com 2+2 %",
    "MBA 2+2 %",
]


def pct(x: float) -> str:
    return f"{100 * x:.1f}"


def label(r: dict[str, Any]) -> str:
    s = f"{r['algo']} {r['seconds']:g}s seed {r['seed']}"
    if r["algo"] == "guided" and r.get("share_b") not in (None, 0.3):
        s += f" share_b {r['share_b']}"
    if r["algo"] == "guided" and r.get("sub_limits") not in (None, "4,8,12"):
        s += f" limits {r['sub_limits']}"
    if r["teacher_limit"]:
        s += f" teacher-limit {r['teacher_limit']}"
    return s


def cells(r: dict[str, Any], src: dict[str, Any]) -> list[str]:
    w = src["waits"]
    mc, mb = w.get("M.Com", {}), w.get("MBA", {})
    tp = src["two_plus_two"]
    return [
        str(src.get("evaluate_total", r["evaluate_total"])),
        str(src["score"]),
        str(src["unplaced"]),
        str(src["clashes"]),
        pct(mc.get("over_limit_share", 0)),
        f"{mc.get('free_periods_per_day', 0):.2f}",
        pct(mb.get("over_limit_share", 0)),
        f"{mb.get('free_periods_per_day', 0):.2f}",
        pct(r["teacher_days_over_2_share"]),
        f"{r['teacher_idle_per_day']:.3f}",
        str(r["teacher_longest_wait"]),
        pct(tp.get("M.Com T=4", 0)),
        pct(tp.get("MBA T=4", 0)),
    ]


def table(rows: list[dict[str, Any]], regroup: bool = False) -> str:
    out = ["| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
    for r in rows:
        out.append("| " + " | ".join([label(r), *cells(r, r["regroup"] if regroup else r)]) + " |")
    return "\n".join(out)


def print_tables(path: str) -> None:
    rows = [json.loads(line) for line in open(path)]
    rows.sort(
        key=lambda r: (
            ORDER.get(r["scenario"], 9),
            bool(r["teacher_limit"]),
            r["seconds"],
            r["seed"],
            r["algo"] != "base",
            r.get("share_b") or 0,
        )
    )
    for sc in ORDER:
        rs = [r for r in rows if r["scenario"] == sc]
        if rs:
            print(f"\n### {sc}\n")
            print(table(rs))
    print("\n### Cost by term\n")
    keys = list(rows[0]["evaluate_parts"]) if rows else []
    print("| scenario | run | " + " | ".join(keys) + " |")
    print("|" + "---|" * (len(keys) + 2))
    for r in rows:
        vals = " | ".join(str(r["evaluate_parts"][k]) for k in keys)
        print(f"| {r['scenario']} | {label(r)} | {vals} |")
    print("\n### Guided search (guided runs)\n")
    print("| scenario | run | cost before | cost after | iterations | accepted |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        g = r["stats"].get("lns")
        if r["algo"] == "guided":
            tail = f"{g['start_cost']} | {g['end_cost']} | {g['iterations']} | {g['accepted']}"
            print(f"| {r['scenario']} | {label(r)} | {tail if g else 'no guided search | | |'} |")
    print("\n| scenario | run | operator | tries | accepted | gain | seconds |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        g = r["stats"].get("lns")
        for op, o in (g["ops"] if g else {}).items():
            print(
                f"| {r['scenario']} | {label(r)} | {op} | {o['tries']} | {o['accepted']} |"
                f" {o['gain']} | {o['seconds']} |"
            )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pickle", nargs="?")
    ap.add_argument("--algo", choices=["base", "guided"])
    ap.add_argument("--seconds", type=float, default=114.0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--share-b", type=float, default=build.SHARE_B)
    ap.add_argument("--sub-limits", default="4,8,12", help="seconds: small sets, a day, two days")
    ap.add_argument("--teacher-limit", type=int, default=0)
    ap.add_argument("--regroup", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--tables", default="", help="print tables from this results file and exit")
    args = ap.parse_args()
    if args.tables:
        print_tables(args.tables)
        return 0
    if not args.pickle or not args.algo:
        ap.error("a pickle and --algo are required")
    return run_one(args)


if __name__ == "__main__":
    sys.exit(main())
