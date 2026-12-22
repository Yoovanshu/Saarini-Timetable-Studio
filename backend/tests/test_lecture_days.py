"""At "Very high" the spread goal is a rule for lectures: the sessions of one lecture group never
share a weekday (the office's standing rule: a 3- or 4-period course is a double and a single, or
two doubles, on different days). Below Very high it stays a cost, and tutorials and practicals are
never held to it. The rule yields for a group taught by a senior teacher (top or highest level, or
Important) who has Preferred times: the teacher's own wishes outweigh it. Every name and number
here is made up."""

from __future__ import annotations

from dataclasses import replace

from saarini.domain.model import (
    DEFAULT_WEIGHTS,
    HIGH,
    VERY_HIGH,
    Pin,
    SessionInfo,
    TeacherInfo,
    TimetableModel,
)
from saarini.domain.options import placement_options
from saarini.domain.validator import Placed, validate
from saarini.solver.build import SolveRequest, solve
from saarini.solver.greedy import greedy
from tests.test_solver import hard_clashes
from tests.test_validator import CLASS1, CLASS2, SEC_A, SEC_B, make_model, sess

MONDAY = {(0, p) for p in range(1, 11)}


def teachers(*who: int, lecturer: str = "high") -> dict[int, TeacherInfo]:
    """Teachers who only wish for Monday, and wish for it a great deal, so that every soft cost
    favours stacking a group's sessions on Monday. Teacher 1 gives the lectures and is NOT senior
    (level "high", three times a normal wish), so the one-a-day rule holds for her groups; the
    others (tutorials, practicals) are senior, which the rule does not look at."""
    return {
        t: TeacherInfo(
            t,
            f"Dr Demo {t:03}",
            f"D{t}",
            priority=lecturer if t == 1 else "highest",
            preferred=frozenset(MONDAY),
        )
        for t in who
    }


def wishing(
    tid: int,
    level: str = "top",
    preferred: frozenset[tuple[int, int]] = frozenset(MONDAY),
    avoid: frozenset[tuple[int, int]] = frozenset(),
    important: bool = False,
) -> TeacherInfo:
    """A teacher of the given level whose only wish is Monday (or the cells given). An Important
    teacher also has every other cell closed, as the loader does (`hard`)."""
    closed = (
        frozenset((d, p) for d in range(5) for p in range(1, 11)) - preferred
        if important
        else frozenset()
    )
    return TeacherInfo(
        tid,
        f"Dr Demo {tid:03}",
        f"D{tid}",
        priority=level,
        unavailable=closed,
        avoid=avoid,
        preferred=preferred,
        important=important,
        hard=closed,
    )


def model(sessions: list[SessionInfo], spread: int, **kw: object) -> TimetableModel:
    kw.setdefault("teachers", teachers(1, 2, 3))
    return make_model(sessions, weights={**DEFAULT_WEIGHTS, "spread": spread}, **kw)


def of_kind(s: SessionInfo, kind: str) -> SessionInfo:
    return replace(s, kind=kind)


def days_of(placements: list[Placed], ids: tuple[int, ...]) -> list[int]:
    got = {p.session_id: p.day for p in placements}
    return sorted(got[i] for i in ids)


def run(m: TimetableModel, **kw: object) -> list[Placed]:
    res = solve(m, SolveRequest(time_limit=4, workers=2, **kw))  # type: ignore[arg-type]
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    return res.placements


def double_and_single(batch: int = 7) -> list[SessionInfo]:
    """A 3-period course: the double and the single of one lecture group."""
    return [sess(1, CLASS1, (1,), 2, batch=batch), sess(2, CLASS1, (1,), 1, batch=batch)]


def two_doubles(batch: int = 7) -> list[SessionInfo]:
    """A 4-period course: two doubles."""
    return [sess(1, CLASS1, (1,), 2, batch=batch), sess(2, CLASS1, (1,), 2, batch=batch)]


# ------------------------------------------------------------------ the solver
def test_a_double_and_a_single_share_a_day_at_high_and_never_at_very_high() -> None:
    high = days_of(run(model(double_and_single(), HIGH)), (1, 2))
    assert high[0] == high[1] == 0  # the soft cost loses to the teacher's wish for Monday
    very = days_of(run(model(double_and_single(), VERY_HIGH)), (1, 2))
    assert very[0] != very[1]


def test_two_doubles_share_a_day_at_high_and_never_at_very_high() -> None:
    high = days_of(run(model(two_doubles(), HIGH)), (1, 2))
    assert high[0] == high[1] == 0
    very = days_of(run(model(two_doubles(), VERY_HIGH)), (1, 2))
    assert very[0] != very[1]


def test_a_fixed_session_keeps_the_rest_of_its_group_off_its_day() -> None:
    m = model(double_and_single(), VERY_HIGH)
    locked = {1: Placed(1, 0, 1, 1, True)}  # the double is locked on Monday
    kept = days_of(run(m, mode="keep_locked", current=locked), (1, 2))
    assert kept[0] == 0 and kept[1] != 0
    # the same when the double is simply not selected ("place only these")
    sel = days_of(
        run(m, mode="place_selected", current={1: Placed(1, 0, 1, 1)}, movable={2}), (1, 2)
    )
    assert sel[0] == 0 and sel[1] != 0
    # and the other way round: the single is fixed on Monday, the double goes elsewhere
    other = days_of(run(m, mode="keep_locked", current={2: Placed(2, 0, 1, 1, True)}), (1, 2))
    assert other[0] == 0 and other[1] != 0


def test_tutorials_and_practicals_of_the_same_course_are_not_held_to_it() -> None:
    sessions = [
        *double_and_single(7),
        of_kind(sess(3, SEC_A, (2,), 1, batch=8), "tutorial"),
        of_kind(sess(4, SEC_A, (2,), 1, batch=8), "tutorial"),
        of_kind(sess(5, SEC_B, (3,), 1, batch=9), "practical"),
        of_kind(sess(6, SEC_B, (3,), 1, batch=9), "practical"),
    ]
    got = run(model(sessions, VERY_HIGH))
    lecture = days_of(got, (1, 2))
    assert lecture[0] != lecture[1]
    assert days_of(got, (3, 4)) == [0, 0]  # the tutorial group still stacks on Monday
    assert days_of(got, (5, 6)) == [0, 0]  # and so does the practical group


def test_a_lecture_group_with_more_sessions_than_days_is_left_soft() -> None:
    # three single periods and only two days: no rule can hold, so nothing is left unplaced for it
    sessions = [sess(i, CLASS1, (1,), 1, batch=7) for i in (1, 2, 3)]
    m = model(sessions, VERY_HIGH, days=(0, 1))
    assert len(days_of(run(m), (1, 2, 3))) == 3


def test_a_pinned_pair_stays_where_the_owner_pinned_it() -> None:
    # two sessions pinned to one day are the office's own choice: the rule never unplaces them
    pinned = [
        replace(sess(1, CLASS1, (1,), 2, batch=7), pin=Pin(0, 1)),
        replace(sess(2, CLASS1, (1,), 1, batch=7), pin=Pin(0, 6)),
        sess(3, CLASS1, (1,), 1, batch=7),
    ]
    got = days_of(run(model(pinned, VERY_HIGH)), (1, 2, 3))
    assert got[:2] == [0, 0] and got[2] != 0  # a third session of the group stays off that day


def test_an_unplaced_session_is_allowed_only_when_no_other_day_is_free() -> None:
    # the teacher can only teach on Monday and Tuesday: one session each day, both placed
    off = frozenset((d, p) for d in (2, 3, 4) for p in range(1, 11))
    two_days = teachers(1)
    two_days[1] = replace(two_days[1], unavailable=off)
    got = days_of(run(model(double_and_single(), VERY_HIGH, teachers=two_days)), (1, 2))
    assert got == [0, 1]
    # only Monday is free: the rule leaves the second session unplaced rather than stacking it
    one = frozenset((d, p) for d in (1, 2, 3, 4) for p in range(1, 11))
    mon = teachers(1)
    mon[1] = replace(mon[1], unavailable=one)
    m = model(double_and_single(), VERY_HIGH, teachers=mon)
    res = solve(m, SolveRequest(time_limit=4, workers=2))
    assert len(res.placements) == 1 and len(res.unplaced) == 1
    assert hard_clashes(m, res.placements) == []


def test_the_guided_search_and_the_fill_keep_the_rule_too() -> None:
    # time_limit 9 runs every stage: stage A, stage B, the guided search and the greedy fill
    m = model(two_doubles(), VERY_HIGH)
    res = solve(m, SolveRequest(time_limit=9, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    assert "lns" in res.stats
    ds = days_of(res.placements, (1, 2))
    assert ds[0] != ds[1]


def test_the_greedy_start_and_fill_do_not_stack_a_lecture_group_at_very_high() -> None:
    # the greedy sees only what a teacher avoids: here every day but Monday, at a senior level, so
    # stacking on Monday is its cheapest choice for both sessions unless the rule forbids it
    away = frozenset((d, p) for d in (1, 2, 3, 4) for p in range(1, 11))
    shy = {1: TeacherInfo(1, "Dr Demo 001", "D1", priority="top", avoid=away)}
    soft = greedy(model(double_and_single(), HIGH, teachers=shy), {})
    assert days_of(list(soft.values()), (1, 2)) == [0, 0]
    hard = greedy(model(double_and_single(), VERY_HIGH, teachers=shy), {})
    ds = days_of(list(hard.values()), (1, 2))
    assert len(ds) == 2 and ds[0] != ds[1]
    # a tutorial group is still free to stack
    tut = [of_kind(sess(i, SEC_A, (1,), 1, batch=8), "tutorial") for i in (3, 4)]
    stacked = greedy(model(tut, VERY_HIGH, teachers=shy), {})
    assert days_of(list(stacked.values()), (3, 4)) == [0, 0]
    # the fill (a locked session on Monday): the other session of its group goes to another day
    held = {1: Placed(1, 0, 1, 1, True)}
    left = greedy(model(double_and_single(), VERY_HIGH, teachers=shy), held)
    assert left[2].day != 0


# ------------------------------------------------------------------ the checks stay warnings
def test_a_manual_placement_on_one_day_is_only_a_warning() -> None:
    m = model(double_and_single(), VERY_HIGH)
    report = validate(m, [Placed(1, 0, 1, 1), Placed(2, 0, 6, 1)])
    spread = [i for i in report.issues if i.type == "spread"]
    assert [(i.severity, i.session_ids) for i in spread] == [("warning", (1, 2))]
    assert report.clashes == 0
    assert "2 sessions on Monday" in spread[0].message


def test_the_options_still_offer_the_same_day_as_a_warning() -> None:
    m = model(double_and_single(), VERY_HIGH)
    options = placement_options(m, [Placed(1, 0, 1, 1)], 2)
    cell = next(s for s in options.slots if (s.day, s.start) == (0, 6))
    assert cell.status == "warning"
    assert [r.kind for r in cell.reasons if r.severity == "warning"] == ["spread"]
    other = next(s for s in options.slots if (s.day, s.start) == (1, 6))
    assert other.status == "ok"


# ------------------------------------------------------------------ a senior teacher's wishes win
def two_groups() -> list[SessionInfo]:
    """Two lecture groups, each a double and a single: group 7 (class 1, teacher 1) and group 8
    (class 2, teacher 2), so that one model shows the rule off for one and on for the other."""
    return [
        *double_and_single(7),
        sess(3, CLASS2, (2,), 2, batch=8, headcount=40),
        sess(4, CLASS2, (2,), 1, batch=8, headcount=40),
    ]


def test_one_answer_for_who_is_senior_and_when_the_rule_is_off() -> None:
    ts = {
        1: wishing(1, "top"),
        2: wishing(2, "highest"),
        3: wishing(3, "high"),
        4: wishing(4, "normal", important=True),
        5: wishing(5, "top", preferred=frozenset()),  # senior, but no Preferred cells
        6: wishing(6, "low"),
    }
    m = model(double_and_single(), VERY_HIGH, teachers=ts)
    assert [m.senior_teacher(t) for t in (1, 2, 3, 4, 5, 6)] == [
        True,
        True,
        False,
        True,
        True,
        False,
    ]
    assert not m.senior_teacher(99)  # an unknown teacher
    for who, off in ((1, True), (2, True), (3, False), (4, True), (5, False), (6, False)):
        batch = [replace(s, teacher_ids=(who,)) for s in double_and_single()]
        assert m.one_lecture_a_day(batch) is (not off), who
    # any session of the group with such a teacher frees the whole group
    mixed = [
        replace(double_and_single()[0], teacher_ids=(3,)),
        replace(double_and_single()[1], teacher_ids=(3, 1)),
    ]
    assert m.one_lecture_a_day(mixed) is False
    # a normal teacher's group is held (the rule), and below Very high nothing is held at all
    plain = [replace(s, teacher_ids=(3,)) for s in double_and_single()]
    assert m.one_lecture_a_day(plain) is True
    assert model(double_and_single(), HIGH, teachers=ts).one_lecture_a_day(plain) is False
    # with the ranking switched off every teacher counts as a normal one, except an Important one
    flat = model(double_and_single(), VERY_HIGH, teachers=ts, rank_teachers=False)
    assert [flat.senior_teacher(t) for t in (1, 2, 4)] == [False, False, True]


def test_a_top_teachers_group_may_share_a_day_while_a_normal_teachers_group_never_does() -> None:
    ts = {1: wishing(1, "top"), 2: wishing(2, "high")}
    got = run(model(two_groups(), VERY_HIGH, teachers=ts))
    assert days_of(got, (1, 2)) == [0, 0]  # the top teacher's wish for Monday wins
    other = days_of(got, (3, 4))
    assert other[0] != other[1]  # the other group is still held to the rule


def test_a_highest_teachers_group_may_share_a_day_too() -> None:
    ts = {1: wishing(1, "highest"), 2: wishing(2, "high")}
    got = run(model(two_groups(), VERY_HIGH, teachers=ts))
    assert days_of(got, (1, 2)) == [0, 0]
    assert len(set(days_of(got, (3, 4)))) == 2


def test_an_important_teachers_group_may_share_a_day() -> None:
    # Important: every cell but Monday is closed, so the rule would leave one session unplaced
    ts = {1: wishing(1, "normal", important=True), 2: wishing(2, "high")}
    got = run(model(two_groups(), VERY_HIGH, teachers=ts))
    assert days_of(got, (1, 2)) == [0, 0]
    assert len(set(days_of(got, (3, 4)))) == 2


def test_a_senior_teacher_with_no_preferred_cells_keeps_the_rule() -> None:
    # she wishes to avoid Tuesday to Friday (an Avoid wish is not a Preferred cell): the group is
    # still held, so one of the two sessions goes to a day she would rather avoid
    away = frozenset((d, p) for d in (1, 2, 3, 4) for p in range(1, 11))
    ts = {1: wishing(1, "top", preferred=frozenset(), avoid=away)}
    got = days_of(run(model(double_and_single(), VERY_HIGH, teachers=ts)), (1, 2))
    assert got[0] != got[1]
    # the same teacher, with a Preferred wish for Monday, is free of the rule and stacks on Monday
    free = {1: wishing(1, "top", avoid=away)}
    assert days_of(run(model(double_and_single(), VERY_HIGH, teachers=free)), (1, 2)) == [0, 0]


def test_the_greedy_start_lets_a_senior_teachers_group_share_a_day() -> None:
    away = frozenset((d, p) for d in (1, 2, 3, 4) for p in range(1, 11))
    held = greedy(
        model(
            double_and_single(),
            VERY_HIGH,
            teachers={1: wishing(1, "top", preferred=frozenset(), avoid=away)},
        ),
        {},
    )
    ds = days_of(list(held.values()), (1, 2))
    assert ds[0] != ds[1]
    free = greedy(
        model(double_and_single(), VERY_HIGH, teachers={1: wishing(1, "top", avoid=away)}), {}
    )
    assert days_of(list(free.values()), (1, 2)) == [0, 0]


def test_the_guided_search_keeps_the_exemption_too() -> None:
    ts = {1: wishing(1, "top"), 2: wishing(2, "high")}
    m = model(two_groups(), VERY_HIGH, teachers=ts)
    res = solve(m, SolveRequest(time_limit=9, workers=2))
    assert res.unplaced == [] and hard_clashes(m, res.placements) == []
    assert days_of(res.placements, (1, 2)) == [0, 0]
    assert len(set(days_of(res.placements, (3, 4)))) == 2
