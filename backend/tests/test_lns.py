"""The guided search (`solver/lns.py`) and its exact evaluator (`solver/objective.py`): the
evaluator equals the CP-SAT objective, the fixed-aware sub-models differ from the full objective
by a constant, the search never makes a timetable worse, never moves what must stay, keeps Must
sync groups together, respects `movable`, stops at once, and the waits count fixed classes."""

from __future__ import annotations

import json
import random
import time
from dataclasses import replace

from hypothesis import given, settings
from ortools.sat.python import cp_model

from saarini.domain.model import Pin, SyncInfo, TeacherInfo, TimetableModel
from saarini.domain.validator import Placed, validate
from saarini.solver import lns, objective
from saarini.solver.build import SolveRequest, build, solve, solve_once
from tests.test_solver import instance
from tests.test_validator import CLASS1, CLASS2, SEC_A, SEC_B, make_model, sess

LOCK = Placed(1, 0, 1, 1, True)


# ------------------------------------------------------------------------------ test models
def guided_model(**kw: object) -> TimetableModel:
    """12 sessions on 3 days x 6 periods: a locked one (1), a pinned one (5), a Must sync pair
    (6, 7), a Prefer sync pair (4, 9), a tutorial beside its lecture (9, 10), a chain (11, 12)."""
    sessions = [
        sess(1, CLASS1, (1,)),
        sess(2, CLASS1, (2,)),
        sess(3, CLASS1, (1,), 2),
        sess(4, CLASS2, (2,), headcount=40),
        replace(sess(5, CLASS2, (1,), headcount=40), pin=Pin(1, 2)),
        sess(6, SEC_A, (2,), headcount=30),
        sess(7, SEC_B, (1,), headcount=30),
        sess(8, CLASS2, (2,), 2, headcount=40),
        sess(9, CLASS1, (1,)),
        replace(sess(10, CLASS1, (2,)), kind="tutorial", offering_id=9),
        replace(sess(11, CLASS2, (1,), headcount=40), component_id=7, chain=True, chain_group="g"),
        replace(sess(12, CLASS2, (2,), headcount=40), component_id=7, chain=True, chain_group="g"),
    ]
    sync = (
        SyncInfo(1, "must", ((6, 7),), True),
        SyncInfo(2, "prefer", ((4, 9),), False, 40),
    )
    base: dict[str, object] = dict(
        days=(0, 1, 2),
        periods=(1, 2, 3, 4, 5, 6),
        period_labels={p: f"P{p}" for p in range(1, 7)},
        boundary_after={3: "hard"},
        sync_groups=sync,
        max_teacher_gap=1,
    )
    base.update(kw)
    return make_model(sessions, **base)


def waits_model(teacher_wait: bool) -> TimetableModel:
    """One day, five periods, a locked session at period 1 and one free session. They share a
    teacher (a teacher's wait) or a class (a student group's wait)."""
    a = sess(1, CLASS1, (1,))
    b = sess(2, CLASS2, (1,), headcount=40) if teacher_wait else sess(2, CLASS1, (2,))
    return make_model(
        [a, b],
        days=(0,),
        periods=(1, 2, 3, 4, 5),
        period_labels={p: f"P{p}" for p in range(1, 6)},
        boundary_after={},
    )


def start_timetable(model: TimetableModel, seed: int = 3) -> dict[int, Placed]:
    """A complete timetable that only cares about placing everything (waits are not optimised)."""
    req = SolveRequest(
        mode="keep_locked",
        current={LOCK.session_id: LOCK},
        gaps=False,
        objective="placement",
        time_limit=5,
        workers=2,
        seed=seed,
    )
    res = solve_once(model, req, None, None, "place", 0.0)
    assert res.status in ("optimal", "feasible") and not res.unplaced
    return {p.session_id: p for p in res.placements}


def cost(model: TimetableModel, placed: dict[int, Placed]) -> int:
    return objective.evaluate(model, placed)[0]


def where(placed: dict[int, Placed], sid: int) -> tuple[int, int, int | None]:
    p = placed[sid]
    return (p.day, p.start, p.hall_id)


def run_improve(
    model: TimetableModel,
    start: dict[int, Placed],
    seconds: float = 4,
    movable: set[int] | None = None,
    should_stop: object = None,
    seed: int = 1,
) -> tuple[dict[int, Placed], dict]:
    req = SolveRequest(mode="improve", current=start, movable=movable, workers=2, seed=seed)
    return lns.improve(
        model,
        req,
        start,
        time.perf_counter() + seconds,
        should_stop=should_stop,  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------------------ the evaluator
@settings(max_examples=25, deadline=None)
@given(instance())
def test_evaluate_equals_the_solver_objective(m: TimetableModel) -> None:
    res = solve_once(m, SolveRequest(time_limit=2, workers=2), None, None, "full", 0.0)
    assert res.status in ("optimal", "feasible")
    got = cost(m, {p.session_id: p for p in res.placements})
    if res.status == "optimal":
        assert got == round(res.objective)
    else:
        assert got <= round(res.objective)


def sub_objective_of(model: TimetableModel, req: SolveRequest, placed: dict[int, Placed]) -> int:
    """Objective of the sub-model of `req` with every free session's start and hall fixed to its
    value in `placed`."""
    b = build(model, req)
    for sid, xs in b.x.items():
        p = placed[sid]
        b.m.add(xs[(p.day, p.start)] == 1)
        for r, y in b.y.get(sid, {}).items():
            b.m.add(y == (1 if r == p.hall_id else 0))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 2
    solver.parameters.max_time_in_seconds = 30
    assert solver.solve(b.m) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    return round(solver.objective_value)


def test_fixed_aware_sub_models_differ_from_the_full_objective_by_a_constant() -> None:
    m = guided_model()
    placed = start_timetable(m)
    base = cost(m, placed)
    rng = random.Random(5)
    ids = sorted(placed)
    free_sets = [set(rng.sample(ids, 5)) - {1} for _ in range(3)] + [
        {i for i in ids if placed[i].day == 0} - {1}
    ]
    for free in free_sets:
        req = SolveRequest(
            mode="improve",
            current=dict(placed),
            movable=free,
            time_limit=5,
            workers=2,
            hint=dict(placed),
            keep_placed=set(placed),
        )
        old_sub = sub_objective_of(m, req, placed)
        res = solve_once(m, req, None, None, "sub", 0.0)
        assert res.status in ("optimal", "feasible")
        new = {p.session_id: p for p in res.placements}
        assert cost(m, new) - base == sub_objective_of(m, req, new) - old_sub
        assert where(new, 1) == where(placed, 1)  # the locked one never moves


# ------------------------------------------------------------------------------ the search
def check_untouched(
    start: dict[int, Placed], end: dict[int, Placed], may_move: set[int] | None = None
) -> None:
    assert LOCK.session_id in end and where(end, 1) == where(start, 1) and end[1].locked
    assert where(end, 5) == where(start, 5)  # the pinned session
    if may_move is not None:
        for sid in start:
            if sid not in may_move:
                assert where(end, sid) == where(start, sid), sid


def test_search_never_worsens_and_keeps_locks_pins_and_sync_groups() -> None:
    m = guided_model()
    for seed in (1, 2):
        start = start_timetable(m, seed)
        before = validate(m, list(start.values()))
        end, stats = run_improve(m, start, seed=seed)
        after = validate(m, list(end.values()))
        assert cost(m, end) <= cost(m, start) and stats["end_cost"] == cost(m, end)
        assert after.clashes <= before.clashes and len(end) >= len(start)
        assert not [i for i in after.issues if i.severity == "clash"]
        check_untouched(start, end)
        assert where(end, 6)[:2] == where(end, 7)[:2]  # the Must sync pair stays together


def test_search_improves_a_scattered_timetable() -> None:
    m = guided_model()
    start = start_timetable(m)
    end, stats = run_improve(m, start, seconds=6)
    assert stats["iterations"] > 0 and stats["accepted"] > 0
    assert cost(m, end) < cost(m, start)
    assert stats["start_cost"] == cost(m, start)


def test_search_respects_movable_and_a_full_lock() -> None:
    m = guided_model()
    start = start_timetable(m)
    movable = {2, 3, 4, 9}
    end, _ = run_improve(m, start, movable=movable)
    check_untouched(start, end, may_move=movable)
    assert cost(m, end) <= cost(m, start)
    # nothing may move: the search ends at once and returns the same timetable
    t0 = time.perf_counter()
    same, stats = run_improve(m, start, movable=set())
    assert time.perf_counter() - t0 < 2 and stats["iterations"] == 0
    assert {sid: where(same, sid) for sid in same} == {sid: where(start, sid) for sid in start}


def test_search_stops_at_once_when_asked() -> None:
    m = guided_model()
    start = start_timetable(m)
    t0 = time.perf_counter()
    end, stats = run_improve(m, start, seconds=60, should_stop=lambda: True)
    assert time.perf_counter() - t0 < 2 and stats["iterations"] == 0 and end == start
    calls = {"n": 0}

    def after_a_while() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    t0 = time.perf_counter()
    run_improve(m, start, seconds=60, should_stop=after_a_while)
    assert time.perf_counter() - t0 < 10


def test_solve_runs_the_guided_search_and_reports_it() -> None:
    m = guided_model()
    seen: list[str] = []
    req = SolveRequest(mode="keep_locked", current={1: LOCK}, time_limit=10, workers=2)
    res = solve(m, req, lambda p: seen.append(p.stage), None)
    got = {p.session_id: p for p in res.placements}
    assert not res.unplaced and not [
        i for i in validate(m, res.placements).issues if i.severity == "clash"
    ]
    assert where(got, 1) == where({1: LOCK}, 1) and where(got, 5)[:2] == (1, 2)
    assert res.objective == cost(m, got)
    lns_stats = res.stats["lns"]
    assert lns_stats["end_cost"] <= lns_stats["start_cost"]
    assert len(lns_stats["trajectory"]) <= 50
    assert set(lns_stats["ops"]) == set(lns.OPERATORS)
    json.dumps(res.stats)
    assert "polish" in seen
    # the plain flow stays reachable
    plain = solve(m, SolveRequest(mode="keep_locked", time_limit=10, workers=2, guided=False))
    assert "lns" not in plain.stats and not plain.unplaced


def test_short_budgets_and_repair_keep_the_plain_flow() -> None:
    m = guided_model()
    short = solve(m, SolveRequest(mode="keep_locked", time_limit=4, workers=2))
    assert "lns" not in short.stats
    start = start_timetable(m)
    req = SolveRequest(mode="repair", current=start, time_limit=10, workers=2)
    assert "lns" not in solve(m, req).stats


# ------------------------------------------------------------------------------ waits
def test_a_teachers_wait_counts_a_locked_class() -> None:
    m = waits_model(teacher_wait=True)
    m.teachers[1] = TeacherInfo(1, "Dr Demo 001", "Dr D001")
    req = SolveRequest(mode="keep_locked", current={1: LOCK}, time_limit=5, workers=2)
    res = solve_once(m, req, None, None, "full", 0.0)
    got = {p.session_id: p for p in res.placements}
    assert (got[1].start, got[2].start) == (1, 2) and got[2].day == 0
    full = solve(m, SolveRequest(mode="keep_locked", current={1: LOCK}, time_limit=10, workers=2))
    assert {p.session_id: p.start for p in full.placements} == {1: 1, 2: 2}


def test_a_student_groups_wait_counts_a_locked_class() -> None:
    m = waits_model(teacher_wait=False)
    req = SolveRequest(mode="keep_locked", current={1: LOCK}, time_limit=5, workers=2)
    res = solve_once(m, req, None, None, "full", 0.0)
    got = {p.session_id: p for p in res.placements}
    assert (got[1].start, got[2].start) == (1, 2)
    full = solve(m, SolveRequest(mode="keep_locked", current={1: LOCK}, time_limit=10, workers=2))
    assert {p.session_id: p.start for p in full.placements} == {1: 1, 2: 2}
