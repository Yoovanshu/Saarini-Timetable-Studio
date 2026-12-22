"""Hall capacity is a baseline, not a ceiling: inside the tolerance a smaller hall is allowed but
visible and a little costly (soft), the solver prefers a hall that fits, below the tolerance it is
still a hard clash; new terms start at a 10 % tolerance; "Set up this term" uses the new intake
numbers. Synthetic "Demo" names only."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from saarini.api.rules import get_settings
from saarini.db.models.rules import DEFAULT_CAPACITY_TOLERANCE, SolverSettings
from saarini.domain.model import HallInfo, TeacherInfo, hall_fit_cost
from saarini.domain.options import placement_options
from saarini.domain.validator import Placed, validate
from saarini.services.term_setup import FALLBACK_SIZE, sample_size
from saarini.solver import objective
from saarini.solver.build import SolveRequest, solve_once
from tests.test_classes_offerings import TERM
from tests.test_validator import CLASS1, CLASS2, keys, make_model, sess, types


def halls(*seats: int) -> dict[int, HallInfo]:
    return {i: HallInfo(i, f"Demo Hall {i}", n, frozenset(), 1) for i, n in enumerate(seats, 1)}


# ------------------------------------------------------------------ the shared cost
def test_hall_fit_cost_is_the_old_term_when_the_hall_fits_and_a_soft_overflow_below() -> None:
    assert hall_fit_cost(25, 100, 100) == 0
    assert hall_fit_cost(25, 100, 150) == 25 * (50 * 4 // 150)  # the old over-fit term
    assert hall_fit_cost(25, 105, 100) == 25 * (2 + 5 * 8 // 105)
    assert hall_fit_cost(25, 120, 100) == 25 * (2 + 20 * 8 // 120)
    assert hall_fit_cost(0, 105, 100) == 0 and hall_fit_cost(25, 0, 100) == 0
    # a snug hall that fits always beats a smaller one
    assert hall_fit_cost(25, 105, 110) < hall_fit_cost(25, 105, 100)


# ------------------------------------------------------------------ the validator
def test_a_few_over_is_a_soft_issue_and_far_over_is_a_hard_clash() -> None:
    m = make_model(
        [sess(1, headcount=105), sess(2, CLASS2, (2,), headcount=120)],
        halls=halls(100, 100),
        capacity_tolerance=0.10,
    )
    r = validate(m, [Placed(1, 0, 1, 1), Placed(2, 1, 1, 2)])
    assert "hall-over:1" in keys(r) and "capacity:1" not in keys(r)
    over = next(i for i in r.issues if i.key == "hall-over:1")
    assert over.type == "hall_over" and over.severity == "info"  # the default weight is LOW
    assert over.cost == hall_fit_cost(m.weights["hall_fit"], 105, 100)
    assert over.fixes == ("change_hall",) and over.hall_ids == (1,)
    assert over.message == "DC1 L has 105 students in Demo Hall 1, which seats 100: a few over."
    # 120 students need at least 108 seats at 10 %: 100 is below that, still a hard clash
    assert "capacity:2" in keys(r) and "hall-over:2" not in keys(r)
    assert types(r)["capacity"] == "clash"
    assert r.clashes == 1


def test_zero_tolerance_keeps_the_hall_a_ceiling() -> None:
    m = make_model([sess(1, headcount=105)], halls=halls(100))
    r = validate(m, [Placed(1, 0, 1, 1)])
    assert "capacity:1" in keys(r) and "hall-over:1" not in keys(r)


def test_a_hall_that_fits_has_no_hall_over_issue() -> None:
    m = make_model([sess(1, headcount=105)], halls=halls(110), capacity_tolerance=0.10)
    assert "hall-over:1" not in keys(validate(m, [Placed(1, 0, 1, 1)]))


def test_the_options_list_marks_a_small_hall_as_a_warning() -> None:
    m = make_model([sess(1, headcount=105)], halls=halls(100, 110, 80), capacity_tolerance=0.10)
    opts = placement_options(m, [], 1, with_swaps=False)
    by_hall = {h.hall_id: h for h in opts.slots[0].halls}
    assert by_hall[2].status == "ok"
    assert by_hall[1].status == "warning" and by_hall[1].reasons[0].kind == "hall_over"
    assert by_hall[3].status == "clash" and by_hall[3].reasons[0].kind == "capacity"
    assert opts.slots[0].best_hall == 2  # the hall that fits is the suggestion


# ------------------------------------------------------------------ the solver
def one_slot_model(seats: tuple[int, ...], counts: tuple[int, ...], tol: float = 0.10) -> Any:
    masks = (CLASS1, CLASS2, 0b1000)
    sessions = [sess(i + 1, masks[i], (i + 1,), headcount=n) for i, n in enumerate(counts)]
    return make_model(
        sessions,
        halls=halls(*seats),
        days=(0,),
        periods=(1,),
        period_labels={1: "P1"},
        boundary_after={},
        unit_count=3,
        capacity_tolerance=tol,
        teachers={i: TeacherInfo(i, f"Dr Demo {i:03d}", f"Dr D{i:03d}") for i in (1, 2, 3)},
    )


def solved(m: Any) -> tuple[dict[int, Placed], Any]:
    res = solve_once(m, SolveRequest(time_limit=5, workers=2), None, None, "full", 0.0)
    assert res.status in ("optimal", "feasible") and not res.unplaced
    return {p.session_id: p for p in res.placements}, res


def test_the_solver_prefers_a_free_110_seat_hall_to_a_100_seat_hall() -> None:
    placed, _ = solved(one_slot_model((100, 110), (105,)))
    assert placed[1].hall_id == 2


def test_the_solver_uses_the_smaller_hall_when_the_bigger_one_is_taken() -> None:
    # both sessions meet in the one period and only one hall seats 105 or more: the other sits in
    # the 100-seater, a few over, with no clash and one soft issue (either may take the big hall:
    # the two choices cost the same)
    m = one_slot_model((100, 110), (110, 105))
    placed, _ = solved(m)
    assert sorted(p.hall_id for p in placed.values()) == [1, 2]  # type: ignore[type-var]
    r = validate(m, list(placed.values()))
    assert r.clashes == 0 and sum(1 for i in r.issues if i.type == "hall_over") == 1


def test_the_exact_objective_equals_the_cp_sat_cost_with_an_overflow_hall() -> None:
    m = one_slot_model((100, 112), (110, 105), tol=0.15)
    placed, res = solved(m)
    total, parts = objective.evaluate(m, placed)[0], objective.evaluate(m, placed)[1]
    assert res.status == "optimal" and total == round(res.objective)
    w = m.weights["hall_fit"]
    assert w > 0 and parts["hall_costs"] == hall_fit_cost(w, 105, 100) + hall_fit_cost(w, 110, 112)
    assert parts["hall_costs"] > 0


# ------------------------------------------------------------------ the default for new terms
def test_a_new_term_starts_at_ten_percent_and_an_existing_row_is_untouched(
    admin: TestClient,
) -> None:
    assert DEFAULT_CAPACITY_TOLERANCE == 0.10
    new = admin.post("/api/terms", json=TERM).json()["id"]
    assert admin.get(f"/api/terms/{new}/solver-settings").json()["capacity_tolerance"] == 0.10
    cur = admin.get(f"/api/terms/{new}/solver-settings").json()
    body = {k: cur[k] for k in ("rev", "weights", "allow_unplaced", "seed")}
    ok = admin.put(f"/api/terms/{new}/solver-settings", json={**body, "capacity_tolerance": 0.0})
    assert ok.status_code == 200 and ok.json()["capacity_tolerance"] == 0.0
    assert admin.get(f"/api/terms/{new}/solver-settings").json()["capacity_tolerance"] == 0.0

    # a row that already exists (as in every older term) is never changed by reading it
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert get_settings(ses, new).capacity_tolerance == 0.0


def test_the_column_default_and_the_pure_default_stay_zero() -> None:
    assert SolverSettings.__table__.c.capacity_tolerance.default.arg == 0.0  # type: ignore[union-attr]
    assert make_model([]).capacity_tolerance == 0.0


# ------------------------------------------------------------------ Set up this term
def test_set_up_uses_the_new_intake_numbers() -> None:
    assert sample_size("Demo International Business")[0] == 100
    assert sample_size("MBA IB")[0] == 100
    assert sample_size("Demo Human Resource")[0] == 100
    assert sample_size("Demo Business Analytics")[0] == 78
    assert sample_size("MBA BA")[0] == 78
    assert sample_size("Demo M.Com") == (400, (("A", 134), ("B", 133), ("C", 133)))
    assert sample_size("Demo Widgets") == (FALLBACK_SIZE, ()) and FALLBACK_SIZE == 60
