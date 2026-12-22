"""A class's Must time window (for example "MBA classes end by period 8") yields to a senior
teacher's own wishes: a session may start outside the window only on cells that are ALL in the
Preferred set of at least one of its senior teachers (top or highest level, or Important). Every
other session stays held inside the window. The placement options, the checker and the solver
(the model, the greedy start and the exact evaluator) must give one answer for one cell: a clash
for a normal teacher, a warning (a soft window, at the class-window cost) for a senior teacher's
own cells. Every name and number here is made up."""

from __future__ import annotations

from dataclasses import replace

from saarini.domain.model import (
    DEFAULT_WEIGHTS,
    CohortInfo,
    SessionInfo,
    TeacherInfo,
    TimetableModel,
)
from saarini.domain.options import placement_options
from saarini.domain.validator import Placed, validate
from saarini.solver import objective
from saarini.solver.build import SolveRequest, solve, solve_once
from saarini.solver.greedy import greedy
from tests.test_solver import hard_clashes
from tests.test_validator import SEC_A, SEC_B, make_model, sess

DAYS = range(5)
LATE = frozenset((d, p) for d in DAYS for p in (9, 10))  # after the window (it ends at period 8)
EARLY = frozenset((d, p) for d in DAYS for p in range(1, 9))
WINDOW = {1: CohortInfo(1, "Demo Class 1", latest=8, window_must=True)}
CLASS_WINDOW = DEFAULT_WEIGHTS["class_window"]


def teacher(
    tid: int,
    level: str = "top",
    preferred: frozenset[tuple[int, int]] = LATE,
    important: bool = False,
    unavailable: frozenset[tuple[int, int]] = frozenset(),
) -> TeacherInfo:
    """A teacher whose only wishes are `preferred`. An Important one has every other cell closed
    (as the loader does)."""
    closed = (
        frozenset((d, p) for d in DAYS for p in range(1, 11)) - preferred
        if important
        else frozenset()
    )
    return TeacherInfo(
        tid,
        f"Dr Demo {tid:03}",
        f"D{tid}",
        priority=level,
        unavailable=unavailable | closed,
        preferred=preferred,
        important=important,
        hard=closed,
    )


def model(sessions: list[SessionInfo], *who: TeacherInfo, **kw: object) -> TimetableModel:
    kw.setdefault("cohorts", {**WINDOW, 2: CohortInfo(2, "Demo Class 2")})
    return make_model(sessions, teachers={t.id: t for t in who}, **kw)


def lecture(sid: int = 1, who: int = 1, duration: int = 2, mask: int = SEC_A) -> SessionInfo:
    return sess(sid, mask, (who,), duration)


def inside(placed: list[Placed], m: TimetableModel, sid: int) -> bool:
    p = next(x for x in placed if x.session_id == sid)
    return p.start + m.sessions[sid].duration - 1 <= 8


# ------------------------------------------------------------------ the one shared answer
def test_who_may_leave_a_must_window_and_where() -> None:
    top = model([lecture()], teacher(1, "top"))
    s = top.sessions[1]
    assert top.outside_must_window(s, 9)  # the window itself is unchanged: 9-10 is outside
    assert top.window_exempt(s, 0, 9) and top.window_exempt(s, 4, 9)
    # cell by cell, on that day: period 8 is not one of her Preferred cells
    assert not top.window_exempt(s, 0, 8)
    # only Monday late is Preferred: Tuesday is not exempt
    monday = model([lecture()], teacher(1, "top", preferred=frozenset({(0, 9), (0, 10)})))
    assert monday.window_exempt(monday.sessions[1], 0, 9)
    assert not monday.window_exempt(monday.sessions[1], 1, 9)


def test_the_levels_that_may_leave_the_window() -> None:
    def exempt(*who: TeacherInfo, **kw: object) -> bool:
        m = model([replace(lecture(), teacher_ids=tuple(t.id for t in who))], *who, **kw)
        return m.window_exempt(m.sessions[1], 0, 9)

    assert exempt(teacher(1, "top")) and exempt(teacher(1, "highest"))
    assert exempt(teacher(1, "normal", important=True))
    assert not exempt(teacher(1, "high")) and not exempt(teacher(1, "normal"))
    assert not exempt(teacher(1, "low"))
    # a senior teacher with no Preferred cells has no wish that could outweigh the window
    assert not exempt(teacher(1, "top", preferred=frozenset()))
    # one senior teacher among several is enough; a normal co-teacher's wishes do not count
    assert exempt(teacher(1, "normal"), teacher(2, "highest"))
    assert not exempt(teacher(1, "top", preferred=EARLY), teacher(2, "normal"))
    # with the ranking switched off a top teacher counts as a normal one, an Important one does not
    assert not exempt(teacher(1, "top"), rank_teachers=False)
    assert exempt(teacher(1, "normal", important=True), rank_teachers=False)


def test_candidate_starts_offer_late_cells_only_to_a_senior_teachers_session() -> None:
    both = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top"),
        teacher(2, "high"),
    )
    senior_starts = both.candidate_starts(both.sessions[1])
    normal_starts = both.candidate_starts(both.sessions[2])
    assert {(d, p) for d, p in senior_starts if p + 1 > 8} == {(d, 9) for d in DAYS}
    assert all(p + 1 <= 8 for _, p in normal_starts)  # held inside the window
    assert (0, 9) in senior_starts and (0, 9) not in normal_starts
    assert (0, 1) in senior_starts and (0, 1) in normal_starts  # inside cells are still offered
    # a senior teacher whose Preferred cells are not the late ones is held inside as well
    early = model([lecture()], teacher(1, "top", preferred=EARLY))
    assert all(p + 1 <= 8 for _, p in early.candidate_starts(early.sessions[1]))
    # a Prefer window, and a class with no window, are untouched
    soft = model(
        [lecture()],
        teacher(1, "high", preferred=LATE),
        cohorts={1: CohortInfo(1, "Demo Class 1", latest=8, window_must=False)},
    )
    assert (0, 9) in soft.candidate_starts(soft.sessions[1])


# ------------------------------------------------------------------ the solver
def test_the_solver_never_places_a_normal_teachers_session_after_the_window() -> None:
    # she wishes for late periods only, a great deal (x3), but the window is a Must for her
    m = model([lecture(1, 1)], teacher(1, "high"))
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    assert inside(res.placements, m, 1)


def test_a_senior_teacher_with_only_late_wishes_is_placed_late() -> None:
    m = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top"),
        teacher(2, "high"),  # the same wishes, but not senior
    )
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    senior = next(p for p in res.placements if p.session_id == 1)
    assert (
        senior.start == 9
    )  # her Preferred cells are 9 and 10: the window is not worth 750 a period
    assert inside(res.placements, m, 2)  # the normal teacher's session never leaves the window
    report = validate(m, res.placements)
    assert report.clashes == 0
    assert [(i.severity, i.type) for i in report.issues if i.type == "window"] == [
        ("warning", "window")
    ]


def test_an_important_teacher_with_only_late_cells_is_placed_late_not_left_unplaced() -> None:
    m = model([lecture()], teacher(1, "normal", important=True))
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    assert res.placements[0].start == 9


def test_a_senior_teacher_whose_wishes_are_not_the_late_cells_stays_inside() -> None:
    m = model([lecture()], teacher(1, "top", preferred=EARLY))
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert res.unplaced == [] and inside(res.placements, m, 1)


def test_a_senior_teacher_who_can_only_teach_late_is_placed_late_and_a_normal_one_is_not() -> None:
    # every cell inside the window is closed to both teachers: only the late cells are left
    shut = EARLY
    m = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top", unavailable=shut),
        teacher(2, "normal", preferred=LATE, unavailable=shut),
    )
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert [p.session_id for p in res.placements] == [1]
    assert res.unplaced and hard_clashes(m, res.placements) == []
    # the greedy start reads the same candidate cells
    got = greedy(m, {})
    assert list(got) == [1] and got[1].start == 9


# ------------------------------------------------------------------ the checker
def test_the_checker_calls_a_senior_teachers_late_cell_a_warning_and_the_rest_a_clash() -> None:
    m = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top"),
        teacher(2, "high"),
    )
    r = validate(m, [Placed(1, 0, 9, 1), Placed(2, 0, 9, 3)])
    by_key = {i.key: i for i in r.issues}
    assert by_key["window:1:1"].severity == "warning"  # her own Preferred cells
    assert by_key["window:1:1"].cost == CLASS_WINDOW * 2  # a soft window: the class-window cost
    assert by_key["window:2:1"].severity == "clash" and by_key["window:2:1"].cost == 0
    assert r.clashes == 1
    # one cell short of her wishes (8 and 9, but only 9 and 10 are Preferred): a clash again
    short = validate(m, [Placed(1, 0, 8, 1)])
    assert {i.key: i.severity for i in short.issues}["window:1:1"] == "clash"
    # inside the window nothing is reported
    assert not [i for i in validate(m, [Placed(1, 0, 1, 1)]).issues if i.type == "window"]


def test_the_checker_still_holds_a_senior_teacher_whose_wishes_are_elsewhere() -> None:
    m = model([lecture()], teacher(1, "top", preferred=EARLY))
    r = validate(m, [Placed(1, 0, 9, 1)])
    assert {i.key: i.severity for i in r.issues}["window:1:1"] == "clash"


# ------------------------------------------------------------------ the placement options
def test_the_options_offer_a_senior_teachers_late_cell_as_a_warning() -> None:
    m = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top"),
        teacher(2, "high"),
    )

    def slot(session: int, day: int, start: int) -> tuple[str, list[tuple[str, str]]]:
        got = next(
            s for s in placement_options(m, [], session).slots if (s.day, s.start) == (day, start)
        )
        return got.time_status, [(r.severity, r.kind) for r in got.reasons]

    assert slot(1, 0, 9) == ("warning", [("warning", "window")])
    assert slot(2, 0, 9) == ("clash", [("clash", "window")])
    assert slot(1, 0, 8) == ("clash", [("clash", "window")])  # period 8 is not one of her wishes
    assert slot(1, 0, 1) == ("ok", [])
    assert slot(2, 0, 1) == ("ok", [])


# ------------------------------------------------------------------ parity
def test_the_evaluator_the_solver_and_the_checker_agree_on_an_exempt_placement() -> None:
    m = model(
        [lecture(1, 1, 2, SEC_A), lecture(2, 2, 2, SEC_B)],
        teacher(1, "top"),
        teacher(2, "high", preferred=EARLY),
    )
    res = solve_once(m, SolveRequest(time_limit=4, workers=2), None, None, "full", 0.0)
    assert res.status == "optimal" and not res.unplaced
    placed = {p.session_id: p for p in res.placements}
    assert placed[1].start == 9 and placed[2].start + 1 <= 8
    total, parts = objective.evaluate(m, placed)
    assert total == round(res.objective)
    # the senior session pays the soft window at the class-window weight (two periods outside),
    # and nothing for her wishes; the normal teacher's session is inside and pays nothing
    assert parts["start_costs"] == CLASS_WINDOW * 2
    issues = {i.key: i for i in validate(m, res.placements).issues}
    assert issues["window:1:1"].cost == parts["start_costs"]


def test_a_partly_outside_session_costs_only_the_periods_outside() -> None:
    # a 2-period session at 8-9: one period outside, and both cells are Preferred
    wishes = frozenset({(0, 8), (0, 9)})
    m = model(
        [lecture()],
        teacher(1, "top", preferred=wishes),
    )
    placed = {1: Placed(1, 0, 8, 1)}
    assert m.window_exempt(m.sessions[1], 0, 8)
    _, parts = objective.evaluate(m, placed)
    assert parts["start_costs"] == CLASS_WINDOW
    issue = next(i for i in validate(m, list(placed.values())).issues if i.type == "window")
    assert issue.severity == "warning" and issue.cost == CLASS_WINDOW
