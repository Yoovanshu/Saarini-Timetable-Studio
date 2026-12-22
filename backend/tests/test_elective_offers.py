"""Offer electives: tick which electives a class runs, type their students, check the tracks.
Every programme, course and number here is made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    ElectiveOption,
    Group,
    GroupSet,
    Offering,
    Placement,
)
from saarini.db.models import Session as SessionRow
from saarini.domain.combos import format_track_rules, keep_students, parse_track_rules
from saarini.services.elective_offers import group_word
from tests.test_classes_offerings import TERM
from tests.test_course_plan_safety import db, place_all
from tests.test_mcom_import import put_rows
from tests.test_term_setup import add_programme, make_course

TRACKS = {
    "credits": 22,
    "tracks": {
        "T1": {"electives": 3, "extra_credits": 0},
        "T2": {"electives": 2, "extra_credits": 6},
        "T3": {"electives": 1, "extra_credits": 10},
    },
}


def demo(
    c: TestClient, rules: dict[str, Any] | None = TRACKS, strength: int = 100
) -> dict[str, Any]:
    """Programme DMB (class Sem III) with electives F3, F5 and I1, a skill course, a generic
    elective, a pool programme's open elective and a course with no classes."""
    term = c.post("/api/terms", json={**TERM, "parity": "odd"}).json()["id"]
    dmb = add_programme(c, "DMB", "Demo MBA")
    doe = add_programme(c, "DOE", "Demo Open Elective")
    h = lambda p, s: [{"programme_id": p, "semester": s}]  # noqa: E731
    ids = {
        "core": make_course(c, "DMB301", "core", h(dmb, 3)),
        "F3": make_course(c, "DSEF03", "elective", h(dmb, 3)),
        "F5": make_course(c, "DSEF05", "elective", h(dmb, 3), "2-0-2"),
        "I1": make_course(c, "DSEI01", "elective", h(dmb, 3)),
        "other_sem": make_course(c, "DSEF09", "elective", h(dmb, 5)),
        "skill": make_course(c, "MBSBC01", "skill", h(dmb, None), "0-0-2"),
        "research": make_course(c, "DMBRES", "research", h(dmb, 3)),
        "oe": make_course(c, "OE301", "open_elective", h(doe, 3)),
        "generic": make_course(c, "OEGEN", "open_elective", h(dmb, None)),
        "none": make_course(c, "DSEG99", "elective", h(dmb, 3), "0-0-0"),
        "plain": make_course(c, "ZZ100", "", []),
    }
    made = c.post(
        f"/api/terms/{term}/cohorts",
        json={"programme_id": dmb, "semester": 3, "strength": strength},
    ).json()
    if rules is not None:
        r = c.patch(f"/api/cohorts/{made['id']}", json={"rev": made["rev"], "track_rules": rules})
        assert r.status_code == 200, r.text
    return {"term": term, "dmb": dmb, "cohort": made["id"], "ids": ids}


def url(s: dict[str, Any]) -> str:
    return f"/api/cohorts/{s['cohort']}/elective-offers"


def get(c: TestClient, s: dict[str, Any]) -> dict[str, Any]:
    r = c.get(url(s))
    assert r.status_code == 200, r.text
    return r.json()


def post(c: TestClient, s: dict[str, Any], offers: list[dict[str, Any]], **kw: Any) -> Any:
    return c.post(url(s), json={"offers": offers, **kw})


def by_code(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["code"]: x for x in state["candidates"]}


def place_more(c: TestClient, version: int, offering_id: int, locked: bool) -> None:
    """Put every class of one more subject into a version that already exists."""
    with db(c) as ses:
        ids = list(
            ses.scalars(
                select(SessionRow.id)
                .join(Batch, SessionRow.batch_id == Batch.id)
                .join(Component, Batch.component_id == Component.id)
                .where(Component.offering_id == offering_id)
            )
        )
        for n, sid in enumerate(ids):
            ses.add(
                Placement(
                    version_id=version,
                    session_id=sid,
                    day=4,
                    start_period=n,
                    is_locked=locked,
                    source="manual",
                )
            )


def snapshot(c: TestClient) -> dict[str, Any]:
    with db(c) as ses:
        return {
            "options": sorted(
                (o.cohort_id, o.key, o.course_id, o.enrolled)
                for o in ses.scalars(select(ElectiveOption))
            ),
            "offerings": ses.scalar(select(func.count()).select_from(Offering)),
            "rules": [co.track_rules for co in ses.scalars(select(Cohort))],
            "revs": [co.rev for co in ses.scalars(select(Cohort))],
        }


# ---------------------------------------------------------------------------- candidates
def test_candidates_follow_the_term_setup_rule_plus_generic_and_existing(admin: TestClient) -> None:
    s = demo(admin)
    state = get(admin, s)
    got = by_code(state)
    assert set(got) == {"DSEF03", "DSEF05", "DSEI01", "DSEG99", "MBSBC01", "OE301", "OEGEN"}
    assert "DMB301" not in got and "DMBRES" not in got and "DSEF09" not in got  # no core/research
    assert got["DSEF03"]["kind"] == "elective" and got["MBSBC01"]["kind"] == "skill"
    assert got["OE301"]["kind"] == "open_elective" and got["OEGEN"]["kind"] == "generic"
    assert len({x["course_id"] for x in state["candidates"]}) == len(state["candidates"])
    assert (got["DSEF05"]["lecture"], got["DSEF05"]["tutorial"], got["DSEF05"]["practical"]) == (
        2,
        0,
        2,
    )
    assert state["label"] == "DMB Sem III" and state["strength"] == 100
    assert state["semester"] == 3 and state["term_parity"] == "odd"
    # an option the office added by hand stays, whatever the course is
    plain = s["ids"]["plain"]
    other = s["ids"]["other_sem"]
    put = admin.put(
        url(s).replace("elective-offers", "elective-options"),
        json={"options": [{"key": "Z1", "course_id": plain}, {"key": "F9", "course_id": other}]},
    )
    assert put.status_code == 200, put.text
    again = by_code(get(admin, s))
    assert again["ZZ100"]["offered"] and again["ZZ100"]["kind"] == "other"
    assert again["DSEF09"]["offered"] and again["DSEF09"]["kind"] == "elective"
    assert len({x["course_id"] for x in get(admin, s)["candidates"]}) == len(again)


def test_a_class_with_no_hints_has_no_candidates(admin: TestClient) -> None:
    s = demo(admin)
    lone = add_programme(admin, "DLN", "Demo Lonely")
    made = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": lone, "semester": 1, "strength": 10},
    ).json()
    r = admin.get(f"/api/cohorts/{made['id']}/elective-offers")
    assert r.status_code == 200 and r.json()["candidates"] == []
    assert admin.get("/api/cohorts/99999/elective-offers").status_code == 404


def test_group_words_for_dse_codes(admin: TestClient) -> None:
    assert group_word("DSEF03") == "Finance" and group_word("dsem12") == "Marketing"
    for letter, word in {
        "A": "Accounting",
        "G": "General",
        "H": "Human resource",
        "I": "International business",
    }.items():
        assert group_word(f"DSE{letter}01") == word
    assert group_word("DSEZ01") == "" and group_word("MBSBC01") == "" and group_word(None) == ""
    got = by_code(get(admin, demo(admin)))
    assert (
        got["DSEF03"]["group"] == "Finance" and got["DSEI01"]["group"] == "International business"
    )
    assert got["MBSBC01"]["group"] == "" and got["OE301"]["group"] == ""


# ---------------------------------------------------------------------------- offering
def test_offering_a_course_adds_the_option_and_its_subject(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    first = get(admin, s)
    assert not any(x["offered"] for x in first["candidates"])
    r = post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["skill"], "offered": True, "enrolled": 100},
            {"course_id": ids["oe"], "offered": True},
        ],
    )
    assert r.status_code == 200, r.text
    got = by_code(r.json())
    assert (got["DSEF03"]["key"], got["DSEF03"]["enrolled"]) == ("F3", 40)  # DSE + letter + number
    assert got["MBSBC01"]["key"] == "SB1" and got["OE301"]["key"] == "OE301"
    assert got["OE301"]["enrolled"] is None
    assert all(
        got[c]["offered"] and got[c]["has_subject"] and not got[c]["placed"]
        for c in got
        if got[c]["offered"]
    )
    assert not got["DSEF05"]["offered"] and not got["DSEF05"]["has_subject"]
    detail = admin.get(f"/api/cohorts/{s['cohort']}").json()
    assert {o["key"]: o["label"] for o in detail["options"]}["F3"] == "Demo Course DSEF03"
    plan = admin.get(
        f"/api/terms/{s['term']}/course-plan", params={"cohort_id": s["cohort"]}
    ).json()
    who = {x["code"]: x["who"] for x in plan["rows"] if x["state"] == "existing"}
    assert who["DSEF03"] == "Elective F3" and who["MBSBC01"] == "Elective SB1"
    assert "DSEF05" not in who and "DMB301" not in who  # only what was ticked
    again = post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    assert again.status_code == 200 and snapshot(admin)["offerings"] == 3


def test_a_key_that_is_taken_falls_back(admin: TestClient) -> None:
    s = demo(admin)
    admin.put(
        url(s).replace("elective-offers", "elective-options"),
        json={"options": [{"key": "F3", "course_id": s["ids"]["plain"]}]},
    )
    r = post(admin, s, [{"course_id": s["ids"]["F3"], "offered": True, "enrolled": 5}])
    assert r.status_code == 200, r.text
    got = by_code(r.json())
    assert got["DSEF03"]["key"] == "DSEF03" and got["ZZ100"]["key"] == "F3"  # the other stays put


def test_updating_enrolled_changes_only_the_number(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 55}])
    assert r.status_code == 200, r.text
    after = snapshot(admin)
    assert after["offerings"] == before["offerings"] == 1
    assert [o[:3] for o in after["options"]] == [o[:3] for o in before["options"]]
    assert by_code(r.json())["DSEF03"]["enrolled"] == 55
    left_out = post(admin, s, [{"course_id": ids["F3"], "offered": True}])  # no number: keep it
    assert by_code(left_out.json())["DSEF03"]["enrolled"] == 55
    cleared = post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": None}])
    assert by_code(cleared.json())["DSEF03"]["enrolled"] is None


def test_a_course_with_no_classes_cannot_be_offered(admin: TestClient) -> None:
    s = demo(admin)
    assert by_code(get(admin, s))["DSEG99"]["no_classes"] is True
    assert by_code(get(admin, s))["DSEF03"]["no_classes"] is False
    before = snapshot(admin)
    r = post(
        admin,
        s,
        [
            {"course_id": s["ids"]["F3"], "offered": True, "enrolled": 10},
            {"course_id": s["ids"]["none"], "offered": True, "enrolled": 10},
        ],
    )
    assert r.status_code == 400
    assert "Demo Course DSEG99" in r.json()["message"] and "no lecture" in r.json()["message"]
    assert snapshot(admin) == before  # the good one was not added either


def test_a_course_that_is_not_a_candidate_cannot_be_offered(admin: TestClient) -> None:
    s = demo(admin)
    before = snapshot(admin)
    for key in ("core", "research", "other_sem"):
        r = post(admin, s, [{"course_id": s["ids"][key], "offered": True}])
        assert r.status_code == 400 and "can offer" in r.json()["message"], key
    assert post(admin, s, [{"course_id": 99999, "offered": True}]).status_code == 404
    dup = post(admin, s, [{"course_id": s["ids"]["F3"], "offered": True}] * 2)
    assert dup.status_code == 400
    assert snapshot(admin) == before


# ---------------------------------------------------------------------------- un-offering
def test_un_offering_removes_the_option_and_its_subject(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["F5"], "offered": True, "enrolled": 30},
        ],
    )
    assert snapshot(admin)["offerings"] == 2
    r = post(
        admin,
        s,
        [{"course_id": ids["F3"], "offered": False}, {"course_id": ids["I1"], "offered": False}],
    )
    assert r.status_code == 200, r.text
    got = by_code(r.json())
    assert not got["DSEF03"]["offered"] and not got["DSEF03"]["has_subject"]
    assert (
        got["DSEF03"]["key"] is None and got["DSEF05"]["offered"] and got["DSEF05"]["has_subject"]
    )
    assert snapshot(admin)["offerings"] == 1
    assert [o[1] for o in snapshot(admin)["options"]] == ["F5"]  # the other option is untouched


def test_un_offering_is_refused_when_classes_are_placed_or_locked(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["F5"], "offered": True, "enrolled": 30},
        ],
    )
    with db(admin) as ses:
        off = {c: o for o, c in ses.execute(select(Offering.id, Offering.course_id)).all()}
    version = place_all(admin, s["term"], off[ids["F3"]])
    placed = by_code(get(admin, s))
    assert placed["DSEF03"]["placed"] is True and placed["DSEF05"]["placed"] is False
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": ids["F3"], "offered": False}])
    assert r.status_code == 409
    assert r.json()["message"] == (
        "Demo Course DSEF03 already has classes placed. Remove them from the timetable first."
    )
    # atomic: the free one in the same request is not removed, a new one is not added
    both = post(
        admin,
        s,
        [
            {"course_id": ids["F5"], "offered": False},
            {"course_id": ids["F3"], "offered": False},
            {"course_id": ids["I1"], "offered": True, "enrolled": 9},
        ],
    )
    assert both.status_code == 409 and snapshot(admin) == before
    assert by_code(get(admin, s))["DSEF05"]["offered"] is True
    locked_off = off[ids["F5"]]
    place_more(admin, version, locked_off, locked=True)
    two = post(
        admin,
        s,
        [{"course_id": ids["F5"], "offered": False}, {"course_id": ids["F3"], "offered": False}],
    )
    assert two.status_code == 409
    assert two.json()["message"] == (
        "Demo Course DSEF05 and Demo Course DSEF03 already have classes placed. "
        "Remove them from the timetable first."
    )
    assert snapshot(admin) == before


def test_a_subject_shared_with_other_students_is_not_removed(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    with db(admin) as ses:
        off = ses.scalars(select(Offering)).one()
        audience = {"any": [*off.audience["any"], {**off.audience["any"][0], "electives": ["F9"]}]}
        off.audience = audience
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": ids["F3"], "offered": False}])
    assert r.status_code == 409 and "also taught to other students" in r.json()["message"]
    assert snapshot(admin) == before


# ---------------------------------------------------------------------------- atomicity, backup
def test_a_refused_save_leaves_the_database_as_it_was(admin: TestClient, config: Any) -> None:
    s = demo(admin)
    ids = s["ids"]
    before = snapshot(admin)
    backups: Path = config.backups_dir
    r = post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["none"], "offered": True},
        ],
        track_students={"T1": 70},
    )
    assert r.status_code == 400
    assert snapshot(admin) == before
    assert not list(backups.glob("*pre-electives*"))  # refused before anything was to be written


def test_a_pre_electives_backup_is_made_when_something_is_written(
    admin: TestClient, config: Any
) -> None:
    s = demo(admin)
    ids = s["ids"]
    backups: Path = config.backups_dir
    assert get(admin, s) and not list(backups.glob("*pre-electives*"))  # reading writes nothing
    post(admin, s, [])  # nothing to do: no backup
    post(admin, s, [{"course_id": ids["F3"], "offered": False}])  # not an option: no backup
    assert not list(backups.glob("*pre-electives*"))
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 4}])
    assert len(list(backups.glob("*pre-electives*"))) == 1
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 4}])  # unchanged
    assert len(list(backups.glob("*pre-electives*"))) == 1
    post(admin, s, [], track_students={"T1": 12})
    assert len(list(backups.glob("*pre-electives*"))) == 2


# ---------------------------------------------------------------------------- tracks
def test_track_students_are_saved_and_read_back(admin: TestClient) -> None:
    s = demo(admin)
    r = post(admin, s, [], track_students={"T1": 70, "T2": 20, "T3": None, "T9": 5})
    assert r.status_code == 200, r.text
    tracks = {t["track"]: t for t in r.json()["tracks"]}
    assert (tracks["T1"]["electives"], tracks["T1"]["extra_credits"], tracks["T1"]["students"]) == (
        3,
        0,
        70,
    )
    assert (tracks["T2"]["electives"], tracks["T2"]["extra_credits"], tracks["T2"]["students"]) == (
        2,
        6,
        20,
    )
    assert tracks["T3"]["students"] is None and "T9" not in tracks  # unknown track is ignored
    saved = admin.get(f"/api/cohorts/{s['cohort']}").json()["track_rules"]["tracks"]
    assert saved["T1"]["students"] == 70 and "students" not in saved["T3"] and "T9" not in saved
    assert get(admin, s)["tracks"] == r.json()["tracks"]
    cleared = post(admin, s, [], track_students={"T1": None})
    assert {t["track"]: t["students"] for t in cleared.json()["tracks"]}["T1"] is None
    assert post(admin, s, [], track_students={"T1": 99999}).status_code == 400
    assert post(admin, s, [], track_students={"T1": -1}).status_code == 400


def test_students_survive_the_text_round_trip_and_a_structure_rewrite(admin: TestClient) -> None:
    rules = {
        "credits": 22,
        "tracks": {"T1": {"electives": 3, "extra_credits": 0, "students": 70}},
    }
    assert format_track_rules(rules) == "credits=22; T1=3"  # `students` is ignored, not a crash
    assert "students" not in parse_track_rules(format_track_rules(rules))["tracks"]["T1"]  # type: ignore[index]
    assert keep_students(rules, parse_track_rules("credits=20; T1=2"))["tracks"]["T1"] == {  # type: ignore[index]
        "electives": 2,
        "extra_credits": 0,
        "students": 70,
    }
    assert "students" not in keep_students(rules, parse_track_rules("T2=1"))["tracks"]["T2"]  # type: ignore[index]
    assert keep_students(None, parse_track_rules("all=2")) == parse_track_rules("all=2")
    assert keep_students(rules, None) is None

    s = demo(admin)
    post(admin, s, [], track_students={"T1": 70, "T2": 20, "T3": 10})
    head = ["Programme", "Semester", "Sections", "Structure"]
    done = put_rows(
        admin, "classes", s["term"], head, [["DMB", "3", "", "credits=22; T1=3; T2=2+6"]]
    )
    assert done.status_code == 200, done.text
    saved = admin.get(f"/api/cohorts/{s['cohort']}").json()["track_rules"]["tracks"]
    assert set(saved) == {"T1", "T2"}  # T3 is gone, so is its number
    assert saved["T1"]["students"] == 70 and saved["T2"]["students"] == 20
    assert saved["T2"]["extra_credits"] == 6
    # a rewrite that makes a track new (or turns the rules into all=N) keeps nothing for it
    put_rows(admin, "classes", s["term"], head, [["DMB", "3", "", "credits=22; T1=3; T3=1+10"]])
    again = admin.get(f"/api/cohorts/{s['cohort']}").json()["track_rules"]["tracks"]
    assert again["T1"]["students"] == 70 and "students" not in again["T3"]
    put_rows(admin, "classes", s["term"], head, [["DMB", "3", "", "credits=22; all=2"]])
    assert "tracks" not in admin.get(f"/api/cohorts/{s['cohort']}").json()["track_rules"]


def test_the_class_screen_save_keeps_a_tracks_students(admin: TestClient) -> None:
    s = demo(admin)
    post(admin, s, [], track_students={"T1": 70})
    detail = admin.get(f"/api/cohorts/{s['cohort']}").json()
    sent = {"credits": 20, "tracks": {"T1": {"electives": 2, "extra_credits": 0}}}
    r = admin.patch(f"/api/cohorts/{s['cohort']}", json={"rev": detail["rev"], "track_rules": sent})
    assert r.status_code == 200, r.text
    assert r.json()["track_rules"]["tracks"]["T1"] == {
        "electives": 2,
        "extra_credits": 0,
        "students": 70,
    }


# ---------------------------------------------------------------------------- the check
def test_the_check_with_tracks(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    first = get(admin, s)["check"]
    assert first["seats_expected"] is None and first["skill_expected"] is None
    assert first["lines"] == [
        "Track 1 has no student number yet.",
        "Track 2 has no student number yet.",
        "Track 3 has no student number yet.",
    ]
    out = post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 60},
            {"course_id": ids["F5"], "offered": True, "enrolled": 30},
            {"course_id": ids["oe"], "offered": True},
            {"course_id": ids["skill"], "offered": True, "enrolled": 100},
        ],
        track_students={"T1": 40, "T2": 30},
    ).json()["check"]
    assert out["seats_offered"] == 90 and out["skill_offered"] == 100
    assert out["seats_expected"] == 3 * 40 + 2 * 30 and out["skill_expected"] is None
    assert out["lines"] == [
        "Track 3 has no student number yet.",
        "1 offered course has no student number yet: OE301.",
    ]
    done = post(
        admin,
        s,
        [{"course_id": ids["oe"], "offered": True, "enrolled": 50}],
        track_students={"T3": 10},
    ).json()["check"]
    assert done["seats_expected"] == 190 and done["seats_offered"] == 140
    assert done["lines"] == [
        "Students need about 190 elective seats (3 x 40 + 2 x 30 + 1 x 10) but 140 are offered: 50 short."
    ]
    more = post(admin, s, [{"course_id": ids["I1"], "offered": True, "enrolled": 60}]).json()[
        "check"
    ]
    assert more["seats_offered"] == 200 and more["lines"] == [
        "Students need about 190 elective seats (3 x 40 + 2 x 30 + 1 x 10) but 200 are offered: 10 extra."
    ]
    fixed = post(admin, s, [{"course_id": ids["I1"], "offered": True, "enrolled": 50}]).json()[
        "check"
    ]
    assert fixed["lines"] == ["The numbers add up."]


def test_the_check_with_all_n(admin: TestClient) -> None:
    s = demo(admin, {"credits": 22, "electives": 2, "extra_credits": 0}, strength=100)
    ids = s["ids"]
    state = get(admin, s)
    assert state["per_student"] == 2 and state["tracks"] == []
    assert state["check"]["seats_expected"] == 200 and state["check"]["skill_expected"] == 100
    assert state["check"]["lines"] == [
        "Students need about 200 elective seats (2 x 100) but 0 are offered: 200 short.",
        "Students need about 100 skill-course seats but 0 are offered: 100 short.",
    ]
    out = post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 120},
            {"course_id": ids["F5"], "offered": True, "enrolled": 80},
            {"course_id": ids["skill"], "offered": True, "enrolled": 90},
        ],
    ).json()["check"]
    assert (out["seats_offered"], out["skill_offered"]) == (200, 90)
    assert out["lines"] == [
        "Students need about 100 skill-course seats but 90 are offered: 10 short."
    ]
    ok = post(admin, s, [{"course_id": ids["skill"], "offered": True, "enrolled": 100}]).json()[
        "check"
    ]
    assert ok["lines"] == ["The numbers add up."]


def test_the_check_with_no_rules(admin: TestClient) -> None:
    s = demo(admin, None)
    state = get(admin, s)
    assert state["tracks"] == [] and state["per_student"] is None
    check = state["check"]
    assert check["seats_expected"] is None and check["skill_expected"] is None
    assert len(check["lines"]) == 1 and "no rule" in check["lines"][0]
    done = post(admin, s, [{"course_id": s["ids"]["F3"], "offered": True, "enrolled": 12}])
    assert (
        done.json()["check"]["seats_offered"] == 12
        and done.json()["check"]["seats_expected"] is None
    )


def test_a_subject_with_pinned_slots_is_not_removed(admin: TestClient) -> None:
    s = demo(admin)
    post(admin, s, [{"course_id": s["ids"]["F3"], "offered": True, "enrolled": 40}])
    with db(admin) as ses:
        for b in ses.scalars(select(Batch)):
            b.pins = [{"day": 0, "start_period": 1}]
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": s["ids"]["F3"], "offered": False}])
    assert r.status_code == 409 and "already has classes placed" in r.json()["message"]
    assert snapshot(admin) == before


def sessions_headcount(c: TestClient, course_id: int) -> set[int]:
    with db(c) as ses:
        return set(
            ses.scalars(
                select(SessionRow.headcount)
                .join(Batch, SessionRow.batch_id == Batch.id)
                .join(Component, Batch.component_id == Component.id)
                .join(Offering, Offering.id == Component.offering_id)
                .where(Offering.course_id == course_id)
            )
        )


# ---------------------------------------------------------------------------- review fixes
def test_headcounts_follow_every_save(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    assert sessions_headcount(admin, ids["F3"]) == {40}
    # only `enrolled` changes: no new subject, yet the sessions' headcount moves with it
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 55}])
    assert sessions_headcount(admin, ids["F3"]) == {55}
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 12}])
    assert sessions_headcount(admin, ids["F3"]) == {12}


def test_headcounts_follow_the_elective_options_screen(admin: TestClient) -> None:
    """Changing a subject's total on the Elective options screen (PUT elective-options) moves the
    headcount of its sessions at once, like every other save (found 24 November 2026: the totals
    were saved but the sessions kept the old numbers until some other change refreshed them)."""
    s = demo(admin)
    ids = s["ids"]
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    assert sessions_headcount(admin, ids["F3"]) == {40}
    opts = admin.get(f"/api/cohorts/{s['cohort']}").json()["options"]
    body = {
        "options": [
            {
                "id": o["id"],
                "key": o["key"],
                "course_id": o["course_id"],
                "label": o.get("label", ""),
                "enrolled": 55 if o["course_id"] == ids["F3"] else o.get("enrolled"),
            }
            for o in opts
        ]
    }
    r = admin.put(f"/api/cohorts/{s['cohort']}/elective-options", json=body)
    assert r.status_code == 200, r.text
    assert sessions_headcount(admin, ids["F3"]) == {55}


def test_an_update_of_enrolled_leaves_a_subject_under_another_audience_alone(
    admin: TestClient,
) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 40}])
    with db(admin) as ses:  # the subject is now a plain "All" one, made by hand
        off = ses.scalars(select(Offering)).one()
        off.audience = {"any": [{"cohort": s["cohort"]}]}
    assert by_code(get(admin, s))["DSEF03"]["has_subject"] is False
    r = post(admin, s, [{"course_id": ids["F3"], "offered": True, "enrolled": 50}])
    assert r.status_code == 200, r.text
    assert by_code(r.json())["DSEF03"]["enrolled"] == 50
    assert snapshot(admin)["offerings"] == 1  # no second subject was made


def test_a_class_that_attends_lectures_with_another_cannot_offer_new_electives(
    admin: TestClient,
) -> None:
    s = demo(admin)
    ids = s["ids"]
    second = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["dmb"], "semester": 5, "strength": 30},
    ).json()
    r = admin.patch(
        f"/api/cohorts/{second['id']}", json={"rev": second["rev"], "lectures_with": s["cohort"]}
    )
    assert r.status_code == 200, r.text
    two = {"cohort": second["id"]}
    before = snapshot(admin)
    refused = admin.post(
        f"/api/cohorts/{second['id']}/elective-offers",
        json={"offers": [{"course_id": ids["other_sem"], "offered": True, "enrolled": 5}]},
    )
    assert refused.status_code == 400
    assert refused.json()["message"] == (
        "This class attends lectures with DMB Sem III. Offer its electives from that class."
    )
    assert snapshot(admin) == before
    admin.put(
        f"/api/cohorts/{second['id']}/elective-options",
        json={"options": [{"key": "F9", "course_id": ids["other_sem"]}]},
    )
    ok = admin.post(
        f"/api/cohorts/{second['id']}/elective-offers",
        json={"offers": [{"course_id": ids["other_sem"], "offered": True, "enrolled": 7}]},
    )
    assert ok.status_code == 200, ok.text  # an existing option can still be updated
    assert by_code(ok.json())["DSEF09"]["enrolled"] == 7 and two["cohort"] == second["id"]


def test_no_skill_check_for_a_class_without_a_skill_course(admin: TestClient) -> None:
    term = admin.post("/api/terms", json={**TERM, "parity": "odd"}).json()["id"]
    pid = add_programme(admin, "DNS", "Demo No Skill")
    make_course(admin, "DNSE01", "elective", [{"programme_id": pid, "semester": 1}])
    made = admin.post(
        f"/api/terms/{term}/cohorts", json={"programme_id": pid, "semester": 1, "strength": 50}
    ).json()
    admin.patch(
        f"/api/cohorts/{made['id']}",
        json={
            "rev": made["rev"],
            "track_rules": {"credits": 22, "electives": 2, "extra_credits": 0},
        },
    )
    check = admin.get(f"/api/cohorts/{made['id']}/elective-offers").json()["check"]
    assert check["seats_expected"] == 100 and check["skill_expected"] is None
    assert not any("skill" in line for line in check["lines"])


def test_un_offering_is_refused_while_student_codes_use_the_key(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["F5"], "offered": True, "enrolled": 30},
        ],
    )
    with db(admin) as ses:
        gs = GroupSet(cohort_id=s["cohort"], name="Codes", kind="combinations", scope="whole_class")
        ses.add(gs)
        ses.flush()
        for n, el in enumerate((["F3", "F5"], ["F3"], ["F5"])):
            ses.add(Group(group_set_id=gs.id, name=f"C{n}", electives=el, strength=10))
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": ids["F3"], "offered": False}])
    assert r.status_code == 409 and r.json()["code"] == "elective_in_codes"
    assert r.json()["message"] == (
        "Demo Course DSEF03 is still used by 2 student codes. "
        "Remove those codes under Combinations first."
    )
    both = post(
        admin,
        s,
        [{"course_id": ids["F3"], "offered": False}, {"course_id": ids["I1"], "offered": True}],
    )
    assert both.status_code == 409 and snapshot(admin) == before
    with db(admin) as ses:  # codes gone: the key can go
        for g in ses.scalars(select(Group)):
            ses.delete(g)
    done = post(admin, s, [{"course_id": ids["F3"], "offered": False}])
    assert done.status_code == 200 and not by_code(done.json())["DSEF03"]["offered"]


def test_a_hand_added_core_course_is_other_and_never_counted(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    admin.put(
        url(s).replace("elective-offers", "elective-options"),
        json={
            "options": [
                {"key": "C1", "course_id": ids["core"], "enrolled": 999},
                {"key": "R1", "course_id": ids["research"]},
                {"key": "Z1", "course_id": ids["plain"]},
            ]
        },
    )
    state = get(admin, s)
    got = by_code(state)
    assert [got[c]["kind"] for c in ("DMB301", "DMBRES", "ZZ100")] == ["other"] * 3
    assert state["candidates"][-1]["kind"] == "other"  # sorted last
    assert all(got[c]["offered"] for c in ("DMB301", "DMBRES", "ZZ100"))
    assert state["check"]["seats_offered"] == 0  # not elective seats
    assert not any("offered course" in line for line in state["check"]["lines"])
    gone = post(admin, s, [{"course_id": ids["plain"], "offered": False}])
    assert gone.status_code == 200 and "ZZ100" not in by_code(gone.json())  # not a candidate


def test_a_subject_only_in_a_published_timetable_cannot_be_removed(admin: TestClient) -> None:
    s = demo(admin)
    ids = s["ids"]
    post(
        admin,
        s,
        [
            {"course_id": ids["F3"], "offered": True, "enrolled": 40},
            {"course_id": ids["F5"], "offered": True, "enrolled": 30},
        ],
    )
    with db(admin) as ses:
        off = {c: o for o, c in ses.execute(select(Offering.id, Offering.course_id)).all()}
    version = place_all(admin, s["term"], off[ids["F3"]], published=True)
    before = snapshot(admin)
    r = post(admin, s, [{"course_id": ids["F3"], "offered": False}])
    assert r.status_code == 409 and r.json()["code"] == "elective_published"
    assert r.json()["message"] == (
        "Demo Course DSEF03 is in a published timetable, so it can not be removed."
    )
    both = post(
        admin,
        s,
        [{"course_id": ids["F3"], "offered": False}, {"course_id": ids["F5"], "offered": False}],
    )
    assert both.status_code == 409 and snapshot(admin) == before
    assert by_code(get(admin, s))["DSEF03"]["placed"] is True
    # a draft placement keeps the "remove them from the timetable first" advice
    draft = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft W"})
    assert draft.status_code == 201, draft.text
    place_more(admin, draft.json()["id"], off[ids["F5"]], locked=False)
    again = post(admin, s, [{"course_id": ids["F5"], "offered": False}])
    assert again.status_code == 409 and again.json()["code"] == "elective_placed"
    assert "Remove them from the timetable first." in again.json()["message"]
    assert version and snapshot(admin) == before


# ---------------------------------------------------------------------------- regrouping
def sectioned(c: TestClient) -> dict[str, Any]:
    """A class of two sections (120 and 100) with two electives, and a biggest hall of 180."""
    term = c.post("/api/terms", json={**TERM, "parity": "odd"}).json()["id"]
    pid = add_programme(c, "DRG", "Demo Regroup")
    h = [{"programme_id": pid, "semester": 3}]
    ids = {
        "F5": make_course(c, "DSEF05", "elective", h),
        "I1": make_course(c, "DSEI01", "elective", h),
    }
    c.post("/api/halls", json={"name": "Demo Hall", "capacity": 180})
    made = c.post(
        f"/api/terms/{term}/cohorts",
        json={
            "programme_id": pid,
            "semester": 3,
            "sections": [{"name": "A", "strength": 120}, {"name": "B", "strength": 100}],
        },
    ).json()
    return {"term": term, "cohort": made["id"], "ids": ids}


def lecture_groups(c: TestClient, s: dict[str, Any], code: str) -> tuple[int, list[str]]:
    plan = c.get(f"/api/terms/{s['term']}/course-plan", params={"cohort_id": s["cohort"]}).json()
    row = next(r for r in plan["rows"] if r["code"] == code and r["state"] == "existing")
    return row["offering_id"], row["lecture_groups"]


def only_offering(c: TestClient, mark: bool) -> int:
    """The one subject's id; with `mark`, also stamp a note on it that a rebuilt subject would lack."""
    with db(c) as ses:
        off = ses.scalars(select(Offering)).one()
        if mark:
            off.notes = "kept"
        return off.id


def is_marked(c: TestClient) -> bool:
    with db(c) as ses:
        return ses.scalars(select(Offering)).one().notes == "kept"


def no_hall_errors(c: TestClient, s: dict[str, Any]) -> list[str]:
    data = c.get(f"/api/terms/{s['term']}/precheck").json()
    return [k["message"] for k in data["checks"] if k["key"].startswith("no-hall")]


def test_a_changed_number_redraws_the_lecture_groups(admin: TestClient) -> None:
    s = sectioned(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True}])  # no number yet: one group
    first, groups = lecture_groups(admin, s, "DSEF05")
    assert groups == []
    post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 219}])
    second, groups = lecture_groups(admin, s, "DSEF05")
    assert groups == ["A", "B"]  # made again, sections shared out
    assert first == second == only_offering(admin, mark=False)  # (SQLite hands the id back)
    assert no_hall_errors(admin, s) == []  # no lecture bigger than the biggest hall
    assert snapshot(admin)["offerings"] == 1
    admin.get(f"/api/cohorts/{s['cohort']}")  # still readable
    # the same number again: the subject is not touched
    only_offering(admin, mark=True)
    again = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 219}])
    assert is_marked(admin) and lecture_groups(admin, s, "DSEF05")[1] == ["A", "B"]
    assert "not changed" not in " ".join(again.json()["check"]["lines"])


def test_a_number_that_needs_no_new_groups_leaves_the_subject_alone(admin: TestClient) -> None:
    s = sectioned(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True}])
    first, _g = lecture_groups(admin, s, "DSEF05")
    only_offering(admin, mark=True)
    r = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 150}])  # fits one hall
    assert r.status_code == 200 and lecture_groups(admin, s, "DSEF05") == (first, [])
    assert is_marked(admin)
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]


def test_a_subject_with_a_teacher_keeps_its_groups_and_says_so(admin: TestClient) -> None:
    s = sectioned(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True}])
    first, _g = lecture_groups(admin, s, "DSEF05")
    teacher = admin.post("/api/teachers", json={"full_name": "Demo Teacher 001"}).json()["id"]
    with db(admin) as ses:
        batch = ses.scalars(
            select(Batch)
            .join(Component, Batch.component_id == Component.id)
            .where(Component.offering_id == first, Component.kind == "lecture")
        ).first()
        assert batch is not None
        ses.add(BatchTeacher(batch_id=batch.id, teacher_id=teacher, position=0))
    only_offering(admin, mark=True)
    r = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 219}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05") == (first, []) and is_marked(admin)
    assert by_code(r.json())["DSEF05"]["enrolled"] == 219  # the number itself is saved
    assert r.json()["check"]["lines"][-1] == (
        "Demo Course DSEF05: its lecture groups were not changed because it already has "
        "teachers or placed classes. Adjust them under Who teaches what."
    )
    assert "The numbers add up." not in r.json()["check"]["lines"]
    assert no_hall_errors(admin, s)  # the capacity problem is real, so the line matters


def test_a_placed_subject_keeps_its_groups_and_says_so(admin: TestClient) -> None:
    s = sectioned(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True}])
    first, _g = lecture_groups(admin, s, "DSEF05")
    place_all(admin, s["term"], first)
    before = snapshot(admin)
    only_offering(admin, mark=True)
    r = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 219}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05") == (first, []) and is_marked(admin)
    assert any("lecture groups were not changed" in x for x in r.json()["check"]["lines"])
    assert snapshot(admin)["offerings"] == before["offerings"] == 1
