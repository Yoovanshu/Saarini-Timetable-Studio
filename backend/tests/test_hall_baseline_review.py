"""Review round 2 for the soft hall capacity: the suggested hall, the greedy and the tutorial
placer pick a hall that fits before a short one (and the largest short one when none fits), a
lecture split accepts a group a few over the biggest hall inside the tolerance, and a settings
PUT that omits the tolerance leaves it unchanged. Synthetic "Demo" names only."""

from __future__ import annotations

from fastapi.testclient import TestClient

from saarini.domain.model import hall_fit_order
from saarini.domain.options import placement_options
from saarini.solver.greedy import greedy
from tests.test_classes_offerings import TERM
from tests.test_hall_baseline import halls
from tests.test_mcom_term import add_halls, two_classes
from tests.test_validator import make_model, sess


def test_the_suggested_hall_is_one_that_fits_before_a_smaller_one() -> None:
    # 104 seats is 1 short (a warning); 108 fits: the 104 must not win as "snuggest"
    m = make_model([sess(1, headcount=105)], halls=halls(104, 108, 200), capacity_tolerance=0.10)
    opts = placement_options(m, [], 1, with_swaps=False)
    by_hall = {h.hall_id: h.status for h in opts.slots[0].halls}
    assert by_hall[1] == "warning" and by_hall[2] == "ok" and by_hall[3] == "ok"
    assert opts.slots[0].best_hall == 2  # the closest hall that fits


def test_hall_fit_order_takes_the_smallest_fit_then_the_largest_short_hall() -> None:
    assert sorted([100, 104, 108, 200], key=lambda c: hall_fit_order(c, 105)) == [
        108,
        200,
        104,
        100,
    ]


def test_the_greedy_seats_in_the_smallest_fit_or_else_the_largest_short_hall() -> None:
    m = make_model(
        [sess(1, headcount=105)], halls=halls(100, 104, 108, 200), capacity_tolerance=0.10
    )
    assert greedy(m, {})[1].hall_id == 3
    short = make_model([sess(1, headcount=105)], halls=halls(100, 104), capacity_tolerance=0.10)
    assert greedy(short, {})[1].hall_id == 2  # 104, the nearest to 105, not 100


def test_a_put_without_the_tolerance_leaves_it_unchanged(admin: TestClient) -> None:
    new = admin.post("/api/terms", json=TERM).json()["id"]
    url = f"/api/terms/{new}/solver-settings"
    cur = admin.get(url).json()
    assert cur["capacity_tolerance"] == 0.10
    body = {k: cur[k] for k in ("rev", "weights", "allow_unplaced", "seed")}
    ok = admin.put(url, json=body)  # no capacity_tolerance key
    assert ok.status_code == 200 and ok.json()["capacity_tolerance"] == 0.10
    assert admin.get(url).json()["capacity_tolerance"] == 0.10
    bad = admin.put(url, json={**body, "rev": ok.json()["rev"], "capacity_tolerance": 0.6})
    assert bad.status_code == 422


def _split(admin: TestClient, tolerance: float | None) -> list[str]:
    s = two_classes(admin)
    add_halls(admin, (54,))  # section B holds 56 students: 56 x 0.9 = 50.4 <= 54 at 10 %
    if tolerance is not None:
        cur = admin.get(f"/api/terms/{s['term']}/solver-settings").json()
        admin.put(
            f"/api/terms/{s['term']}/solver-settings",
            json={"rev": cur["rev"], "capacity_tolerance": tolerance},
        )
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]
    body = {
        "course_id": s["courses"]["H3"],
        "audience": {"any": [{"cohort": two}, {"cohort": one}]},
        "components": [
            {"kind": "lecture", "batches": [{"name": "Whole class", "periods_per_week": 3}]}
        ],
    }
    off = admin.post(f"/api/terms/{s['term']}/offerings", json=body).json()
    comp = off["components"][0]["id"]
    r = admin.post(f"/api/offerings/{off['id']}/components/{comp}/split-lecture", json={"parts": 2})
    assert r.status_code == 200, r.text
    return [b["name"] for b in r.json()["components"][0]["batches"]]


def test_split_lecture_accepts_a_group_a_few_over_the_biggest_hall(admin: TestClient) -> None:
    assert "Section B" in _split(admin, None)  # the new-term tolerance of 10 %


def test_split_lecture_refuses_that_group_with_no_tolerance(admin: TestClient) -> None:
    assert _split(admin, 0.0) == ["Group 1", "Group 2"]  # student codes instead of sections
