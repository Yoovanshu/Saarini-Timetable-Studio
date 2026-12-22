"""Halls kept for extra tutorials of the 1-year class (for example Pragya Bhawan) and the teachers
who may teach in them: the solver never puts a lecture, practical or other class there, a tutorial
only with teachers who are allowed, the validator flags a manual placement as a clash, and a term
with no such hall behaves as before. Every name here is made up.

Covers: domain/model.py (hall_allowed, candidate_halls), domain/validator.py (reserved-hall,
reserved-teacher), domain/options.py, solver/build.py, services/model_loader.py, the 0007 migration.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi.testclient import TestClient

from saarini.domain.explain import explain
from saarini.domain.model import HIGH, HallInfo, SessionInfo, TeacherInfo, TimetableModel
from saarini.domain.options import placement_options
from saarini.domain.prechecks import run_prechecks
from saarini.domain.validator import Placed, validate
from saarini.io.importing.course_plan_import import largest_hall
from saarini.services.model_cache import get_compiled
from saarini.services.tutorial_sync import _pick_hall, _swap_teacher
from saarini.solver.build import SolveRequest, solve
from tests.test_migrations import _engine, _upgrade, _value
from tests.test_validator import CLASS1, CLASS2, make_model
from tests.test_validator import sess as base_sess
from tests.test_versions import demo_term

ANNEXE, MAIN = 1, 2
# Hall 1 is the reserved hall and the best fit (50 seats for 50 students); hall 2 is a bigger
# ordinary hall, so a session that may use both picks Hall 1 first.
HALLS_FLAGGED = {
    1: HallInfo(1, "Demo Annexe 1", 50, frozenset(), ANNEXE, tutorial_only=True, reserved=True),
    2: HallInfo(2, "Demo Hall 2", 120, frozenset(), MAIN),
}
HALLS_PLAIN = {
    1: HallInfo(1, "Demo Annexe 1", 50, frozenset(), ANNEXE),
    2: HallInfo(2, "Demo Hall 2", 120, frozenset(), MAIN),
}


def teachers(ok: bool) -> dict[int, TeacherInfo]:
    return {
        1: TeacherInfo(1, "Dr Demo 001", "D1"),
        2: TeacherInfo(2, "Tutor Demo 002", "T2", reserved_ok=ok),
        3: TeacherInfo(3, "Tutor Demo 003", "T3"),
    }


def tutorial(sid: int, mask: int = CLASS2, teacher: int = 2, extra: bool = True) -> SessionInfo:
    return sess(
        sid,
        mask,
        (teacher,),
        kind="tutorial",
        auto_group=True,
        extra_tutorial=extra,
        headcount=50,
    )


def sess(sid: int, mask: int = CLASS1, teachers: tuple[int, ...] = (1,), **kw: Any) -> SessionInfo:
    """A session of any kind (the shared helper makes lectures only)."""
    kind = kw.pop("kind", "lecture")
    s = base_sess(sid, mask, teachers, **{k: v for k, v in kw.items() if k != "kind"})
    return SessionInfo(**{**s.__dict__, "kind": kind}) if kind != "lecture" else s


def model_of(sessions: list[SessionInfo], halls: dict[int, HallInfo], ok: bool) -> TimetableModel:
    return make_model(sessions, halls=halls, teachers=teachers(ok))


# ---------------------------------------------------------------- the solver (a), (b)
def test_solver_never_puts_a_lecture_practical_or_other_class_in_the_reserved_hall() -> None:
    others = [
        sess(1, CLASS1, (1,), headcount=50),  # a lecture
        sess(2, CLASS2, (1,), kind="practical", headcount=50),  # a practical
        sess(3, CLASS2, (1,), kind="tutorial", headcount=50),  # a tutorial that is not automatic
        sess(4, CLASS1, (1,), kind="tutorial", auto_group=True, headcount=50),  # a 2-year tutorial
    ]
    for mode in ("keep_locked", "improve"):
        m = model_of(others, HALLS_FLAGGED, ok=True)
        for s in others:
            assert 1 not in m.candidate_halls(s), s.label
        res = solve(m, SolveRequest(mode=mode, time_limit=3, workers=2))
        assert res.unplaced == []
        assert {p.hall_id for p in res.placements} == {2}
        assert validate(m, res.placements).clashes == 0


def test_the_reserved_hall_is_where_an_allowed_extra_tutorial_goes() -> None:
    m = model_of([tutorial(1)], HALLS_FLAGGED, ok=True)
    assert m.candidate_halls(m.sessions[1]) == [1, 2]
    res = solve(m, SolveRequest(time_limit=3, workers=2))
    assert res.unplaced == [] and [p.hall_id for p in res.placements] == [1]  # best fit
    assert validate(m, res.placements).clashes == 0


def test_a_tutorial_of_a_teacher_who_may_not_is_never_in_the_reserved_hall() -> None:
    m = model_of([tutorial(1)], HALLS_FLAGGED, ok=False)
    assert m.candidate_halls(m.sessions[1]) == [2]
    res = solve(m, SolveRequest(time_limit=3, workers=2))
    assert [p.hall_id for p in res.placements] == [2]
    # one teacher of two not allowed is enough to keep the tutorial out
    both = SessionInfo(**{**tutorial(1).__dict__, "teacher_ids": (1, 2)})
    m2 = model_of([both], HALLS_FLAGGED, ok=True)  # teacher 1 never ticked
    assert m2.candidate_halls(both) == [2]


def test_a_tutorial_with_two_year_students_stays_out_even_with_ticked_teachers() -> None:
    m = model_of([tutorial(1, CLASS1, extra=False)], HALLS_FLAGGED, ok=True)
    assert m.candidate_halls(m.sessions[1]) == [2]
    res = solve(m, SolveRequest(time_limit=3, workers=2))
    assert [p.hall_id for p in res.placements] == [2]


def test_a_class_that_only_fits_the_reserved_hall_is_left_unplaced_not_put_there() -> None:
    m = make_model(
        [sess(1, CLASS1, (1,), headcount=50)],
        halls={1: HALLS_FLAGGED[1]},
        teachers=teachers(True),
    )
    res = solve(m, SolveRequest(time_limit=3, workers=2))
    assert res.unplaced == [1] and res.placements == []


def test_a_tutorial_with_no_teacher_is_not_allowed_in_the_reserved_hall() -> None:
    # "TBA" must not slip in: most teachers never teach at the reserved hall
    s = SessionInfo(**{**tutorial(1).__dict__, "teacher_ids": ()})
    m = model_of([s], HALLS_FLAGGED, ok=True)
    assert not m.reserved_teachers_ok(s)
    assert m.candidate_halls(s) == [2]
    by_hand = validate(m, [Placed(1, 0, 1, 1)])
    assert kinds(by_hand)["reserved_teacher"] == "clash" and by_hand.clashes >= 1
    assert "reserved-teacher:1:none" in {i.key for i in by_hand.issues}
    reasons = next(x for x in placement_options(m, [], 1).slots if (x.day, x.start) == (0, 1)).halls
    assert next(h for h in reasons if h.hall_id == 1).status == "clash"
    # with no reserved hall in the term a tutorial with no teacher is as before
    plain = model_of([s], HALLS_PLAIN, ok=True)
    assert plain.candidate_halls(s) == [1, 2]


# ---------------------------------------------------------------- after a teacher swap
def test_a_swapped_teacher_is_one_who_may_teach_in_the_reserved_hall() -> None:
    m = model_of([tutorial(1, teacher=1)], HALLS_FLAGGED, ok=True)
    # teacher 3 comes first in the pool but is not ticked; teacher 2 is
    assert _swap_teacher(m, [3, 2], 1, 1) == 2
    assert _swap_teacher(m, [3, 2], 2, 1) == 3  # an ordinary hall: the pool order as before
    assert _swap_teacher(m, [3], 1, 1) == 3  # nobody ticked is left: the caller looks at the hall


def test_after_a_swap_the_reserved_hall_is_looked_at_again() -> None:
    s = tutorial(1, teacher=2)
    m = model_of([s], HALLS_FLAGGED, ok=True)
    cells = set(m.cells_of(0, 1, 1))
    assert _pick_hall(m, s, set(), cells) == 1  # ticked teacher: the best fit
    swapped = SessionInfo(**{**s.__dict__, "teacher_ids": (3,)})  # not ticked
    assert _pick_hall(m, swapped, set(), cells) == 2  # moves to the ordinary hall
    assert _pick_hall(m, swapped, {2}, cells) is None  # no other hall free: not placed there
    nobody = SessionInfo(**{**s.__dict__, "teacher_ids": ()})
    assert _pick_hall(m, nobody, set(), cells) == 2


# ---------------------------------------------------------------- the biggest hall
def test_the_biggest_hall_ignores_a_reserved_hall() -> None:
    halls = {
        1: HallInfo(
            1, "Demo Annexe 1", 300, frozenset(), ANNEXE, tutorial_only=True, reserved=True
        ),
        2: HallInfo(2, "Demo Hall 2", 120, frozenset(), MAIN),
    }
    s = sess(1, CLASS1, (1,), headcount=200)
    m = make_model([s], halls=halls, teachers=teachers(True))
    assert m.candidate_halls(s) == []
    msgs = [c.message for c in run_prechecks(m) if c.key == "no-hall:1"]
    assert len(msgs) == 1 and "seats 120" in msgs[0]
    assert "seats 120" in explain(m, [], 1).sentence


def test_the_course_plan_largest_hall_ignores_a_reserved_hall(admin: TestClient) -> None:
    demo_term(admin)
    halls = admin.get("/api/halls").json()
    halls = halls["items"] if isinstance(halls, dict) else halls
    biggest = max(halls, key=lambda h: h["capacity"])
    rest = max(h["capacity"] for h in halls if h["id"] != biggest["id"])
    assert rest < biggest["capacity"]
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert largest_hall(ses) == biggest["capacity"]
    r = admin.patch(
        f"/api/halls/{biggest['id']}", json={"rev": biggest["rev"], "reserved_for_tutorials": True}
    )
    assert r.status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert largest_hall(ses) == rest


# ---------------------------------------------------------------- the validator (c)
def kinds(report: Any) -> dict[str, str]:
    return {i.type: i.severity for i in report.issues}


def test_a_lecture_placed_by_hand_in_the_reserved_hall_is_a_clash() -> None:
    m = model_of([sess(1, CLASS1, (1,), headcount=50)], HALLS_FLAGGED, ok=True)
    r = validate(m, [Placed(1, 0, 1, 1)])
    assert kinds(r)["reserved_hall"] == "clash" and r.clashes >= 1
    assert "reserved-hall:1" in {i.key for i in r.issues}
    # the drag-and-drop options mark that hall as impossible and pick the other one
    opts = placement_options(m, [], 1)
    slot = next(x for x in opts.slots if (x.day, x.start) == (0, 1))
    assert slot.best_hall == 2
    assert next(h for h in slot.halls if h.hall_id == 1).status == "clash"


def test_a_tutorial_of_a_not_allowed_teacher_is_a_clash_and_an_allowed_one_is_clean() -> None:
    bad = validate(model_of([tutorial(1)], HALLS_FLAGGED, ok=False), [Placed(1, 0, 1, 1)])
    assert kinds(bad)["reserved_teacher"] == "clash"
    good = validate(model_of([tutorial(1)], HALLS_FLAGGED, ok=True), [Placed(1, 0, 1, 1)])
    assert good.clashes == 0 and not {"reserved_hall", "reserved_teacher"} & set(kinds(good))
    # students of a 2-year class are not extra tutorials, whoever teaches them
    two = validate(
        model_of([tutorial(1, CLASS1, extra=False)], HALLS_FLAGGED, ok=True), [Placed(1, 0, 1, 1)]
    )
    assert kinds(two)["reserved_hall"] == "clash"


# ---------------------------------------------------------------- nothing set: nothing changes (d)
def test_with_no_reserved_hall_everything_is_as_before() -> None:
    sessions = [sess(1, CLASS1, (1,), headcount=50), tutorial(2, CLASS2, 2)]
    m = model_of(sessions, HALLS_PLAIN, ok=False)
    assert all(1 in m.candidate_halls(s) for s in sessions)
    r = validate(m, [Placed(1, 0, 1, 1), Placed(2, 0, 2, 1)])
    assert not {"reserved_hall", "reserved_teacher"} & set(kinds(r))
    assert not [c for c in run_prechecks(m) if c.key == "reserved-halls-empty"]


def test_a_hall_kept_by_a_one_year_class_stays_a_warning_free_tutorial_hall() -> None:
    # tutorial_only without the new flag (the old way, from a class's tutorial halls): any
    # automatic tutorial may use it with any teacher, as before
    halls = {1: HallInfo(1, "Demo Annexe 1", 50, frozenset(), ANNEXE, tutorial_only=True)}
    halls[2] = HALLS_PLAIN[2]
    m = model_of([tutorial(1, CLASS1, extra=False)], halls, ok=False)
    assert 1 in m.candidate_halls(m.sessions[1])
    assert validate(m, [Placed(1, 0, 1, 1)]).clashes == 0


def test_a_hall_kept_by_a_class_list_stays_a_soft_high_cost_issue_for_a_lecture() -> None:
    # the old annexe rule: a lecture in a hall that is only tutorial_only because a 1-year class
    # lists it is a warning with a high cost, never a clash, and the options do not forbid it
    halls = {1: HallInfo(1, "Demo Annexe 1", 50, frozenset(), ANNEXE, tutorial_only=True)}
    halls[2] = HALLS_PLAIN[2]
    m = model_of([sess(1, CLASS1, (1,), headcount=50)], halls, ok=False)
    r = validate(m, [Placed(1, 0, 1, 1)])
    issue = next(i for i in r.issues if i.type == "reserved_hall")
    assert issue.severity == "warning" and issue.cost == HIGH and r.clashes == 0
    slot = next(x for x in placement_options(m, [], 1).slots if (x.day, x.start) == (0, 1))
    hall = next(h for h in slot.halls if h.hall_id == 1)
    assert hall.status != "clash" and not [x for x in hall.reasons if x.kind == "reserved_hall"]
    # the same hall ticked reserved is a clash with no cost of its own
    flagged = model_of([sess(1, CLASS1, (1,), headcount=50)], HALLS_FLAGGED, ok=False)
    hard = next(
        i for i in validate(flagged, [Placed(1, 0, 1, 1)]).issues if i.type == "reserved_hall"
    )
    assert hard.severity == "clash"


def test_readiness_says_the_reserved_hall_is_empty_when_there_are_no_extra_tutorials() -> None:
    m = model_of([sess(1)], HALLS_FLAGGED, ok=True)
    notes = [c for c in run_prechecks(m) if c.key == "reserved-halls-empty"]
    assert len(notes) == 1 and notes[0].severity == "info" and "Demo Annexe 1" in notes[0].message
    m2 = model_of([tutorial(1)], HALLS_FLAGGED, ok=True)
    assert not [c for c in run_prechecks(m2) if c.key == "reserved-halls-empty"]


# ---------------------------------------------------------------- from the database
def test_the_settings_reach_the_compiled_model(admin: TestClient) -> None:
    term = demo_term(admin)
    halls = admin.get("/api/halls").json()
    teachers_ = admin.get("/api/teachers").json()
    teachers_ = teachers_["items"] if isinstance(teachers_, dict) else teachers_
    assert not any(h["reserved_for_tutorials"] for h in halls)
    assert not any(t["can_use_reserved_halls"] for t in teachers_)
    hall, teacher = halls[-1], teachers_[0]

    r = admin.patch(
        f"/api/halls/{hall['id']}", json={"rev": hall["rev"], "reserved_for_tutorials": True}
    )
    assert r.status_code == 200 and r.json()["reserved_for_tutorials"] is True
    t = admin.patch(
        f"/api/teachers/{teacher['id']}",
        json={"rev": teacher["rev"], "can_use_reserved_halls": True},
    )
    assert t.status_code == 200 and t.json()["can_use_reserved_halls"] is True

    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        model = get_compiled(ses, term)[0]
    info = model.halls[hall["id"]]
    assert info.reserved and info.tutorial_only
    assert model.teachers[teacher["id"]].reserved_ok
    assert not any(h.reserved for i, h in model.halls.items() if i != hall["id"])
    # nobody (this demo term has no 1-year class) may use it, and readiness says so
    assert all(hall["id"] not in model.candidate_halls(s) for s in model.sessions.values())
    keys = [c["key"] for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]]
    assert "reserved-halls-empty" in keys


# ---------------------------------------------------------------- the migration (e)
def test_0007_adds_the_two_columns_off_and_is_safe_to_run_again(tmp_path: Any) -> None:
    engine = _engine(tmp_path)
    _upgrade(engine, "0006")
    insp = sa.inspect(engine)
    assert "reserved_for_tutorials" not in {c["name"] for c in insp.get_columns("halls")}
    with engine.begin() as conn:
        for table in ("halls", "teachers"):
            values = {
                c["name"]: _value(c)
                for c in insp.get_columns(table)
                if c["name"] != "id" and not c["nullable"] and c.get("default") is None
            }
            meta = sa.Table(table, sa.MetaData(), autoload_with=engine)
            conn.execute(sa.insert(meta).values(**values))
    _upgrade(engine, "head")
    _upgrade(engine, "head")  # nothing to do the second time
    with engine.connect() as conn:
        assert conn.execute(
            sa.text("SELECT reserved_for_tutorials FROM halls")
        ).scalars().all() == [0]
        assert conn.execute(
            sa.text("SELECT can_use_reserved_halls FROM teachers")
        ).scalars().all() == [0]
