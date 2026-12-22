"""Whole-department end-to-end scenarios, three set-ups for each of the odd and the even term, so
every one of the four semesters is generated three times.

The department as described by the office: M.Com 400 (Year 1) + 400 (X year) + 125 (1-year course);
MBA IB 80 + 80, HR 100 + 100 (juniors + seniors), BA 50 + 50. The three set-ups differ in how many
elective subjects the M.Com classes and the MBA classes offer. MBA BA has its practicals in Group A
and Group B (3 lecture + 1 practical credit = 5 periods booked, and so on); IB and HR have lectures
only, with an open elective in Semester III and an elective in Semester IV. Every name is made up.

Slow (about 3 minutes each, 20 minutes in all), so it runs only when `SAARINI_SCENARIOS=1`:
`SAARINI_SCENARIOS=1 uv run pytest tests/test_campus_scenarios.py -s`. Set
`SAARINI_SCENARIO_REPORT=<file>` to also write one JSON line per run, and
`SAARINI_SCENARIO_DUMP=<folder>` to keep each compiled model and its placements (a pickle, synthetic
data only) for `scripts/experiment_clustering.py`.
"""

from __future__ import annotations

import json
import os
import pickle
import random
from collections import Counter, defaultdict
from typing import Any

import pytest
from fastapi.testclient import TestClient

from saarini.io.workbook import build_workbook
from saarini.services.model_cache import get_compiled
from saarini.services.synth import generate
from tests.test_classes_offerings import TERM
from tests.test_mcom_import import XLSX
from tests.test_mcom_term import clashes_of, no_overlap_per_unit, world
from tests.test_solver import wait


def run_generate(c: TestClient, version: int, **kw: Any) -> dict[str, Any]:
    r = c.post("/api/solver/jobs", json={"version_id": version, **kw})
    assert r.status_code == 201, r.text
    job = wait(c, r.json()["id"], timeout=900)
    assert job["status"] == "done", job
    return job


pytestmark = pytest.mark.skipif(
    os.environ.get("SAARINI_SCENARIOS") != "1", reason="slow; set SAARINI_SCENARIOS=1 to run"
)

# (theory credits, practical credits) of the MBA BA core courses, as in the programme document
BA_CORE = {
    1: [(3, 1), (3, 1), (3, 1), (4, 0), (3, 1), (3, 1), (1, 1), (2, 0)],
    2: [(3, 1), (3, 1), (3, 1), (2, 2), (3, 1), (3, 1), (1, 1), (2, 0)],
    3: [(4, 0), (1, 1), (3, 1), (3, 1), (3, 1), (3, 1)],
    4: [(3, 1), (4, 0), (3, 1), (3, 1), (1, 1), (3, 1), (2, 0)],
}
# the open elective (Semester III) and elective (Semester IV) options of BA: (theory, practical)
BA_OPTIONS = [(3, 1), (3, 1), (4, 0), (3, 1), (3, 1), (2, 2), (0, 4), (3, 1), (3, 1), (4, 0)]

SCENARIOS = {
    # name: M.Com X-year electives, M.Com Year-1 electives, MBA elective options, seed
    "many-electives": dict(x=10, y=6, opts=5, seed=11),
    "some-electives": dict(x=7, y=5, opts=4, seed=22),
    "few-electives": dict(x=5, y=4, opts=3, seed=33),
}
PRACTICAL = {
    "mode": "parts",
    "parts": 2,
    "scope": "lecture_batch",
    "mix_cohorts": True,
    "cabin": False,
    "teacher_source": "lecture",
}


class Department:
    """Builds the MBA classes (which the synthetic M.Com workbook leaves out) through the API."""

    def __init__(self, c: TestClient, term: int, jun: int, sen: int, opts: int, seed: int) -> None:
        self.c, self.term, self.jun, self.sen = c, term, jun, sen
        # SAARINI_MBA_OPTIONS_MAX=2 asks "what if every MBA class offered at most 2 electives?"
        self.opts = min(opts, int(os.environ.get("SAARINI_MBA_OPTIONS_MAX", "99")))
        self.rng = random.Random(seed)
        self.programmes = {p["code"]: p["id"] for p in c.get("/api/programmes").json()}
        self.teachers = [
            c.post("/api/teachers", json={"full_name": f"Dr Demo MBA {i:02d}"}).json()["id"]
            for i in range(1, 41)
        ]
        self.n = 0
        self.cohorts: dict[str, int] = {}

    def teacher(self) -> int:
        self.n += 1
        return self.teachers[self.n % len(self.teachers)]

    def course(self, name: str, kind: str, lec: int, prac: int) -> int:
        r = self.c.post(
            "/api/courses",
            json={
                "name": f"Demo {name}",
                "code": f"{name}"[:30],
                "type": kind,
                "default_lecture_periods": lec,
                "default_practical_periods": prac,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def offering(
        self, cohort: int, course: int, lec: int, prac: int, elective: str | None = None
    ) -> None:
        term: dict[str, Any] = {"cohort": cohort}
        if elective:
            term["electives"] = [elective]
        audience = {"any": [term]}
        t = self.teacher()
        comps: list[dict[str, Any]] = []
        if lec:
            comps.append(
                {
                    "kind": "lecture",
                    "batches": [
                        {
                            "name": "Whole class",
                            "periods_per_week": lec,
                            "teacher_ids": [t],
                            "audience": audience,
                        }
                    ],
                }
            )
        if prac:
            comps.append(
                {
                    "kind": "practical",
                    "chain_batches": True,
                    "auto_group": {**PRACTICAL, "periods": prac},
                    "batches": [],
                }
            )
        r = self.c.post(
            f"/api/terms/{self.term}/offerings",
            json={"course_id": course, "audience": audience, "components": comps},
        )
        assert r.status_code == 201, r.text

    def mba_class(self, code: str, sem: int, size: int) -> int:
        r = self.c.post(
            f"/api/terms/{self.term}/cohorts",
            json={"programme_id": self.programmes[code], "semester": sem, "strength": size},
        )
        assert r.status_code == 201, r.text
        cohort = r.json()
        # MBA prefers the morning and afternoon (periods 1 to 6)
        window = {"earliest_period": 1, "latest_period": 6, "strength": "high"}
        r = self.c.patch(
            f"/api/cohorts/{cohort['id']}", json={"rev": cohort["rev"], "time_window": window}
        )
        assert r.status_code == 200, r.text
        self.cohorts[f"{code} {sem}"] = cohort["id"]
        return cohort["id"]

    def electives(self, cohort: int, sem: int, label: str, size: int, kind: str, ba: bool) -> None:
        # An option runs only with enough students (20), so the class is shared out in parts of at
        # least 20. BA Semester III has one open elective that everybody takes.
        n = 1 if (ba and sem == 3) else max(1, min(self.opts, size // 20))
        keys = [f"E{i}" for i in range(1, n + 1)]
        spare = size - 20 * n
        cuts = sorted(self.rng.randint(0, spare) for _ in range(n - 1))
        counts = [20 + b - a for a, b in zip([0, *cuts], [*cuts, spare], strict=True)]
        if n == 1:
            counts = [size]
        shapes = [BA_OPTIONS[i % len(BA_OPTIONS)] for i in range(n)] if ba else [(4, 0)] * n
        options, made = [], []
        for key, count, (lec, prac) in zip(keys, counts, shapes, strict=True):
            course = self.course(f"{label} {sem} {key}", kind, lec, prac)
            options.append({"key": key, "course_id": course, "enrolled": count})
            made.append((course, lec, prac, key))
        r = self.c.put(f"/api/cohorts/{cohort}/elective-options", json={"options": options})
        assert r.status_code == 200, r.text
        for course, lec, prac, key in made:
            self.offering(cohort, course, lec, prac, elective=key)

    def build(self, sizes: dict[str, tuple[int, int]]) -> None:
        for code, (jun_n, sen_n) in sizes.items():
            ba = code == "DMBA-BA"
            for sem, size in ((self.jun, jun_n), (self.sen, sen_n)):
                cohort = self.mba_class(code, sem, size)
                if ba:
                    for i, (lec, prac) in enumerate(BA_CORE[sem], 1):
                        course = self.course(f"{code} {sem}.{i}", "core", lec, prac)
                        self.offering(cohort, course, lec, prac)
                else:  # IB and HR: lectures only, 4 hours a week, seven courses a semester
                    cores = 7 if sem in (1, 2) else 6
                    for i in range(1, cores + 1):
                        course = self.course(f"{code} {sem}.{i}", "core", 4, 0)
                        self.offering(cohort, course, 4, 0)
                if sem in (3, 4):
                    kind = "open_elective" if sem == 3 else "elective"
                    self.electives(cohort, sem, f"{code} X", size, kind, ba)


def waits(model: Any, placed: dict[int, tuple[int, int]]) -> dict[str, Any]:
    """Per class: share of student-days with a wait over 2 free periods, and the free periods."""
    day_bits: dict[tuple[int, int], int] = defaultdict(int)
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            for k in range(s.duration):
                day_bits[(unit, day)] |= 1 << (start + k)
    per: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])  # days, over limit, idle, worst
    for (unit, _day), bits in day_bits.items():
        name = model.cohort_names[model.unit_cohort[unit]]
        run = best = idle = 0
        seen = False
        b = bits
        while b:
            if b & 1:
                best = max(best, run)
                idle += run
                run = 0
                seen = True
            elif seen:
                run += 1
            b >>= 1
        row = per[name]
        row[0] += 1
        row[1] += best > 2
        row[2] += idle
        row[3] = max(row[3], best)
    return {
        n: {
            "student_days": r[0],
            "over_limit_share": round(r[1] / r[0], 3),
            "free_periods_per_day": round(r[2] / r[0], 2),
            "worst_wait": r[3],
        }
        for n, r in sorted(per.items())
    }


def block_shapes(model: Any, placed: dict[int, tuple[int, int]]) -> dict[str, dict[str, int]]:
    """How each course sits in a student's week: sessions of one course that touch (same day,
    consecutive periods) join into one block. Counts, per programme group and weekly total T, the
    shapes seen (for example '2+2 on 2 days' is two blocks of two on different days)."""
    out: dict[str, Counter[str]] = defaultdict(Counter)
    by_unit_course: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            by_unit_course[(unit, s.course_id)].append((day, start, s.duration))
    for (unit, _course), items in by_unit_course.items():
        name = model.cohort_names[model.unit_cohort[unit]]
        group = "M.Com" if name.startswith("DMCOM") else "MBA"
        total = sum(d for _, _, d in items)
        blocks: list[tuple[int, int]] = []  # (day, length)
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
    return {k: dict(v.most_common()) for k, v in sorted(out.items())}


@pytest.mark.parametrize("even", [False, True], ids=["odd-term", "even-term"])
@pytest.mark.parametrize("name", list(SCENARIOS), ids=list(SCENARIOS))
def test_whole_department_scenario(admin: TestClient, name: str, even: bool) -> None:
    sc = SCENARIOS[name]
    jun, sen = (2, 4) if even else (1, 3)
    term = admin.post(
        "/api/terms",
        json={
            **TERM,
            "name": f"{name}-{'even' if even else 'odd'}",
            "parity": "even" if even else "odd",
            "start_month": 1 if even else 7,
            "end_month": 6 if even else 12,
            "start_year": 2027 if even else 2026,
            "end_year": 2027 if even else 2026,
        },
    ).json()["id"]
    data = build_workbook(
        generate(
            "mcom",
            sc["seed"],
            even=even,
            campus=True,
            x_electives=sc["x"],
            y_electives=sc["y"],
            no_mba=True,
        ).ordered()
    )
    r = admin.post(
        f"/api/imports/workbook/{term}/commit?skip_errors=true",
        files={"file": ("setup.xlsx", data, XLSX)},
    )
    assert r.status_code == 200, r.text
    dept = Department(admin, term, jun, sen, sc["opts"], sc["seed"])
    dept.build({"DMBA-IB": (80, 80), "DMBA-HR": (100, 100), "DMBA-BA": (50, 50)})
    # M.Com prefers the afternoon and evening (periods 4 to 10)
    for c in admin.get(f"/api/terms/{term}/cohorts").json():
        if c["display_name"].startswith("DMCOM"):
            window = {"earliest_period": 4, "latest_period": 10, "strength": "high"}
            r = admin.patch(
                f"/api/cohorts/{c['id']}", json={"rev": c["rev"], "time_window": window}
            )
            assert r.status_code == 200, r.text

    # lectures bigger than the biggest hall are split in two, as the office does with one button
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        first = get_compiled(ses, term)[0]
    too_big = {
        int(c["key"].split(":")[1])
        for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]
        if c["key"].startswith("no-hall:")
    }
    done: set[int] = set()
    for sid in sorted(too_big):
        s = first.sessions[sid]
        if s.component_id in done:
            continue
        done.add(s.component_id)
        r = admin.post(
            f"/api/offerings/{s.offering_id}/components/{s.component_id}/split-lecture",
            json={"parts": 2},
        )
        assert r.status_code == 200, r.text
    # the office presses "Rebuild groups" on Readiness after changing the lectures
    r = admin.post(f"/api/terms/{term}/tutorial-groups/sync", json={"rebuild": True})
    assert r.status_code == 200, r.text
    errors = [
        f"{c['key']}: {c.get('message') or c.get('title') or c}"
        for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]
        if c["severity"] == "error"
    ]
    assert errors == [], errors

    extra = os.environ.get("SAARINI_SCENARIO_WEIGHTS")  # e.g. "course_blocks=300,student_waits=100"
    if extra:
        cur = admin.get(f"/api/terms/{term}/solver-settings").json()
        weights = {
            **cur["weights"],
            **{k: int(v) for k, v in (x.split("=") for x in extra.split(","))},
        }
        r = admin.put(
            f"/api/terms/{term}/solver-settings",
            json={
                **{k: cur[k] for k in ("rev", "allow_unplaced", "capacity_tolerance", "seed")},
                "weights": weights,
            },
        )
        assert r.status_code == 200, r.text
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": name}).json()["id"]
    job = run_generate(admin, vid, budget_seconds=240)
    summary, ver = job["summary"], job["version_id"]
    model, index, placed = world(admin, term, ver)

    # ---- the numbers asked for
    size: Counter[str] = Counter()
    names = {c["id"]: c["display_name"] for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    for u in index.units:
        size[names[u.cohort_id]] += round(u.size)
    roman = {1: "I", 2: "II", 3: "III", 4: "IV"}
    want = {
        f"DMCOM2 Sem {roman[jun]}": 400,
        f"DMCOM2 Sem {roman[sen]}": 400,
        f"DMCOM1 Sem {roman[sen - 2]}": 125,
        f"DMBA-IB Sem {roman[jun]}": 80,
        f"DMBA-IB Sem {roman[sen]}": 80,
        f"DMBA-HR Sem {roman[jun]}": 100,
        f"DMBA-HR Sem {roman[sen]}": 100,
        f"DMBA-BA Sem {roman[jun]}": 50,
        f"DMBA-BA Sem {roman[sen]}": 50,
    }
    assert {k: size[k] for k in want} == want

    # ---- everything is placed, nothing clashes, nobody is in two places at once
    assert summary["unplaced"] == 0 and summary["clashes"] == 0, summary
    assert clashes_of(admin, ver) == []
    assert len(placed) == len(model.sessions)
    no_overlap_per_unit(model, placed)

    # ---- MBA BA: every practical in Group A and Group B, periods booked = theory + 2 x practical
    ba_ids = {i for i, n in names.items() if n.startswith("DMBA-BA")}
    by_course: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    groups: dict[int, set[str]] = defaultdict(set)
    for s in model.sessions.values():
        if set(s.cohort_ids) <= ba_ids:
            by_course[s.course_id][s.kind] += s.duration
            if s.kind == "practical":
                groups[s.course_id].add(
                    s.label.rsplit(" ", 2)[-2] + " " + s.label.rsplit(" ", 1)[-1]
                )
    practical_courses = 0
    for cid, kinds in by_course.items():
        if kinds["practical"]:
            practical_courses += 1
            assert kinds["practical"] % 2 == 0, "two groups, equal periods each"
            assert groups[cid] == {"Group A", "Group B"}, groups[cid]
    assert practical_courses >= 6

    mba_ids = {i for i, n in names.items() if n.startswith("DMBA")}
    report = {
        "scenario": name,
        "term": "even (II, IV)" if even else "odd (I, III)",
        "sessions": len(model.sessions),
        "mba_sessions": sum(
            1 for x in model.sessions.values() if all(c in mba_ids for c in x.cohort_ids)
        ),
        "mba_groups": len(
            {x.batch_id for x in model.sessions.values() if all(c in mba_ids for c in x.cohort_ids)}
        ),
        "unplaced": summary["unplaced"],
        "clashes": summary["clashes"],
        "warnings": summary["warnings"],
        "score": summary["score"],
        "waits": waits(model, placed),
        "blocks": block_shapes(model, placed),
    }
    print("SCENARIO", json.dumps(report))
    path = os.environ.get("SAARINI_SCENARIO_REPORT")
    if path:
        with open(path, "a") as f:
            f.write(json.dumps(report) + "\n")
    dump = os.environ.get("SAARINI_SCENARIO_DUMP")
    if dump:
        os.makedirs(dump, exist_ok=True)
        with open(os.path.join(dump, f"{name}-{'even' if even else 'odd'}.pickle"), "wb") as f:
            pickle.dump({"model": model, "placed": placed, "report": report}, f)
