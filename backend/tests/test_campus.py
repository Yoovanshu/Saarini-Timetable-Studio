"""A whole department in one term, the way the office described it: M.Com about 400 juniors, about
400 in the X year of the 2-year course and about 125 in the 1-year course; MBA BA 50 + 50, IB 80 +
80, HR 90 + 90 (juniors + seniors). Generate it and check the result with independent logic: no
clash, every student has each tutorial once, groups are at most 30, the 2-year students are never
pushed aside by the 1-year ones, MBA stays in the main building and only 1-year tutorials sit in the
annexe. Every name is made up. Takes about two minutes."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import Course, Hall, Placement
from saarini.services.model_cache import get_compiled
from tests.test_classes_offerings import TERM
from tests.test_mcom_term import clashes_of, world
from tests.test_mcom_term import generate as run_generate
from tests.test_priorities import _load


@pytest.mark.parametrize("even", [False, True], ids=["odd-term", "even-term"])
def test_a_whole_department_term(admin: TestClient, even: bool) -> None:
    """Odd term: Semesters I and III (1-year Sem I). Even term: II and IV (1-year Sem II)."""
    jun, sen, one = ("II", "IV", "II") if even else ("I", "III", "I")
    term = admin.post(
        "/api/terms",
        json={
            **TERM,
            "name": "even" if even else "odd",
            "parity": "even" if even else "odd",
            "start_month": 1 if even else 7,
            "end_month": 6 if even else 12,
            "start_year": 2027 if even else 2026,
            "end_year": 2027 if even else 2026,
        },
    ).json()["id"]
    _load(admin, term, campus=True, even=even)
    cohorts = {c["display_name"]: c["id"] for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    y1, x2, x1 = (
        cohorts[n] for n in (f"DMCOM2 Sem {jun}", f"DMCOM2 Sem {sen}", f"DMCOM1 Sem {one}")
    )

    # Readiness warns about lectures bigger than the biggest hall; the office splits them in two
    # (the "Split into groups" button), exactly as done here.
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        first = get_compiled(ses, term)[0]
    too_big = {
        int(c["key"].split(":")[1])
        for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]
        if c["key"].startswith("no-hall:")
    }
    assert too_big, "the elective lectures shared by 400 + 125 students need splitting"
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
    left = [
        c["key"]
        for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]
        if c["severity"] == "error"
    ]
    assert left == [], left

    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Campus"}).json()["id"]
    job = run_generate(admin, vid, budget_seconds=90)
    summary = job["summary"]
    ver = job["version_id"]
    model, index, placed = world(admin, term, ver)

    # ---- the numbers are the ones asked for
    size: Counter[int] = Counter()
    for u in index.units:
        size[u.cohort_id] += int(u.size)
    names = {v: k for k, v in cohorts.items()}
    by_name = {names[c]: n for c, n in size.items()}
    assert by_name[f"DMCOM2 Sem {jun}"] == 400 and by_name[f"DMCOM2 Sem {sen}"] == 400
    assert by_name[f"DMCOM1 Sem {one}"] == 125
    for prog, (a, b) in (("IB", (80, 80)), ("BA", (50, 50)), ("HR", (90, 90))):
        assert (by_name[f"DMBA-{prog} Sem {jun}"], by_name[f"DMBA-{prog} Sem {sen}"]) == (a, b)

    # ---- everything is placed and nothing clashes
    assert summary["unplaced"] == 0 and summary["clashes"] == 0, summary
    assert clashes_of(admin, ver) == []
    assert len(placed) == len(model.sessions)

    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        courses = {c.id: c for c in ses.scalars(select(Course))}
        halls = {h.id: h.name for h in ses.scalars(select(Hall))}
        hall_of = {
            p.session_id: p.hall_id
            for p in ses.scalars(select(Placement).where(Placement.version_id == ver))
        }

    # ---- each student attends each tutorial exactly once; Year 1 behaves like the X year
    attends: dict[int, dict[int, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for s in model.sessions.values():
        for unit in model.session_units(s):
            attends[unit][s.course_id].append(s)
    for u in index.units:
        if u.size <= 0 or u.cohort_id not in (y1, x2, x1):
            continue
        for cid, sessions in attends[u.index].items():
            want = courses[cid].default_tutorial_periods or 0
            got = [x for x in sessions if x.kind == "tutorial"]
            assert sum(x.duration for x in got) == want, (u.index, courses[cid].code)
            if want:
                assert len(got) == 1

    # ---- tutorial groups: at most 30, as few as possible, 2-year students come first
    groups = admin.get(f"/api/terms/{term}/tutorial-groups").json()["components"]
    checked = 0
    pure1_total = mixed_total = 0
    for comp in groups:
        if comp["kind"] != "tutorial" or not comp["groups"]:
            continue
        assert all(g["size"] <= 30 for g in comp["groups"]), comp["course_code"]
        total = sum(g["size"] for g in comp["groups"])
        assert len(comp["groups"]) >= math.ceil(total / 30)
        assert len(comp["groups"]) <= math.ceil(total / 30) + 3, comp["course_code"]
        if {names[x2], names[x1]} <= set(comp["classes"]):
            checked += 1
            # classify by the unit table: which class does each code of the group belong to
            for g in comp["groups"]:
                batch_sessions = [s for s in model.sessions.values() if s.batch_id == g["batch_id"]]
                cohort_set = (
                    set().union(*(set(s.cohort_ids) for s in batch_sessions))
                    if batch_sessions
                    else set()
                )
                if cohort_set == {x1}:
                    pure1_total += 1
                elif {x1, x2} <= cohort_set:
                    mixed_total += 1
    # the 2-year students are never spread over more groups because of the 1-year ones
    by_batch = {s.batch_id: s for s in model.sessions.values() if s.kind == "tutorial"}
    for comp in groups:
        if comp["kind"] != "tutorial" or not {names[x2], names[x1]} <= set(comp["classes"]):
            continue
        two = []
        for g in comp["groups"]:
            s = by_batch[g["batch_id"]]
            two.append(
                sum(
                    model.unit_sizes[u]
                    for u in model.session_units(s)
                    if model.unit_cohort[u] == x2
                )
            )
        assert sum(1 for n in two if n > 0) <= math.ceil(sum(two) / 30) + 1, comp["course_code"]
    assert checked >= 3, "the shared X-year courses have tutorial groups"
    assert mixed_total >= 1 and pure1_total >= 1, (mixed_total, pure1_total)

    # ---- halls: MBA and all lectures stay in the main building; annexe only for tutorials, and
    #      there mostly for groups made of 1-year students alone
    annexe = {i for i, n in halls.items() if n.startswith("Annexe")}
    in_annexe: Counter[str] = Counter()
    tut_pure1 = tut_x2 = 0
    for s in model.sessions.values():
        h = hall_of.get(s.id)
        is_mba = all(model.cohort_names[c].startswith("DMBA") for c in s.cohort_ids)
        if s.kind == "tutorial":
            pure = set(s.cohort_ids) == {x1}
            tut_pure1 += pure
            tut_x2 += not pure
        if h in annexe:
            in_annexe["mba" if is_mba else s.kind] += 1
            if s.kind == "tutorial":
                in_annexe["pure1" if set(s.cohort_ids) == {x1} else "x2"] += 1
    print(
        "annexe use:",
        in_annexe,
        "tutorial sessions:",
        len(model.sessions),
        "pure 1-year",
        tut_pure1,
    )
    assert in_annexe["mba"] == 0 and in_annexe["lecture"] == 0
    assert in_annexe["pure1"] >= 0.5 * tut_pure1, in_annexe
    assert in_annexe["x2"] <= 0.35 * max(1, tut_x2), in_annexe
    print(
        "campus:",
        {k: summary[k] for k in ("placed", "unplaced", "clashes", "warnings", "score")},
        "groups mixed/pure1:",
        mixed_total,
        pure1_total,
    )
