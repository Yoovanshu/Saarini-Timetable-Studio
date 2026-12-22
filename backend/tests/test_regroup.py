"""Regroup after placement (`domain/regroup.py`) on small hand-built timetables: students change
tutorial group only when every rule allows it, nothing is moved, and other classes are untouched."""

from __future__ import annotations

from saarini.domain.model import CohortInfo, HallInfo, SessionInfo, TeacherInfo, TimetableModel
from saarini.domain.regroup import apply, regroup
from saarini.domain.validator import Placed, validate

MON = 0
COURSE = 7


def lecture(
    sid: int, units: tuple[int, ...], teacher: int = 1, course: int = COURSE
) -> SessionInfo:
    return SessionInfo(
        id=sid,
        batch_id=sid,
        offering_id=sid,
        course_id=course,
        kind="lecture",
        index=0,
        duration=1,
        teacher_ids=(teacher,),
        mask=sum(1 << u for u in units),
        headcount=10 * len(units),
        estimated=False,
        cohort_ids=(1,),
        label=f"DC{sid} L",
    )


def tutorial(sid: int, units: tuple[int, ...], teacher: int, **kw: object) -> SessionInfo:
    base: dict[str, object] = dict(
        id=sid,
        batch_id=sid,
        offering_id=90,
        course_id=COURSE,
        kind="tutorial",
        index=0,
        duration=1,
        teacher_ids=(teacher,),
        mask=sum(1 << u for u in units),
        headcount=10 * len(units),
        estimated=False,
        cohort_ids=(1,),
        label=f"DC T{sid}",
        component_id=5,
        auto_group=True,
        max_group_size=10,
    )
    base.update(kw)
    return SessionInfo(**base)  # type: ignore[arg-type]


def make(sessions: list[SessionInfo], **kw: object) -> TimetableModel:
    base: dict[str, object] = dict(
        term_id=1,
        days=(0, 1, 2, 3, 4),
        periods=tuple(range(1, 11)),
        period_labels={p: f"P{p}" for p in range(1, 11)},
        boundary_after={4: "hard"},
        allow_soft_doubles=True,
        halls={h: HallInfo(h, f"Hall {h}", 40, frozenset(), 1) for h in (1, 2, 3, 4)},
        teachers={t: TeacherInfo(t, f"Dr Demo 00{t}", f"Dr D00{t}") for t in (1, 2, 3, 4)},
        sessions={s.id: s for s in sessions},
        unit_count=3,
        unit_sizes=(10.0, 10.0, 10.0),
        unit_cohort=(1, 1, 2),
        cohort_names={1: "Demo Class 1", 2: "Demo Class 2"},
        cohorts={1: CohortInfo(1, "Demo Class 1"), 2: CohortInfo(2, "Demo Class 2")},
    )
    base.update(kw)
    return TimetableModel(**base)  # type: ignore[arg-type]


def crossed(**kw: object) -> tuple[TimetableModel, list[Placed]]:
    """Code 0 has its lecture at P5 and its tutorial at P10; code 1 the other way round."""
    model = make(
        [
            lecture(1, (0,), teacher=1),
            lecture(2, (1,), teacher=2),
            tutorial(10, (1,), teacher=3),  # P6: beside code 0's lecture
            tutorial(11, (0,), teacher=4),  # P10: beside code 1's lecture
        ],
        **kw,
    )
    placed = [
        Placed(1, MON, 5, 1),
        Placed(2, MON, 9, 2),
        Placed(10, MON, 6, 3),
        Placed(11, MON, 10, 4),
    ]
    return model, placed


def waits(model: TimetableModel, placed: list[Placed]) -> int:
    issues = validate(model, placed).issues
    return sum(1 for i in issues if i.type == "gap")


def test_swap_puts_each_code_beside_its_lecture() -> None:
    model, placed = crossed()
    result = regroup(model, placed)
    assert result.groups == {10: frozenset({0}), 11: frozenset({1})}
    assert sorted(result.moved) == [(0, 11, 10), (1, 10, 11)]
    assert result.cost_after < result.cost_before
    after = apply(model, result)
    assert after.sessions[10].mask == 0b01 and after.sessions[11].mask == 0b10
    assert after.sessions[10].headcount == 10 and after.sessions[11].headcount == 10
    # lectures, teachers and the model handed in are untouched
    assert after.sessions[1] is model.sessions[1]
    assert after.sessions[10].teacher_ids == (3,)
    assert model.sessions[10].mask == 0b10
    report = validate(after, placed)
    assert report.clashes == 0
    assert waits(model, placed) > 0 and waits(after, placed) == 0


def test_same_answer_every_time() -> None:
    model, placed = crossed()
    assert regroup(model, placed) == regroup(model, list(reversed(placed)))


def test_groups_made_by_hand_are_left_alone() -> None:
    model, placed = crossed()
    for sid in (10, 11):
        s = model.sessions[sid]
        model.sessions[sid] = SessionInfo(**{**s.__dict__, "auto_group": False})
    result = regroup(model, placed)
    assert result.moved == () and result.groups == {}
    assert apply(model, result).sessions == model.sessions


def test_locked_tutorial_keeps_its_students() -> None:
    model, placed = crossed()
    placed[2] = Placed(10, MON, 6, 3, locked=True)
    assert regroup(model, placed).moved == ()


def test_unplaced_group_is_left_alone() -> None:
    model, placed = crossed()
    assert regroup(model, placed[:3]).moved == ()


def test_a_code_never_joins_a_group_without_its_class() -> None:
    # code 2 belongs to another class: it may not enter a group that holds only Demo Class 1
    model = make(
        [
            lecture(1, (2,)),
            tutorial(10, (1,), teacher=3, max_group_size=30),
            tutorial(11, (2,), teacher=4, max_group_size=30, cohort_ids=(2,)),
        ]
    )
    placed = [Placed(1, MON, 5, 1), Placed(10, MON, 6, 3), Placed(11, MON, 10, 4)]
    assert regroup(model, placed).moved == ()


def test_busy_students_stay() -> None:
    model, placed = crossed()
    model.sessions[3] = lecture(3, (0,), teacher=2, course=8)  # code 0 is busy at P6
    placed.append(Placed(3, MON, 6, 2))
    assert regroup(model, placed).moved == ()


def test_unavailable_students_stay() -> None:
    model, placed = crossed(unit_unavailable={0: frozenset({(MON, 6)})})
    assert regroup(model, placed).moved == ()


def test_tutorial_teacher_who_lectures_the_students_is_not_given_to_them() -> None:
    model, placed = crossed()
    s = model.sessions[10]
    model.sessions[10] = SessionInfo(**{**s.__dict__, "teacher_ids": (1,)})  # lectures code 0
    assert regroup(model, placed).moved == ()


def test_size_limit_and_hall_hold() -> None:
    # one group has room on paper (limit 30) but sits in a hall of 10 seats: only a swap fits
    model, placed = crossed()
    model.halls[3] = HallInfo(3, "Hall 3", 10, frozenset(), 1)
    for sid in (10, 11):
        s = model.sessions[sid]
        model.sessions[sid] = SessionInfo(**{**s.__dict__, "max_group_size": 30})
    result = regroup(model, placed)
    assert {bid: len(units) for bid, units in result.groups.items()} == {10: 1, 11: 1}


def test_a_cabin_group_never_grows() -> None:
    # code 1 would sit better in group 11, which meets in a cabin (no hall): it may not grow
    model = make(
        [
            lecture(2, (1,), teacher=2),
            lecture(3, (0,), teacher=1, course=8),  # code 0 is busy at P6: no swap either
            tutorial(10, (1, 2), teacher=3, max_group_size=30),  # code 2 has no lecture: it stays
            tutorial(11, (0,), teacher=4, max_group_size=30, needs_hall=False, hall_optional=True),
        ],
        unit_cohort=(1, 1, 1),
    )
    placed = [
        Placed(2, MON, 9, 2),
        Placed(3, MON, 6, 1),
        Placed(10, MON, 6, 3),
        Placed(11, MON, 10, None),
    ]
    assert regroup(model, placed).moved == ()
    # with a hall that has the seats, the move is taken
    placed[3] = Placed(11, MON, 10, 4)
    assert regroup(model, placed).moved == ((1, 10, 11),)


def test_class_day_limit_is_respected() -> None:
    # code 1's tutorial is on Tuesday; moving it beside Monday's lecture would make 2 periods
    # on a day where the class allows 1
    model = make(
        [
            lecture(2, (1,), teacher=2),
            lecture(3, (1,), teacher=2, course=8),
            tutorial(10, (1, 2), teacher=3, max_group_size=30),  # code 2 has no lecture: it stays
            tutorial(11, (0,), teacher=4, max_group_size=30),
        ],
        unit_cohort=(1, 1, 1),
        cohorts={1: CohortInfo(1, "Demo Class 1", max_day=1), 2: CohortInfo(2, "Demo Class 2")},
    )
    placed = [
        Placed(2, MON, 9, 2),
        Placed(3, 1, 5, 2),
        Placed(10, 1, 9, 3),  # Tuesday, three free periods after the lecture
        Placed(11, MON, 10, 4),
    ]
    assert regroup(model, placed).moved == ()
    model.cohorts[1] = CohortInfo(1, "Demo Class 1")
    assert regroup(model, placed).moved == ((1, 10, 11),)


def test_a_move_never_empties_a_group() -> None:
    # code 1 would sit better in group 11 (beside its lecture) and group 11 has room, but it is the
    # only code of group 10, and code 0 cannot swap places (group 10's teacher lectures code 0)
    model, placed = crossed()
    for sid in (10, 11):
        s = model.sessions[sid]
        model.sessions[sid] = SessionInfo(**{**s.__dict__, "max_group_size": 30})
    s = model.sessions[10]
    model.sessions[10] = SessionInfo(**{**s.__dict__, "teacher_ids": (1,)})
    result = regroup(model, placed)
    assert result.moved == ()
    assert all(result.groups.values())


def test_a_student_in_two_tutorials_is_not_counted_as_moved_when_nothing_changes() -> None:
    # code 0 sits in a group of two different courses; nothing improves, so nothing moved
    model = make(
        [
            lecture(1, (0,), teacher=1),
            tutorial(10, (0,), teacher=3, max_group_size=30),
            tutorial(11, (1,), teacher=4, max_group_size=30),
            tutorial(12, (0,), teacher=3, course_id=8, component_id=6, max_group_size=30),
            tutorial(13, (1,), teacher=4, course_id=8, component_id=6, max_group_size=30),
        ]
    )
    placed = [
        Placed(1, MON, 5, 1),
        Placed(10, MON, 6, 3),
        Placed(11, MON, 6, 4),
        Placed(12, 1, 6, 3),
        Placed(13, 1, 6, 4),
    ]
    result = regroup(model, placed)
    assert result.moved == () and result.students_moved == 0
