"""The validator and placement options (spec 10.6) on hand-built models, plus property tests
that compare them with a brute-force checker on random tiny timetables (spec 17.1)."""

from __future__ import annotations

import time
from itertools import combinations

from hypothesis import given, settings
from hypothesis import strategies as st

from saarini.domain.model import (
    CohortInfo,
    HallInfo,
    Pin,
    SessionInfo,
    TeacherInfo,
    TimetableModel,
)
from saarini.domain.options import placement_options
from saarini.domain.validator import Placed, validate

# Units: 0, 1 = class 1 sections A and B; 2 = class 2
CLASS1, CLASS2 = 0b011, 0b100
SEC_A, SEC_B = 0b001, 0b010


def make_model(sessions: list[SessionInfo], **kw: object) -> TimetableModel:
    base: dict[str, object] = dict(
        term_id=1,
        days=(0, 1, 2, 3, 4),
        periods=tuple(range(1, 11)),
        period_labels={p: f"P{p}" for p in range(1, 11)},
        boundary_after={4: "hard", 2: "soft"},  # lunch after P4, short break after P2
        allow_soft_doubles=True,
        halls={
            1: HallInfo(1, "Hall 1", 60, frozenset({"projector"}), 1),
            2: HallInfo(2, "Hall 2", 30, frozenset(), 1),
            3: HallInfo(3, "Hall 3", 200, frozenset(), 2),
        },
        teachers={
            1: TeacherInfo(1, "Dr Demo 001", "Dr D001"),
            2: TeacherInfo(2, "Dr Demo 002", "Dr D002"),
        },
        sessions={s.id: s for s in sessions},
        unit_count=3,
        unit_sizes=(30.0, 30.0, 40.0),
        unit_cohort=(1, 1, 2),
        cohort_names={1: "Demo Class 1", 2: "Demo Class 2"},
        cohorts={1: CohortInfo(1, "Demo Class 1"), 2: CohortInfo(2, "Demo Class 2")},
    )
    base.update(kw)
    return TimetableModel(**base)  # type: ignore[arg-type]


def sess(
    sid: int,
    mask: int = CLASS1,
    teachers: tuple[int, ...] = (1,),
    duration: int = 1,
    batch: int | None = None,
    headcount: int = 50,
    **kw: object,
) -> SessionInfo:
    cohorts = tuple(sorted({1 if mask & CLASS1 else 0, 2 if mask & CLASS2 else 0} - {0}))
    return SessionInfo(
        id=sid,
        batch_id=batch if batch is not None else sid,
        offering_id=sid,
        course_id=sid,
        kind="lecture",
        index=0,
        duration=duration,
        teacher_ids=teachers,
        mask=mask,
        headcount=headcount,
        estimated=False,
        cohort_ids=cohorts,
        label=f"DC{sid} L",
        **kw,  # type: ignore[arg-type]
    )


def types(report: object) -> dict[str, str]:
    return {i.type: i.severity for i in report.issues}  # type: ignore[attr-defined]


def keys(report: object) -> set[str]:
    return {i.key for i in report.issues}  # type: ignore[attr-defined]


# ------------------------------------------------------------------ hard rules
def test_clean_timetable_has_no_clashes() -> None:
    m = make_model([sess(1, CLASS1, (1,)), sess(2, CLASS2, (2,), headcount=40)])
    r = validate(m, [Placed(1, 0, 1, 1), Placed(2, 0, 1, 3)])
    assert r.clashes == 0 and r.placed == 2 and r.unplaced == 0


def test_unplaced_is_a_clash_with_a_big_cost() -> None:
    m = make_model([sess(1, duration=2)])
    r = validate(m, [])
    assert keys(r) == {"unplaced:1"} and r.clashes == 1 and r.score == 20_000


def test_teacher_students_and_hall_double_booking() -> None:
    m = make_model([sess(1, SEC_A, (1,)), sess(2, SEC_A, (1,))])
    r = validate(m, [Placed(1, 0, 3, 1), Placed(2, 0, 3, 1)])
    assert {"teacher:1:1:2", "students:1:2", "hall:1:1:2"} <= keys(r)
    msg = next(i.message for i in r.issues if i.type == "students")
    assert "Demo Class 1" in msg and "Monday P3" in msg and "About 30 students" in msg


def test_sections_and_practical_groups_run_in_parallel() -> None:
    m = make_model([sess(1, SEC_A, (1,)), sess(2, SEC_B, (2,))])
    r = validate(m, [Placed(1, 2, 5, 1), Placed(2, 2, 5, 3)])
    assert r.clashes == 0


def test_whole_class_clashes_with_a_section() -> None:
    m = make_model([sess(1, CLASS1, (1,)), sess(2, SEC_B, (2,))])
    r = validate(m, [Placed(1, 2, 5, 1), Placed(2, 2, 5, 3)])
    assert "students:1:2" in keys(r)


def test_double_period_overlap_is_reported_once() -> None:
    m = make_model([sess(1, CLASS1, (1,), duration=2), sess(2, CLASS1, (2,), duration=2)])
    r = validate(m, [Placed(1, 1, 5, 1), Placed(2, 1, 5, 3)])
    assert [i.key for i in r.issues if i.type == "students"] == ["students:1:2"]


def test_tba_teacher_blocks_nobody() -> None:
    m = make_model([sess(1, SEC_A, ()), sess(2, SEC_B, ())])
    assert validate(m, [Placed(1, 0, 1, 1), Placed(2, 0, 1, 3)]).clashes == 0


def test_span_across_lunch_and_off_days() -> None:
    m = make_model([sess(1, duration=2), sess(2)])
    r = validate(m, [Placed(1, 0, 4, 1), Placed(2, 5, 1, 3)])  # P4-P5 crosses lunch; Saturday
    assert types(r)["bad_time"] == "clash"
    assert {"bad-time:1", "bad-time:2"} <= keys(r)


def test_soft_break_double_is_a_warning() -> None:
    m = make_model([sess(1, duration=2)])
    r = validate(m, [Placed(1, 0, 2, 1)])
    assert types(r) == {"period_pair": "warning"}


def test_capacity_features_and_no_hall() -> None:
    m = make_model(
        [
            sess(1, headcount=50, required_features=frozenset({"projector"})),
            sess(2, CLASS2, (2,), headcount=40),
            sess(3, CLASS2, (2,), headcount=10, needs_hall=False),
        ]
    )
    r = validate(m, [Placed(1, 0, 1, 2), Placed(2, 1, 1, None), Placed(3, 2, 1, None)])
    assert types(r)["capacity"] == "clash" and types(r)["features"] == "clash"
    assert "no-hall:2" in keys(r) and not any(":3" in k for k in keys(r))
    assert "50 students, but Hall 2 seats 30" in " ".join(i.message for i in r.issues)


def test_capacity_tolerance() -> None:
    m = make_model([sess(1, headcount=33)], capacity_tolerance=0.1)
    assert validate(m, [Placed(1, 0, 1, 2)]).clashes == 0


def test_unavailable_teacher_hall_class_and_department() -> None:
    teachers = {1: TeacherInfo(1, "Dr Demo 001", "Dr D001", unavailable=frozenset({(0, 1)}))}
    halls = {1: HallInfo(1, "Hall 1", 60, frozenset(), 1, frozenset({(0, 1)}))}
    m = make_model(
        [sess(1), sess(2, CLASS2, (), headcount=10)],
        teachers=teachers,
        halls=halls,
        unit_unavailable={2: frozenset({(1, 1)})},
        department_unavailable=frozenset({(1, 1)}),
    )
    r = validate(m, [Placed(1, 0, 1, 1), Placed(2, 1, 1, None)])
    assert {
        "teacher-unavailable:1:1",
        "hall-unavailable:1",
        "class-unavailable:2",
        "dept-unavailable:2",
    } <= keys(r)


def test_pins_and_hall_locks() -> None:
    m = make_model([sess(1, pin=Pin(1, 3, 1)), sess(2, CLASS2, (2,), headcount=10, hall_lock=2)])
    r = validate(m, [Placed(1, 1, 4, 3), Placed(2, 0, 1, 3)])
    assert {"pin:1", "hall-lock:1", "hall-lock:2"} <= keys(r)
    assert validate(m, [Placed(1, 1, 3, 1), Placed(2, 0, 1, 2)]).clashes == 0


def test_class_window_must_and_prefer() -> None:
    cohorts = {
        1: CohortInfo(1, "Demo Class 1", earliest=3, latest=8, window_must=True),
        2: CohortInfo(2, "Demo Class 2", earliest=3),
    }
    m = make_model([sess(1), sess(2, CLASS2, (2,), headcount=10)], cohorts=cohorts)
    r = validate(m, [Placed(1, 0, 9, 1), Placed(2, 0, 1, 2)])
    by_key = {i.key: i.severity for i in r.issues}
    assert by_key["window:1:1"] == "clash" and by_key["window:2:2"] == "warning"


def test_teacher_limits_must_and_prefer() -> None:
    teachers = {
        1: TeacherInfo(1, "Dr Demo 001", "D1", max_day=1, max_day_must=True),
        2: TeacherInfo(2, "Dr Demo 002", "D2", max_week=1),
    }
    m = make_model(
        [sess(1, SEC_A), sess(2, SEC_A, batch=9), sess(3, CLASS2, (2,)), sess(4, SEC_B, (2,))],
        teachers=teachers,
    )
    r = validate(
        m, [Placed(1, 0, 1, 1), Placed(2, 0, 2, 1), Placed(3, 1, 1, 3), Placed(4, 2, 1, 3)]
    )
    by_key = {i.key: i.severity for i in r.issues}
    assert by_key["teacher-day:1:0"] == "clash" and by_key["teacher-week:2"] == "warning"


# ------------------------------------------------------------------ soft goals
def test_teacher_avoid_and_priority_weighting() -> None:
    normal = TeacherInfo(1, "Dr Demo 001", "D1", avoid=frozenset({(0, 1)}))
    vip = TeacherInfo(1, "Dr Demo 001", "D1", priority="highest", avoid=frozenset({(0, 1)}))
    r1 = validate(make_model([sess(1)], teachers={1: normal}), [Placed(1, 0, 1, 1)])
    r2 = validate(make_model([sess(1)], teachers={1: vip}), [Placed(1, 0, 1, 1)])
    assert types(r1)["preference"] == "warning"
    assert r2.score == 10 * r1.score


def test_neutral_cells_cost_only_when_teacher_marked_preferred() -> None:
    plain = make_model([sess(1)])
    picky = make_model(
        [sess(1)], teachers={1: TeacherInfo(1, "D", "D", preferred=frozenset({(1, 1)}))}
    )
    assert validate(plain, [Placed(1, 0, 1, 1)]).score == 0
    assert validate(picky, [Placed(1, 0, 1, 1)]).score > 0
    assert validate(picky, [Placed(1, 1, 1, 1)]).score == 0


def test_spread_same_hall_and_hall_fit() -> None:
    m = make_model([sess(1, batch=7, headcount=20), sess(2, batch=7, headcount=20)])
    r = validate(m, [Placed(1, 0, 1, 2), Placed(2, 0, 3, 3)])
    t = types(r)
    assert t["spread"] == "warning" and t["same_hall"] == "info" and t["hall_fit"] == "info"


def test_gaps_for_students_and_teachers() -> None:
    m = make_model([sess(1), sess(2, batch=1)])
    r = validate(m, [Placed(1, 0, 1, 1), Placed(2, 0, 3, 1)])
    assert {"class-gap:1:0", "teacher-gap:1:0"} <= keys(r)
    lunch = validate(m, [Placed(1, 0, 4, 1), Placed(2, 0, 5, 1)])  # P4 then P5 across lunch
    assert not any(k.startswith(("class-gap", "teacher-gap")) for k in keys(lunch))


def test_building_changes() -> None:
    m = make_model([sess(1, headcount=20), sess(2, headcount=20)])
    r = validate(m, [Placed(1, 0, 5, 1), Placed(2, 0, 6, 3)])  # Hall 1 (bldg 1) -> Hall 3 (bldg 2)
    assert "teacher-building:1:0:5" in keys(r) and "class-building:1:0:5" in keys(r)


def test_chain_back_to_back() -> None:
    a = sess(1, SEC_A, (1,), headcount=20, component_id=5, chain=True)
    b = sess(2, SEC_B, (2,), headcount=20, component_id=5, chain=True)
    m = make_model([a, b])
    assert "chain:5:0" not in keys(validate(m, [Placed(1, 0, 5, 1), Placed(2, 0, 6, 1)]))
    assert "chain:5:0" in keys(validate(m, [Placed(1, 0, 5, 1), Placed(2, 0, 7, 1)]))
    assert "chain:5:0" in keys(validate(m, [Placed(1, 0, 5, 1), Placed(2, 1, 6, 1)]))


def test_class_limits() -> None:
    cohorts = {1: CohortInfo(1, "Demo Class 1", max_day=2, max_consecutive=2)}
    m = make_model([sess(i, teachers=(), headcount=10) for i in range(1, 4)], cohorts=cohorts)
    r = validate(m, [Placed(i, 0, i + 4, 2) for i in range(1, 4)])
    assert {"class-day:1:0", "class-run:1:0"} <= keys(r)


# ------------------------------------------------------------------ cabins and groups (M.Com)
def cabin(
    sid: int, mask: int = SEC_A, teachers: tuple[int, ...] = (), headcount: int = 9
) -> SessionInfo:
    return sess(sid, mask, teachers, headcount=headcount, hall_optional=True)


def test_cabin_session_without_a_hall_is_fine() -> None:
    m = make_model([cabin(1, teachers=(1,))])
    r = validate(m, [Placed(1, 0, 1, None)])
    assert "no-hall:1" not in keys(r) and r.clashes == 0 and "cabin-grey:1" not in keys(r)
    # an ordinary session with no hall still warns
    m2 = make_model([sess(1, headcount=9)])
    assert "no-hall:1" in keys(validate(m2, [Placed(1, 0, 1, None)]))


def test_many_cabin_sessions_at_once_need_different_teachers() -> None:
    sessions = [cabin(1, SEC_A, (1,)), cabin(2, SEC_B, (2,)), cabin(3, CLASS2, ())]
    m = make_model(sessions)
    assert validate(m, [Placed(i, 0, 1, None) for i in (1, 2, 3)]).clashes == 0
    m = make_model([cabin(1, SEC_A, (1,)), cabin(2, SEC_B, (1,))])
    r = validate(m, [Placed(1, 0, 1, None), Placed(2, 0, 1, None)])
    assert keys(r) == {"teacher:1:1:2"}


def test_cabin_session_given_a_hall_follows_hall_rules() -> None:
    m = make_model([cabin(1, SEC_A, (1,), headcount=40), cabin(2, SEC_B, (2,), headcount=9)])
    r = validate(m, [Placed(1, 0, 1, 2), Placed(2, 0, 1, 2)])  # Hall 2 seats 30
    assert {"capacity:1", "hall:2:1:2"} <= keys(r)


def test_group_size_limit_and_grey_cabin() -> None:
    big = sess(1, headcount=31, max_group_size=30, auto_group=True)
    r = validate(make_model([big]), [Placed(1, 0, 1, 1)])
    assert "group-size:1" in keys(r) and types(r)["group_size"] == "clash"
    fine = sess(1, headcount=30, max_group_size=30)
    assert "group-size:1" not in keys(validate(make_model([fine]), [Placed(1, 0, 1, 1)]))
    grey = cabin(1, teachers=(1,), headcount=14)
    r = validate(make_model([grey], cabin_usual=12), [Placed(1, 0, 1, None)])
    assert types(r)["cabin"] == "info" and "cabin-grey:1" in keys(r)
    usual = cabin(1, teachers=(1,), headcount=12)
    assert "cabin-grey:1" not in keys(validate(make_model([usual]), [Placed(1, 0, 1, None)]))


def test_preferred_big_hall_is_not_a_fit_note_for_automatic_groups() -> None:
    plain = sess(1, headcount=25, preferred_halls=(3,))
    auto = sess(2, SEC_B, (2,), headcount=25, preferred_halls=(3,), auto_group=True)
    m = make_model([plain, auto])
    r = validate(m, [Placed(1, 0, 1, 3), Placed(2, 1, 1, 3)])
    assert "hall-fit:1" in keys(r) and "hall-fit:2" not in keys(r)


def test_chain_groups_are_independent_pairs() -> None:
    def pair(a: int, b: int, group: str) -> list[SessionInfo]:
        return [
            sess(a, SEC_A, (1,), headcount=20, component_id=5, chain=True, chain_group=group),
            sess(b, SEC_B, (2,), headcount=20, component_id=5, chain=True, chain_group=group),
        ]

    m = make_model([*pair(1, 2, "L1"), *pair(3, 4, "L2")])
    good = [Placed(1, 0, 5, 1), Placed(2, 0, 6, 1), Placed(3, 1, 5, 1), Placed(4, 1, 6, 1)]
    assert not [k for k in keys(validate(m, good)) if k.startswith("chain:")]
    bad = [Placed(1, 0, 5, 1), Placed(2, 0, 6, 1), Placed(3, 1, 5, 1), Placed(4, 1, 8, 1)]
    assert "chain:5:L2:0" in keys(validate(m, bad)) and "chain:5:L1:0" not in keys(validate(m, bad))


def test_tutorial_teacher_note_only_when_students_are_shared() -> None:
    lecture = sess(1, SEC_A, (1,), headcount=20)
    tut = sess(2, SEC_A, (1,), headcount=10, auto_group=True)
    tut = SessionInfo(**{**tut.__dict__, "kind": "tutorial", "course_id": 1})
    lecture = SessionInfo(**{**lecture.__dict__, "course_id": 1})
    placed = [Placed(1, 0, 1, 1), Placed(2, 1, 1, 2)]
    assert "tutorial-teacher:2" in keys(validate(make_model([lecture, tut]), placed))
    apart = SessionInfo(**{**tut.__dict__, "mask": SEC_B})
    assert "tutorial-teacher:2" not in keys(validate(make_model([lecture, apart]), placed))
    other = SessionInfo(**{**tut.__dict__, "teacher_ids": (2,)})
    assert "tutorial-teacher:2" not in keys(validate(make_model([lecture, other]), placed))


def test_options_for_a_cabin_session_pick_no_hall() -> None:
    m = make_model([cabin(1, SEC_A, (1,))])
    o = placement_options(m, [], 1)
    slot = next(s for s in o.slots if (s.day, s.start) == (0, 1))
    assert slot.best_hall is None and slot.status == "ok" and slot.halls


# ------------------------------------------------------------------ placement options
def test_options_tint_clashes_warnings_and_pick_a_hall() -> None:
    teachers = {1: TeacherInfo(1, "Dr Demo 001", "D1", avoid=frozenset({(0, 2)}))}
    m = make_model(
        [sess(1, SEC_A, (1,), headcount=25), sess(2, SEC_A, (2,), headcount=25)],
        teachers=teachers,
    )
    o = placement_options(m, [Placed(2, 0, 1, 1)], 1)
    slot = {(s.day, s.start): s for s in o.slots}
    assert slot[(0, 1)].status == "clash"
    assert any(r.kind == "students_busy" for r in slot[(0, 1)].reasons)
    assert slot[(0, 2)].status == "warning"
    assert slot[(0, 3)].status == "ok" and slot[(0, 3)].best_hall == 2  # snuggest fit
    hall1 = next(h for h in slot[(0, 3)].halls if h.hall_id == 1)
    assert hall1.status == "ok"


def test_options_hall_busy_and_swaps() -> None:
    m = make_model([sess(1, SEC_A, (1,), headcount=20), sess(2, SEC_A, (1,), headcount=20)])
    placed = [Placed(1, 0, 1, 1), Placed(2, 1, 1, 1)]
    o = placement_options(m, placed, 1)
    tue = next(s for s in o.slots if (s.day, s.start) == (1, 1))
    assert tue.time_status == "clash"
    assert [w.session_id for w in o.swaps] == [2]


# ------------------------------------------------------------------ property tests
def brute_force_clashes(m: TimetableModel, placed: list[Placed]) -> set[str]:
    out: set[str] = set()
    for p, q in combinations(sorted(placed, key=lambda x: x.session_id), 2):
        a, b = m.sessions[p.session_id], m.sessions[q.session_id]
        cells_a = {(p.day, x) for x in range(p.start, p.start + a.duration)}
        cells_b = {(q.day, x) for x in range(q.start, q.start + b.duration)}
        if not cells_a & cells_b:
            continue
        for t in set(a.teacher_ids) & set(b.teacher_ids):
            out.add(f"teacher:{t}:{a.id}:{b.id}")
        if a.mask & b.mask:
            out.add(f"students:{a.id}:{b.id}")
        if p.hall_id is not None and p.hall_id == q.hall_id:
            out.add(f"hall:{p.hall_id}:{a.id}:{b.id}")
    return out


@st.composite
def tiny_timetable(draw: st.DrawFn) -> tuple[TimetableModel, list[Placed]]:
    n = draw(st.integers(1, 7))
    sessions = [
        sess(
            i,
            draw(st.integers(1, 7)),
            tuple(draw(st.sets(st.integers(1, 2), max_size=2))),
            draw(st.integers(1, 2)),
            headcount=10,
            hall_optional=draw(st.booleans()),
        )
        for i in range(1, n + 1)
    ]
    m = make_model(sessions, boundary_after={})
    placed = []
    for s in sessions:
        if draw(st.booleans()):
            placed.append(
                Placed(
                    s.id,
                    draw(st.integers(0, 1)),
                    draw(st.integers(1, 4)),
                    draw(st.sampled_from([None, 1, 2, 3] if s.hall_optional else [1, 2, 3])),
                )
            )
    return m, placed


@settings(max_examples=300, deadline=None)
@given(tiny_timetable())
def test_validator_agrees_with_brute_force(case: tuple[TimetableModel, list[Placed]]) -> None:
    m, placed = case
    r = validate(m, placed)
    pair_types = {"teacher", "students", "hall"}
    found = {i.key for i in r.issues if i.type in pair_types}
    assert found == brute_force_clashes(m, placed)
    assert r.unplaced == len(m.sessions) - len(placed)


@settings(max_examples=150, deadline=None)
@given(tiny_timetable())
def test_options_agree_with_the_validator(case: tuple[TimetableModel, list[Placed]]) -> None:
    """Placing a session where options say 'no clash' (time and hall) adds no pair clash."""
    m, placed = case
    target = next(iter(m.sessions))
    others = [p for p in placed if p.session_id != target]
    before = {
        i.key for i in validate(m, others).issues if i.type in {"teacher", "students", "hall"}
    }
    for slot in placement_options(m, others, target, with_swaps=False).slots:
        for h in slot.halls:
            trial = [*others, Placed(target, slot.day, slot.start, h.hall_id)]
            after = {
                i.key
                for i in validate(m, trial).issues
                if i.type in {"teacher", "students", "hall"}
            }
            clean = slot.time_status != "clash" and h.status != "clash"
            assert clean == (after == before), (slot, h)


def test_speed_on_a_department_sized_timetable() -> None:
    """About 700 sessions over 75 units: validate under 50 ms, options under 30 ms (spec 10.6)."""
    units = 75
    halls = {h: HallInfo(h, f"Hall {h}", 120, frozenset(), h % 3) for h in range(1, 31)}
    teachers = {t: TeacherInfo(t, f"Dr Demo {t:03}", f"D{t}") for t in range(1, 111)}
    sessions = []
    placed = []
    for i in range(1, 701):
        mask = (1 << (i % units)) | (1 << ((i * 7) % units))
        sessions.append(sess(i, mask, (1 + i % 110,), 1 + (i % 3 == 0), headcount=40))
    m = make_model(
        sessions,
        halls=halls,
        teachers=teachers,
        unit_count=units,
        unit_sizes=tuple([30.0] * units),
        unit_cohort=tuple(u // 5 for u in range(units)),
        cohort_names={c: f"Demo Class {c}" for c in range(16)},
        cohorts={c: CohortInfo(c, f"Demo Class {c}") for c in range(16)},
    )
    for i, s in enumerate(sessions):
        placed.append(Placed(s.id, i % 5, 1 + (i // 5) % 8, 1 + i % 30))
    validate(m, placed)  # warm the unit cache
    t0 = time.perf_counter()
    validate(m, placed)
    v_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    placement_options(m, placed, 1)
    o_ms = (time.perf_counter() - t0) * 1000
    # generous margins so slow CI machines don't flake; the spec targets are 50 and 30 ms
    assert v_ms < 200, v_ms
    assert o_ms < 150, o_ms


def test_a_wait_longer_than_the_limit_is_reported_and_the_limit_can_be_changed() -> None:
    m = make_model([sess(1), sess(2, batch=1)])
    far = [Placed(1, 0, 1, 1), Placed(2, 0, 5, 1)]  # three free periods between
    assert "class-wait:1:0" in keys(validate(m, far))
    near = [Placed(1, 0, 1, 1), Placed(2, 0, 4, 1)]  # two free periods: fine
    assert "class-wait:1:0" not in keys(validate(m, near))
    loose = make_model([sess(1), sess(2, batch=1)], max_student_gap=0)  # 0 = no limit
    assert "class-wait:1:0" not in keys(validate(loose, far))
    strict = make_model([sess(1), sess(2, batch=1)], max_student_gap=1)
    assert "class-wait:1:0" in keys(validate(strict, near))


def test_a_teachers_wait_is_reported_only_when_a_limit_is_chosen() -> None:
    # Two classes of the same teacher with three free periods between: no limit unless chosen.
    far = [Placed(1, 0, 1, 1), Placed(2, 0, 5, 1)]
    off = make_model([sess(1), sess(2, batch=1)])
    assert off.max_teacher_gap == 0
    assert "teacher-wait:1:0" not in keys(validate(off, far))
    on = make_model([sess(1), sess(2, batch=1)], max_teacher_gap=2)
    assert "teacher-wait:1:0" in keys(validate(on, far))
    near = [Placed(1, 0, 1, 1), Placed(2, 0, 4, 1)]  # two free periods: inside the limit
    assert "teacher-wait:1:0" not in keys(validate(on, near))
    assert "teacher-wait:1:0" in keys(
        validate(make_model([sess(1), sess(2, batch=1)], max_teacher_gap=1), near)
    )
