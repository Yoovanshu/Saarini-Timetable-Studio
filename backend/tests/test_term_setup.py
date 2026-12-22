"""Set up this term: an odd or even term brings its classes, elective options and subjects.
Every programme, course and number here is made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from saarini.db.models import Cohort, Course, ElectiveOption, Offering
from saarini.db.models import Section as SectionRow
from saarini.services.term_setup import (
    FALLBACK_SIZE,
    NOTE,
    ONE_YEAR,
    ONE_YEAR_REASON,
    option_key,
    sample_size,
)
from tests.test_classes_offerings import TERM


def make_course(
    c: TestClient, code: str, ctype: str, hints: list[dict[str, Any]], ltp: str = "3-0-0"
) -> int:
    lec, tut, pra = (int(x) for x in ltp.split("-"))
    r = c.post(
        "/api/courses",
        json={
            "code": code,
            "name": f"Demo Course {code}",
            "type": ctype,
            "default_lecture_periods": lec,
            "default_tutorial_periods": tut,
            "default_practical_periods": pra,
            "programme_hints": hints,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def world(c: TestClient, parity: str = "odd") -> dict[str, Any]:
    """Programmes DMB (the MBA-like one), DMC (M.Com-like), DHR, DWG, DEM, DOE and a catalogue."""
    half = {"start_month": 1, "end_month": 6} if parity == "even" else {}
    term = c.post("/api/terms", json={**TERM, "parity": parity, **half}).json()["id"]
    p: dict[str, int] = {}
    for code, name in [
        ("DMB", "Demo MBA"),
        ("DMC", "Demo M.Com"),
        ("DHR", "Demo Human Resource"),
        ("DWG", "Demo Widgets"),
        ("DEM", "Demo Only Even"),
        ("DOE", "Demo Open Elective"),
    ]:
        p[code] = c.post("/api/programmes", json={"name": name, "code": code}).json()["id"]

    def h(code: str, sem: int | None) -> list[dict[str, Any]]:
        return [{"programme_id": p[code], "semester": sem}]

    make_course(c, "DMB101", "core", h("DMB", 1), "3-1-0")
    make_course(c, "DMB102", "core", h("DMB", 1), "2-0-2")
    make_course(c, "DMB201", "core", h("DMB", 2))
    make_course(c, "DMB301", "core", h("DMB", 3), "4-0-0")
    make_course(c, "DSEF03", "elective", h("DMB", 3))
    make_course(c, "MBSBC01", "skill", h("DMB", None), "0-0-2")
    make_course(c, "DMBRES", "research", h("DMB", 3))
    make_course(c, "OE301", "open_elective", h("DOE", 3))
    make_course(c, "OEGEN", "open_elective", h("DOE", None))
    make_course(c, "DMC101", "core", h("DMC", 1))
    make_course(c, "DMC201", "core", h("DMC", 2))
    make_course(c, "DMC401", "core", h("DMC", 4))
    make_course(c, "DHR101", "core", h("DHR", 1))
    make_course(c, "DWG101", "", h("DWG", 1))  # a blank type counts as core
    make_course(c, "DEM201", "core", h("DEM", 2))
    return {"term": term, "p": p}


def preview(c: TestClient, s: dict[str, Any]) -> dict[str, Any]:
    r = c.post(f"/api/terms/{s['term']}/standard-setup/preview")
    assert r.status_code == 200, r.text
    return r.json()


def commit(c: TestClient, s: dict[str, Any]) -> dict[str, Any]:
    r = c.post(f"/api/terms/{s['term']}/standard-setup/commit")
    assert r.status_code == 200, r.text
    return r.json()


def by_label(out: dict[str, Any]) -> dict[str, Any]:
    return {x["label"]: x for x in out["classes"]}


def counts(c: TestClient) -> dict[str, int]:
    with c.app.state.db.session() as ses:  # type: ignore[union-attr]
        return {
            m.__name__: ses.scalar(select(func.count()).select_from(m)) or 0
            for m in (Cohort, SectionRow, ElectiveOption, Offering, Course)
        }


def plan_rows(c: TestClient, s: dict[str, Any], cohort_id: int) -> dict[str, dict[str, Any]]:
    r = c.get(f"/api/terms/{s['term']}/course-plan", params={"cohort_id": cohort_id})
    assert r.status_code == 200, r.text
    return {x["code"]: x for x in r.json()["rows"] if x["state"] == "existing"}


# ---------------------------------------------------------------------------- which classes
def test_an_odd_term_brings_semesters_one_and_three(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = commit(admin, s)
    assert out["parity"] == "odd" and out["semesters"] == [1, 3]
    assert sorted(by_label(out)) == [
        "Demo Human Resource Sem I",
        "Demo M.Com Sem I",
        "Demo MBA Sem I",
        "Demo MBA Sem III",
        "Demo Widgets Sem I",
    ]
    assert out["created"] == 5
    assert all(x["created"] and not x["exists"] for x in out["classes"])
    names = {x["display_name"] for x in admin.get(f"/api/terms/{s['term']}/cohorts").json()}
    assert "DMB Sem I" in names and "DMB Sem III" in names and "DMB Sem II" not in names


def test_an_even_term_brings_semesters_two_and_four(admin: TestClient) -> None:
    s = world(admin, "even")
    out = commit(admin, s)
    assert out["semesters"] == [2, 4]
    assert sorted(by_label(out)) == [
        "Demo M.Com Sem II",
        "Demo M.Com Sem IV",
        "Demo MBA Sem II",
        "Demo Only Even Sem II",
    ]
    assert {x["semester"] for x in out["classes"]} == {2, 4}


def test_a_programme_with_nothing_for_the_term_is_listed_as_skipped(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = preview(admin, s)
    assert out["skipped"] == [
        {
            "programme_name": "Demo Only Even",
            "reason": "No courses for this term's semesters in the catalogue",
        }
    ]  # the open-elective-only programme is skipped quietly


# ---------------------------------------------------------------------------- subjects
def test_core_courses_become_subjects_with_their_periods(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = commit(admin, s)
    s1 = by_label(out)["Demo MBA Sem I"]
    assert (s1["core_subjects"], s1["elective_options"], s1["subjects"]) == (2, 1, 3)
    rows = plan_rows(admin, s, s1["cohort_id"])
    assert set(rows) == {"DMB101", "DMB102", "MBSBC01"}
    a, b = rows["DMB101"]["resolved"], rows["DMB102"]["resolved"]
    assert (a["lecture_periods"], a["tutorial_periods"], a["practical_periods"]) == (3, 1, 0)
    assert (b["lecture_periods"], b["tutorial_periods"], b["practical_periods"]) == (2, 0, 2)
    assert rows["MBSBC01"]["who"] == "Elective SB1"
    blank = by_label(out)["Demo Widgets Sem I"]
    assert blank["core_subjects"] == 1 and blank["subjects"] == 1


def test_electives_become_options_with_the_key_rule(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = commit(admin, s)
    s3 = by_label(out)["Demo MBA Sem III"]
    detail = admin.get(f"/api/cohorts/{s3['cohort_id']}").json()
    keys = {o["key"]: o["course_code"] for o in detail["options"]}
    assert keys["F3"] == "DSEF03"  # DSE + letter + number
    assert keys["SB1"] == "MBSBC01"  # ...SBC + digits
    assert keys["OE301"] == "OE301"  # any other code is used as it is
    assert all(o["label"] == f"Demo Course {o['course_code']}" for o in detail["options"])
    assert all(o["enrolled"] is None for o in detail["options"])
    assert (s3["core_subjects"], s3["elective_options"], s3["subjects"]) == (1, 3, 4)
    rows = plan_rows(admin, s, s3["cohort_id"])
    assert rows["DSEF03"]["who"] == "Elective F3" and rows["OE301"]["who"] == "Elective OE301"
    assert rows["DMB301"]["resolved"]["lecture_periods"] == 4


def test_option_key_rule_and_collisions() -> None:
    assert option_key("DSEF03", set(), 1) == "F3"
    assert option_key("dsee12", set(), 1) == "E12"
    assert option_key("MCSBC07", set(), 1) == "SB7"
    assert option_key("ABC", set(), 1) == "ABC"
    assert option_key("A" * 20, set(), 1) == "A" * 16
    assert option_key("DSEF03", {"F3"}, 1) == "DSEF03"  # key taken: the code
    assert option_key("DSEF03", {"F3", "DSEF03"}, 1) == "DSEF03"[:13] + "-2"
    assert option_key(None, set(), 9) == "C9"


def test_open_electives_follow_the_semester_not_the_programme(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = commit(admin, s)
    third = admin.get(f"/api/cohorts/{by_label(out)['Demo MBA Sem III']['cohort_id']}").json()
    first = admin.get(f"/api/cohorts/{by_label(out)['Demo MBA Sem I']['cohort_id']}").json()
    assert "OE301" in {o["course_code"] for o in third["options"]}
    assert "OE301" not in {o["course_code"] for o in first["options"]}
    for detail in (first, third):  # a generic (no semester) elective and research: never options
        codes = {o["course_code"] for o in detail["options"]}
        assert "OEGEN" not in codes and "DMBRES" not in codes
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        offered = {c for c in ses.scalars(select(Course.code).join(Offering))}
    assert "OEGEN" not in offered and "DMBRES" not in offered


def add_programme(c: TestClient, code: str, name: str) -> int:
    return c.post("/api/programmes", json={"name": name, "code": code}).json()["id"]


def option_codes(c: TestClient, out: dict[str, Any], label: str) -> set[str]:
    detail = c.get(f"/api/cohorts/{by_label(out)[label]['cohort_id']}").json()
    return {o["course_code"] for o in detail["options"]}


def test_an_open_elective_of_an_ordinary_programme_does_not_leak(admin: TestClient) -> None:
    s = world(admin, "odd")
    lk = add_programme(admin, "DLK", "Demo Leaky")
    make_course(admin, "LK301", "core", [{"programme_id": lk, "semester": 3}])
    # a generic elective placed by hand in one programme's plan gets a (programme, semester) hint
    make_course(admin, "OELEAK", "open_elective", [{"programme_id": lk, "semester": 3}])
    out = commit(admin, s)
    assert "OELEAK" in option_codes(admin, out, "Demo Leaky Sem III")
    assert "OELEAK" not in option_codes(admin, out, "Demo MBA Sem III")
    # the pool programme's open elective (no core course at all) still reaches every class of
    # that semester, and the programme's own hint still counts for its own class
    assert "OE301" in option_codes(admin, out, "Demo MBA Sem III")
    assert "OE301" in option_codes(admin, out, "Demo Leaky Sem III")
    assert "OE301" not in option_codes(admin, out, "Demo MBA Sem I")  # still the exact semester


def test_a_programme_with_a_skill_course_only_is_not_a_pool(admin: TestClient) -> None:
    s = world(admin, "odd")
    sk = add_programme(admin, "DSK", "Demo Skills Only")
    make_course(admin, "SKOE3", "open_elective", [{"programme_id": sk, "semester": 3}])
    make_course(admin, "SKRES", "research", [{"programme_id": sk, "semester": 3}])
    # research is not core, so this programme holds no core course: it is a pool programme
    out = commit(admin, s)
    assert "SKOE3" in option_codes(admin, out, "Demo MBA Sem III")


def test_the_one_year_class_is_skipped_by_name(admin: TestClient) -> None:
    s = world(admin, "odd")
    for code, name in [
        ("DM1", "Demo M.Com 1 Year"),
        ("DM2", "Demo M.Com (1-Year)"),
        ("DM3", "Demo M.Com One year"),
    ]:
        pid = add_programme(admin, code, name)
        make_course(admin, f"{code}101", "core", [{"programme_id": pid, "semester": 1}])
    two = add_programme(admin, "DM4", "Demo M.Com 2 Year")
    make_course(admin, "DM4101", "core", [{"programme_id": two, "semester": 1}])
    for out in (preview(admin, s), commit(admin, s)):
        labels = by_label(out)
        assert "Demo M.Com 2 Year Sem I" in labels
        assert not any(x for x in labels if "1 Year" in x or "1-Year" in x or "One year" in x)
        reasons = {x["programme_name"]: x["reason"] for x in out["skipped"]}
        for name in ("Demo M.Com 1 Year", "Demo M.Com (1-Year)", "Demo M.Com One year"):
            assert reasons[name] == ONE_YEAR_REASON
        assert "Demo M.Com 2 Year" not in reasons
    assert ONE_YEAR_REASON == (
        "The 1-year class is not set up automatically: add it by hand when its numbers arrive."
    )
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        names = set(ses.scalars(select(Cohort.display_name)))
    assert not any(n.startswith(("DM1", "DM2", "DM3")) for n in names)


def test_the_one_year_pattern() -> None:
    for yes in ("M.Com 1 Year", "M.Com 1-year", "MCom (one-year)", "M.Com ONE YEAR", "M.Com 1year"):
        assert ONE_YEAR.search(yes), yes
    for no in ("M.Com 2 Year", "M.Com", "MBA Sem 11 year", "Demo Anyone Yearly"):
        assert not ONE_YEAR.search(no), no


def test_a_semester_with_courses_but_no_core_is_reported(admin: TestClient) -> None:
    s = world(admin, "odd")
    gp = add_programme(admin, "DGP", "Demo Gap")
    make_course(admin, "GP101", "core", [{"programme_id": gp, "semester": 1}])
    make_course(admin, "GP3E", "elective", [{"programme_id": gp, "semester": 3}])  # no core in 3
    make_course(admin, "GP2", "core", [{"programme_id": gp, "semester": 2}])  # other parity
    reason = "Demo Gap Sem III has no core courses in the catalogue, so no class was made."
    for out in (preview(admin, s), commit(admin, s)):  # commit returns skipped as preview does
        gaps = [x for x in out["skipped"] if x["programme_name"] == "Demo Gap"]
        assert [x["reason"] for x in gaps] == [reason]
        assert "Demo Gap Sem I" in by_label(out) and "Demo Gap Sem III" not in by_label(out)
        # a semester with no courses at all (DMB has nothing in semester 4 or 2 here) is not listed
        assert not any(x["programme_name"] == "Demo MBA" for x in out["skipped"])


# ---------------------------------------------------------------------------- numbers
def test_numbers_default_from_the_sample_table() -> None:
    assert sample_size("Master of M.Com") == (400, (("A", 134), ("B", 133), ("C", 133)))
    assert sample_size("MCom (Hons)")[0] == 400
    assert sample_size("MBA International Business") == (100, ())
    assert sample_size("MBA IB")[0] == 100
    assert sample_size("MBA Human Resource") == (100, ())
    assert sample_size("MBA HR")[0] == 100
    assert sample_size("MBA Business Analytics") == (78, ())
    assert sample_size("MBA BA")[0] == 78
    assert sample_size("Demo Widgets") == (FALLBACK_SIZE, ()) and FALLBACK_SIZE == 60


def test_new_classes_get_the_estimated_numbers_and_a_note(admin: TestClient) -> None:
    s = world(admin, "odd")
    out = commit(admin, s)
    mcom = by_label(out)["Demo M.Com Sem I"]
    assert mcom["strength"] == 400
    assert [(x["name"], x["strength"]) for x in mcom["sections"]] == [
        ("A", 134),
        ("B", 133),
        ("C", 133),
    ]
    hr = by_label(out)["Demo Human Resource Sem I"]
    assert hr["strength"] == 100 and hr["sections"] == []
    assert by_label(out)["Demo Widgets Sem I"]["strength"] == 60
    assert by_label(out)["Demo MBA Sem I"]["strength"] == 60
    detail = admin.get(f"/api/cohorts/{mcom['cohort_id']}").json()
    assert detail["notes"] == NOTE and detail["strength"] == 400


# ---------------------------------------------------------------------------- safety
def test_an_existing_class_is_left_alone(admin: TestClient) -> None:
    s = world(admin, "odd")
    made = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["p"]["DMB"], "semester": 1, "strength": 45},
    ).json()
    before = counts(admin)
    out = commit(admin, s)
    mba1 = by_label(out)["Demo MBA Sem I"]
    assert mba1["exists"] and not mba1["created"] and mba1["cohort_id"] == made["id"]
    assert mba1["strength"] == 45 and mba1["subjects"] == 0
    assert out["created"] == 4
    after = counts(admin)
    assert plan_rows(admin, s, made["id"]) == {}  # its subjects untouched (it had none)
    detail = admin.get(f"/api/cohorts/{made['id']}").json()
    assert detail["options"] == [] and detail["strength"] == 45 and detail["notes"] == ""
    assert after["Cohort"] == before["Cohort"] + 4


def test_preview_writes_nothing(admin: TestClient) -> None:
    s = world(admin, "odd")
    before = counts(admin)
    out = preview(admin, s)
    assert counts(admin) == before
    assert out["created"] == 0 and not any(x["created"] for x in out["classes"])
    assert all(x["subjects"] for x in out["classes"]) and len(out["classes"]) == 5
    assert all(x["cohort_id"] is None for x in out["classes"])
    done = commit(admin, s)  # the same numbers come out of the real thing
    for a, b in zip(out["classes"], done["classes"], strict=True):
        assert {k: v for k, v in a.items() if k not in ("created", "cohort_id")} == {
            k: v for k, v in b.items() if k not in ("created", "cohort_id")
        }


def test_commit_twice_creates_nothing_the_second_time(admin: TestClient) -> None:
    s = world(admin, "odd")
    commit(admin, s)
    before = counts(admin)
    second = commit(admin, s)
    assert counts(admin) == before
    assert second["created"] == 0
    assert second["classes"] and all(x["exists"] and not x["created"] for x in second["classes"])
    again = preview(admin, s)
    assert all(x["exists"] for x in again["classes"])


def test_commit_makes_a_pre_setup_backup(admin: TestClient, config: Any) -> None:
    s = world(admin, "odd")
    backups: Path = config.backups_dir
    assert not list(backups.glob("*pre-setup*"))
    commit(admin, s)
    assert len(list(backups.glob("*pre-setup*"))) == 1
    commit(admin, s)  # nothing to make: no second backup
    assert len(list(backups.glob("*pre-setup*"))) == 1


def test_an_unknown_term_is_a_404(admin: TestClient) -> None:
    assert admin.post("/api/terms/999/standard-setup/preview").status_code == 404
    assert admin.post("/api/terms/999/standard-setup/commit").status_code == 404


# ---------------------------------------------------------------------------- no classes
def make_no_class_course(
    c: TestClient, code: str, ctype: str, hints: list[dict[str, Any]], periods: int | None
) -> int:
    r = c.post(
        "/api/courses",
        json={
            "code": code,
            "name": f"Demo Report {code}",
            "type": ctype,
            "default_lecture_periods": periods,
            "default_tutorial_periods": periods,
            "default_practical_periods": periods,
            "programme_hints": hints,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def no_class_message(code: str) -> str:
    return (
        f"Demo Report {code} ({code}) has no classes in the syllabus, so it is not on the "
        "timetable. Add it by hand in Who teaches what if you need it."
    )


def test_a_course_with_no_classes_is_not_added_and_is_reported(admin: TestClient) -> None:
    s = world(admin, "odd")
    gp = add_programme(admin, "DNC", "Demo No Classes")
    h = [{"programme_id": gp, "semester": 3}]
    make_course(admin, "NC301", "core", h, "3-0-0")  # a normal course stays
    make_no_class_course(admin, "NCNONE", "core", h, None)
    make_no_class_course(admin, "NCZERO", "core", h, 0)
    make_no_class_course(admin, "NCELE", "elective", h, None)
    make_no_class_course(admin, "NCSKL", "skill", [{"programme_id": gp, "semester": None}], 0)
    wanted = [
        {"programme_name": "Demo No Classes", "reason": no_class_message(code)}
        for code in ("NCNONE", "NCZERO", "NCELE", "NCSKL")
    ]
    seen = []
    for out in (preview(admin, s), commit(admin, s)):
        mine = [x for x in out["skipped"] if x["programme_name"] == "Demo No Classes"]
        assert sorted(mine, key=lambda x: x["reason"]) == sorted(wanted, key=lambda x: x["reason"])
        cls = by_label(out)["Demo No Classes Sem III"]
        # the one option is the world's pool open elective OE301 (Sem III); none of the report
        # courses, the no-period elective and skill included, is made an option or a subject
        assert (cls["core_subjects"], cls["elective_options"], cls["subjects"]) == (1, 1, 2)
        seen.append(mine)
    assert seen[0] == seen[1]  # preview and commit agree
    done = commit(admin, s)
    assert option_codes(admin, done, "Demo No Classes Sem III") == {"OE301"}
    rows = plan_rows(admin, s, by_label(done)["Demo No Classes Sem III"]["cohort_id"])
    assert set(rows) == {"NC301", "OE301"}
    with admin.app.state.db.session() as ses:  # type: ignore[union-attr]
        before = counts(admin)
        offered = set(ses.scalars(select(Course.code).join(Offering)))
    assert not offered & {"NCNONE", "NCZERO", "NCELE", "NCSKL"}
    again = commit(admin, s)  # a second commit is idempotent: the entries come back, nothing new
    assert [x for x in again["skipped"] if x["programme_name"] == "Demo No Classes"] == seen[0]
    assert counts(admin) == before


# ---------------------------------------------------------------------------- standard MBA rules
def mba_world(c: TestClient, parity: str = "odd") -> dict[str, Any]:
    """One MBA programme (its name starts with MBA) and one M.Com-like programme, a class each."""
    half = {"start_month": 1, "end_month": 6} if parity == "even" else {}
    term = c.post("/api/terms", json={**TERM, "parity": parity, **half}).json()["id"]
    ids = {}
    for code, name in (("XMB", "MBA Demo Analytics"), ("XMC", "Demo M.Com")):
        ids[code] = c.post("/api/programmes", json={"name": name, "code": code}).json()["id"]
    sem = 2 if parity == "even" else 1
    make_course(c, "XMB1", "core", [{"programme_id": ids["XMB"], "semester": sem}], "3-1-0")
    make_course(c, "XMC1", "core", [{"programme_id": ids["XMC"], "semester": sem}], "3-1-0")
    return {"term": term, "p": ids}


def term_rules(c: TestClient, s: dict[str, Any]) -> list[dict[str, Any]]:
    return c.get(f"/api/terms/{s['term']}/rules").json()


def test_a_new_mba_class_brings_three_standard_rules_and_mcom_none(admin: TestClient) -> None:
    s = mba_world(admin)
    out = commit(admin, s)
    rules = term_rules(admin, s)
    assert sorted(r["type"] for r in rules) == ["balance_days", "one_hall", "time_window"]
    assert all(r["scope"] == {"kind": "programme", "ids": [s["p"]["XMB"]]} for r in rules)
    by_type = {r["type"]: r for r in rules}
    assert by_type["one_hall"]["strength"] == "high"
    assert (by_type["balance_days"]["strength"], by_type["balance_days"]["params"]) == (
        "high",
        {"min": 4},
    )
    window = by_type["time_window"]
    assert window["strength"] == "high" and window["note"] == "MBA classes end by 4:35"
    assert window["params"] == {"latest": 8}  # the default grid: P8 ends at 16:35
    assert "earliest" not in window["params"] and "days" not in window["params"]
    assert [x["added"] for x in out["rules"]] == [3] and out["rules_added"] == 3
    assert out["rules"][0]["summary"] == "Standard MBA rules: 3 added"
    assert out["rules"][0]["programme_name"] == "MBA Demo Analytics"


def test_the_standard_rules_are_made_once_and_never_doubled(admin: TestClient) -> None:
    s = mba_world(admin)
    commit(admin, s)
    again = commit(admin, s)
    assert again["rules_added"] == 0 and again["rules"] == []
    assert len(term_rules(admin, s)) == 3
    # an office that deleted one does not get it back by running the setup again
    r = term_rules(admin, s)[0]
    assert admin.delete(f"/api/rules/{r['id']}").status_code == 200
    commit(admin, s)
    assert len(term_rules(admin, s)) == 2


def test_only_the_missing_standard_rules_are_added(admin: TestClient) -> None:
    s = mba_world(admin)
    made = admin.post(
        f"/api/terms/{s['term']}/rules",
        json={
            "type": "one_hall",
            "scope": {"kind": "programme", "ids": [s["p"]["XMB"]]},
            "strength": "low",
        },
    )
    assert made.status_code == 201
    out = commit(admin, s)
    assert out["rules_added"] == 2
    one = [r for r in term_rules(admin, s) if r["type"] == "one_hall"]
    assert len(one) == 1 and one[0]["strength"] == "low"  # theirs is left alone


def test_the_preview_reports_the_rules_but_writes_none(admin: TestClient) -> None:
    s = mba_world(admin)
    out = preview(admin, s)
    assert out["rules_added"] == 3 and out["rules"][0]["added"] == 3
    assert term_rules(admin, s) == []
    assert commit(admin, s)["rules_added"] == 3


def test_a_programme_that_is_not_mba_gets_no_rules(admin: TestClient) -> None:
    s = world(admin, "odd")  # Demo MBA, Demo M.Com ... none of the names starts with MBA
    out = commit(admin, s)
    assert out["rules"] == [] and out["rules_added"] == 0
    assert admin.get(f"/api/terms/{s['term']}/rules").json() == []
