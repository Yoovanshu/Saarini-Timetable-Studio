"""Teachers' runs of consecutive periods, a soft day cap, and the two class goals "one hall" and
"balanced days": exact evaluator numbers on hand-made models, the validator's clash and notes,
the CP-SAT build against the evaluator (parity), the hard cap forcing a break, and the API
(settings, rule types, "must" refused, the loader, the term clone). Every name and number here is
made up.

Covers: domain/teacher_runs.py, solver/objective.py, solver/build.py (_teacher_runs, _one_hall,
_balance_days, the day cap in _limits), solver/greedy.py, domain/validator.py, api/rules.py,
services/{model_loader,term_clone}.py.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from saarini.domain.model import (
    DEFAULT_WEIGHTS,
    CohortInfo,
    Pin,
    TeacherInfo,
    TimetableModel,
)
from saarini.domain.rule_compile import UnitRef, compile_rules
from saarini.domain.rules import RULE_TYPES, describe
from saarini.domain.teacher_runs import break_after, run_lengths, segments
from saarini.domain.validator import Placed, validate
from saarini.services.model_loader import load_model
from saarini.solver import objective
from saarini.solver.build import SolveRequest, solve, solve_once
from saarini.solver.greedy import greedy
from tests.test_solver import instance
from tests.test_validator import make_model, sess
from tests.test_versions import demo_term

CLASS_1, CLASS_2 = 0b011, 0b100  # as in test_validator


def place(*cells: tuple[int, int, int, int | None]) -> dict[int, Placed]:
    """(session id, day, start, hall) -> placements."""
    return {sid: Placed(sid, d, p, h) for sid, d, p, h in cells}


def teacher_model(n: int, **kw: Any) -> TimetableModel:
    """`n` one-period sessions of teacher 1 for n different classes; one day of ten periods,
    lunch after P4, a short break after P2 (the defaults of `make_model`)."""
    ses = [sess(i, 0b001 << (i - 1), (1,), headcount=20) for i in range(1, n + 1)]
    return make_model(
        ses,
        days=(0,),
        unit_count=n,
        unit_sizes=(30.0,) * n,
        unit_cohort=(1,) * n,
        **kw,
    )


def runs_cost(model: TimetableModel, starts: list[int]) -> int:
    placed = place(*[(i, 0, p, 1) for i, p in enumerate(starts, start=1)])
    return objective.evaluate(model, placed)[1]["teacher_runs"]


# ------------------------------------------------------------------------------ the helpers
def test_run_lengths_and_lunch() -> None:
    m = teacher_model(1)
    assert segments(m) == [[0, 1, 2, 3], [4, 5, 6, 7, 8, 9]]
    hard = 1 << 4  # lunch after period 4 in the period-number view
    bits = sum(1 << p for p in (3, 4, 5, 6))  # P3, P4 | P5, P6
    assert run_lengths(bits, hard) == [2, 2]
    assert run_lengths(sum(1 << p for p in (2, 3, 4)), hard) == [3]  # P2-P4, lunch ends it
    assert run_lengths(sum(1 << p for p in (1, 2, 3, 6, 7)), hard) == [3, 2]
    assert run_lengths(0, hard) == []


def test_break_after_never_exceeds_the_hard_cap() -> None:
    assert break_after(teacher_model(1, teacher_break_after=4, teacher_run_max=2)) == 2
    assert break_after(teacher_model(1, teacher_break_after=2, teacher_run_max=4)) == 2
    assert break_after(teacher_model(1, teacher_break_after=0, teacher_run_max=4)) == 0
    assert break_after(teacher_model(1, teacher_break_after=3)) == 3


# ------------------------------------------------------------------------------ the evaluator
def test_runs_of_one_to_five_periods_cost_the_extra_periods() -> None:
    weight = DEFAULT_WEIGHTS["teacher_runs"]
    m = teacher_model(5, teacher_break_after=2)
    # P5.. is after lunch and has no boundary until P10: plain runs of 1 to 5
    got = [runs_cost(replace(m), list(range(5, 5 + n))) for n in range(1, 6)]
    assert got == [0, 0, weight, 2 * weight, 3 * weight]
    # a run of 5 is cheaper with a bigger allowance, and free when the setting is off
    assert runs_cost(teacher_model(5, teacher_break_after=4), [5, 6, 7, 8, 9]) == weight
    assert runs_cost(teacher_model(5), [5, 6, 7, 8, 9]) == 0


def test_lunch_breaks_a_run_but_a_short_break_does_not() -> None:
    weight = DEFAULT_WEIGHTS["teacher_runs"]
    m = teacher_model(4, teacher_break_after=2)
    assert runs_cost(m, [3, 4, 5, 6]) == 0  # two hours before and after lunch: two runs of 2
    assert runs_cost(teacher_model(5, teacher_break_after=2), [2, 3, 4, 5, 6]) == weight  # 3 + 2
    assert runs_cost(m, [1, 2, 3, 4]) == 2 * weight  # the short break after P2 is no break
    assert runs_cost(m, [1, 2, 4, 5]) == 0  # a free P3: two runs of 2
    # two days are counted apart
    placed = place((1, 0, 5, 1), (2, 0, 6, 1), (3, 1, 5, 1), (4, 1, 6, 1))
    m2 = replace(m, days=(0, 1))
    assert objective.evaluate(m2, placed)[1]["teacher_runs"] == 0


def test_the_soft_run_length_is_clamped_to_the_hard_cap() -> None:
    weight = DEFAULT_WEIGHTS["teacher_runs"]
    m = teacher_model(3, teacher_break_after=3, teacher_run_max=2)
    assert runs_cost(m, [5, 6, 7]) == weight  # counted against 2, not 3


def test_a_weight_of_zero_switches_the_soft_runs_off() -> None:
    m = teacher_model(4, teacher_break_after=2, weights={**DEFAULT_WEIGHTS, "teacher_runs": 0})
    assert runs_cost(m, [5, 6, 7, 8]) == 0


def test_co_taught_sessions_count_for_every_teacher() -> None:
    weight = DEFAULT_WEIGHTS["teacher_runs"]
    ses = [
        sess(1, 0b001, (1, 2), headcount=20),
        sess(2, 0b010, (1,), headcount=20),
        sess(3, 0b100, (2,), headcount=20),
    ]
    m = make_model(ses, days=(0,), teacher_break_after=2)
    placed = place((1, 0, 5, 1), (2, 0, 6, 1), (3, 0, 7, 1))
    # teacher 1: P5, P6 (a run of 2); teacher 2: P5, P7 (not in a row): no cost for either
    assert objective.evaluate(m, placed)[1]["teacher_runs"] == 0
    placed = place((1, 0, 6, 1), (2, 0, 5, 1), (3, 0, 7, 1))
    # teacher 2: P6, P7 only; teacher 1: P5, P6
    assert objective.evaluate(m, placed)[1]["teacher_runs"] == 0
    ses2 = [*ses, sess(4, 0b001, (2,), headcount=20)]
    m2 = make_model(ses2, days=(0,), teacher_break_after=2)
    placed = place((1, 0, 6, 1), (2, 0, 5, 1), (3, 0, 7, 1), (4, 0, 8, 1))
    # teacher 2 now has P6, P7, P8 (3 in a row): one extra period
    assert objective.evaluate(m2, placed)[1]["teacher_runs"] == weight


def day_load_model(**kw: Any) -> tuple[TimetableModel, dict[int, Placed]]:
    """Teacher 1 teaches five periods on one day (P1, P2, P4, P6, P8: no run above 2)."""
    m = teacher_model(5, **kw)
    return m, place(*[(i, 0, p, 1) for i, p in enumerate((1, 2, 4, 6, 8), start=1)])


def test_the_day_cap_costs_each_period_above_it() -> None:
    cap = DEFAULT_WEIGHTS["teacher_limits"]
    m, placed = day_load_model(teacher_day_soft=3)
    assert objective.evaluate(m, placed)[1]["limits"] == 2 * cap
    m, placed = day_load_model(teacher_day_soft=5)
    assert objective.evaluate(m, placed)[1]["limits"] == 0
    m, placed = day_load_model()
    assert objective.evaluate(m, placed)[1]["limits"] == 0  # off


def test_a_teachers_own_day_limit_governs_and_is_not_counted_twice() -> None:
    cap = DEFAULT_WEIGHTS["teacher_limits"]
    own = {1: TeacherInfo(1, "Dr Demo 001", "D1", max_day=4)}
    m, placed = day_load_model(teacher_day_soft=3, teachers=own)
    assert objective.evaluate(m, placed)[1]["limits"] == cap  # 5 - 4, not 5 - 3 as well
    must = {1: TeacherInfo(1, "Dr Demo 001", "D1", max_day=4, max_day_must=True)}
    m, placed = day_load_model(teacher_day_soft=3, teachers=must)
    assert objective.evaluate(m, placed)[1]["limits"] == 0  # a Must limit is a hard rule


def one_hall_model(weight: int = 5) -> TimetableModel:
    ses = [
        sess(1, CLASS_1, (1,), headcount=20),
        sess(2, CLASS_1, (1,), headcount=20),
        sess(3, CLASS_1, (1,), headcount=20),
        sess(4, CLASS_1, (1,), headcount=20),
        sess(5, CLASS_1 | CLASS_2, (1,), headcount=20),  # shared with another class
    ]
    cohorts = {
        1: CohortInfo(1, "Demo Class 1", one_hall_weight=weight),
        2: CohortInfo(2, "Demo Class 2"),
    }
    return make_model(ses, cohorts=cohorts)


def test_one_hall_costs_each_hall_beyond_the_first_and_ignores_shared_sessions() -> None:
    m = one_hall_model()
    one = place((1, 0, 1, 1), (2, 0, 2, 1), (3, 0, 3, 1), (4, 0, 4, 1), (5, 0, 5, 3))
    two = place((1, 0, 1, 1), (2, 0, 2, 1), (3, 0, 3, 2), (4, 0, 4, 2), (5, 0, 5, 3))
    three = place((1, 0, 1, 1), (2, 0, 2, 2), (3, 0, 3, 3), (4, 0, 4, 3), (5, 0, 5, 3))
    assert [objective.evaluate(m, p)[1]["one_hall"] for p in (one, two, three)] == [0, 5, 10]
    # a different weight, and a class without the rule
    assert objective.evaluate(one_hall_model(25), three)[1]["one_hall"] == 50
    assert objective.evaluate(one_hall_model(0), three)[1]["one_hall"] == 0


def balance_model(sessions: int, floor_min: int = 4, weight: int = 5) -> TimetableModel:
    ses = [sess(i, CLASS_1, (1,), headcount=20) for i in range(1, sessions + 1)]
    cohorts = {
        1: CohortInfo(1, "Demo Class 1", balance_min=floor_min, balance_weight=weight),
        2: CohortInfo(2, "Demo Class 2"),
    }
    return make_model(ses, cohorts=cohorts)  # five days


def spread_over(loads: list[int]) -> dict[int, Placed]:
    out: dict[int, Placed] = {}
    sid = 1
    for day, n in enumerate(loads):
        for k in range(n):
            out[sid] = Placed(sid, day, 1 + k, 1)
            sid += 1
    return out


def test_balanced_days_floor_math_and_cost() -> None:
    # 10 periods over 5 days: floor = min(4, ceil(0.7 x 10 / 5) = 2, 10 // 5 = 2) = 2; two empty days cost 2 x 5 each
    m = balance_model(10)
    assert objective.evaluate(m, spread_over([4, 3, 3, 0, 0]))[1]["balance"] == 20
    assert objective.evaluate(m, spread_over([2, 2, 2, 2, 2]))[1]["balance"] == 0
    # 20 periods: floor = min(4, ceil(0.7 x 20 / 5) = 3, 4) = 3: an empty day costs 3, a day of 1 costs 2
    m = balance_model(20)
    assert objective.evaluate(m, spread_over([8, 8, 3, 1, 0]))[1]["balance"] == 5 * (2 + 3)
    # 30 periods: floor 4 (the setting caps it)
    m = balance_model(30)
    assert objective.evaluate(m, spread_over([10, 10, 6, 3, 1]))[1]["balance"] == 5 * (1 + 3)
    # a smaller setting wins over the 70 % share
    m = balance_model(30, floor_min=2)
    assert objective.evaluate(m, spread_over([15, 15, 0, 0, 0]))[1]["balance"] == 5 * 6
    # few periods: the floor is 0 and nothing is asked (3 periods over 5 days cannot fill every day)
    m = balance_model(3)
    assert objective.evaluate(m, spread_over([3, 0, 0, 0, 0]))[1]["balance"] == 0
    # the rule weighs by its strength; a class without it costs nothing
    assert (
        objective.evaluate(balance_model(10, weight=25), spread_over([4, 3, 3, 0, 0]))[1]["balance"]
        == 100
    )
    assert (
        objective.evaluate(balance_model(10, weight=0), spread_over([4, 3, 3, 0, 0]))[1]["balance"]
        == 0
    )


def test_an_unplaced_session_does_not_count_towards_a_day() -> None:
    m = balance_model(10)
    placed = spread_over([2, 2, 2, 2, 1])  # one of ten is not placed: that day is one short
    assert objective.evaluate(m, placed)[1]["balance"] == 5
    placed = spread_over([4, 3, 2, 0, 0])
    assert objective.evaluate(m, placed)[1]["balance"] == 20


# ------------------------------------------------------------------------------ the rules
def compiled(rule_list: list[dict[str, Any]]) -> Any:
    units = [UnitRef(0, 1, 1), UnitRef(1, 2, 2)]
    return compile_rules(rule_list, units, {1: 10, 2: 11}, (0, 1, 2, 3, 4), tuple(range(1, 11)))


def test_the_rules_compile_to_class_goals_with_the_strength_weight() -> None:
    c = compiled(
        [
            {"type": "one_hall", "scope": {"kind": "class", "ids": [1]}, "strength": "medium"},
            {
                "type": "balance_days",
                "scope": {"kind": "programme", "ids": [11]},
                "params": {"min": 3},
                "strength": "high",
            },
            {"type": "balance_days", "scope": {"kind": "class", "ids": [2]}, "strength": "low"},
        ]
    )
    assert c.one_hall == {1: 5}
    assert c.balance == {2: (3, 25)}  # the stronger rule wins; the default of the other is 4


def test_the_new_rule_types_and_their_sentences() -> None:
    assert RULE_TYPES["one_hall"].default_strength == "medium"
    assert RULE_TYPES["balance_days"].params == ("min",)
    names = {"class": {1: "Demo Class 1"}, "programme": {2: "Demo MBA"}}
    one = {"type": "one_hall", "scope": {"kind": "class", "ids": [1]}, "strength": "medium"}
    assert describe(one, names, {}) == "Demo Class 1 should stay in one hall."
    bal = {
        "type": "balance_days",
        "scope": {"kind": "programme", "ids": [2]},
        "params": {"min": 4},
        "strength": "medium",
    }
    assert (
        describe(bal, names, {}) == "Demo MBA should have at least 4 periods on every teaching day."
    )


# ------------------------------------------------------------------------------ the validator
def kinds(m: TimetableModel, placed: dict[int, Placed]) -> dict[str, str]:
    return {i.key: i.severity for i in validate(m, list(placed.values())).issues}


def test_a_run_above_the_cap_is_a_clash_and_lunch_ends_a_run() -> None:
    m = teacher_model(5, teacher_run_max=3)
    got = kinds(m, place(*[(i, 0, p, 1) for i, p in enumerate((5, 6, 7, 8), start=1)]))
    assert got["teacher-runmax:1:0"] == "clash"
    report = validate(
        m, list(place(*[(i, 0, p, 1) for i, p in enumerate((5, 6, 7, 8), 1)]).values())
    )
    issue = next(i for i in report.issues if i.key == "teacher-runmax:1:0")
    assert issue.message == "Dr Demo 001 would teach 4 periods in a row on Monday (the limit is 3)."
    ok = kinds(m, place(*[(i, 0, p, 1) for i, p in enumerate((2, 3, 4, 5, 6), start=1)]))
    assert "teacher-runmax:1:0" not in ok  # P2-P4 | P5-P6 across lunch: 3 and 2
    off = kinds(teacher_model(5), place(*[(i, 0, p, 1) for i, p in enumerate((5, 6, 7, 8), 1)]))
    assert not any(k.startswith("teacher-run") for k in off)


def test_a_run_above_the_allowance_is_a_warning_with_the_extra_cost() -> None:
    m = teacher_model(4, teacher_break_after=2)
    report = validate(m, list(place(*[(i, 0, p, 1) for i, p in enumerate((5, 6, 7), 1)]).values()))
    issue = next(i for i in report.issues if i.key == "teacher-break:1:0")
    assert issue.severity == "warning" and issue.cost == DEFAULT_WEIGHTS["teacher_runs"]
    assert "3 periods in a row" in issue.message
    fine = validate(m, list(place((1, 0, 5, 1), (2, 0, 6, 1), (3, 0, 8, 1)).values()))
    assert not any(i.key.startswith("teacher-break") for i in fine.issues)


def test_the_day_cap_is_a_note_unless_the_teacher_has_their_own_limit() -> None:
    m, placed = day_load_model(teacher_day_soft=3)
    report = validate(m, list(placed.values()))
    issue = next(i for i in report.issues if i.key == "teacher-daysoft:1:0")
    assert issue.cost == 2 * DEFAULT_WEIGHTS["teacher_limits"]
    own = {1: TeacherInfo(1, "Dr Demo 001", "D1", max_day=4)}
    m, placed = day_load_model(teacher_day_soft=3, teachers=own)
    keys = kinds(m, placed)
    assert "teacher-daysoft:1:0" not in keys and "teacher-day:1:0" in keys


def test_one_hall_and_balanced_days_are_warnings_only_for_classes_that_have_them() -> None:
    m = one_hall_model()
    three = place((1, 0, 1, 1), (2, 0, 2, 2), (3, 0, 3, 3), (4, 0, 4, 3), (5, 0, 5, 3))
    assert kinds(m, three)["one-hall:1"] == "warning"
    plain = one_hall_model(0)
    assert not any(k.startswith("one-hall") for k in kinds(plain, three))
    m = balance_model(10)
    got = kinds(m, spread_over([4, 3, 3, 0, 0]))
    assert got["class-balance:1:3"] == "warning" and got["class-balance:1:4"] == "warning"
    assert not any(k.startswith("class-balance:2") for k in got)


# ------------------------------------------------------------------------------ the solver
FIVE = dict(days=(0,), periods=(1, 2, 3, 4, 5), period_labels={p: f"P{p}" for p in range(1, 6)})


def hard_cap_model(**kw: Any) -> TimetableModel:
    """Four classes of one teacher on a five-period day with no lunch: with a cap of 2 the only
    way is P1, P2, P4, P5."""
    ses = [sess(i, 0b001 << (i - 1), (1,), headcount=20) for i in range(1, 5)]
    return make_model(
        ses,
        boundary_after={},
        unit_count=4,
        unit_sizes=(30.0,) * 4,
        unit_cohort=(1,) * 4,
        **FIVE,
        **kw,
    )


def test_the_hard_cap_forces_a_break_and_the_validator_agrees() -> None:
    m = hard_cap_model(teacher_run_max=2)
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == []
    assert sorted(p.start for p in res.placements) == [1, 2, 4, 5]
    assert not any(i.key.startswith("teacher-runmax") for i in validate(m, res.placements).issues)
    # a hand placement above the cap is flagged
    bad = [Placed(i, 0, i, 1) for i in range(1, 5)]
    assert any(i.key == "teacher-runmax:1:0" for i in validate(m, bad).issues)


def test_a_locked_run_over_the_cap_never_makes_the_model_infeasible() -> None:
    m = hard_cap_model(teacher_run_max=2)
    locked = {i: Placed(i, 0, i, 1, True) for i in (1, 2, 3)}  # P1-P3 already breaks the cap
    req = SolveRequest(mode="keep_locked", current=locked, time_limit=4, workers=2)
    res = solve(m, req)
    assert res.status in ("optimal", "feasible", "stopped")
    assert {p.session_id for p in res.placements} >= {1, 2, 3}  # the locks stay, no crash


def test_the_soft_allowance_pulls_a_run_apart_but_may_be_broken_when_nothing_else_fits() -> None:
    m = hard_cap_model(teacher_break_after=2)
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == []
    assert objective.evaluate(m, {p.session_id: p for p in res.placements})[1]["teacher_runs"] == 0


def test_greedy_respects_the_hard_cap() -> None:
    m = hard_cap_model(teacher_run_max=2)
    got = greedy(m, {})
    assert not any(
        i.key.startswith("teacher-runmax") for i in validate(m, list(got.values())).issues
    )


def parity_model() -> TimetableModel:
    """Two days of six periods (lunch after P3), teacher 1 with five classes, two halls, one class
    with a "one hall" rule and a balanced-days rule, every new term switched on."""
    ses = [sess(i, 0b001 << (i - 1), (1,), headcount=20) for i in range(1, 6)]
    ses += [sess(6, CLASS_2, (2,), headcount=20), sess(7, CLASS_2, (2,), headcount=20)]
    return make_model(
        ses,
        days=(0, 1),
        periods=(1, 2, 3, 4, 5, 6),
        period_labels={p: f"P{p}" for p in range(1, 7)},
        boundary_after={3: "hard"},
        unit_count=5,
        unit_sizes=(30.0,) * 5,
        unit_cohort=(1, 1, 1, 1, 2),
        cohorts={
            1: CohortInfo(1, "Demo Class 1", one_hall_weight=5, balance_min=2, balance_weight=5),
            2: CohortInfo(2, "Demo Class 2"),
        },
        teacher_break_after=2,
        teacher_run_max=3,
        teacher_day_soft=3,
    )


def test_the_solver_objective_equals_the_evaluator_with_the_new_terms() -> None:
    m = parity_model()
    res = solve_once(m, SolveRequest(time_limit=20, workers=2), None, None, "full", 0.0)
    assert res.status == "optimal"
    placed = {p.session_id: p for p in res.placements}
    assert objective.evaluate(m, placed)[0] == round(res.objective)
    assert not any(i.key.startswith("teacher-runmax") for i in validate(m, res.placements).issues)


def forced_model() -> TimetableModel:
    """Every new term is forced above zero: class 1 is pinned to P1-P4 of Monday (teacher 1, so a
    run of 3 before lunch, four periods in the day, nothing on Tuesday) and locked into three
    different halls; two more classes are free."""
    pins = [Pin(0, 1), Pin(0, 2), Pin(0, 3), Pin(0, 4)]
    locks = [1, 2, 3, 3]
    ses = [
        sess(i + 1, CLASS_1, (1,), headcount=20, pin=pins[i], hall_lock=locks[i]) for i in range(4)
    ]
    ses += [sess(5, CLASS_2, (2,), headcount=20), sess(6, CLASS_2, (1, 2), headcount=20)]
    return make_model(
        ses,
        days=(0, 1),
        periods=(1, 2, 3, 4, 5, 6),
        period_labels={p: f"P{p}" for p in range(1, 7)},
        boundary_after={3: "hard"},
        unit_count=3,
        cohorts={
            1: CohortInfo(1, "Demo Class 1", one_hall_weight=5, balance_min=4, balance_weight=5),
            2: CohortInfo(2, "Demo Class 2"),
        },
        teacher_break_after=2,
        teacher_run_max=3,
        teacher_day_soft=3,
    )


def test_the_solver_and_the_evaluator_agree_when_every_new_term_costs_something() -> None:
    m = forced_model()
    res = solve_once(m, SolveRequest(time_limit=20, workers=2), None, None, "full", 0.0)
    assert res.status == "optimal"
    placed = {p.session_id: p for p in res.placements}
    total, parts = objective.evaluate(m, placed)
    assert parts["teacher_runs"] >= 25 and parts["one_hall"] == 10 and parts["balance"] >= 5
    assert parts["limits"] >= 25  # four periods on one day against a cap of three
    assert total == round(res.objective)
    # the validator reports the same things
    keys = {i.key for i in validate(m, res.placements).issues}
    assert {"teacher-break:1:0", "teacher-daysoft:1:0", "one-hall:1", "class-balance:1:1"} <= keys


@settings(max_examples=25, deadline=None)
@given(
    instance(),
    st.sampled_from([0, 1, 2]),
    st.sampled_from([0, 2, 3]),
    st.sampled_from([0, 1, 2]),
    st.booleans(),
)
def test_parity_and_the_hard_cap_on_random_instances(
    m: TimetableModel, ba: int, mx: int, day: int, goals: bool
) -> None:
    cohorts = (
        {
            1: CohortInfo(1, "Demo Class 1", one_hall_weight=5, balance_min=1, balance_weight=5),
            2: CohortInfo(2, "Demo Class 2", one_hall_weight=25),
        }
        if goals
        else m.cohorts
    )
    m = replace(
        m, teacher_break_after=ba, teacher_run_max=mx, teacher_day_soft=day, cohorts=cohorts
    )
    res = solve_once(m, SolveRequest(time_limit=3, workers=2), None, None, "full", 0.0)
    assert res.status in ("optimal", "feasible")
    got = objective.evaluate(m, {p.session_id: p for p in res.placements})[0]
    if res.status == "optimal":
        assert got == round(res.objective)
    else:
        assert got <= round(res.objective)
    assert not any(i.key.startswith("teacher-runmax") for i in validate(m, res.placements).issues)


# ------------------------------------------------------------------------------ the API
def test_the_settings_round_trip_and_clone_copy_the_new_limits(admin: TestClient) -> None:
    term = demo_term(admin)
    got = admin.get(f"/api/terms/{term}/solver-settings").json()
    # a term this copy creates starts with the department's norms
    assert (got["teacher_break_after"], got["teacher_run_max"], got["teacher_day_soft"]) == (
        2,
        4,
        5,
    )
    assert got["weights"]["teacher_runs"] == 25 and got["defaults"]["teacher_runs"] == 25
    assert got["weights"]["chains"] == 100  # practical groups back to back: Very high
    put = admin.put(
        f"/api/terms/{term}/solver-settings",
        json={
            "rev": got["rev"],
            "teacher_break_after": 3,
            "teacher_run_max": 0,
            "teacher_day_soft": 6,
        },
    )
    assert put.status_code == 200, put.text
    back = put.json()
    assert (back["teacher_break_after"], back["teacher_run_max"], back["teacher_day_soft"]) == (
        3,
        0,
        6,
    )
    again = admin.get(f"/api/terms/{term}/solver-settings").json()
    assert (again["teacher_break_after"], again["teacher_run_max"]) == (3, 0)
    # a call that leaves them out leaves them alone
    keep = admin.put(
        f"/api/terms/{term}/solver-settings", json={"rev": again["rev"], "weights": {}}
    ).json()
    assert (keep["teacher_break_after"], keep["teacher_day_soft"]) == (3, 6)
    for bad in ({"teacher_break_after": 17}, {"teacher_run_max": -1}, {"teacher_day_soft": 99}):
        r = admin.put(f"/api/terms/{term}/solver-settings", json={"rev": keep["rev"], **bad})
        assert r.status_code == 422, bad
    # the model sees them
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        model = load_model(ses, term)
    assert (model.teacher_break_after, model.teacher_run_max, model.teacher_day_soft) == (3, 0, 6)
    # cloning the term copies them
    nxt = {
        "name": "Next",
        "parity": "even",
        "start_month": 1,
        "start_year": 2027,
        "end_month": 6,
        "end_year": 2027,
    }
    clone = admin.post(f"/api/terms/{term}/clone", json={"term": nxt})
    assert clone.status_code == 201, clone.text
    new = clone.json()["term"]["id"]
    c = admin.get(f"/api/terms/{new}/solver-settings").json()
    assert (c["teacher_break_after"], c["teacher_run_max"], c["teacher_day_soft"]) == (3, 0, 6)


def test_an_old_weights_row_falls_back_to_the_default_importance(admin: TestClient) -> None:
    term = demo_term(admin)
    got = admin.get(f"/api/terms/{term}/solver-settings").json()
    # a row saved before "teacher_runs" existed has no such key
    old = {k: v for k, v in got["weights"].items() if k != "teacher_runs"}
    admin.put(f"/api/terms/{term}/solver-settings", json={"rev": got["rev"], "weights": old})
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        model = load_model(ses, term)
    assert model.weights["teacher_runs"] == DEFAULT_WEIGHTS["teacher_runs"]


def test_the_new_rule_types_through_the_api(admin: TestClient) -> None:
    term = demo_term(admin)
    cohort = admin.get(f"/api/terms/{term}/board").json()["cohorts"][0]
    types = {t["key"]: t for t in admin.get("/api/rule-types").json()}
    assert (
        types["one_hall"]["scopes"] == ["class", "programme"] and types["one_hall"]["params"] == []
    )
    assert types["balance_days"]["params"] == ["min"]
    assert types["one_hall"]["default_strength"] == "medium"
    scope = {"kind": "class", "ids": [cohort["id"]]}
    r = admin.post(f"/api/terms/{term}/rules", json={"type": "one_hall", "scope": scope})
    assert r.status_code == 201, r.text
    assert r.json()["strength"] == "medium"
    assert r.json()["sentence"] == f"{cohort['name']} should stay in one hall."
    r = admin.post(
        f"/api/terms/{term}/rules",
        json={"type": "balance_days", "scope": scope, "params": {"min": 3}, "strength": "high"},
    )
    assert r.status_code == 201, r.text
    assert (
        r.json()["sentence"]
        == f"{cohort['name']} should have at least 3 periods on every teaching day."
    )
    default = admin.post(f"/api/terms/{term}/rules", json={"type": "balance_days", "scope": scope})
    assert default.json()["sentence"].endswith("at least 4 periods on every teaching day.")
    for body in (
        {"type": "one_hall", "scope": scope, "strength": "must"},
        {"type": "balance_days", "scope": scope, "strength": "must"},
    ):
        bad = admin.post(f"/api/terms/{term}/rules", json=body)
        assert bad.status_code == 400
        assert "only be a preference" in bad.text
    for n in (0, 9, "x"):
        bad = admin.post(
            f"/api/terms/{term}/rules",
            json={"type": "balance_days", "scope": scope, "params": {"min": n}},
        )
        assert bad.status_code == 400, n
    nope = admin.post(
        f"/api/terms/{term}/rules",
        json={"type": "one_hall", "scope": {"kind": "everyone"}},
    )
    assert nope.status_code == 400  # a class or a programme, not everyone
    # an existing rule cannot be turned into a must either
    rule = admin.get(f"/api/terms/{term}/rules").json()[0]
    upd = admin.patch(
        f"/api/rules/{rule['id']}",
        json={
            "rev": rule["rev"],
            "type": rule["type"],
            "scope": rule["scope"],
            "params": rule["params"],
            "strength": "must",
        },
    )
    assert upd.status_code == 400
    # the model carries them
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        model = load_model(ses, term)
    ci: CohortInfo = model.cohorts[cohort["id"]]
    assert ci.one_hall_weight == 5
    assert (ci.balance_min, ci.balance_weight) == (4, 5) or (ci.balance_min, ci.balance_weight) == (
        3,
        25,
    )


@pytest.mark.parametrize("name", ["teacher_break_after", "teacher_run_max", "teacher_day_soft"])
def test_the_model_default_is_off(name: str) -> None:
    assert getattr(teacher_model(1), name) == 0


def test_a_run_limit_of_one_is_refused(admin: TestClient) -> None:
    """A hard cap of 1 would silently leave every double class unplaced (review, 18 Nov 2026)."""
    term = demo_term(admin)
    cur = admin.get(f"/api/terms/{term}/solver-settings").json()
    r = admin.put(
        f"/api/terms/{term}/solver-settings", json={"rev": cur["rev"], "teacher_run_max": 1}
    )
    assert r.status_code == 400
    ok = admin.put(
        f"/api/terms/{term}/solver-settings", json={"rev": cur["rev"], "teacher_run_max": 2}
    )
    assert ok.status_code == 200 and ok.json()["teacher_run_max"] == 2
