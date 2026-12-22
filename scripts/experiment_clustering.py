"""Experiment harness: solve a dumped whole-department scenario again and measure students' waits.

Reads the pickles written by `tests/test_campus_scenarios.py` (`SAARINI_SCENARIO_DUMP=<folder>`:
the compiled model and the placements of the normal Generate, synthetic data only), solves the same
model with the same request the Generate job uses, and prints one JSON line of numbers: waits over
the limit (per student group and per student), free periods, the 2+2 share of 4-period courses,
unplaced sessions, clashes, the score and the cost by kind of warning. Nothing is written to a
database.

Run from `backend/`:
`uv run python ../scripts/experiment_clustering.py ../.experiment/models/many-electives-odd.pickle
--label base [--set key=value ...] [--seconds 240] [--seed 1] [--stored]`
`--set` changes a weight or a model field for this run (for example `--set student_waits=200`,
`--set max_gap_units=0`); `--stored` only measures the placements kept in the pickle.

`--regroup` also measures the same timetable after `saarini.domain.regroup` (students exchanged
between automatic tutorial groups, no session moved); `--polish N` solves N more seconds around the
new groups; `--sync all|singles` asks the lecture groups of one M.Com course to start together.

Depends on: saarini.solver.build, saarini.domain.validator, saarini.domain.regroup.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pickle
import sys
import time
from collections import Counter, defaultdict
from typing import Any

from saarini.domain.model import SyncInfo
from saarini.domain.regroup import apply as apply_groups
from saarini.domain.regroup import regroup as regroup_groups
from saarini.domain.validator import Placed, validate
from saarini.solver import build as solver_build
from saarini.solver.build import SolveRequest, solve

# without halls (the stored placements) these findings mean nothing
HALL_KEYS = ("score", "cost_by_type", "count_by_type", "clashes")


def group_of(name: str) -> str:
    return "M.Com" if "MCOM" in name.upper() else "MBA"


def waits(model: Any, placed: dict[int, tuple[int, int]]) -> dict[str, dict[str, float]]:
    """Per class and per programme group: student-days with a wait over the limit (counted per
    student group, as the scenario test does, and per student), free periods a day, worst wait."""
    limit = model.max_student_gap or 2
    day_bits: dict[tuple[int, int], int] = defaultdict(int)
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            for k in range(s.duration):
                day_bits[(unit, day)] |= 1 << (start + k)
    # days, over, idle, worst, students, students over, student idle, separate waits
    per: dict[str, list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0.0, 0.0, 0.0, 0])
    for (unit, _day), bits in day_bits.items():
        name = model.cohort_names[model.unit_cohort[unit]]
        size = model.unit_sizes[unit]
        run = best = idle = holes = 0
        seen = False
        b = bits
        while b:
            if b & 1:
                best = max(best, run)
                idle += run
                holes += run > 0
                run = 0
                seen = True
            elif seen:
                run += 1
            b >>= 1
        for key in (name, group_of(name)):
            row = per[key]
            row[0] += 1
            row[1] += best > limit
            row[2] += idle
            row[3] = max(row[3], best)
            row[4] += size
            row[5] += size * (best > limit)
            row[6] += size * idle
            row[7] += holes
    return {
        n: {
            "student_days": r[0],
            "over_limit_share": round(r[1] / r[0], 3),
            "free_periods_per_day": round(r[2] / r[0], 2),
            "worst_wait": r[3],
            "students_over_limit_share": round(r[5] / r[4], 3) if r[4] else 0,
            "students_free_periods_per_day": round(r[6] / r[4], 2) if r[4] else 0,
            "waits_per_day": round(r[7] / r[0], 2),
        }
        for n, r in sorted(per.items())
    }


def block_shapes(model: Any, placed: dict[int, tuple[int, int]]) -> dict[str, Any]:
    """Share of (student group, 4-period course) pairs that sit as two blocks of two on two days."""
    out: dict[str, Counter[str]] = defaultdict(Counter)
    by_unit_course: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            by_unit_course[(unit, s.course_id)].append((day, start, s.duration))
    for (unit, _course), items in by_unit_course.items():
        group = group_of(model.cohort_names[model.unit_cohort[unit]])
        total = sum(d for _, _, d in items)
        blocks: list[tuple[int, int]] = []
        cells = sorted((day, p) for day, start, dur in items for p in range(start, start + dur))
        prev: tuple[int, int] | None = None
        for day, p in cells:
            if prev and prev[0] == day and prev[1] + 1 == p:
                blocks[-1] = (day, blocks[-1][1] + 1)
            else:
                blocks.append((day, 1))
            prev = (day, p)
        shape = "+".join(str(n) for _, n in sorted(blocks, key=lambda b: -b[1]))
        days = len({d for d, _ in blocks})
        out[f"{group} T={total}"][f"{shape} on {days} day{'s' if days != 1 else ''}"] += 1
    res: dict[str, Any] = {}
    for key in ("M.Com T=4", "MBA T=4"):
        c = out.get(key)
        if c:
            res[key] = round(c["2+2 on 2 days"] / sum(c.values()), 3)
    return res


def measure(model: Any, placements: list[Placed]) -> dict[str, Any]:
    placed = {p.session_id: (p.day, p.start) for p in placements}
    report = validate(model, placements)
    by_type: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for i in report.issues:
        by_type[i.type] += i.cost
        count[i.type] += 1
    return {
        "sessions": len(model.sessions),
        "unplaced": report.unplaced,
        "clashes": report.clashes,
        "warnings": report.warnings,
        "score": report.score,
        "two_plus_two": block_shapes(model, placed),
        "waits": waits(model, placed),
        "cost_by_type": dict(by_type.most_common()),
        "count_by_type": dict(count.most_common()),
    }


def add_section_sync(model: Any, which: str, weight: int) -> int:
    """Soft sync between the lecture groups of one M.Com course that no student shares (sections
    A, B, C): sessions of the same length should start together. Returns the number of tuples."""
    by_comp: dict[tuple[int, int], dict[int, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for s in model.sessions.values():
        if s.kind == "lecture" and all(
            group_of(model.cohort_names[c]) == "M.Com" for c in s.cohort_ids
        ):
            by_comp[(s.course_id, s.component_id)][s.batch_id].append(s)
    groups: list[SyncInfo] = []
    for (_course, comp), batches in sorted(by_comp.items()):
        if len(batches) < 2:
            continue
        masks = [b[0].mask for b in batches.values()]
        if any(a & c for i, a in enumerate(masks) for c in masks[i + 1 :]):
            continue  # some student sits in two of them: they cannot run together
        rows = [sorted(b, key=lambda s: (-s.duration, s.index)) for b in batches.values()]
        tuples = []
        for k in range(min(len(r) for r in rows)):
            if len({r[k].duration for r in rows}) != 1:
                continue
            if which == "singles" and rows[0][k].duration != 1:
                continue
            tuples.append(tuple(r[k].id for r in rows))
        if tuples:
            groups.append(SyncInfo(-comp, f"sections {comp}", tuple(tuples), False, weight))
    model.sync_groups = tuple(model.sync_groups) + tuple(groups)
    return sum(len(g.tuples) for g in groups)


def regroup(model: Any, placements: list[Placed]) -> tuple[Any, dict[str, Any]]:
    """Regroup after placement (`saarini.domain.regroup`): the new model and what changed."""
    result = regroup_groups(model, placements)
    stats = {
        "codes_moved": len(result.moved),
        "students_moved": round(result.students_moved),
        "passes": result.passes,
        "cost_before": round(result.cost_before),
        "cost_after": round(result.cost_after),
    }
    return apply_groups(model, result), stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pickle")
    ap.add_argument("--label", default="base")
    ap.add_argument("--set", action="append", default=[], dest="sets")
    ap.add_argument("--seconds", type=float, default=240.0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--stored", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--keep", default="", help="write the placements to this pickle")
    ap.add_argument("--from", default="", dest="source", help="measure kept placements again")
    ap.add_argument("--sync", default="", choices=["", "all", "singles"])
    ap.add_argument("--sync-weight", type=int, default=100)
    ap.add_argument("--regroup", action="store_true")
    ap.add_argument("--polish", type=float, default=0.0, help="seconds of solving after regroup")
    args = ap.parse_args()
    with open(args.pickle, "rb") as f:
        data = pickle.load(f)
    model = data["model"]
    fields = {f.name for f in dataclasses.fields(model)}
    for item in args.sets:
        key, value = item.split("=", 1)
        if key == "max_gap_units":
            solver_build.MAX_GAP_UNITS = int(value) or 10**9
        elif key in model.weights:
            model.weights[key] = int(value)
        elif key in fields:
            setattr(model, key, type(getattr(model, key))(int(value)))
        else:
            model.weights[key] = int(value)  # an experimental weight
    row: dict[str, Any] = {
        "scenario": os.path.basename(args.pickle).removesuffix(".pickle"),
        "label": args.label,
        "sets": args.sets,
        "seconds": args.seconds,
        "seed": args.seed,
    }
    if args.sync:
        row["sync_tuples"] = add_section_sync(model, args.sync, args.sync_weight)
    placements: list[Placed]
    if args.stored:
        placements = [Placed(sid, d, p, None) for sid, (d, p) in data["placed"].items()]
        row["label"] = "stored"
        m = measure(model, placements)
        # halls are not kept in the pickle: hall findings are meaningless here
        for key in HALL_KEYS:
            m.pop(key)
        row.update(m)
    elif args.source:
        with open(args.source, "rb") as f:
            placements = pickle.load(f)
        row.update(measure(model, placements))
    else:
        started = time.perf_counter()
        req = SolveRequest(
            mode="keep_locked",
            time_limit=args.seconds,
            seed=args.seed,
            workers=min(8, os.cpu_count() or 4),
            allow_unplaced=model.allow_unplaced,
        )
        res = solve(model, req)
        row.update(
            status=res.status,
            objective=res.objective,
            bound=res.bound,
            wall_seconds=round(time.perf_counter() - started, 1),
            stats=res.stats,
        )
        placements = list(res.placements)
        row.update(measure(model, placements))
        if args.keep:
            with open(args.keep, "wb") as f:
                pickle.dump(placements, f)
    if args.regroup:
        started = time.perf_counter()
        new_model, stats = regroup(model, placements)
        after = measure(new_model, placements)
        if args.stored:
            for key in HALL_KEYS:
                after.pop(key)
        stats["seconds"] = round(time.perf_counter() - started, 1)
        row["regroup"] = {"stats": stats, **after}
        if args.polish > 0 and not args.stored:
            # the solver moves sessions again around the new groups, then one more regroup
            req = SolveRequest(
                mode="keep_locked",
                time_limit=args.polish,
                seed=args.seed,
                workers=min(8, os.cpu_count() or 4),
                allow_unplaced=model.allow_unplaced,
                hint={p.session_id: p for p in placements},
            )
            res = solver_build._solve_once(new_model, req, None, None, "polish", 0.0)  # pyright: ignore[reportPrivateUsage]
            if res.placements and len(res.unplaced) <= after["unplaced"]:
                placements = list(res.placements)
            row["polish"] = {"status": res.status, **measure(new_model, placements)}
            newer, stats2 = regroup(new_model, placements)
            row["polish_regroup"] = {"stats": stats2, **measure(newer, placements)}
    line = json.dumps(row, default=str)
    print(line)
    if args.out:
        with open(args.out, "a") as f:
            f.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
