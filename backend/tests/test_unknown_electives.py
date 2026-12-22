"""Electives that nobody has said anything about (no student codes, no subject totals) must not sit
on top of the class's compulsory courses.

If no student takes an elective, as far as the data says, a naive compile gives it an empty
audience and the validator calls the timetable clash-free. A real student who picks it would
then clash with a compulsory course. So an elective with no student data at all is treated as
open to the WHOLE class: it avoids every compulsory session of every section. Two such electives
may share a time though (students pick a few and the electives run side by side; nobody knows
which pairs clash), and a soft cost spreads them over the week. A class whose electives have
student codes or subject totals is unchanged.

All names are synthetic. The solver runs here are tiny (a few seconds).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi.testclient import TestClient

from saarini.domain.model import ELECTIVE_STACK_WEIGHT
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    compile_units,
    elective_guess_cohorts,
    evaluate,
    evaluate_clash,
    headcount,
    planned_headcount,
)
from saarini.domain.validator import Placed, validate
from saarini.solver import objective
from saarini.solver.objective import analyse
from tests.test_classes_offerings import TERM
from tests.test_mcom_term import STRUCTURE, add_halls, clashes_of, generate, world

# ------------------------------------------------------------------ the pure rule


def klass(
    *,
    codes: bool = False,
    totals: tuple[tuple[str, int], ...] = (),
    keys: tuple[str, ...] = ("E1", "E2"),
    sections: tuple[tuple[str, int, int], ...] = (("A", 30, 0), ("B", 30, 0)),
) -> CohortDef:
    """A class of two sections; optionally with student codes (E1 and E2 taken by whole
    sections) or subject totals."""
    secs = tuple(SectionDef(40 + i, n, s, o) for i, (n, s, o) in enumerate(sections))
    sets: tuple[GroupSetDef, ...] = ()
    if codes:
        combos = (
            GroupDef(61, "AE1", 40, 30, ("E1",)),
            GroupDef(62, "BE2", 41, 30, ("E2",)),
        )
        sets = (GroupSetDef(60, "Combinations", "combinations", "per_section", combos),)
    return CohortDef(5, "Demo Sem IV", 60, secs, sets, totals, keys)


def whole(idx: object) -> int:
    return evaluate(idx, {"any": [{"cohort": 5}]})  # type: ignore[arg-type]


def test_an_elective_with_no_data_covers_the_whole_class() -> None:
    idx = compile_units([klass()])
    everyone = whole(idx)
    assert everyone != 0
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == everyone
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E2"]}]}) == everyone
    # a section filter still narrows it, and an elective with no section filter clashes with it
    only_a = evaluate(idx, {"any": [{"cohort": 5, "electives": ["E1"], "sections": ["A"]}]})
    assert only_a != 0 and only_a != everyone and only_a & everyone == only_a
    # and a term with elective and track filters is whole-class too (nobody's track is known)
    both = {"any": [{"cohort": 5, "electives": ["E1"], "tracks": ["T1"]}]}
    assert evaluate(idx, both) == everyone


def test_electives_with_student_data_are_unchanged() -> None:
    # student codes: only the sections whose codes take the elective
    idx = compile_units([klass(codes=True)])
    a = evaluate(idx, {"any": [{"cohort": 5, "sections": ["A"]}]})
    b = evaluate(idx, {"any": [{"cohort": 5, "sections": ["B"]}]})
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == a
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E2"]}]}) == b
    # an elective nobody takes stays empty when the class does have codes
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E9"]}]}) == 0
    # subject totals only: the "no choices yet" mode, whole class as before
    idx2 = compile_units([klass(totals=(("E1", 20),))])
    assert evaluate(idx2, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == whole(idx2)
    assert elective_guess_cohorts(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == set()
    assert elective_guess_cohorts(idx2, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == set()


def test_only_an_elective_filter_is_opened_up() -> None:
    idx = compile_units([klass()])
    # no elective filter: an ordinary audience, never counted as "unknown"
    assert elective_guess_cohorts(idx, {"any": [{"cohort": 5}]}) == set()
    assert elective_guess_cohorts(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == {5}
    assert elective_guess_cohorts(idx, {"any": [{"cohort": 99, "electives": ["E1"]}]}) == set()
    # a combination code that does not exist is still nobody (no codes were ever entered)
    assert evaluate(idx, {"any": [{"cohort": 5, "combinations": ["AE1"]}]}) == 0


def test_electives_meet_compulsory_courses_but_not_each_other() -> None:
    idx = compile_units([klass()])
    everyone = whole(idx)
    n = len(idx.units)
    assert n == 2 and len(idx.echoes) == 4  # 2 units x 2 electives
    e1 = evaluate_clash(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]})
    e2 = evaluate_clash(idx, {"any": [{"cohort": 5, "electives": ["e2"]}]})
    both = evaluate_clash(idx, {"any": [{"cohort": 5, "electives": ["E1", "E2"]}]})
    compulsory = evaluate_clash(idx, {"any": [{"cohort": 5}]})
    sec_a = evaluate_clash(idx, {"any": [{"cohort": 5, "sections": ["A"]}]})
    sec_b = evaluate_clash(idx, {"any": [{"cohort": 5, "sections": ["B"]}]})
    # an elective holds no real unit, only its own stand-ins
    assert e1 and e2 and e1 & ((1 << n) - 1) == 0 and e2 & ((1 << n) - 1) == 0
    assert e1 & e2 == 0  # two electives may sit in the same period
    assert both == e1 | e2  # one session shared by two electives meets both
    # every compulsory audience meets every elective of its students (and only theirs)
    assert compulsory & e1 and compulsory & e2 and compulsory & everyone == everyone
    assert sec_a & e1 and sec_b & e1 and sec_a & sec_b == 0
    only_a = evaluate_clash(idx, {"any": [{"cohort": 5, "electives": ["E1"], "sections": ["A"]}]})
    assert only_a & sec_a and not only_a & sec_b  # an elective of section A leaves section B alone
    # an elective of the class that is not in its option list keeps the whole class (as before)
    loose = evaluate_clash(idx, {"any": [{"cohort": 5, "electives": ["E9"]}]})
    assert loose == everyone and loose & compulsory == everyone
    # a class with data (or none of the elective stand-ins) clashes exactly as it evaluates
    with_codes = compile_units([klass(codes=True)])
    with_totals = compile_units([klass(totals=(("E1", 20),))])
    for index in (with_codes, with_totals):
        assert not index.echoes
        for term in ({"cohort": 5}, {"cohort": 5, "electives": ["E1"]}):
            assert evaluate_clash(index, {"any": [term]}) == evaluate(index, {"any": [term]})
    # the audience (who attends) is still the whole class, whatever the clash view says
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["E1"]}]}) == everyone


def test_the_headcount_of_an_unknown_elective_is_a_safe_estimate() -> None:
    idx = compile_units([klass()])
    aud = {"any": [{"cohort": 5, "electives": ["E1"]}]}
    # 60 students, two electives offered: 30 each (never the whole class, which no hall seats)
    assert planned_headcount(idx, aud) == 30
    assert planned_headcount(idx, {"any": [{"cohort": 5, "electives": ["E1", "E2"]}]}) == 60
    # only section A (30 of 60): half of that
    assert (
        planned_headcount(idx, {"any": [{"cohort": 5, "electives": ["E1"], "sections": ["A"]}]})
        == 15
    )
    # a single elective for the whole class really is the whole class
    one = compile_units([klass(keys=("E1",))])
    assert planned_headcount(one, aud) == 60
    # a class with no option rows at all: counted by the keys the audience names
    bare = compile_units([klass(keys=())])
    assert planned_headcount(bare, aud) == 60
    # never below 1, whatever the strength
    tiny = compile_units([klass(keys=("E1", "E2", "E3"), sections=(("A", 1, 0),))])
    assert planned_headcount(tiny, aud) == 1
    # a tutorial or practical counts the department's own students only
    out = compile_units([klass(sections=(("A", 30, 10), ("B", 30, 0)))])
    assert planned_headcount(out, aud, doc=True) == 25  # (60 - 10) / 2
    # an audience with no elective filter has no plan: the ordinary headcount applies
    assert planned_headcount(idx, {"any": [{"cohort": 5}]}) is None
    assert headcount(idx, whole(idx)).count == 60


# ------------------------------------------------------------------ a small synthetic term


def make_class(
    c: TestClient,
    term: int,
    programme: int,
    semester: int,
    n_electives: int,
    teachers: list[int],
    *,
    sections: tuple[tuple[str, int], ...] = (("A", 30), ("B", 30)),
    compulsory: int = 3,
    periods: int = 3,
    elective_periods: int | None = None,
    enrolled: dict[str, int] | None = None,
    tag: str = "X",
    track_rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A class with `compulsory` courses (one lecture group per section) and `n_electives`
    electives, each a lecture for the whole class. `enrolled` gives subject totals."""
    cohort = c.post(
        f"/api/terms/{term}/cohorts",
        json={
            "programme_id": programme,
            "semester": semester,
            "sections": [{"name": n, "strength": s} for n, s in sections],
        },
    ).json()
    pool = iter(teachers * 4)

    def course(name: str, kind: str) -> int:
        r = c.post("/api/courses", json={"code": name, "name": f"Demo {name}", "type": kind})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def offering(course_id: int, audience: dict[str, Any], batches: list[dict[str, Any]]) -> None:
        r = c.post(
            f"/api/terms/{term}/offerings",
            json={
                "course_id": course_id,
                "audience": audience,
                "components": [{"kind": "lecture", "batches": batches}],
            },
        )
        assert r.status_code == 201, r.text

    cid = cohort["id"]
    for i in range(1, compulsory + 1):
        batches = [
            {
                "name": f"Section {name}",
                "periods_per_week": periods,
                "teacher_ids": [next(pool)],
                "audience": {"any": [{"cohort": cid, "sections": [name]}]},
            }
            for name, _ in sections
        ]
        offering(course(f"{tag}C{i}", "core"), {"any": [{"cohort": cid}]}, batches)
    keys = [f"{tag}E{i}" for i in range(1, n_electives + 1)]
    courses = {k: course(k, "elective") for k in keys}
    options = [
        {"key": k, "course_id": courses[k], **({"enrolled": enrolled[k]} if enrolled else {})}
        for k in keys
    ]
    r = c.put(f"/api/cohorts/{cid}/elective-options", json={"options": options})
    assert r.status_code == 200, r.text
    if track_rules:
        r = c.patch(
            f"/api/cohorts/{cid}", json={"rev": r.json()["rev"], "track_rules": track_rules}
        )
        assert r.status_code == 200, r.text
    for k in keys:
        offering(
            courses[k],
            {"any": [{"cohort": cid, "electives": [k]}]},
            [
                {
                    "name": "Whole class",
                    "periods_per_week": elective_periods or periods,
                    "teacher_ids": [next(pool)],
                    "audience": {"any": [{"cohort": cid, "electives": [k]}]},
                }
            ],
        )
    return {"cohort": cid, "keys": keys, "courses": courses}


def basic_term(c: TestClient, n_teachers: int = 40) -> dict[str, Any]:
    term = c.post("/api/terms", json=TERM).json()["id"]
    prog = c.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA"}).json()["id"]
    teachers = [
        c.post("/api/teachers", json={"full_name": f"Dr Demo {i:03}"}).json()["id"]
        for i in range(1, n_teachers + 1)
    ]
    add_halls(c, (80, 80, 60, 60, 40, 40))
    return {"term": term, "programme": prog, "teachers": teachers}


def split_sessions(model: Any, cohort: int, keys: list[str]) -> tuple[list[Any], list[Any]]:
    """(elective sessions, compulsory sessions) of one class, told apart by course code."""
    mine = [s for s in model.sessions.values() if cohort in s.cohort_ids]
    elective = [s for s in mine if s.label.split(" ")[0] in keys]  # the label starts with the code
    compulsory = [s for s in mine if s.label.split(" ")[0] not in keys]
    return elective, compulsory


def spans(placed: dict[int, tuple[int, int]], model: Any, s: Any) -> set[tuple[int, int]]:
    day, start = placed[s.id]
    return {(day, start + k) for k in range(s.duration)}


def overlaps(
    model: Any,
    placed: dict[int, tuple[int, int]],
    left: list[Any],
    right: list[Any],
) -> list[tuple[str, str]]:
    """Pairs (one from each list) that are in the same period of the same day. Sessions that
    are in both lists are not compared with themselves."""
    out = []
    for a in left:
        for b in right:
            both_placed = a.id in placed and b.id in placed
            if a.id != b.id and both_placed and spans(placed, model, a) & spans(placed, model, b):
                out.append((a.label, b.label))
    return out


def generate_small(c: TestClient, term: int, **kw: Any) -> tuple[dict[str, Any], int]:
    vid = c.post(f"/api/terms/{term}/versions", json={"name": "Draft"}).json()["id"]
    job = generate(c, vid, budget_seconds=kw.pop("budget_seconds", 10), **kw)
    return job, job["version_id"]


def test_the_generated_timetable_keeps_unknown_electives_off_every_compulsory_course(
    admin: TestClient,
) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="H")
    model0, _i0, _p0 = world(admin, t["term"], 0)
    elective0, compulsory0 = split_sessions(model0, k["cohort"], k["keys"])
    # 2 electives (one batch each) and 3 courses x 2 sections (six batches), 3 periods = 2 + 1
    assert len({s.batch_id for s in elective0}) == 2 and len(elective0) == 4
    assert len({s.batch_id for s in compulsory0}) == 6 and len(compulsory0) == 12
    # the electives hold only stand-in units; every real student of the class is a possible taker
    every_unit = {u for s in compulsory0 for u in model0.real_units(s)}
    assert all(all(model0.is_echo(u) for u in model0.session_units(s)) for s in elective0)
    assert all(set(model0.real_units(s)) == every_unit for s in elective0)
    # the compulsory sessions hold their students AND the stand-ins of both electives
    assert all(len(model0.session_units(s)) > len(model0.real_units(s)) for s in compulsory0)
    # a safe estimate of the numbers, flagged as one: 60 students, 2 electives
    assert {s.headcount for s in elective0} == {30} and all(s.estimated for s in elective0)

    job, ver = generate_small(admin, t["term"])
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert overlaps(model, placed, elective, compulsory) == []
    assert clashes_of(admin, ver) == []


def test_a_single_elective_for_the_whole_class(admin: TestClient) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 1, t["teachers"], tag="S")
    model0, _i, _p = world(admin, t["term"], 0)
    elective0, _c = split_sessions(model0, k["cohort"], k["keys"])
    assert {s.headcount for s in elective0} == {60}  # the whole class, in one hall
    job, ver = generate_small(admin, t["term"])
    assert job["summary"]["unplaced"] == 0
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert overlaps(model, placed, elective, compulsory) == []


def two_sessions(model: Any, cohort: int, keys: list[str]) -> tuple[Any, Any]:
    elective, compulsory = split_sessions(model, cohort, keys)
    return elective[0], compulsory[0]


def issues_of(c: TestClient, version: int) -> list[dict[str, Any]]:
    return c.get(f"/api/versions/{version}/issues").json()["issues"]


def test_the_validator_reports_a_manual_overlap_with_a_compulsory_course(
    admin: TestClient,
) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="V")
    vid = admin.post(f"/api/terms/{t['term']}/versions", json={"name": "Hand"}).json()["id"]
    model, _i, _p = world(admin, t["term"], vid)
    elective, compulsory = two_sessions(model, k["cohort"], k["keys"])
    halls = sorted(model.halls)
    ops = [
        {"session_id": compulsory.id, "day": 1, "start_period": 2, "hall_id": halls[0]},
        {"session_id": elective.id, "day": 1, "start_period": 2, "hall_id": halls[1]},
    ]
    r = admin.patch(f"/api/versions/{vid}/placements", json={"ops": ops})
    assert r.status_code == 200, r.text
    students = [i for i in issues_of(admin, vid) if i["type"] == "students"]
    assert students, "an elective on a compulsory course must be reported as a student clash"
    assert {compulsory.id, elective.id} <= {s for i in students for s in i["session_ids"]}
    # the same move on a different day is fine
    r = admin.patch(
        f"/api/versions/{vid}/placements",
        json={"ops": [{"session_id": elective.id, "day": 2, "start_period": 2}]},
    )
    assert r.status_code == 200, r.text
    assert [i for i in issues_of(admin, vid) if i["type"] == "students"] == []


def test_repair_and_place_only_unplaced_keep_electives_off_the_compulsory(
    admin: TestClient,
) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="R")
    _job, ver = generate_small(admin, t["term"])
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    e0 = elective[0]
    # 1. place only unplaced: take two electives off the board and put them back
    ops = [{"session_id": s.id, "unplace": True} for s in elective]
    assert admin.patch(f"/api/versions/{ver}/placements", json={"ops": ops}).status_code == 200
    job = generate(
        admin,
        ver,
        mode="place_selected",
        target="current",
        session_ids=[s.id for s in elective],
        budget_seconds=5,
    )
    assert job["status"] == "done"
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert {s.id for s in elective} <= set(placed)
    assert overlaps(model, placed, elective, compulsory) == []
    # 2. put one elective on a compulsory course by hand (a clash), then repair
    target = placed[compulsory[0].id]
    hall = sorted(model.halls)[-1]
    ops = [{"session_id": e0.id, "day": target[0], "start_period": target[1], "hall_id": hall}]
    assert admin.patch(f"/api/versions/{ver}/placements", json={"ops": ops}).status_code == 200
    assert [i for i in issues_of(admin, ver) if i["type"] == "students"]
    generate(admin, ver, mode="repair", target="current", budget_seconds=5)
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert overlaps(model, placed, elective, compulsory) == []
    assert clashes_of(admin, ver) == []


def test_the_guided_search_keeps_electives_off_the_compulsory(admin: TestClient) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="G")
    _job, ver = generate_small(admin, t["term"])
    generate(admin, ver, mode="improve", target="current", budget_seconds=6)
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert overlaps(model, placed, elective, compulsory) == []
    assert clashes_of(admin, ver) == []


def test_a_class_whose_electives_have_subject_totals_is_unchanged(admin: TestClient) -> None:
    t = basic_term(admin)
    k = make_class(
        admin,
        t["term"],
        t["programme"],
        4,
        2,
        t["teachers"],
        tag="T",
        enrolled={"TE1": 40, "TE2": 20},
    )
    model, _i, _p = world(admin, t["term"], 0)
    elective, _c = split_sessions(model, k["cohort"], k["keys"])
    # the totals give the numbers (as before), not the guess
    assert sorted({s.headcount for s in elective}) == [20, 40]
    # and no "no student numbers" note for it
    checks = admin.get(f"/api/terms/{t['term']}/precheck").json()["checks"]
    assert not [c for c in checks if c["key"].startswith("electives-unknown")]


def test_readiness_says_once_per_class_that_the_electives_have_no_numbers(
    admin: TestClient,
) -> None:
    t = basic_term(admin)
    a = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="N")
    prog2 = admin.post("/api/programmes", json={"name": "Demo MBA 2", "code": "DMB2"}).json()["id"]
    b = make_class(
        admin, t["term"], prog2, 4, 2, t["teachers"], tag="M", enrolled={"ME1": 30, "ME2": 30}
    )
    checks = admin.get(f"/api/terms/{t['term']}/precheck").json()["checks"]
    notes = [c for c in checks if c["key"].startswith("electives-unknown")]
    assert [c["key"] for c in notes] == [f"electives-unknown:{a['cohort']}"]
    assert notes[0]["severity"] == "info" and b["cohort"] != a["cohort"]
    assert "no student numbers yet" in notes[0]["message"]
    assert "never overlap a compulsory course of the class" in notes[0]["message"]
    assert "two electives may share a time" in notes[0]["message"]
    assert "tutorials and practicals" in notes[0]["message"]
    # an info line never blocks generating
    assert admin.get(f"/api/terms/{t['term']}/precheck").json()["errors"] == 0


def test_tutorials_and_practicals_of_an_unknown_elective_wait_without_an_error(
    admin: TestClient,
) -> None:
    from sqlalchemy import select

    from saarini.db.models import Batch
    from saarini.services import tutorial_sync

    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 1, t["teachers"], tag="W")
    # give the elective a tutorial and a practical that are made automatically
    detail = admin.get(f"/api/terms/{t['term']}/offerings").json()
    off = next(o for o in detail if o["course_id"] == k["courses"]["WE1"])
    full = admin.get(f"/api/offerings/{off['id']}").json()
    body = {
        "course_id": full["course_id"],
        "audience": full["audience"],
        "rev": full["rev"],
        "components": [
            *[
                {
                    "id": cmp["id"],
                    "kind": cmp["kind"],
                    "batches": [
                        {
                            "id": b["id"],
                            "name": b["name"],
                            "periods_per_week": b["periods_per_week"],
                            "teacher_ids": b["teacher_ids"],
                            "audience": b["audience"],
                        }
                        for b in cmp["batches"]
                    ],
                }
                for cmp in full["components"]
            ],
            {
                "kind": "tutorial",
                "auto_group": {"mode": "max_size", "max_size": 30, "periods": 1},
                "batches": [],
            },
            {
                "kind": "practical",
                "chain_batches": True,
                "auto_group": {"mode": "parts", "parts": 2, "periods": 1},
                "batches": [],
            },
        ],
    }
    r = admin.put(f"/api/offerings/{off['id']}", json=body)
    assert r.status_code == 200, r.text
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        report = tutorial_sync.sync_term(ses, t["term"])
        ses.commit()
        assert report.problems == [] and report.groups == 0
        states = tutorial_sync.inspect_term(ses, t["term"])
        assert all(not s.problems and not s.missing for s in states)
        autos = list(ses.scalars(select(Batch).where(Batch.is_auto.is_(True))))
        assert autos == []
    checks = admin.get(f"/api/terms/{t['term']}/precheck").json()["checks"]
    assert [c["key"] for c in checks if c["severity"] == "error"] == []
    assert not [c for c in checks if c["key"].startswith("auto-")]


def test_mcom_and_mba_classes_together_still_place_everything(admin: TestClient) -> None:
    """An M.Com style class (tracks, three sections, five electives, none with numbers) next to
    an MBA style class (two electives): every session is placed, with no overlap anywhere."""
    t = basic_term(admin, n_teachers=60)
    mcom = admin.post("/api/programmes", json={"name": "Demo MCom", "code": "DMC"}).json()["id"]
    m = make_class(
        admin,
        t["term"],
        mcom,
        4,
        5,
        t["teachers"],
        sections=(("A", 30), ("B", 30), ("C", 30)),
        compulsory=2,
        periods=3,
        tag="Q",
        track_rules=STRUCTURE,
    )
    b = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"][::-1], tag="P")
    model0, _i, _p = world(admin, t["term"], 0)
    job, ver = generate_small(admin, t["term"], budget_seconds=20)
    print(
        "\nmcom+mba small term: sessions", len(model0.sessions), "summary", job["summary"]
    )  # numbers for the report
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    model, _index, placed = world(admin, t["term"], ver)
    assert len(placed) == len(model.sessions)
    by_class: dict[int, tuple[list[Any], list[Any]]] = {}
    for cohort, keys in ((m["cohort"], m["keys"]), (b["cohort"], b["keys"])):
        elective, compulsory = split_sessions(model, cohort, keys)
        by_class[cohort] = (elective, compulsory)
        assert overlaps(model, placed, elective, compulsory) == []
    # no unit (a student group or a stand-in) is ever in two places at once
    seen: defaultdict[tuple[int, int, int], int] = defaultdict(int)
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            for k in range(s.duration):
                seen[(unit, day, start + k)] += 1
    assert max(seen.values()) == 1


# ------------------------------------------------------------------ electives side by side


def spare_halls(c: TestClient, n: int, capacity: int = 40) -> None:
    """More halls, so that the number of halls never forces electives into different periods."""
    for i in range(1, n + 1):
        r = c.post("/api/halls", json={"name": f"Spare Hall {i}", "capacity": capacity})
        assert r.status_code == 201, r.text


def test_two_electives_may_share_a_time_and_cost_a_little_for_it(admin: TestClient) -> None:
    t = basic_term(admin)
    k = make_class(admin, t["term"], t["programme"], 4, 2, t["teachers"], tag="B")
    vid = admin.post(f"/api/terms/{t['term']}/versions", json={"name": "Hand"}).json()["id"]
    model, _i, _p = world(admin, t["term"], vid)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    firsts: dict[int, Any] = {}
    for s in sorted(elective, key=lambda s: s.id):
        firsts.setdefault(s.batch_id, s)
    e1, e2 = firsts.values()
    assert e1.duration == e2.duration and e1.teacher_ids != e2.teacher_ids
    halls = sorted(model.halls)
    # two electives at the same time, in two halls with two teachers: nobody is double-booked
    ops = [
        {"session_id": e1.id, "day": 1, "start_period": 2, "hall_id": halls[0]},
        {"session_id": e2.id, "day": 1, "start_period": 2, "hall_id": halls[1]},
    ]
    assert admin.patch(f"/api/versions/{vid}/placements", json={"ops": ops}).status_code == 200
    assert [i for i in issues_of(admin, vid) if i["type"] == "students"] == []
    assert clashes_of(admin, vid) == []
    # ... at a small cost (soft): each period shared by two electives counts once
    stacked = {
        e1.id: Placed(e1.id, 1, 2, halls[0]),
        e2.id: Placed(e2.id, 1, 2, halls[1]),
    }
    assert analyse(model, stacked).parts["stacked"] == ELECTIVE_STACK_WEIGHT * e1.duration
    apart = {**stacked, e2.id: Placed(e2.id, 2, 2, halls[1])}
    assert analyse(model, apart).parts["stacked"] == 0
    # a compulsory course of the same students at that time is still a clash
    target = compulsory[0]
    ops = [
        {"session_id": target.id, "day": 1, "start_period": 2, "hall_id": halls[2]},
    ]
    assert admin.patch(f"/api/versions/{vid}/placements", json={"ops": ops}).status_code == 200
    students = [i for i in issues_of(admin, vid) if i["type"] == "students"]
    assert {target.id, e1.id} <= {s for i in students for s in i["session_ids"]}
    assert {target.id, e2.id} <= {s for i in students for s in i["session_ids"]}


def test_sixteen_electives_above_the_week_are_placed_side_by_side_and_spread(
    admin: TestClient,
) -> None:
    """The real shape of an M.Com Semester IV: 2 compulsory courses and 16 electives of 2 periods
    would need more periods than the week has if electives had to be kept apart. They run side by
    side instead: no readiness error, everything placed, no clash, no elective on a compulsory
    course, and the electives are spread over the week and not piled into a few periods."""
    t = basic_term(admin, n_teachers=60)
    spare_halls(admin, 14)  # 20 halls: the halls never force the electives apart
    k = make_class(
        admin,
        t["term"],
        t["programme"],
        4,
        16,
        t["teachers"],
        compulsory=2,
        periods=10,
        elective_periods=2,
        tag="D",
    )
    model0, _i, _p = world(admin, t["term"], 0)
    week = len(model0.days) * len(model0.periods)
    elective0, compulsory0 = split_sessions(model0, k["cohort"], k["keys"])
    a_student = [s for s in compulsory0 if 0 in model0.real_units(s)]
    need = sum(s.duration for s in a_student) + sum(s.duration for s in elective0)
    print("\n16 electives: a student's periods if all were apart", need, "against the week", week)
    assert need > week  # kept apart (as before) these 18 courses could not fit the week
    checks = admin.get(f"/api/terms/{t['term']}/precheck").json()
    assert checks["errors"] == 0, [c for c in checks["checks"] if c["severity"] == "error"]
    assert not [c for c in checks["checks"] if c["key"].startswith(("clique", "class-time"))]

    job, ver = generate_small(admin, t["term"], budget_seconds=30)
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    model, _index, placed = world(admin, t["term"], ver)
    elective, compulsory = split_sessions(model, k["cohort"], k["keys"])
    assert len(placed) == len(model.sessions) and len(elective) == 16
    assert overlaps(model, placed, elective, compulsory) == []
    assert clashes_of(admin, ver) == []
    slots = {placed[s.id] for s in elective}
    shared = len(elective) - len(slots)
    print(
        "16 electives sit in", len(slots), "different slots;", shared, "share a slot with another"
    )
    assert len(slots) >= 3  # not all in one or two slots (they could, as far as halls go)
    stacked = analyse(model, {sid: Placed(sid, d, p) for sid, (d, p) in placed.items()})
    assert stacked.parts["stacked"] == ELECTIVE_STACK_WEIGHT * sum(
        n - 1 for n in _periods_held(model, placed, elective).values() if n > 1
    )


def _periods_held(model: Any, placed: dict[int, tuple[int, int]], ss: list[Any]) -> dict[Any, int]:
    """How many of these sessions hold each (day, period)."""
    held: dict[tuple[int, int], int] = defaultdict(int)
    for s in ss:
        for cell in spans(placed, model, s):
            held[cell] += 1
    return held


# ------------------------------------------------------------------ the solver and its evaluator


def standin_model(periods: int) -> Any:
    """One day. Unit 0 is a real group of students; units 1 to 3 are the stand-ins of three
    undecided electives (E1, E2, E3). Session 1 is a compulsory course of the class (the students
    and all three stand-ins); sessions 2 to 4 are the electives (their own stand-in only)."""
    from saarini.domain.model import HallInfo
    from tests.test_validator import make_model, sess

    # three equal halls, so the choice of hall never decides where an elective goes
    halls = {i: HallInfo(i, f"Hall {i}", 40, frozenset(), 1) for i in (1, 2, 3)}
    sessions = [
        sess(1, 0b1111, (), 1, headcount=30),
        sess(2, 0b0010, (), 1, headcount=10),
        sess(3, 0b0100, (), 1, headcount=10),
        sess(4, 0b1000, (), 1, headcount=10),
    ]
    return make_model(
        sessions,
        days=(0,),
        periods=tuple(range(1, periods + 1)),
        period_labels={p: f"P{p}" for p in range(1, periods + 1)},
        boundary_after={},
        halls=halls,
        unit_count=4,
        unit_sizes=(30.0, 30.0, 30.0, 30.0),
        unit_cohort=(1, 1, 1, 1),
        echo_start=1,
        echo_real=(0, 0, 0),
        echo_bits={0: 0b1110},
    )


def test_the_solver_spreads_stand_in_electives_and_agrees_with_the_evaluator() -> None:
    from saarini.solver.build import SolveRequest, solve_once

    model = standin_model(periods=6)
    # a start with all three electives piled into one period (the compulsory course in another)
    piled = {
        1: Placed(1, 0, 1, 1),
        2: Placed(2, 0, 2, 1),
        3: Placed(3, 0, 2, 2),
        4: Placed(4, 0, 2, 3),
    }
    req = SolveRequest(time_limit=5, workers=2, hint=piled)
    res = solve_once(model, req, None, None, "full", 0.0)
    assert res.status == "optimal" and not res.unplaced
    placed = {p.session_id: p for p in res.placements}
    at = {sid: p.start for sid, p in placed.items()}
    assert len({at[2], at[3], at[4]}) == 3  # side by side is allowed, but spread is cheaper
    assert at[1] not in (at[2], at[3], at[4])  # never on the compulsory course
    total, parts = objective.evaluate(model, placed)
    assert parts["stacked"] == 0 and total == round(res.objective)
    assert validate(model, res.placements).clashes == 0


def test_a_forced_stack_is_counted_by_the_solver_and_the_evaluator() -> None:
    from saarini.solver.build import SolveRequest, solve_once

    # two periods: the compulsory course takes one, so the three electives must share the other
    # (allowed) at the soft cost of one per extra elective in that period
    model = standin_model(periods=2)
    res = solve_once(model, SolveRequest(time_limit=5, workers=2), None, None, "full", 0.0)
    assert res.status == "optimal" and not res.unplaced
    placed = {p.session_id: p for p in res.placements}
    assert len({placed[i].start for i in (2, 3, 4)}) == 1 and placed[1].start != placed[2].start
    total, parts = objective.evaluate(model, placed)
    assert parts["stacked"] == ELECTIVE_STACK_WEIGHT * 2  # three electives in one period
    assert total == round(res.objective)
    assert validate(model, res.placements).clashes == 0
    # an elective moved onto the compulsory course is a student clash
    bad = [Placed(2, 0, placed[1].start, 3) if p.session_id == 2 else p for p in placed.values()]
    assert validate(model, bad).clashes >= 1


def test_a_free_elective_avoids_a_period_two_locked_electives_already_share() -> None:
    from saarini.solver.build import SolveRequest, solve_once

    model = standin_model(periods=3)
    lock = {
        1: Placed(1, 0, 1, 1, True),
        2: Placed(2, 0, 2, 2, True),
        3: Placed(3, 0, 2, 3, True),
    }
    req = SolveRequest(mode="keep_locked", current=lock, time_limit=5, workers=2, gaps=False)
    res = solve_once(model, req, None, None, "full", 0.0)
    placed = {p.session_id: p for p in res.placements}
    assert placed[4].start == 3  # the free one takes the third period, not a third in the second
