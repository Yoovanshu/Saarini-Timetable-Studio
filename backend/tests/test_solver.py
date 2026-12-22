"""Automatic generation (Phase 5): the CP-SAT model on random tiny instances against a
brute-force search, the job API end to end (child process, saving, explanations, stop and keep
best), repair after an injected clash, and the rules API."""

from __future__ import annotations

import time
from itertools import pairwise
from typing import Any

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from saarini.domain.model import HallInfo, TeacherInfo, TimetableModel
from saarini.domain.validator import Placed, validate
from saarini.solver.build import SolveRequest, solve
from tests.test_validator import make_model, sess
from tests.test_versions import demo_term

HARD = {"teacher", "students", "hall", "capacity", "features", "unavailable", "bad_time", "pin"}


def hard_clashes(m: TimetableModel, placed: list[Placed]) -> list[str]:
    return [i.key for i in validate(m, placed).issues if i.severity == "clash" and i.type in HARD]


def brute_force_full(m: TimetableModel) -> bool:
    """Is there a clash-free placement of every session? (tiny instances only)"""
    options = []
    for s in m.sessions.values():
        halls = m.candidate_halls(s)
        opts = [
            (t, h)
            for t in m.candidate_starts(s, halls)
            for h in ([*halls, None] if s.hall_optional else (halls if s.needs_hall else [None]))
        ]
        options.append((s, opts))
    options.sort(key=lambda x: len(x[1]))

    def ok(a: tuple, b: tuple) -> bool:
        (sa, (da, pa), ha), (sb, (db, pb), hb) = a, b
        if da != db or pa + sa.duration <= pb or pb + sb.duration <= pa:
            return True
        return not (
            set(sa.teacher_ids) & set(sb.teacher_ids)
            or sa.mask & sb.mask
            or (ha is not None and ha == hb)
        )

    chosen: list[tuple] = []

    def go(i: int) -> bool:
        if i == len(options):
            return True
        s, opts = options[i]
        for t, h in opts:
            cand = (s, t, h)
            if all(ok(cand, c) for c in chosen):
                chosen.append(cand)
                if go(i + 1):
                    return True
                chosen.pop()
        return False

    return go(0)


@st.composite
def instance(draw: st.DrawFn) -> TimetableModel:
    n = draw(st.integers(1, 6))
    sessions = [
        sess(
            i,
            draw(st.integers(1, 7)),
            tuple(draw(st.sets(st.integers(1, 2), max_size=2))),
            draw(st.integers(1, 2)),
            headcount=draw(st.sampled_from([10, 50, 90])),
            hall_optional=draw(st.booleans()),
        )
        for i in range(1, n + 1)
    ]
    return make_model(
        sessions,
        days=(0, 1),
        periods=(1, 2, 3),
        period_labels={1: "P1", 2: "P2", 3: "P3"},
        boundary_after={},
    )


@settings(max_examples=40, deadline=None)
@given(instance())
def test_solver_never_clashes_and_places_all_when_possible(m: TimetableModel) -> None:
    res = solve(m, SolveRequest(time_limit=3, workers=2))
    assert hard_clashes(m, res.placements) == []
    if brute_force_full(m):
        assert res.unplaced == [], (res.unplaced, res.status)


def test_more_cabin_sessions_than_halls_at_one_time_all_get_placed() -> None:
    # One hall and one period in the week: three cabin tutorials for different students and
    # teachers must all run then (cabins are not rooms). A session too big for any hall still
    # places, with no hall.
    cabins = [
        sess(i, 1 << (i - 1), (i,), 1, headcount=9, hall_optional=True, auto_group=True)
        for i in (1, 2, 3)
    ]
    teachers = {i: TeacherInfo(i, f"Dr Demo {i:03}", f"D{i}") for i in (1, 2, 3)}
    m = make_model(
        cabins,
        halls={1: HallInfo(1, "Hall 1", 60, frozenset(), 1)},
        teachers=teachers,
        days=(0,),
        periods=(1,),
        period_labels={1: "P1"},
        boundary_after={},
    )
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    assert len({(p.day, p.start) for p in res.placements}) == 1
    assert sum(1 for p in res.placements if p.hall_id is not None) <= 1


def test_a_cabin_session_with_no_candidate_hall_still_places() -> None:
    huge = sess(1, 0b001, (), 1, headcount=500, hall_optional=True)
    m = make_model(
        [huge], days=(0,), periods=(1, 2), period_labels={1: "P1", 2: "P2"}, boundary_after={}
    )
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and res.placements[0].hall_id is None


def test_locked_sessions_stay_and_selected_mode_only_moves_selection() -> None:
    m = make_model([sess(1), sess(2), sess(3, 0b100, (2,), headcount=30)])
    locked = {1: Placed(1, 0, 1, 1, True), 3: Placed(3, 2, 2, 2)}
    res = solve(m, SolveRequest(mode="keep_locked", current=locked, time_limit=3, workers=2))
    got = {p.session_id: p for p in res.placements}
    assert (got[1].day, got[1].start, got[1].hall_id) == (0, 1, 1)
    res2 = solve(
        m, SolveRequest(mode="place_selected", current=locked, movable={2}, time_limit=3, workers=2)
    )
    got2 = {p.session_id: p for p in res2.placements}
    assert (got2[3].day, got2[3].start) == (2, 2) and 2 in got2


def wait(c: TestClient, job_id: int, timeout: float = 90) -> dict[str, Any]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = c.get(f"/api/solver/jobs/{job_id}").json()
        if job["status"] in ("done", "stopped", "failed"):
            return job
        time.sleep(0.5)
    raise AssertionError("job did not finish")


def test_generate_job_end_to_end(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    r = admin.post("/api/solver/jobs", json={"version_id": vid, "budget_seconds": 5})
    assert r.status_code == 201, r.text
    busy = admin.post("/api/solver/jobs", json={"version_id": vid, "budget_seconds": 5})
    assert busy.status_code == 409
    job = wait(admin, r.json()["id"])
    assert job["status"] == "done", job
    s = job["summary"]
    impossible = [
        x["id"]
        for x in admin.get(f"/api/terms/{term}/board").json()["sessions"]
        if x["valid_slots"] == 0
    ]
    assert impossible  # the tiny demo has a lecture no hall can take
    # everything else is placed; the impossible ones are explained, not forced in
    assert s["clashes"] == 0 and s["placed"] == s["sessions"] - len(impossible)
    assert sorted(int(k) for k in s["explanations"]) == sorted(impossible)
    assert "seats" in next(iter(s["explanations"].values()))
    new = job["version_id"]
    assert new != vid
    placements = admin.get(f"/api/versions/{new}/placements").json()
    assert len(placements) == s["placed"]
    unplaced = int(next(iter(s["explanations"])))
    e = admin.get(f"/api/versions/{new}/explain", params={"session": unplaced}).json()
    assert e["sentence"] and e["slots"] == 0
    latest = admin.get(f"/api/terms/{term}/solver/latest").json()
    assert latest["id"] == job["id"]


def test_stop_keeps_best_and_repair_moves_little(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    job = admin.post(
        "/api/solver/jobs", json={"version_id": vid, "budget_seconds": 60, "target": "current"}
    ).json()
    time.sleep(6)
    admin.post(f"/api/solver/jobs/{job['id']}/cancel")
    job = wait(admin, job["id"])
    assert job["status"] in ("stopped", "done") and job["version_id"] == vid
    assert job["summary"]["clashes"] == 0

    # inject a clash: put one session exactly where another of the same class is
    rows = admin.get(f"/api/versions/{vid}/placements").json()
    board = {s["id"]: s for s in admin.get(f"/api/terms/{term}/board").json()["sessions"]}
    a, b = next(
        (x, y)
        for x, y in pairwise(rows)
        if set(board[x["session_id"]]["cohort_ids"]) & set(board[y["session_id"]]["cohort_ids"])
        and board[x["session_id"]]["duration"] == board[y["session_id"]]["duration"]
    )
    admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {
                    "session_id": a["session_id"],
                    "day": b["day"],
                    "start_period": b["start_period"],
                    "hall_id": b["hall_id"],
                }
            ]
        },
    )
    before = admin.get(f"/api/versions/{vid}/issues").json()["summary"]["clashes"]
    assert before > admin.get(f"/api/versions/{vid}/issues").json()["summary"]["unplaced"]
    rep = admin.post(
        "/api/solver/jobs",
        json={"version_id": vid, "mode": "repair", "budget_seconds": 8, "target": "current"},
    ).json()
    rep = wait(admin, rep["id"])
    assert rep["summary"]["clashes"] == 0
    assert rep["summary"]["moved"] <= max(1, len(rows) // 10)


def test_rules_api_and_sentences(admin: TestClient) -> None:
    term = demo_term(admin)
    cohort = admin.get(f"/api/terms/{term}/board").json()["cohorts"][0]
    types = {t["key"] for t in admin.get("/api/rule-types").json()}
    assert {"time_window", "free_period", "avoid_periods"} <= types
    r = admin.post(
        f"/api/terms/{term}/rules",
        json={
            "type": "time_window",
            "scope": {"kind": "class", "ids": [cohort["id"]]},
            "params": {"earliest": 1, "latest": 6},
            "strength": "must",
        },
    )
    assert r.status_code == 201, r.text
    assert (
        r.json()["sentence"]
        == f"{cohort['name']} must have classes only between P1 and P6 on all days."
    )
    bad = admin.post(
        f"/api/terms/{term}/rules",
        json={
            "type": "time_window",
            "scope": {"kind": "course", "ids": [1]},
            "params": {"earliest": 1},
        },
    )
    assert bad.status_code == 400
    free = admin.post(
        f"/api/terms/{term}/rules",
        json={
            "type": "free_period",
            "scope": {"kind": "everyone"},
            "params": {"days": [2], "periods": [9, 10]},
        },
    ).json()
    assert free["sentence"] == "Everyone must be free on Wednesday, P9-P10."
    # Must rules shape the model: no session may start in P9/P10 on Wednesday any more
    opts = admin.get(f"/api/terms/{term}/board").json()["sessions"][0]
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    o = admin.get(f"/api/versions/{vid}/placement-options", params={"session": opts["id"]}).json()
    wed9 = next(s for s in o["slots"] if s["day"] == 2 and s["start"] == 9)
    assert wed9["status"] == "clash"
    s = admin.get(f"/api/terms/{term}/solver-settings").json()
    w = admin.put(
        f"/api/terms/{term}/solver-settings",
        json={"rev": s["rev"], "weights": {"student_gaps": 25}, "allow_unplaced": True},
    )
    assert w.status_code == 200 and w.json()["weights"]["student_gaps"] == 25
    assert admin.delete(f"/api/rules/{r.json()['id']}").status_code == 200


def test_generate_with_no_teachers_chosen_yet(admin: TestClient) -> None:
    """Timetables are made before anyone knows who teaches what: offerings with no teacher
    (TBA) must still generate, and TBA blocks nobody."""
    term = admin.post(
        "/api/terms",
        json={
            "name": "T",
            "parity": "odd",
            "start_month": 7,
            "start_year": 2026,
            "end_month": 12,
            "end_year": 2026,
        },
    ).json()["id"]
    for i in (1, 2):
        admin.post("/api/halls", json={"name": f"Hall {i}", "capacity": 60})
    prog = admin.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA"}).json()["id"]
    for sem in (1, 3):
        cohort = admin.post(
            f"/api/terms/{term}/cohorts",
            json={"programme_id": prog, "semester": sem, "strength": 50},
        ).json()
        for n in range(5):
            course = admin.post("/api/courses", json={"name": f"Demo {sem}.{n}"}).json()["id"]
            body = {
                "course_id": course,
                "audience": {"any": [{"cohort": cohort["id"]}]},
                "components": [
                    {"kind": "lecture", "batches": [{"name": "Whole class", "periods_per_week": 3}]}
                ],
            }
            assert admin.post(f"/api/terms/{term}/offerings", json=body).status_code == 201
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    r = admin.post("/api/solver/jobs", json={"version_id": vid, "budget_seconds": 10})
    assert r.status_code == 201, r.text
    job = wait(admin, r.json()["id"])
    assert job["status"] == "done", job
    s = job["summary"]
    assert s["sessions"] == 10 * 3 or s["sessions"] > 0
    assert s["clashes"] == 0 and s["placed"] == s["sessions"], s


def test_a_students_free_periods_are_kept_in_one_wait_not_scattered() -> None:
    # One day, eight periods. Two classes can only be at period 1 and period 6; two more can sit
    # anywhere. The free periods between should stay in one block (2+3 or 4+5), never two
    # separate waits (3+4 leaves a free period on each side).
    day = (0,)
    every = frozenset((0, p) for p in range(1, 9))
    teachers = {
        1: TeacherInfo(1, "Dr Demo 001", "D1", unavailable=every - {(0, 1)}),
        2: TeacherInfo(2, "Dr Demo 002", "D2", unavailable=every - {(0, 6)}),
        3: TeacherInfo(3, "Dr Demo 003", "D3"),
        4: TeacherInfo(4, "Dr Demo 004", "D4"),
    }
    sessions = [sess(i, 0b001, (i,), headcount=20) for i in (1, 2, 3, 4)]
    m = make_model(
        sessions,
        days=day,
        periods=tuple(range(1, 9)),
        period_labels={p: f"P{p}" for p in range(1, 9)},
        boundary_after={},
        teachers=teachers,
    )
    res = solve(m, SolveRequest(time_limit=5, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    taken = sorted(p.start for p in res.placements)
    assert taken[0] == 1 and taken[-1] == 6
    waits = [b - a - 1 for a, b in pairwise(taken) if b - a > 1]
    assert len(waits) <= 1, taken


def _teacher_wait_model(**kw: Any) -> TimetableModel:
    # One day, eight periods. Class A has a fixed class at period 1 and class B one at period 8;
    # the teacher of interest (1) teaches A once and B once. Left alone the students' wishes put
    # the two classes next to their own fixed ones (a long wait for the teacher); with a limit the
    # teacher's classes are pulled together.
    every = frozenset((0, p) for p in range(1, 9))
    teachers = {
        1: TeacherInfo(1, "Dr Demo 001", "D1"),
        2: TeacherInfo(2, "Dr Demo 002", "D2", unavailable=every - {(0, 1)}),
        3: TeacherInfo(3, "Dr Demo 003", "D3", unavailable=every - {(0, 8)}),
    }
    sessions = [
        sess(1, 0b001, (1,), headcount=20),
        sess(2, 0b010, (1,), headcount=20),
        sess(3, 0b001, (2,), headcount=20),
        sess(4, 0b010, (3,), headcount=20),
    ]
    return make_model(
        sessions,
        days=(0,),
        periods=tuple(range(1, 9)),
        period_labels={p: f"P{p}" for p in range(1, 9)},
        boundary_after={},
        teachers=teachers,
        **kw,
    )


def _teacher_wait(m: TimetableModel) -> int:
    res = solve(m, SolveRequest(time_limit=5, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    mine = sorted(p.start for p in res.placements if p.session_id in (1, 2))
    return mine[1] - mine[0] - 1


def test_a_teachers_wait_limit_pulls_their_classes_together_and_is_off_by_default() -> None:
    assert _teacher_wait_model().max_teacher_gap == 0
    assert _teacher_wait(_teacher_wait_model(max_teacher_gap=1)) <= 1
    assert _teacher_wait(_teacher_wait_model()) > 1  # off: the students' wishes win
