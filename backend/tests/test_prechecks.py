"""Readiness pre-checks flag impossible setups (spec 10.3 and the Phase 3 'done when')."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_classes_offerings import setup_term


def offering(
    c: TestClient,
    term: int,
    course: int,
    cohort: int,
    periods: int,
    teachers: list[int],
    **batch: object,
) -> dict:
    body = {
        "course_id": course,
        "audience": {"any": [{"cohort": cohort}]},
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {
                        "name": "Whole class",
                        "periods_per_week": periods,
                        "teacher_ids": teachers,
                        **batch,
                    }
                ],
            }
        ],
    }
    r = c.post(f"/api/terms/{term}/offerings", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def keys(c: TestClient, term: int) -> dict[str, str]:
    data = c.get(f"/api/terms/{term}/precheck").json()
    return {k["key"].split(":")[0]: k["message"] for k in data["checks"]}


def test_clean_setup_is_ready(admin: TestClient) -> None:
    s = setup_term(admin)
    admin.post("/api/halls", json={"name": "Hall 1", "capacity": 80})
    c = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 1, "strength": 60},
    ).json()
    offering(admin, s["term"], s["courses"]["C1"], c["id"], 3, [s["t1"]])
    data = admin.get(f"/api/terms/{s['term']}/precheck").json()
    assert data["errors"] == 0 and data["ready"] is True
    assert data["counts"]["sessions"] == 2 and data["counts"]["classes"] == 1


def test_impossible_cases_are_flagged(admin: TestClient) -> None:
    s = setup_term(admin)
    admin.post("/api/halls", json={"name": "Small hall", "capacity": 30})
    big = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 3, "strength": 90},
    ).json()
    small = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mcom"], "semester": 1, "strength": 20},
    ).json()
    offering(admin, s["term"], s["courses"]["C1"], big["id"], 2, [s["t1"]])  # too big for any hall
    # teacher 2 is unavailable all week except Monday P1, but teaches 4 periods
    grid = {str(d): {str(p): "unavailable" for p in range(1, 11)} for d in range(5)}
    grid["0"].pop("1")
    admin.put(f"/api/availability/teacher/{s['t2']}", json={"rev": 0, "grid": grid})
    offering(admin, s["term"], s["courses"]["C2"], small["id"], 4, [s["t2"]])
    # two pinned sessions for the same teacher at the same time
    t3 = admin.post("/api/teachers", json={"full_name": "Demo Teacher 003"}).json()["id"]
    pin = [{"day": 1, "start_period": 3}]
    offering(admin, s["term"], s["courses"]["F3"], small["id"], 1, [t3], pins=pin)
    offering(admin, s["term"], s["courses"]["F5"], small["id"], 1, [t3], pins=pin)
    offering(admin, s["term"], s["courses"]["I5"], small["id"], 1, [])  # TBA
    found = keys(admin, s["term"])
    assert "biggest hall seats 30" in found["no-hall"]
    assert "available for only 1" in found["teacher-time"]
    assert "no-start" in found
    assert "same teacher" in found["pin-clash"]
    assert "no teacher yet" in found["tba"]
    assert admin.get(f"/api/terms/{s['term']}/precheck").json()["ready"] is False


def test_class_with_no_offerings_warns(admin: TestClient) -> None:
    s = setup_term(admin)
    admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 1, "strength": 40},
    )
    found = keys(admin, s["term"])
    assert "no courses" in found["no-offerings"]


def test_cabin_sessions_need_no_hall_and_oversize_groups_are_an_error() -> None:
    from saarini.domain.prechecks import run_prechecks
    from tests.test_validator import make_model, sess

    cabin = sess(1, headcount=500, hall_optional=True)
    assert not [c for c in run_prechecks(make_model([cabin])) if c.key.startswith("no-hall")]
    plain = sess(2, headcount=500)
    assert any(c.key == "no-hall:2" for c in run_prechecks(make_model([plain])))
    big = sess(3, headcount=31, max_group_size=30, auto_group=True)
    checks = run_prechecks(make_model([big]))
    assert any(c.key == "group-size:3" and c.severity == "error" for c in checks)
    assert not any(c.key.startswith("group-size") for c in run_prechecks(make_model([sess(4)])))


def test_clique_lower_bound_and_the_week_check() -> None:
    from saarini.domain.prechecks import clique_lower_bound, run_prechecks
    from tests.test_validator import SEC_A, SEC_B, make_model, sess

    # three batches that share students pairwise: 3 + 4 + 5 = 12 periods
    a = sess(1, SEC_A, (), duration=3)
    b = sess(2, SEC_A, (), duration=4)
    c = sess(3, SEC_A | SEC_B, (), duration=5)
    apart = sess(4, SEC_B, (), duration=9)  # shares nothing with a or b (but does with c)
    m = make_model([a, b, c, apart])
    need, ids = clique_lower_bound(m)
    assert need == 14 and ids == [3, 4]  # c with apart: 5 + 9; the greedy picks the biggest
    assert not [k for k in run_prechecks(m) if k.key.startswith("clique")]  # 14 of 50: fine
    # a week of 4 days x 2 periods cannot hold 12 periods that all clash
    tight = make_model(
        [sess(i, SEC_A, (), duration=1) for i in range(1, 13)],
        days=(0, 1, 2, 3),
        periods=(1, 2),
        period_labels={1: "P1", 2: "P2"},
        boundary_after={},
    )
    need, ids = clique_lower_bound(tight)
    assert need == 12 and len(ids) == 12
    errors = [k for k in run_prechecks(tight) if k.key.startswith("clique:")]
    assert errors and errors[0].severity == "error" and "12 periods" in errors[0].message
    assert "the week has 8" in errors[0].message


def test_very_tight_warning_only_for_automatic_groups() -> None:
    from saarini.domain.prechecks import run_prechecks
    from tests.test_validator import SEC_A, make_model, sess

    def model(auto: bool):  # type: ignore[no-untyped-def]
        return make_model(
            [sess(i, SEC_A, (), duration=1, auto_group=auto) for i in range(1, 8)],
            days=(0, 1, 2, 3),
            periods=(1, 2),
            period_labels={1: "P1", 2: "P2"},
            boundary_after={},
        )

    assert any(k.key.startswith("clique-tight") for k in run_prechecks(model(True)))
    assert not any(k.key.startswith("clique") for k in run_prechecks(model(False)))


def test_department_unavailable_cells_shrink_the_week() -> None:
    from saarini.domain.prechecks import run_prechecks
    from tests.test_validator import SEC_A, make_model, sess

    m = make_model(
        [sess(i, SEC_A, (), duration=1) for i in range(1, 7)],
        days=(0, 1),
        periods=(1, 2, 3, 4),
        period_labels={p: f"P{p}" for p in range(1, 5)},
        boundary_after={},
        department_unavailable=frozenset({(0, 1), (0, 2), (0, 3)}),
    )
    assert any(k.key.startswith("clique:") for k in run_prechecks(m))  # 6 > 8 - 3


def test_class_semester_must_match_the_term_parity(admin: TestClient) -> None:
    """Semesters I and III run in an odd term, II and IV in an even one: a class in the wrong
    one gets a warning (never an error: the department may have a reason)."""
    s = setup_term(admin)
    parity = admin.get(f"/api/terms/{s['term']}").json()["parity"]
    right, wrong = (1, 2) if parity == "odd" else (2, 1)
    admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": right, "strength": 40},
    )
    assert "semester-parity" not in keys(admin, s["term"])
    admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mcom"], "semester": wrong, "strength": 40},
    )
    found = keys(admin, s["term"])
    assert f"semester {wrong}" in found["semester-parity"]
    data = admin.get(f"/api/terms/{s['term']}/precheck").json()
    assert [c["severity"] for c in data["checks"] if c["key"].startswith("semester-parity")] == [
        "warning"
    ]


def test_a_practical_only_course_with_automatic_groups_is_not_flagged(admin: TestClient) -> None:
    """A part made automatically gets its groups at Generate: no "nothing set up" warning for it."""
    s = setup_term(admin)
    cohort = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 1, "strength": 40},
    ).json()
    course = admin.post(
        "/api/courses",
        json={
            "code": "DPR1",
            "name": "Demo Practical Only",
            "default_lecture_periods": 0,
            "default_tutorial_periods": 0,
            "default_practical_periods": 4,
            "programme_hints": [{"programme_id": s["mba"], "semester": 1}],
        },
    ).json()
    plan = admin.get(
        f"/api/terms/{s['term']}/course-plan", params={"cohort_id": cohort["id"]}
    ).json()
    row = next(r for r in plan["rows"] if r["code"] == "DPR1")
    res = admin.post(
        f"/api/terms/{s['term']}/course-plan/commit",
        json={
            "cohort_id": cohort["id"],
            "rows": [
                {
                    "course_id": course["id"],
                    "class_ids": row["class_ids"],
                    "who": row["who"],
                    "lecture_groups": row["lecture_groups"],
                }
            ],
        },
    )
    assert res.status_code == 200, res.text
    found = keys(admin, s["term"])
    assert "no-batches" not in found
