"""The course plan on screen, for any programme: drafts, the read/preview/commit API, tutorials
and practicals together, the setup workbook and the places where the screen and the Excel tab
must agree. Every name here is made up."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from saarini.db.models import Offering
from saarini.domain.course_plan import (
    DraftClass,
    DraftCourse,
    DraftInputs,
    DraftOption,
    draft_rows,
    who_choices,
)
from saarini.io.importing.course_plan_import import _program_inputs
from saarini.services import tutorial_sync
from tests.test_classes_offerings import TERM
from tests.test_mcom_term import add_halls, clashes_of, generate, no_overlap_per_unit, world

HERE = Path(__file__).parent


# ------------------------------------------------------------------------ builders
def term_with_mba(
    c: TestClient, semester: int = 3, sections: tuple[int, ...] = (60,), code: str = "DMB"
) -> dict[str, Any]:
    """A one-section (or more) MBA-like class with no student codes, and a few courses."""
    term = c.post("/api/terms", json=TERM).json()["id"]
    prog = c.post("/api/programmes", json={"name": f"Demo {code}", "code": code}).json()
    body: dict[str, Any] = {"programme_id": prog["id"], "semester": semester}
    if len(sections) == 1:
        body["strength"] = sections[0]
    else:
        body["sections"] = [{"name": "ABCD"[i], "strength": n} for i, n in enumerate(sections)]
    cohort = c.post(f"/api/terms/{term}/cohorts", json=body)
    assert cohort.status_code == 201, cohort.text
    teachers = [
        c.post("/api/teachers", json={"full_name": f"Dr Demo {i:03d}"}).json()["id"]
        for i in range(1, 5)
    ]
    return {"term": term, "prog": prog["id"], "cohort": cohort.json()["id"], "teachers": teachers}


def course(c: TestClient, s: dict[str, Any], code: str, ltp: str, **kw: Any) -> int:
    lec, tut, pra = (int(x) for x in ltp.split("-"))
    body = {
        "code": code,
        "name": f"Demo Course {code}",
        "default_lecture_periods": lec,
        "default_tutorial_periods": tut,
        "default_practical_periods": pra,
        **kw,
    }
    r = c.post("/api/courses", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def course_row(c: TestClient, course_id: int) -> dict[str, Any]:
    return next(x for x in c.get("/api/courses").json() if x["id"] == course_id)


def get_plan(c: TestClient, s: dict[str, Any], cohort: int | None = None) -> dict[str, Any]:
    r = c.get(f"/api/terms/{s['term']}/course-plan", params={"cohort_id": cohort or s["cohort"]})
    assert r.status_code == 200, r.text
    return r.json()


def post_plan(
    c: TestClient, s: dict[str, Any], rows: list[dict[str, Any]], what: str = "commit", **kw: Any
) -> Any:
    body = {"cohort_id": kw.pop("cohort", s["cohort"]), "rows": rows, **kw}
    return c.post(f"/api/terms/{s['term']}/course-plan/{what}", json=body)


def rows_by_name(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["code"] or r["name"]: r for r in plan["rows"]}


def components(c: TestClient, term: int, code: str) -> dict[str, list[dict[str, Any]]]:
    off = next(
        o
        for o in c.get(f"/api/terms/{term}/offerings").json()
        if o["course_code"] == code or o.get("course", {}).get("code") == code
    )
    full = c.get(f"/api/offerings/{off['id']}").json()
    return {cm["kind"]: cm["batches"] for cm in full["components"]}


# ------------------------------------------------------------------------ 1. the draft
def test_a_draft_treats_every_type_alike_except_the_ones_students_choose() -> None:
    """Core, research and skill keep their rules; any other type is drafted like core."""
    # the pure function; the next test compares the real synthetic term with the golden rows
    inputs = DraftInputs(
        classes=[
            DraftClass(1, "DMC Sem III", 7, 3, (("A", 20), ("B", 20), ("S3", 4)), True, "S3"),
            DraftClass(2, "DMC1Y Sem I", 8, 1, (("A", 5),), False, None, 1),
        ],
        courses=[
            DraftCourse(1, "DC 1", "Core one", "core", ((7, 3),)),
            DraftCourse(2, "DC 2", "Research one", "research", ((7, 3),)),
            DraftCourse(3, "DC 3", "Skill one", "skill", ((7, None),)),
            DraftCourse(4, "DC 4", "Elective one", "elective", ((7, 3),)),
            DraftCourse(5, "DC 5", "Option one", "elective", ((7, 3),)),
            DraftCourse(6, "DC 6", "Blank type", "", ((7, 3),)),
            DraftCourse(7, "DC 7", "Other type", "other", ((7, None),)),
            DraftCourse(8, "DC 8", "Open one", "open_elective", ((7, 3),)),
        ],
        options=[DraftOption(1, "F3", 5, 30)],
        largest_hall=100,
    )
    rows = draft_rows(inputs)
    by = {r[1]: r for r in rows}
    assert by["DC 1"][:4] == ["DMC Sem III; DMC1Y Sem I", "DC 1", "Sections A+B", "A; B"]
    assert by["DC 2"][2] == "Section S3"
    assert by["DC 3"][2] == "Track 1" and by["DC 3"][3] == "A; B"
    assert by["DC 5"][2] == "Elective F3"
    # a blank or custom type behaves like core; "chosen" types are never given to everyone
    assert by["DC 6"][2] == "Sections A+B"
    assert "DC 4" not in by and "DC 8" not in by
    # hinted for the programme with no semester: only a skill course is drafted
    assert "DC 7" not in by


def test_the_synthetic_mcom_term_drafts_the_same_rows_as_before(admin: TestClient) -> None:
    """The golden file holds the 62 rows drafted for the synthetic M.Com term (with its MBA
    classes) before drafts were made programme neutral. M.Com terms must not change."""
    term = admin.post("/api/terms", json=TERM).json()["id"]
    assert admin.post("/api/demo/load", json={"term_id": term, "scale": "mcom"}).status_code == 200
    golden = json.loads((HERE / "golden_mcom_course_plan_draft.json").read_text())
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert draft_rows(_program_inputs(ses, term)) == golden


def test_who_choices_show_tracks_only_for_a_class_that_has_them() -> None:
    plain = who_choices(["A", "B"], [("F3", "Demo F3")], [])
    assert [w.value for w in plain] == [
        "All",
        "Sections A+B",
        "Section A",
        "Section B",
        "Elective F3",
    ]
    tracked = who_choices(["A", "B", "S3"], [], ["Track 1", "Track 2"], "S3")
    values = [w.value for w in tracked]
    assert values[:3] == ["All", "Sections A+B", "Sections A+B+S3"]
    assert values[-2:] == ["Track 1", "Track 2"]


# ------------------------------------------------------------------------ 2. the API
def test_get_plan_suggests_hinted_courses_of_any_type_for_a_mba_like_class(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin)
    hint = [{"programme_id": s["prog"], "semester": 3}]
    course(admin, s, "MB 3.1", "3-0-1", type="core", programme_hints=hint)
    course(admin, s, "MB 3.2", "3-1-0", type="", programme_hints=hint)  # blank type
    course(admin, s, "MB 3.3", "2-0-0", type="elective", programme_hints=hint)  # chosen, not given
    course(admin, s, "MB 4.1", "3-0-0", type="core", programme_hints=[{**hint[0], "semester": 4}])
    plan = get_plan(admin, s)
    assert [c["name"] for c in plan["classes"]] == ["DMB Sem III"]
    assert plan["classes_text"] == "DMB Sem III"
    rows = rows_by_name(plan)
    assert set(rows) == {"MB 3.1", "MB 3.2"}
    one = rows["MB 3.1"]
    assert one["state"] == "suggested" and one["offering_id"] is None
    assert one["who"] == "Sections A" or one["who"] == "All"
    assert one["lecture_periods"] is None  # blank: the course's own L-T-P applies
    assert one["resolved"] == {
        "lecture_periods": 3,
        "tutorial_periods": 0,
        "practical_periods": 1,
        "practical_groups": 2,
        "student_periods": 4,
    }
    assert plan["tutorial_max"] == 30
    assert plan["auto_defaults"]["practical"]["parts"] == 2
    # the opt-in rule: no tracks for a class without track rules
    assert not plan["uses_tracks"]
    assert all(w["kind"] != "track" for w in plan["who_choices"])
    assert plan["who_choices"][0] == {
        "value": "All",
        "label": "Everyone in the class",
        "kind": "all",
    }


def test_get_plan_errors(admin: TestClient) -> None:
    s = term_with_mba(admin)
    assert admin.get("/api/terms/999/course-plan", params={"cohort_id": 1}).status_code == 404
    assert (
        admin.get(f"/api/terms/{s['term']}/course-plan", params={"cohort_id": 999}).status_code
        == 404
    )
    assert (
        admin.get(
            f"/api/terms/{s['term']}/course-plan", params={"cohort_id": s["cohort"]}
        ).status_code
        == 200
    )


def test_commit_saves_rows_builds_groups_hints_the_course_and_can_be_undone(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-1")  # no hint yet
    rows = [{"course_id": c1, "who": "All"}]
    prev = post_plan(admin, s, rows, "preview")
    assert prev.status_code == 200, prev.text
    body = prev.json()
    assert body["summary"]["new"] == 1 and body["summary"]["error"] == 0
    assert body["rows"][0]["status"] == "new" and body["rows"][0]["offering_id"] is None
    assert admin.get(f"/api/terms/{s['term']}/offerings").json() == []  # a preview writes nothing
    done = post_plan(admin, s, rows)
    assert done.status_code == 200, done.text
    out = done.json()
    assert out["rows"][0]["status"] == "new" and out["rows"][0]["offering_id"]
    # the practical groups exist now, without pressing "Rebuild groups"
    comps = components(admin, s["term"], "MB 3.1")
    assert [b["name"] for b in comps["practical"]] == ["Group A", "Group B"]
    # the course carries the hint of the class, so next term's draft suggests it
    got = course_row(admin, c1)
    assert {"programme_id": s["prog"], "semester": 3} in got["programme_hints"]
    # now it is an existing row with real numbers
    plan = get_plan(admin, s)
    row = rows_by_name(plan)["MB 3.1"]
    assert row["state"] == "existing" and row["offering_id"] == out["rows"][0]["offering_id"]
    assert (row["lecture_periods"], row["tutorial_periods"], row["practical_periods"]) == (3, 0, 1)
    # recorded like an import, and undone like one
    recent = admin.get("/api/imports").json()
    assert recent[0]["entity"] == "course_plan" and recent[0]["id"] == out["import_id"]
    assert recent[0]["label"] == "Course plan"
    u = admin.post(f"/api/imports/{out['import_id']}/undo")
    assert u.status_code == 200, u.text
    assert admin.get(f"/api/terms/{s['term']}/offerings").json() == []
    assert course_row(admin, c1)["programme_hints"] == []
    assert admin.post(f"/api/imports/{out['import_id']}/undo").status_code == 400


def test_a_practical_only_course_gets_two_practical_groups_unless_one_is_asked(
    admin: TestClient,
) -> None:
    """0-0-4 has no lecture group to split inside: the class is split into Group A and Group B
    by default; the caller may ask for one group (the whole class) and that wins."""
    s = term_with_mba(admin)
    two = course(admin, s, "MB 3.7", "0-0-4")
    one = course(admin, s, "MB 3.8", "0-0-4")
    rows = [
        {"course_id": two, "who": "All"},
        {"course_id": one, "who": "All", "practical_groups": 1},
    ]
    done = post_plan(admin, s, rows)
    assert done.status_code == 200, done.text
    parts = {}
    for code in ("MB 3.7", "MB 3.8"):
        off = next(
            o
            for o in admin.get(f"/api/terms/{s['term']}/offerings").json()
            if o["course_code"] == code
        )
        full = admin.get(f"/api/offerings/{off['id']}").json()
        parts[code] = next(c for c in full["components"] if c["kind"] == "practical")
    assert parts["MB 3.7"]["auto_group"]["parts"] == 2
    assert parts["MB 3.8"]["auto_group"]["parts"] == 1
    assert [b["name"] for b in parts["MB 3.7"]["batches"]] == ["Group A", "Group B"]
    assert [b["name"] for b in parts["MB 3.8"]["batches"]] == ["Group 1"]


def test_a_new_course_is_created_with_its_hint_and_undone_with_the_rows(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin)
    rows = [
        {
            "new_course": {
                "name": "Demo Brand Lab",
                "code": "mb 3.9",
                "type": "Core",
                "lecture_periods": 2,
                "practical_periods": 2,
            },
            "who": "All",
        }
    ]
    prev = post_plan(admin, s, rows, "preview").json()
    assert prev["rows"][0]["status"] == "new" and prev["rows"][0]["new_course"] is True
    assert prev["summary"]["courses_new"] == 1
    assert admin.get("/api/courses").json() == [] or all(
        c["code"] != "MB 3.9" for c in admin.get("/api/courses").json()
    )
    done = post_plan(admin, s, rows)
    assert done.status_code == 200, done.text
    made = next(c for c in admin.get("/api/courses").json() if c["code"] == "MB 3.9")
    assert made["type"] == "core" and made["default_lecture_periods"] == 2
    assert made["programme_hints"] == [{"programme_id": s["prog"], "semester": 3}]
    comps = components(admin, s["term"], "MB 3.9")
    assert len(comps["lecture"]) == 1 and [b["name"] for b in comps["practical"]] == [
        "Group A",
        "Group B",
    ]
    # the same name again is refused: choose it from the list
    again = post_plan(admin, s, rows, "preview").json()
    assert again["rows"][0]["status"] == "error" and "course" in again["rows"][0]["errors"]
    # one Undo takes back the course and the offering
    assert admin.post(f"/api/imports/{done.json()['import_id']}/undo").status_code == 200
    assert all(c["code"] != "MB 3.9" for c in admin.get("/api/courses").json())
    assert admin.get(f"/api/terms/{s['term']}/offerings").json() == []


def test_errors_are_reported_per_row_and_a_commit_is_blocked_unless_skipped(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin)
    good = course(admin, s, "MB 3.1", "3-0-1")
    empty = admin.post("/api/courses", json={"code": "MB 0.0", "name": "No periods"}).json()["id"]
    rows = [
        {"course_id": good, "who": "All"},
        {"course_id": empty, "who": "All"},  # a course with no periods
        {"course_id": good + 99},  # a course that is not there
        {"course_id": good, "who": "Elective Z9"},  # no such elective
        {"new_course": {"name": "Demo Bad Type", "type": "wizard"}},
        {"course_id": good, "who": "All", "class_ids": [999]},
        {"course_id": good, "who": "Track 1"},  # this class has no tracks
        {"course_id": good, "block_pattern": "9+9"},
    ]
    body = post_plan(admin, s, rows, "preview").json()
    st = [r["status"] for r in body["rows"]]
    assert st[0] == "new" and set(st[1:]) == {"error"}
    assert "lecture_periods" in body["rows"][1]["errors"]
    assert "course" in body["rows"][2]["errors"]
    assert "who" in body["rows"][3]["errors"] or body["rows"][3]["warnings"]
    assert "type" in body["rows"][4]["errors"]
    assert "classes" in body["rows"][5]["errors"]
    assert "who" in body["rows"][6]["errors"] or body["rows"][6]["warnings"]
    assert "block_pattern" in body["rows"][7]["errors"]
    blocked = post_plan(admin, s, rows)
    assert blocked.status_code == 400 and blocked.json()["code"] == "import_blocked"
    assert admin.get(f"/api/terms/{s['term']}/offerings").json() == []
    ok = post_plan(admin, s, rows, skip_errors=True)
    assert ok.status_code == 200, ok.text
    assert ok.json()["summary"]["new"] == 1 and ok.json()["summary"]["error"] == 7
    assert len(admin.get(f"/api/terms/{s['term']}/offerings").json()) == 1
    nothing = post_plan(admin, s, rows[1:3], skip_errors=True)
    assert nothing.status_code == 400


def test_a_row_for_a_hand_made_offering_is_shown_and_never_changed(admin: TestClient) -> None:
    s = term_with_mba(admin)
    c1 = course(
        admin, s, "MB 3.1", "3-0-0", programme_hints=[{"programme_id": s["prog"], "semester": 3}]
    )
    r = admin.post(
        f"/api/terms/{s['term']}/offerings",
        json={
            "course_id": c1,
            "audience": {"any": [{"cohort": s["cohort"]}]},
            "components": [
                {
                    "kind": "lecture",
                    "batches": [{"name": "Hand made", "periods_per_week": 4}],
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    plan = get_plan(admin, s)
    row = rows_by_name(plan)["MB 3.1"]
    assert row["state"] == "manual" and row["manual_reason"] and row["offering_id"]
    assert row["lecture_periods"] == 4
    # it is not suggested a second time, and a row that names it is refused
    assert [x["state"] for x in plan["rows"]] == ["manual"]
    # a new row for the same course and class is refused, and so is an edit of the hand-made one
    res = post_plan(admin, s, [{"course_id": c1, "lecture_periods": 2}], "preview").json()
    assert res["rows"][0]["status"] == "error" and "course" in res["rows"][0]["errors"]
    edit = {"offering_id": row["offering_id"], "fingerprint": "", "lecture_periods": 2}
    res = post_plan(admin, s, [edit], "preview").json()
    assert res["rows"][0]["status"] == "error" and "_" in res["rows"][0]["errors"]
    full = admin.get(f"/api/offerings/{row['offering_id']}").json()
    lecture = next(cm for cm in full["components"] if cm["kind"] == "lecture")["batches"]
    assert [(b["name"], b["periods_per_week"]) for b in lecture] == [("Hand made", 4)]


def test_an_existing_row_can_be_edited_and_keeps_its_offering(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 40))
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    first = post_plan(
        admin, s, [{"course_id": c1, "who": "Sections A+B", "lecture_groups": ["A", "B"]}]
    )
    assert first.status_code == 200, first.text
    row = rows_by_name(get_plan(admin, s))["MB 3.1"]
    assert row["state"] == "existing" and row["lecture_groups"] == ["A", "B"]
    off = row["offering_id"]
    again = post_plan(
        admin,
        s,
        [
            {
                "offering_id": off,
                "fingerprint": row["fingerprint"],
                "course_id": c1,
                "who": "Sections A+B",
                "lecture_periods": 2,
                "tutorial_periods": 1,
            }
        ],
    )
    assert again.status_code == 200 and again.json()["rows"][0]["status"] == "update"
    assert again.json()["rows"][0]["offering_id"] == off
    row = rows_by_name(get_plan(admin, s))["MB 3.1"]
    assert (
        row["offering_id"] == off and row["lecture_periods"] == 2 and row["tutorial_periods"] == 1
    )


# ------------------------------------------------------------------------ the class set
def test_the_class_set_follows_attends_lectures_with_and_tracks_show_only_there(
    admin: TestClient,
) -> None:
    from tests.test_mcom_term import mcom_class

    s = mcom_class(admin)
    cohort = s["cohort"]
    prog = admin.post("/api/programmes", json={"name": "Demo MCom 1Y", "code": "DM1"}).json()
    one = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": prog["id"], "semester": 1, "strength": 10},
    ).json()
    r = admin.patch(
        f"/api/cohorts/{one['id']}", json={"rev": one["rev"], "lectures_with": cohort["id"]}
    )
    assert r.status_code == 200, r.text
    mine = {"term": s["term"], "cohort": cohort["id"]}
    plan = get_plan(admin, mine, cohort["id"])
    assert [c["name"] for c in plan["classes"]] == ["DMC Sem III", "DM1 Sem I"]
    assert plan["classes"][0]["is_primary"] and not plan["classes"][1]["is_primary"]
    assert plan["classes_text"] == "DMC Sem III; DM1 Sem I"
    assert get_plan(admin, mine, one["id"])["classes_text"] == plan["classes_text"]
    values = [w["value"] for w in plan["who_choices"]]
    assert "Track 1" in values and "Track 3" in values and "Elective F3" in values
    assert "Section S3" in values and "Sections A+B" in values
    assert plan["uses_tracks"]
    # elective options of the primary class are suggested as Elective rows
    assert {"Elective F3", "Elective SB2"} <= {r["who"] for r in plan["rows"]}


# ------------------------------------------------------------------------ 3. tutorials, practicals
def booked(c: TestClient, term: int) -> list[Any]:
    from saarini.db.models import Session as SessionRow

    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        return list(ses.scalars(select(SessionRow).where(SessionRow.term_id == term)))


def test_a_plain_class_gets_group_a_and_group_b_for_a_practical_in_any_semester(
    admin: TestClient,
) -> None:
    for semester in (3, 4):  # an odd and an even semester
        s = term_with_mba(admin, semester=semester, code=f"DM{semester}")
        c1 = course(admin, s, f"MB {semester}.1", "3-0-1")
        done = post_plan(admin, s, [{"course_id": c1, "who": "All"}])
        assert done.status_code == 200, done.text
        comps = components(admin, s["term"], f"MB {semester}.1")
        assert [b["name"] for b in comps["practical"]] == ["Group A", "Group B"]
        assert sum(r.duration_periods for r in booked(admin, s["term"])) == 5  # 3 + 1 + 1
        assert get_plan(admin, s)["rows"][0]["group_problems"] == []


def test_a_practical_row_gives_the_same_groups_as_the_old_screen_and_the_excel_tab(
    admin: TestClient,
) -> None:
    """One code path: the same row typed into the Course plan tab builds the same groups."""
    from tests.test_mcom_import import PLAN_HEAD, put_rows

    s = term_with_mba(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-1")
    c2 = course(admin, s, "MB 3.2", "3-0-1")
    assert post_plan(admin, s, [{"course_id": c1, "who": "All"}]).status_code == 200
    row = ["DMB Sem III", "MB 3.2", "All", "", "", "", "", "", ""]
    assert put_rows(admin, "course_plan", s["term"], PLAN_HEAD, [row]).status_code == 200
    one, two = (components(admin, s["term"], c)["practical"] for c in ("MB 3.1", "MB 3.2"))

    def shape(bs: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [(b["name"], b["periods_per_week"], b["chain_group"]) for b in bs]

    assert shape(one) == shape(two) and c2


def test_lecture_tutorial_and_practical_together_on_an_mcom_class_with_codes(
    admin: TestClient,
) -> None:
    from tests.test_mcom_term import two_classes

    s = two_classes(admin, with_offering=False)
    add_halls(admin, (200, 120, 60, 60))
    rows = [
        {
            "course_id": s["courses"]["F3"],
            "who": "Elective F3",
            "lecture_periods": 2,
            "tutorial_periods": 1,
            "practical_periods": 2,
        }
    ]
    mine = {"term": s["term"], "cohort": s["cohorts"]["two"]}
    done = post_plan(admin, mine, rows)
    assert done.status_code == 200, done.text
    comps = components(admin, s["term"], "DC F3")
    assert comps["tutorial"] and all(b["is_auto"] for b in comps["tutorial"])
    assert comps["practical"] and all(b["periods_per_week"] == 2 for b in comps["practical"])
    assert get_plan(admin, mine)["rows"][0]["group_problems"] == []
    version = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "V"}).json()["id"]
    job = generate(admin, version)
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    assert clashes_of(admin, job["version_id"]) == []
    model, _index, placed = world(admin, s["term"], job["version_id"])
    assert len(placed) == len(model.sessions)
    no_overlap_per_unit(model, placed)


# ------------------------------------------------------------------------ 4. the workbook
def sheet(data: bytes, name: str) -> list[list[Any]]:
    wb = load_workbook(io.BytesIO(data))
    return [
        [c.value for c in row] for row in wb[name].iter_rows(min_row=2) if any(c.value for c in row)
    ]


def start_text(data: bytes) -> str:
    wb = load_workbook(io.BytesIO(data))
    return "\n".join(str(c.value) for row in wb["Start here"].iter_rows() for c in row if c.value)


def mixed_term(c: TestClient) -> dict[str, Any]:
    """An M.Com class set (2-year and 1-year, with codes) and two MBA-like classes."""
    from tests.test_mcom_term import two_classes

    s = two_classes(c, with_offering=False)
    out = {"term": s["term"], "mcom": s, "mba": {}}
    one = c.get(
        f"/api/cohorts/{s['cohorts']['one']}"
    ).json()  # the 1-year class sits with the 2-year
    two_id = s["cohorts"]["two"]
    for cid in s["courses"].values():  # the M.Com courses need periods, as every course does
        row = course_row(c, cid)
        r = c.patch(
            f"/api/courses/{cid}",
            json={"rev": row["rev"], "default_lecture_periods": 3, "default_tutorial_periods": 1},
        )
        assert r.status_code == 200, r.text
    r = c.patch(f"/api/cohorts/{one['id']}", json={"rev": one["rev"], "lectures_with": two_id})
    assert r.status_code == 200, r.text
    for sem, sections, code in ((1, (50,), "DMB"), (3, (60, 40), "DMB")):
        prog = (
            next((p for p in c.get("/api/programmes").json() if p["code"] == code), None)
            or c.post("/api/programmes", json={"name": "Demo MBA", "code": code}).json()
        )
        body: dict[str, Any] = {"programme_id": prog["id"], "semester": sem}
        if len(sections) == 1:
            body["strength"] = sections[0]
        else:
            body["sections"] = [{"name": "AB"[i], "strength": n} for i, n in enumerate(sections)]
        cohort = c.post(f"/api/terms/{s['term']}/cohorts", json=body)
        assert cohort.status_code == 201, cohort.text
        hint = [{"programme_id": prog["id"], "semester": sem}]
        for n, ltp in enumerate(("3-0-1", "2-1-2", "3-0-0"), start=1):
            course(c, {}, f"MB {sem}.{n}", ltp, type="core", programme_hints=hint)
        out["mba"][sem] = cohort.json()["id"]
    return out


def plan_sheet(c: TestClient, term: int) -> list[list[Any]]:
    data = c.get(f"/api/imports/setup-template/{term}").content
    return sheet(data, "Course plan")


def test_the_workbook_drafts_every_class_without_rows_even_when_others_have_rows(
    admin: TestClient,
) -> None:
    m = mixed_term(admin)
    first = plan_sheet(admin, m["term"])
    classes = {r[0] for r in first}
    assert {"DM2 Sem III; DM1 Sem I", "DMB Sem I", "DMB Sem III"} <= classes
    # give one class real rows on screen: the others are still drafted
    one = m["mba"][1]
    rows = [
        {"course_id": c["id"], "who": "All"}
        for c in admin.get("/api/courses").json()
        if c["code"] == "MB 1.1"
    ]
    assert post_plan(admin, {"term": m["term"], "cohort": one}, rows).status_code == 200
    second = plan_sheet(admin, m["term"])
    by_class: dict[str, list[list[Any]]] = {}
    for r in second:
        by_class.setdefault(r[0], []).append(r)
    assert [r[1] for r in by_class["DMB Sem I"]] == ["MB 1.1"]  # its rows, no draft beside them
    assert "DMB Sem III" in by_class and "DM2 Sem III; DM1 Sem I" in by_class
    assert str(by_class["DMB Sem I"][0][4]) == "3"  # a real row has real numbers


def test_workbook_round_trip_keeps_the_course_plan_rows(admin: TestClient) -> None:
    m = mixed_term(admin)
    term = m["term"]
    drafted = plan_sheet(admin, term)
    assert len(drafted) >= 9
    for _ in range(2):  # upload what was downloaded, download again
        data = admin.get(f"/api/imports/setup-template/{term}").content
        r = admin.post(
            f"/api/imports/workbook/{term}/commit",
            files={"file": ("setup.xlsx", data, "application/octet-stream")},
        )
        assert r.status_code == 200, (
            r.text,
            admin.post(
                f"/api/imports/workbook/{term}/preview",
                files={"file": ("setup.xlsx", data, "application/octet-stream")},
            ).json(),
        )
        assert all(not x["errors"] for x in r.json()["sheets"]), r.json()
    after_one = plan_sheet(admin, term)  # (the second download is the first one after a plan)
    data = admin.get(f"/api/imports/setup-template/{term}").content
    admin.post(
        f"/api/imports/workbook/{term}/commit",
        files={"file": ("setup.xlsx", data, "application/octet-stream")},
    )
    after_two = plan_sheet(admin, term)
    assert after_one == after_two
    # every drafted row came back as a real row (same classes, course and who)
    assert {tuple(r[:3]) for r in drafted} <= {tuple(r[:3]) for r in after_one}
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert len(list(ses.scalars(select(Offering)))) == len(after_one)


def test_the_start_here_sheet_and_examples_read_for_any_programme(admin: TestClient) -> None:
    m = mixed_term(admin)
    data = admin.get(f"/api/imports/setup-template/{m['term']}").content
    text = start_text(data)
    assert "Group A and Group B" in text and "L-T-P" in text and "for any programme" in text
    assert "—" not in text and "Press Generate" in text
    wb = load_workbook(io.BytesIO(data))
    examples = [[c.value for c in row] for row in wb["Examples"].iter_rows()]
    flat = " ".join(str(v) for row in examples for v in row if v)
    assert "MB 1.3" in flat and "MB 3.4" in flat and "DC 3.1" in flat


def test_the_screen_and_the_excel_tab_build_the_same_offering(admin: TestClient) -> None:
    """A row saved on screen and then downloaded as an Excel row is the same row."""
    s = term_with_mba(admin, sections=(60, 40))
    c1 = course(admin, s, "MB 3.1", "3-0-1")
    rows = [
        {
            "course_id": c1,
            "who": "Sections A+B",
            "lecture_groups": ["A", "B"],
            "tutorial_periods": 0,
        }
    ]
    assert post_plan(admin, s, rows).status_code == 200
    got = plan_sheet(admin, s["term"])
    assert [str(x) for x in got[0][:4]] == ["DMB Sem III", "MB 3.1", "Sections A+B", "A; B"]
    assert [str(x or "") for x in got[0][4:9]] == ["3", "", "0", "1", "2"]


def test_auto_defaults_match_the_frontend_copy() -> None:
    """The screen's presets copy the server's automatic-group defaults. This fails if they drift."""
    ts = (HERE.parent.parent / "frontend/src/features/offerings/presets.ts").read_text()
    body = ts[ts.index("export function autoDefaults") : ts.index("export function blankBatch")]

    def literal(text: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in re.findall(r"^\s*(\w+):\s*([^,/\n]+?),?\s*(?://.*)?$", text, flags=re.M):
            out[k] = {"null": None, "true": True, "false": False}.get(
                v, v.strip("'\"") if not v.isdigit() else int(v)
            )
        return out

    base_text = body[body.index("const base") : body.index("if (kind ===")]
    base = literal(base_text)
    base.pop("teacher_pool", None)
    want = tutorial_sync.default_auto_group("tutorial")
    want.pop("teacher_pool")
    base["periods"] = want["periods"]  # the preset takes the periods as an argument
    assert base == want
    practical = literal(body[body.index("return {") :])
    expect = {
        k: v
        for k, v in tutorial_sync.default_auto_group("practical").items()
        if base.get(k) != v and k != "teacher_pool"
    }
    assert {k: practical[k] for k in expect if k in practical} == {
        k: v for k, v in expect.items() if k in practical
    }
    assert set(expect) - {"periods"} <= set(practical), (expect, practical)


def test_an_archived_term_can_be_read_but_not_changed(admin: TestClient) -> None:
    s = term_with_mba(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    term = admin.get(f"/api/terms/{s['term']}").json()
    arch = admin.post(
        f"/api/terms/{s['term']}/status", json={"rev": term["rev"], "status": "archived"}
    )
    assert arch.status_code == 200, arch.text
    assert get_plan(admin, s)["classes"]
    r = post_plan(admin, s, [{"course_id": c1}])
    assert r.status_code == 409, r.text


# ------------------------------------------------------------------------ plain tutorials
def tut_sizes(c: TestClient, term: int, code: str) -> list[tuple[str, int]]:
    return [(b["name"], b["headcount"]) for b in components(c, term, code)["tutorial"]]


def tut_sections(c: TestClient, term: int, code: str) -> list[set[str]]:
    """The sections each tutorial group draws from (no group may mix sections)."""
    from saarini.db.models import Batch as B
    from saarini.db.models import Component, Offering

    out = []
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        for b in ses.scalars(
            select(B).join(Component).join(Offering).where(Offering.term_id == term)
        ):
            if b.name.startswith("Group") or "Tut" not in b.name:
                continue
            out.append({sec for t in b.audience["any"] for sec in t["sections"]})
    return out


def test_a_plain_class_gets_tutorial_groups_within_the_limit(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-2")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    sizes = tut_sizes(admin, s["term"], "MB 3.1")
    assert [n for _b, n in sizes] == [24, 23, 23]  # fewest groups, as even as possible
    assert max(n for _b, n in sizes) <= 30 and sum(n for _b, n in sizes) == 70
    row = get_plan(admin, s)["rows"][0]
    assert row["group_problems"] == []
    assert row["resolved"]["student_periods"] == 5  # what one student attends is unchanged
    assert [b["name"] for b in components(admin, s["term"], "MB 3.1")["practical"]] == [
        "Group A",
        "Group B",
    ]
    # nothing about the cut shows on the Classes screen
    detail = admin.get(f"/api/cohorts/{s['cohort']}").json()
    assert [g for g in detail["group_sets"] if not g.get("is_hidden")] == []
    checks = admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]
    assert not [c for c in checks if c["key"].startswith("auto-group")]
    state = admin.get(f"/api/terms/{s['term']}/tutorial-groups").json()["components"]
    tut = next(c for c in state if c["kind"] == "tutorial")
    assert tut["problems"] == [] and tut["missing"] == [] and tut["doubled"] == []
    assert sorted(g["size"] for g in tut["groups"]) == [23, 23, 24]


def test_plain_tutorial_groups_stay_inside_their_section(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 50))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1, "who": "Sections A+B"}]).status_code == 200
    sizes = dict(tut_sizes(admin, s["term"], "MB 3.1"))
    assert sorted(sizes.values()) == [25, 25, 30, 30]
    assert all(len(x) == 1 for x in tut_sections(admin, s["term"], "MB 3.1"))
    assert sum(sizes.values()) == 110  # every student is in exactly one group


def test_a_section_within_the_limit_is_one_group_and_makes_no_hidden_set(
    admin: TestClient,
) -> None:
    from saarini.db.models import GroupSet

    s = term_with_mba(admin, sections=(25,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    assert tut_sizes(admin, s["term"], "MB 3.1") == [("Tut 1", 25)]
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert [g.name for g in ses.scalars(select(GroupSet))] == []
    # a class with no tutorials at all gets no hidden tutorial set either
    c2 = course(admin, s, "MB 3.2", "3-0-0")
    assert post_plan(admin, s, [{"course_id": c2}]).status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert [g.name for g in ses.scalars(select(GroupSet))] == []


def test_every_course_of_the_class_shares_the_same_parts_and_a_sync_changes_nothing(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    c2 = course(admin, s, "MB 3.2", "3-1-0")
    assert post_plan(admin, s, [{"course_id": c1}, {"course_id": c2}]).status_code == 200
    one, two = (components(admin, s["term"], c)["tutorial"] for c in ("MB 3.1", "MB 3.2"))
    assert [b["audience"] for b in one] == [b["audience"] for b in two]  # Tut 1 = same students
    ids = [b["id"] for b in one + two]
    for rebuild in (False, True):
        r = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": rebuild})
        assert r.status_code == 200, r.text
        assert r.json()["created"] == 0 and r.json()["removed"] == 0 and r.json()["problems"] == []
    again = [
        b["id"] for c in ("MB 3.1", "MB 3.2") for b in components(admin, s["term"], c)["tutorial"]
    ]
    assert again == ids
    from saarini.db.models import GroupSet

    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        assert [g.name for g in ses.scalars(select(GroupSet))] == ["Tutorial parts 3"]


def test_a_components_own_limit_and_teacher_list_are_followed(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    done = post_plan(admin, s, [{"course_id": c1}])
    assert done.status_code == 200, done.text
    off = next(o for o in admin.get(f"/api/terms/{s['term']}/offerings").json())
    full = admin.get(f"/api/offerings/{off['id']}").json()
    comps = []
    for cm in full["components"]:
        cm = {**cm, "batches": [] if cm["kind"] == "tutorial" else cm["batches"]}
        if cm["kind"] == "tutorial":
            cm["auto_group"] = {
                **cm["auto_group"],
                "max_size": 20,
                "teacher_pool": {"all": s["teachers"][1:3]},
            }
        comps.append(cm)
    lecture = next(cm for cm in comps if cm["kind"] == "lecture")
    for b in lecture["batches"]:
        b["teacher_ids"] = [s["teachers"][1]]  # the lecture teacher must not take the tutorials
    r = admin.put(f"/api/offerings/{off['id']}", json={**full, "components": comps})
    assert r.status_code == 200, r.text
    got = components(admin, s["term"], "MB 3.1")["tutorial"]
    assert [b["headcount"] for b in got] == [18, 18, 17, 17]  # four groups, none above 20
    teachers = {t for b in got for t in b["teacher_ids"]}
    assert teachers == {s["teachers"][2]}  # the pool, minus the lecture teacher


def small_plain_term(c: TestClient, sections: tuple[int, ...]) -> dict[str, Any]:
    s = term_with_mba(c, sections=sections)
    add_halls(c, (200, 120, 60, 60, 40))
    for n, ltp in enumerate(("2-1-2", "3-1-0"), start=1):
        cid = course(c, s, f"MB 3.{n}", ltp)
        assert post_plan(c, s, [{"course_id": cid}]).status_code == 200
    return s


def check_generate_plain(admin: TestClient, sections: tuple[int, ...]) -> None:
    s = small_plain_term(admin, sections)
    version = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "V"}).json()["id"]
    job = generate(admin, version)
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0, job
    assert clashes_of(admin, job["version_id"]) == []
    model, _index, placed = world(admin, s["term"], job["version_id"])
    assert len(placed) == len(model.sessions)
    no_overlap_per_unit(model, placed)
    tut = [x for x in model.sessions.values() if x.kind == "tutorial"]
    assert tut and all(x.headcount <= 30 for x in tut)
    for code in ("MB 3.1", "MB 3.2"):  # every student sits in exactly one tutorial group
        assert sum(n for _b, n in tut_sizes(admin, s["term"], code)) == sum(sections)
    # the other tools leave a plain class's groups alone
    r = admin.post(f"/api/versions/{job['version_id']}/tutorial-groups/regroup")
    assert r.status_code == 200 and r.json()["groups_changed"] == 0, r.text
    r = admin.post(f"/api/versions/{job['version_id']}/tutorial-groups/split-unplaced")
    assert r.status_code == 200, r.text


def test_generate_places_plain_tutorials_of_one_section_without_a_clash(
    admin: TestClient,
) -> None:
    check_generate_plain(admin, (70,))


def test_generate_places_plain_tutorials_of_two_sections_without_a_clash(
    admin: TestClient,
) -> None:
    check_generate_plain(admin, (45, 35))


def test_a_cloned_term_keeps_its_plain_tutorial_groups(admin: TestClient) -> None:
    s = small_plain_term(admin, (70,))
    r = admin.post(
        f"/api/terms/{s['term']}/clone",
        json={
            "term": {
                **TERM,
                "name": "Next",
                "parity": "even",
                "start_month": 1,
                "start_year": 2027,
                "end_month": 6,
                "end_year": 2027,
            },
            "include": {"timetable": False},
        },
    )
    assert r.status_code == 201, r.text
    new = r.json()["term"]["id"]
    out = admin.post(f"/api/terms/{new}/tutorial-groups/sync", json={"rebuild": False})
    assert out.status_code == 200, out.text
    assert out.json()["problems"] == [] and out.json()["created"] == 0
    assert [n for _b, n in tut_sizes(admin, new, "MB 3.1")] == [24, 23, 23]


def test_the_course_plan_and_workbook_round_trip_with_plain_tutorials(admin: TestClient) -> None:
    s = small_plain_term(admin, (70,))
    rows = plan_sheet(admin, s["term"])
    assert [tuple(str(x) for x in r[:3]) for r in rows] == [
        ("DMB Sem III", "MB 3.1", "All"),
        ("DMB Sem III", "MB 3.2", "All"),
    ]
    data = admin.get(f"/api/imports/setup-template/{s['term']}").content
    r = admin.post(
        f"/api/imports/workbook/{s['term']}/commit",
        files={"file": ("setup.xlsx", data, "application/octet-stream")},
    )
    assert r.status_code == 200, r.text
    assert plan_sheet(admin, s["term"]) == rows
    assert [n for _b, n in tut_sizes(admin, s["term"], "MB 3.1")] == [24, 23, 23]


def test_codes_tracks_and_electives_keep_the_code_based_path(admin: TestClient) -> None:
    """A class with student codes is not plain: its tutorials still need codes."""
    from tests.test_mcom_term import two_classes

    s = two_classes(admin)
    groups = tutorial_batches_of(admin, s["offering"]["id"])
    assert groups and all("combinations" in str(b["audience"]) for b in groups)


def tutorial_batches_of(c: TestClient, offering_id: int) -> list[dict[str, Any]]:
    full = c.get(f"/api/offerings/{offering_id}").json()
    return next(cm for cm in full["components"] if cm["kind"] == "tutorial")["batches"]
