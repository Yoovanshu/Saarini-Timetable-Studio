"""Teacher levels and the Important switch, the M.Com course order and tutorial priority, halls
kept free for activities, tutorial groups shared by linked classes, and the skill course as a
choice of subjects. Every name here is made up."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import Hall, Placement, Programme, Teacher
from saarini.domain.model import (
    COURSE_SHARE,
    PRIORITY_LEVELS,
    TUTORIAL_SHARE,
    UNPLACED_PER_PERIOD,
    priority_cost,
)
from saarini.io.workbook import build_workbook
from saarini.services.defaults import DEFAULT_LOOKUPS
from saarini.services.model_cache import get_compiled
from saarini.services.synth import generate
from tests.test_classes_offerings import TERM
from tests.test_mcom_import import XLSX
from tests.test_mcom_term import clashes_of, mcom_term
from tests.test_mcom_term import generate as run_generate


def compiled(c: TestClient, term: int) -> Any:
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        return get_compiled(ses, term)[0]


def one(c: TestClient, kind: str, row_id: int) -> dict[str, Any]:
    """A teacher, hall or programme from its list."""
    data = c.get(f"/api/{kind}").json()
    rows = data["items"] if isinstance(data, dict) else data
    return next(r for r in rows if r["id"] == row_id)


def settings(c: TestClient, term: int) -> dict[str, Any]:
    return c.get(f"/api/terms/{term}/solver-settings").json()


def put_settings(c: TestClient, term: int, **changes: Any) -> dict[str, Any]:
    cur = settings(c, term)
    body = {
        "rev": cur["rev"],
        "weights": cur["weights"],
        "allow_unplaced": cur["allow_unplaced"],
        "capacity_tolerance": cur["capacity_tolerance"],
        "seed": cur["seed"],
        **changes,
    }
    r = c.put(f"/api/terms/{term}/solver-settings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ teacher levels
def test_the_old_three_levels_weigh_exactly_as_before() -> None:
    # normal 1x, high 3x, highest 10x of the base: nothing changes for existing teachers
    assert [priority_cost(p, 25) for p in ("normal", "high", "highest")] == [25, 75, 250]
    assert priority_cost("top", 25) == 750  # Level 1
    assert priority_cost("low", 25) == 12  # Level 5 counts for half a normal teacher
    assert priority_cost("top", 25, rank=False) == 25  # the Rules switch off: all equal
    assert priority_cost("unknown", 25) == 25
    assert list(PRIORITY_LEVELS) == ["top", "highest", "high", "normal", "low"]


def test_designations_run_from_senior_professor_to_guest() -> None:
    des = {k: d["priority"] for k, _label, d in DEFAULT_LOOKUPS["designation"]}
    assert des["senior_professor"] == "top"
    assert des["professor"] == "highest"
    assert des["associate_professor"] == "high"  # Associate ranks above Assistant
    assert des["assistant_professor"] == "normal"
    assert des["guest_faculty"] == "low"


def test_teacher_levels_and_important_round_trip(admin: TestClient) -> None:
    r = admin.post(
        "/api/teachers",
        json={"full_name": "Demo Senior", "designation": "senior_professor", "important": True},
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["priority"] == "top" and t["important"] is True
    r = admin.patch(
        f"/api/teachers/{t['id']}", json={"rev": t["rev"], "priority": "low", "important": False}
    )
    assert r.json()["priority"] == "low" and r.json()["important"] is False
    bad = admin.patch(f"/api/teachers/{t['id']}", json={"rev": r.json()["rev"], "priority": "x"})
    assert bad.status_code == 422


def test_an_important_teachers_wishes_are_hard_rules(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()["id"]
    assert admin.post("/api/demo/load", json={"term_id": term, "scale": "tiny"}).status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        tid = ses.scalars(select(Teacher.id).order_by(Teacher.id)).first()
    assert tid is not None
    grid = {"0": {"1": "preferred", "2": "preferred"}, "1": {"3": "avoid"}}
    r = admin.put(f"/api/availability/teacher/{tid}", json={"rev": 0, "grid": grid})
    assert r.status_code == 200, r.text
    plain = compiled(admin, term).teachers[tid]
    assert not plain.important and (1, 3) not in plain.unavailable
    t = one(admin, "teachers", tid)
    admin.patch(f"/api/teachers/{tid}", json={"rev": t["rev"], "important": True})
    model = compiled(admin, term)
    info = model.teachers[tid]
    cells = {(d, p) for d in model.days for p in model.periods}
    # only the preferred cells are open, and the avoided cell is shut
    assert info.important and cells - info.unavailable == {(0, 1), (0, 2)}
    assert (1, 3) in info.hard and (0, 1) not in info.hard


# ------------------------------------------------------------------ course order
def test_course_order_applies_only_to_programmes_that_opt_in(admin: TestClient) -> None:
    term = mcom_term(admin)
    model = compiled(admin, term)
    pp = {(s.kind, s.unplaced_per_period) for s in model.sessions.values()}
    # M.Com sessions are ranked; the MBA classes in the same term keep the plain cost
    assert (
        "tutorial",
        UNPLACED_PER_PERIOD * TUTORIAL_SHARE[3] // 100,
    ) in pp
    assert ("lecture", UNPLACED_PER_PERIOD) in pp
    assert any(v == UNPLACED_PER_PERIOD * COURSE_SHARE["core"] // 100 for _k, v in pp), (
        "core courses come first"
    )
    mba = [
        s
        for s in model.sessions.values()
        if all(model.cohort_names[c].startswith("DMBA") for c in s.cohort_ids)
    ]
    assert mba and all(s.unplaced_per_period == UNPLACED_PER_PERIOD for s in mba)
    # the Likert scale moves only the tutorials
    put_settings(admin, term, tutorial_priority=1)
    low = compiled(admin, term)
    tuts = [s for s in low.sessions.values() if s.kind == "tutorial"]
    assert tuts and all(
        s.unplaced_per_period == UNPLACED_PER_PERIOD * TUTORIAL_SHARE[1] // 100 for s in tuts
    )
    assert all(
        s.unplaced_per_period == UNPLACED_PER_PERIOD
        for s in low.sessions.values()
        if s.id in {m.id for m in mba}
    )
    # switch the programmes' flag off and nothing is ranked any more
    for p in admin.get("/api/programmes").json():  # a plain list
        admin.patch(f"/api/programmes/{p['id']}", json={"rev": p["rev"], "rank_courses": False})
    flat = compiled(admin, term)
    assert {s.unplaced_per_period for s in flat.sessions.values()} == {UNPLACED_PER_PERIOD}


def test_new_settings_default_and_are_left_alone_when_not_sent(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()["id"]
    s = settings(admin, term)
    assert (s["tutorial_priority"], s["rank_teachers"], s["activity_from"]) == (3, True, 0)
    after = put_settings(admin, term, activity_from=6)
    assert after["activity_from"] == 6 and after["tutorial_priority"] == 3
    after = put_settings(admin, term, rank_teachers=False, activity_from=0)
    assert after["rank_teachers"] is False and after["activity_from"] == 0
    assert (
        admin.put(
            f"/api/terms/{term}/solver-settings",
            json={"rev": after["rev"], "tutorial_priority": 9},
        ).status_code
        == 422
    )


# ------------------------------------------------------------------ halls kept free
def test_halls_kept_free_are_only_set_from_the_activity_time(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()["id"]
    assert admin.post("/api/demo/load", json={"term_id": term, "scale": "tiny"}).status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        hid = ses.scalars(select(Hall.id).order_by(Hall.id)).first()
    assert hid is not None
    h = one(admin, "halls", hid)
    r = admin.patch(f"/api/halls/{hid}", json={"rev": h["rev"], "keep_free": True})
    assert r.json()["keep_free"] is True
    assert not compiled(admin, term).halls[hid].keep_free  # no activity time yet: nothing
    put_settings(admin, term, activity_from=5)
    model = compiled(admin, term)
    assert model.halls[hid].keep_free == {
        (d, p) for d in model.days for p in model.periods if p >= 5
    }
    others = [h for i, h in model.halls.items() if i != hid]
    assert others and all(not h.keep_free for h in others)


def test_a_session_in_a_hall_kept_free_is_avoided_and_noted(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()["id"]
    assert admin.post("/api/demo/load", json={"term_id": term, "scale": "tiny"}).status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        halls = list(ses.scalars(select(Hall).order_by(Hall.id)))
    flagged = halls[-1]
    admin.patch(f"/api/halls/{flagged.id}", json={"rev": flagged.rev, "keep_free": True})
    cur = settings(admin, term)
    weights = {**cur["weights"], "activity_halls": 1000}
    put_settings(admin, term, activity_from=3, weights=weights)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Free"}).json()["id"]
    job = run_generate(admin, vid, budget_seconds=20)
    assert job["summary"]["unplaced"] <= 2  # the tiny demo leaves two lab sessions out anyway
    assert clashes_of(admin, vid) == []
    model = compiled(admin, term)
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        rows = list(ses.scalars(select(Placement).where(Placement.version_id == vid)))
    late = [p for p in rows if p.hall_id == flagged.id and p.start_period >= 3]
    assert late == [], "a heavy weight keeps the flagged hall free after the activity time"
    assert model.halls[flagged.id].keep_free


# ------------------------------------------------------------------ shared tutorial groups
def test_linked_classes_share_tutorial_groups_and_unlinked_ones_do_not(
    admin: TestClient,
) -> None:
    term = mcom_term(admin)
    cohorts = {c["display_name"]: c for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    x1, x2 = cohorts["DMCOM1 Sem I"], cohorts["DMCOM2 Sem III"]

    admin.post(f"/api/terms/{term}/tutorial-groups/sync", json={"rebuild": True})
    out = admin.get(f"/api/terms/{term}/tutorial-groups").json()
    both = [
        c
        for c in out["components"]
        if c["kind"] == "tutorial" and {x1["display_name"], x2["display_name"]} <= set(c["classes"])
    ]
    assert both and all(g["size"] <= 30 for c in both for g in c["groups"])
    shared = sum(1 for c in both for g in c["groups"] if len(g["codes"]) > 1 and g["size"] > 0)
    assert shared, "some tutorial groups hold students of both X-year classes"
    # unlink the 1-year class and rebuild: the classes now keep their groups apart
    r = admin.patch(f"/api/cohorts/{x1['id']}", json={"rev": x1["rev"], "lectures_with": None})
    assert r.status_code == 200, r.text
    admin.post(f"/api/terms/{term}/tutorial-groups/sync", json={"rebuild": True})
    model = compiled(admin, term)
    for s in model.sessions.values():
        if s.kind == "tutorial" and s.auto_group:
            assert len(s.cohort_ids) == 1, s.label


# ------------------------------------------------------------------ the skill course as a choice
def test_the_skill_course_can_be_a_choice_of_subjects_in_every_semester(
    admin: TestClient,
) -> None:
    term = admin.post("/api/terms", json=TERM).json()["id"]
    data = build_workbook(generate("mcom", 42, sbc_choice=True).ordered())
    r = admin.post(
        f"/api/imports/workbook/{term}/commit?skip_errors=true",
        files={"file": ("setup.xlsx", data, XLSX)},
    )
    assert r.status_code == 200, r.text
    cohorts = {c["display_name"]: c["id"] for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    for name in ("DMCOM2 Sem I", "DMCOM2 Sem III", "DMCOM1 Sem I"):
        opts = admin.get(f"/api/cohorts/{cohorts[name]}").json()["options"]
        skills = [o for o in opts if o["key"].startswith("SB")]
        assert len(skills) == 3, name  # Semester I and the 1-year class too, not only later
    checks = admin.get(f"/api/terms/{term}/precheck").json()
    keys = [c["key"] for c in checks["checks"]]
    assert not any(k.startswith(("combo-composition", "code-credits")) for k in keys), keys


def test_a_code_with_two_skill_courses_is_flagged(admin: TestClient) -> None:
    from saarini.domain.structure_check import ClassFact, CodeFact, Facts, structure_checks

    rules = {"credits": 22, "tracks": {"T1": {"electives": 1, "extra_credits": 0}}}
    fact = ClassFact(
        id=1,
        name="Demo class",
        track_rules=rules,
        codes=(
            CodeFact("AF1SB1SB2", "A", "T1", ("F1", "SB1", "SB2"), 10, None),
            CodeFact("AF1SB1", "A", "T1", ("F1", "SB1"), 10, None),
        ),
        skill_keys=frozenset({"SB1", "SB2"}),
    )
    checks = structure_checks(Facts(classes=[fact]))
    text = " ".join(c.message for c in checks)
    assert "AF1SB1SB2 has more than one skill course" in text


def test_programme_flag_is_stored_and_listed(admin: TestClient) -> None:
    r = admin.post(
        "/api/programmes", json={"name": "Demo M.Com", "code": "DMC", "rank_courses": True}
    )
    assert r.status_code == 201, r.text
    assert r.json()["rank_courses"] is True
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert ses.scalars(select(Programme.rank_courses)).first() is True


def _load(c: TestClient, term: int, **kw: Any) -> None:
    data = build_workbook(generate("mcom", 42, **kw).ordered())
    r = c.post(
        f"/api/imports/workbook/{term}/commit?skip_errors=true",
        files={"file": ("setup.xlsx", data, XLSX)},
    )
    assert r.status_code == 200, r.text


def test_the_skill_choice_works_in_all_four_semesters_and_the_one_year_course(
    admin: TestClient,
) -> None:
    """Odd term: Semesters I and III (1-year Sem I). Even term: II and IV (1-year Sem II)."""
    seen: set[str] = set()
    for parity, month, sems in (("odd", 7, "I and III"), ("even", 1, "II and IV")):
        term = admin.post(
            "/api/terms",
            json={
                **TERM,
                "name": parity,
                "parity": parity,
                "start_month": month,
                "end_month": month + 5,
                "start_year": 2027 if parity == "even" else 2026,
                "end_year": 2027 if parity == "even" else 2026,
            },
        ).json()["id"]
        _load(admin, term, sbc_choice=True, even=parity == "even")
        cohorts = {
            c["display_name"]: c["id"] for c in admin.get(f"/api/terms/{term}/cohorts").json()
        }
        wanted = (
            ["DMCOM2 Sem I", "DMCOM2 Sem III", "DMCOM1 Sem I"]
            if parity == "odd"
            else ["DMCOM2 Sem II", "DMCOM2 Sem IV", "DMCOM1 Sem II"]
        )
        assert set(wanted) <= set(cohorts), (sems, sorted(cohorts))
        for name in wanted:
            opts = admin.get(f"/api/cohorts/{cohorts[name]}").json()["options"]
            assert len([o for o in opts if o["key"].startswith("SB")]) == 3, name
            seen.add(name)
        keys = [c["key"] for c in admin.get(f"/api/terms/{term}/precheck").json()["checks"]]
        assert not any(k.startswith(("combo-composition", "code-credits")) for k in keys), keys
    assert len(seen) == 6


def test_two_year_students_fill_the_groups_first_and_one_year_ones_the_rest() -> None:
    from saarini.domain.tutorial_groups import Member, pack_priority

    def member(cohort: int, code: str, size: int) -> Member:
        return Member((cohort, code, ""), "A", frozenset({"F"}), size)

    two = [member(1, f"T{i}", 14) for i in range(4)]  # 56 students: two groups of 28
    one = [member(2, f"O{i}", 12) for i in range(5)]  # 60 students admitted later
    plans = pack_priority(two, one, 30, frozenset())
    assert all(p.size <= 30 for p in plans)
    with_two = [p for p in plans if any(m.cohort_id == 1 for m in p.members)]
    assert len(with_two) == 2  # the 2-year students needed two groups and still do
    pure_one = [p for p in plans if all(m.cohort_id == 2 for m in p.members)]
    assert pure_one and sum(p.size for p in plans) == 116


def test_the_one_year_classs_tutorial_halls_take_tutorials_only(admin: TestClient) -> None:
    term = mcom_term(admin)
    model = compiled(admin, term)
    reserved = {i for i, h in model.halls.items() if h.tutorial_only}
    assert reserved, "the demo's annexe halls are the 1-year class's tutorial halls"
    for s in model.sessions.values():
        offered = set(model.candidate_halls(s))
        if s.kind == "tutorial" and s.auto_group:
            assert reserved & offered or not model.candidate_halls(s)
        else:
            assert not reserved & offered, s.label
