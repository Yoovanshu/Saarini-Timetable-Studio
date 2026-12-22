"""Bulk upload for M.Com terms: the pre-filled setup workbook, the Course plan and Teacher
allocation tabs, Google Forms style student choices, the friendlier existing tabs, alias sheet
names, undo and round trips. Every name here is made up."""

from __future__ import annotations

import io
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from saarini.db.models import Batch, BatchTeacher, Cohort, Component, Group, Offering
from tests.test_mcom_term import add_halls, tutorial_batches, two_classes

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def put_rows(
    c: TestClient, entity: str, term: int, headers: list[str], rows: list[list[str]], **kw: Any
) -> Any:
    body = {"headers": headers, "rows": rows, "term_id": term, "mode": "upsert", **kw}
    return c.post(f"/api/imports/{entity}/commit", json=body)


def preview_rows(
    c: TestClient, entity: str, term: int, headers: list[str], rows: list[list[str]], **kw: Any
) -> Any:
    body = {"headers": headers, "rows": rows, "term_id": term, "mode": "upsert", **kw}
    return c.post(f"/api/imports/{entity}/preview", json=body)


def workbook(sheets: dict[str, list[list[Any]]]) -> bytes:
    wb = Workbook()
    first = wb.active
    assert first is not None
    wb.remove(first)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def upload(c: TestClient, term: int, data: bytes, commit: bool = True) -> Any:
    kind = "commit" if commit else "preview"
    return c.post(
        f"/api/imports/workbook/{term}/{kind}", files={"file": ("setup.xlsx", data, XLSX)}
    )


def counts(c: TestClient) -> dict[str, int]:
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        return {
            "cohorts": len(list(ses.scalars(select(Cohort)))),
            "offerings": len(list(ses.scalars(select(Offering)))),
            "components": len(list(ses.scalars(select(Component)))),
            "batches": len(list(ses.scalars(select(Batch)))),
            "groups": len(list(ses.scalars(select(Group)))),
        }


PLAN_HEAD = [
    "Classes",
    "Course",
    "Who",
    "Lecture groups",
    "Lecture periods",
    "Block pattern",
    "Tutorial periods",
    "Practical periods",
    "Practical groups",
]


def test_setup_template_has_every_tab_hidden_lists_and_dropdowns(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    r = admin.get(f"/api/imports/setup-template/{s['term']}")
    assert r.status_code == 200 and "saarini-term-setup-" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    names = wb.sheetnames
    for tab in (
        "Start here",
        "Programmes",
        "Halls",
        "Teachers",
        "Courses",
        "Classes",
        "Elective options",
        "Student choices",
        "Combinations",
        "Course plan",
        "Teacher allocation",
        "Teacher availability",
        "Hall availability",
        "Examples",
        "Lists",
    ):
        assert tab in names, tab
    assert wb["Lists"].sheet_state == "hidden"
    start = "\n".join(str(c.value) for row in wb["Start here"].iter_rows() for c in row if c.value)
    assert "Press Generate" in start and "Use one of these" in start
    formulas = {dv.formula1 for dv in wb["Course plan"].data_validations.dataValidation}
    assert "=Lists!$A$2:$A$500" in formulas  # courses, by range
    assert all(not dv.showErrorMessage for dv in wb["Course plan"].data_validations.dataValidation)
    # the current state is in it: classes and their sections
    classes = [[c.value for c in row] for row in wb["Classes"].iter_rows(min_row=2)]
    assert {str(row[0]) for row in classes if row[0]} == {"DM2", "DM1"}
    lists = [str(c.value) for c in wb["Lists"]["B"] if c.value]
    assert "DM2 Sem III" in lists


def test_uploading_the_downloaded_template_changes_nothing(admin: TestClient) -> None:
    s = two_classes(admin)
    before = counts(admin)
    data = admin.get(f"/api/imports/setup-template/{s['term']}").content
    prev = upload(admin, s["term"], data, commit=False)
    assert prev.status_code == 200, prev.text
    assert all(not x["errors"] for x in prev.json()["sheets"]), prev.json()
    done = upload(admin, s["term"], data, commit=True)
    assert done.status_code == 200, done.text
    assert counts(admin) == before


def test_course_plan_shares_classes_and_intersects_lecture_groups_by_class(
    admin: TestClient,
) -> None:
    s = two_classes(admin, with_offering=False)
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]
    rows = [["DM2 Sem III; DM1 Sem I", "DC F3", "Elective F3", "A; B+S3", "3", "", "1", "", ""]]
    r = put_rows(admin, "course_plan", s["term"], PLAN_HEAD, rows)
    assert r.status_code == 200, r.text
    offs = admin.get(f"/api/terms/{s['term']}/offerings").json()
    assert len(offs) == 1
    off = offs[0]
    assert [t["cohort"] for t in off["audience"]["any"]] == [two, one]
    lecture = next(c for c in off["components"] if c["kind"] == "lecture")["batches"]
    assert [b["name"] for b in lecture] == ["Section A", "Group 2"]
    for b, letters in zip(lecture, (["A"], ["B", "S3"]), strict=True):
        per_class = {t["cohort"]: t["sections"] for t in b["audience"]["any"]}
        assert per_class == {two: letters, one: letters}  # the same letters in both classes
    tut = next(c for c in off["components"] if c["kind"] == "tutorial")
    assert tut["auto_group"]["periods"] == 1 and tut["batches"]  # groups were built at once
    # a lecture group that matches no section is a row error naming it
    bad = preview_rows(
        admin,
        "course_plan",
        s["term"],
        PLAN_HEAD,
        [["DM2 Sem III", "DC F4", "Elective F4", "Z", "3", "", "", "", ""]],
    ).json()
    assert bad["rows"][0]["status"] == "error" and "lecture_groups" in bad["rows"][0]["errors"]
    unknown = preview_rows(
        admin,
        "course_plan",
        s["term"],
        PLAN_HEAD,
        [["Nowhere Sem I", "DC F4", "", "", "", "", "", "", ""]],
    ).json()
    assert "This term has" in unknown["rows"][0]["errors"]["classes"]


def test_course_plan_track_and_update_keeps_ids_and_undo_removes_it(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    two = s["cohorts"]["two"]
    detail = admin.get(f"/api/cohorts/{two}").json()
    rules = {
        "credits": 22,
        "tracks": {
            "T1": {"electives": 3, "extra_credits": 0},
            "T2": {"electives": 2, "extra_credits": 6},
        },
    }
    assert (
        admin.patch(
            f"/api/cohorts/{two}", json={"rev": detail["rev"], "track_rules": rules}
        ).status_code
        == 200
    )
    before = counts(admin)
    rows = [["DM2 Sem III", "DC H3", "Track 1", "A; B; S3", "3", "", "1", "", ""]]
    r = put_rows(admin, "course_plan", s["term"], PLAN_HEAD, rows)
    assert r.status_code == 200, r.text
    import_id = r.json()["import_id"]
    off = admin.get(f"/api/terms/{s['term']}/offerings").json()[0]
    assert off["audience"]["any"][0]["tracks"] == ["T1"]
    lecture_ids = [
        b["id"] for b in next(c for c in off["components"] if c["kind"] == "lecture")["batches"]
    ]
    # change the plan: same offering, same lecture batches, groups re-sized
    rows2 = [["DM2 Sem III", "DC H3", "Track 1", "A; B; S3", "3", "", "1", "", ""]]
    put_rows(admin, "course_plan", s["term"], PLAN_HEAD, rows2)
    off2 = admin.get(f"/api/terms/{s['term']}/offerings").json()
    assert len(off2) == 1 and off2[0]["id"] == off["id"]
    assert [
        b["id"] for b in next(c for c in off2[0]["components"] if c["kind"] == "lecture")["batches"]
    ] == lecture_ids
    # now drop a lecture group and the tutorials: the removed rows are put back by Undo
    r3 = put_rows(
        admin,
        "course_plan",
        s["term"],
        PLAN_HEAD,
        [["DM2 Sem III", "DC H3", "Track 1", "", "3", "", "0", "", ""]],
    )
    off3 = admin.get(f"/api/terms/{s['term']}/offerings").json()[0]
    assert [c["kind"] for c in off3["components"]] == ["lecture"]
    assert len(off3["components"][0]["batches"]) == 1
    assert admin.post(f"/api/imports/{r3.json()['import_id']}/undo").status_code == 200
    off4 = admin.get(f"/api/terms/{s['term']}/offerings").json()[0]
    assert {c["kind"] for c in off4["components"]} == {"lecture", "tutorial"}
    assert len(next(c for c in off4["components"] if c["kind"] == "lecture")["batches"]) == 3
    # undoing the very first import removes the offering and what it built
    assert admin.post(f"/api/imports/{import_id}/undo").status_code == 200
    assert admin.get(f"/api/terms/{s['term']}/offerings").json() == []
    assert counts(admin)["offerings"] == before["offerings"]


def test_teacher_allocation_rules(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    t0, t1, t2, t3 = s["teachers"]
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]
    put_rows(
        admin,
        "course_plan",
        s["term"],
        PLAN_HEAD,
        [["DM2 Sem III; DM1 Sem I", "DC F3", "Elective F3", "A; B+S3", "3", "", "1", "", ""]],
    )
    head = ["Course", "Teacher(s)", "Part", "Class", "Group"]
    names = {t["id"]: t["full_name"] for t in admin.get("/api/teachers").json()}

    def lecture_teachers() -> dict[str, list[int]]:
        off = admin.get(f"/api/terms/{s['term']}/offerings").json()[0]
        lec = next(c for c in off["components"] if c["kind"] == "lecture")["batches"]
        return {b["name"]: b["teacher_ids"] for b in lec}

    def run(rows: list[list[str]]) -> Any:
        r = put_rows(admin, "teacher_allocation", s["term"], head, rows)
        assert r.status_code == 200, r.text
        return r

    # one teacher goes on every lecture group
    run([["DC F3", names[t0], "Lecture", "", ""]])
    assert lecture_teachers() == {"Section A": [t0], "Group 2": [t0]}
    # as many teachers as groups: in order
    run([["DC F3", f"{names[t1]}; {names[t2]}", "Lecture", "", ""]])
    assert lecture_teachers() == {"Section A": [t1], "Group 2": [t2]}
    # a Group names one batch only
    run([["DC F3", names[t3], "Lecture", "", "Section A"]])
    assert lecture_teachers() == {"Section A": [t3], "Group 2": [t2]}
    # more teachers than groups: all co-teach, with a warning
    prev = preview_rows(
        admin,
        "teacher_allocation",
        s["term"],
        head,
        [["DC F3", f"{names[t0]}; {names[t1]}; {names[t2]}", "Lecture", "", ""]],
    ).json()
    assert prev["rows"][0]["status"] == "update"
    run([["DC F3", f"{names[t0]}; {names[t1]}; {names[t2]}", "Lecture", "", ""]])
    assert lecture_teachers() == {"Section A": [t0, t1, t2], "Group 2": [t0, t1, t2]}
    # blank (or TBA) clears
    run([["DC F3", "TBA", "Lecture", "", ""]])
    assert lecture_teachers() == {"Section A": [], "Group 2": []}
    # tutorial lists per class
    run(
        [
            ["DC F3", f"{names[t2]}", "Tutorial", "DM2 Sem III", ""],
            ["DC F3", f"{names[t3]}", "Tutorial", "DM1 Sem I", ""],
        ]
    )
    off = admin.get(f"/api/terms/{s['term']}/offerings").json()[0]
    pool = next(c for c in off["components"] if c["kind"] == "tutorial")["auto_group"][
        "teacher_pool"
    ]
    assert pool == {str(two): [t2], str(one): [t3]}
    for b in tutorial_batches(admin, off["id"]):
        cls = b["audience"]["any"][0]["cohort"]
        assert b["teacher_ids"] == [t2 if cls == two else t3]
    # one tutorial group's teacher by name
    first = tutorial_batches(admin, off["id"])[0]
    run([["DC F3", names[t0], "Tutorial", "", first["name"]]])
    assert tutorial_batches(admin, off["id"])[0]["teacher_ids"] == [t0]
    # an unknown teacher names the closest one and says where to add them
    bad = preview_rows(
        admin,
        "teacher_allocation",
        s["term"],
        head,
        [["DC F3", "Dr Demo 00l", "Lecture", "", ""]],
    ).json()
    err = bad["rows"][0]["errors"]["teachers"]
    assert "Add them in the Teachers tab first" in err and "Did you mean" in err
    # the same sheet again changes nothing
    c1 = counts(admin)
    run([["DC F3", names[t2], "Tutorial", "DM2 Sem III", ""]])
    assert counts(admin) == c1
    assert admin.get(f"/api/terms/{s['term']}/tutorial-groups").status_code == 200
    _ = (add_halls, BatchTeacher)


# ---------------------------------------------------------------- student choices
from tests.test_mcom_term import mcom_class  # noqa: E402

CHOICE_HEAD = ["Programme", "Semester", "Timestamp", "Email Address", "Name", "Section"]


def combos_of(c: TestClient, cohort: int) -> dict[str, dict[str, Any]]:
    detail = c.get(f"/api/cohorts/{cohort}").json()
    gs = next(g for g in detail["group_sets"] if g["kind"] == "combinations")
    return {g["name"]: g for g in gs["groups"]}


def add_option(c: TestClient, cohort: int, key: str, name: str, code: str) -> int:
    course = c.post("/api/courses", json={"code": code, "name": name}).json()["id"]
    detail = c.get(f"/api/cohorts/{cohort}").json()
    options = [
        {"id": o["id"], "key": o["key"], "course_id": o["course_id"], "enrolled": o["enrolled"]}
        for o in detail["options"]
    ]
    options.append({"key": key, "course_id": course})
    assert (
        c.put(f"/api/cohorts/{cohort}/elective-options", json={"options": options}).status_code
        == 200
    )
    return course


def test_google_forms_export_as_it_comes(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    add_option(admin, cid, "BK", "Demo Banking, Markets and Law", "DC BK")
    add_option(admin, cid, "F10", "Demo Course F10", "DC F10")
    head = [*CHOICE_HEAD, "Choice 1", "DSE 2", "Subject 3"]
    rows = [
        # extra columns are ignored; names are never kept
        [
            "DMC",
            "3",
            "2026/07/15 3:42:10 PM GMT+5:30",
            "a1@example.test",
            "Demo Person 001",
            "Section A",
            "F3",
            "Demo Course F4",
            "H3",
        ],
        # a section written loosely; keys, codes and full names all work
        [
            "DMC",
            "3",
            "2026/07/15 4:00:00 PM GMT+5:30",
            "a2@example.test",
            "Demo Person 002",
            "a ",
            "DC F3",
            "DC F4",
            "Demo Course H3",
        ],
        [
            "DMC",
            "3",
            "2026/07/15 4:05:00 PM GMT+5:30",
            "b1@example.test",
            "Demo Person 003",
            "B",
            "F10",
            "F3",
            "F5",
        ],
    ]
    r = put_rows(admin, "student_choices", term, head, rows)
    assert r.status_code == 200, r.text
    got = combos_of(admin, cid)
    assert got["AF3F4H3"]["strength"] == 2 and got["AF3F4H3"]["track"] == "T1"
    assert "BF3F5F10" in got or "BF3F10F5" in got  # natural order: F3 F5 F10
    assert "BF3F5F10" in got and got["BF3F5F10"]["track"] == "T1"
    # no names, e-mails or rolls anywhere in the database afterwards
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        dump = "\n".join(ses.connection().connection.iterdump())  # type: ignore[attr-defined]
    assert "Demo Person" not in dump and "example.test" not in dump


def test_choices_one_cell_with_several_names_and_commas_in_course_names(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    add_option(admin, cid, "BK", "Demo Banking, Markets and Law", "DC BK")
    head = ["Programme", "Semester", "Section", "Electives"]
    rows = [
        ["DMC", "3", "A", "Demo Course F3, Demo Banking, Markets and Law, Demo Course F4"],
        ["DMC", "3", "A", "Demo Course F3; Demo Course F5; DC H3"],
    ]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    got = combos_of(admin, cid)
    assert set(got) == {"AF3F4BK", "AF3F5H3"} or set(got) == {"ABKF3F4", "AF3F5H3"}
    unknown = preview_rows(
        admin, "student_choices", term, head, [["DMC", "3", "A", "Demo Course F3, Demo Nonsense"]]
    ).json()
    assert "Not offered: demo nonsense" in unknown["rows"][0]["errors"]["electives"]


def test_choices_merge_rows_replace_twice_submitters_and_use_a_track(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Roll", "Section", "Elective 1"]
    # one row per student per course, same roll: they merge
    rows = [
        ["DMC", "3", "R1", "A", "F3"],
        ["DMC", "3", "R1", "A", "F4"],
        ["DMC", "3", "R1", "A", "H3"],
        ["DMC", "3", "R2", "A", "F3"],
        ["DMC", "3", "R2", "A", "F5"],
    ]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    assert {k: v["strength"] for k, v in combos_of(admin, cid).items()} == {
        "AF3F4H3": 1,
        "AF3F5": 1,
    }
    # with a Timestamp the latest answer for a roll wins, and a warning says so
    head2 = ["Programme", "Semester", "Timestamp", "Roll", "Section", "Electives"]
    rows2 = [
        ["DMC", "3", "2026/07/15 10:00:00", "R1", "A", "F3, F4, H3"],
        ["DMC", "3", "2026/07/16 10:00:00", "R1", "A", "F3, F5"],
    ]
    prev = preview_rows(admin, "student_choices", term, head2, rows2).json()
    assert prev["rows"][0]["warnings"] == ["Replaced by this student's later answer."]
    assert put_rows(admin, "student_choices", term, head2, rows2).status_code == 200
    got = combos_of(admin, cid)
    assert got["AF3F5"]["strength"] == 1
    # a shorter list sets the codes it no longer has to 0 (they must not inflate the totals)
    assert got["AF3F4H3"]["strength"] == 0


def test_choices_track_inferred_given_and_moved_to_the_research_section(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Section", "Track", "Electives"]
    rows = [
        ["DMC", "3", "A", "", "F3, F4, H3"],  # Track 1 by count
        ["DMC", "3", "A", "", "F3, F5"],  # Track 2 by count
        ["DMC", "3", "B", "Track 3", "F3"],  # research student listed under B: moved to S3
        ["DMC", "3", "S3", "", "F4"],  # S3 is the research section: Track 3
    ]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    got = combos_of(admin, cid)
    assert {k: v["track"] for k, v in got.items()} == {
        "AF3F4H3": "T1",
        "AF3F5": "T2",
        "S3F3": "T3",
        "S3F4": "T3",
    }
    # ranked preferences by mistake: too many electives trip the composition warning
    rows = [["DMC", "3", "A", "", "F3, F4, F5, H3"]]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    checks = {c["key"] for c in admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]}
    assert f"combo-composition:{cid}" in checks


# ---------------------------------------------------------------- friendlier existing tabs
def test_courses_ltp_type_spellings_and_short_names(admin: TestClient) -> None:
    head = ["Code", "Name", "Short name", "Type", "L-T-P", "Credits"]
    rows = [
        ["DC L1", "Demo Course L1", "Demo L1", "DSC", "3-1-0", "4"],
        ["DC L2", "Demo Course L2", "", "DSE", "3-0-1", "4"],
        ["DC L3", "Demo Course L3", "", "SBC", "1-0-1", "2"],
        ["DC L4", "Demo Course L4", "", "GE", "2-1-2", "4"],
    ]
    r = admin.post(
        "/api/imports/courses/commit", json={"headers": head, "rows": rows, "mode": "upsert"}
    )
    assert r.status_code == 200, r.text
    courses = {c["code"]: c for c in admin.get("/api/courses").json()}
    assert (
        courses["DC L1"]["default_lecture_periods"],
        courses["DC L1"]["default_tutorial_periods"],
        courses["DC L1"]["default_practical_periods"],
    ) == (3, 1, 0)
    assert (
        courses["DC L2"]["default_practical_periods"] == 1
        and courses["DC L2"]["default_tutorial_periods"] == 0
    )
    assert [courses[c]["type"] for c in ("DC L1", "DC L2", "DC L3", "DC L4")] == [
        "core",
        "elective",
        "skill",
        "open_elective",
    ]
    assert courses["DC L4"]["default_practical_periods"] == 2
    bad = admin.post(
        "/api/imports/courses/preview",
        json={"headers": head, "rows": [["DC L5", "Demo Course L5", "", "DSC", "3-1", ""]]},
    ).json()
    assert "lecture-tutorial-practical" in bad["rows"][0]["errors"]["ltp"]
    # a course can be found by its short name, with a hint when it is misspelt
    s = mcom_class(admin)
    detail = admin.get(f"/api/cohorts/{s['cohort']['id']}").json()
    assert detail["options"]
    near = preview_rows(
        admin,
        "elective_options",
        s["term"],
        ["Programme", "Semester", "Key", "Course"],
        [["DMC", "3", "Q1", "Demo Cuorse F3"]],
    ).json()
    assert "Did you mean" in near["rows"][0]["errors"]["course"]


def test_classes_new_columns_options_enrolled_and_alias_sheets(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    term = s["term"]
    halls = add_halls(admin, (60, 60))
    names = {h["id"]: h["name"] for h in admin.get("/api/halls").json()}
    head = [
        "Programme",
        "Semester",
        "Sections",
        "Attends lectures with",
        "Tutorial halls",
        "Tutorials in cabins",
        "Structure",
    ]
    rows = [
        [
            "DM1",
            "1",
            "A:11, B:7, S3:2",
            "DM2 Sem III",
            f"{names[halls[0]]}; {names[halls[1]]}",
            "No",
            "credits=22; T1=3; T2=2+6; T3=1+10@S3",
        ]
    ]
    r = put_rows(admin, "classes", term, head, rows)
    assert r.status_code == 200, r.text
    one = admin.get(f"/api/cohorts/{s['cohorts']['one']}").json()
    assert one["lectures_with"] == s["cohorts"]["two"] and one["tutorial_halls"] == halls
    assert one["tutorial_cabin_allowed"] is False
    assert one["track_rules"]["tracks"]["T3"]["section"] == "S3"
    bad = preview_rows(
        admin, "classes", term, head, [["DM1", "1", "A:11", "Nowhere Sem I", "", "", ""]]
    ).json()
    assert "No class called" in bad["rows"][0]["errors"]["lectures_with"]
    # export brings the same columns back
    exported = admin.get(f"/api/exports/classes?term_id={term}")
    assert exported.status_code == 200
    # Students enrolled on options, with a subject name instead of a code
    r = put_rows(
        admin,
        "elective_options",
        term,
        ["Programme", "Semester", "Subject", "No of students"],
        [["DM2", "3", "Demo Course F3", "100"]],
    )
    assert r.status_code == 200, r.text
    detail = admin.get(f"/api/cohorts/{s['cohorts']['two']}").json()
    assert {o["key"]: o["enrolled"] for o in detail["options"]}["F3"] == 100
    # the office's own sheet names are understood
    data = workbook(
        {
            "Subjects": [
                ["Programme", "Semester", "Key", "Course", "Students enrolled"],
                ["DM2", 3, "F4", "DC F4", 55],
            ]
        }
    )
    done = upload(admin, term, data, commit=True)
    assert done.status_code == 200, done.text
    assert done.json()["sheets"][0]["label"] == "Elective options"
    detail = admin.get(f"/api/cohorts/{s['cohorts']['two']}").json()
    assert {o["key"]: o["enrolled"] for o in detail["options"]}["F4"] == 55
    # Combinations and Student choices in one file: choices win, with a warning
    both = workbook(
        {
            "Student numbers": [
                ["Programme", "Semester", "Section", "Code", "Strength"],
                ["DM2", 3, "A", "AF3F5", 9],
            ],
            "Student choices": [
                ["Programme", "Semester", "Roll", "Section", "Elective 1", "Elective 2"],
                ["DM2", 3, "R1", "A", "F3", "F5"],
            ],
        }
    )
    res = upload(admin, term, both, commit=True).json()
    choices = next(x for x in res["sheets"] if x["entity"] == "student_choices")
    assert "win" in choices["warnings"][0]
    assert combos_of(admin, s["cohorts"]["two"])["AF3F5"]["strength"] == 1


def test_workbook_round_trip_keeps_the_structure_including_the_course_plan(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    add_halls(admin)
    assert counts(admin)["offerings"] == 1
    plan = put_rows(
        admin,
        "course_plan",
        s["term"],
        PLAN_HEAD,
        [["DM2 Sem III; DM1 Sem I", "DC F4", "Elective F4", "A; B+S3", "3", "", "1", "", ""]],
    )
    assert plan.status_code == 200, plan.text
    before = counts(admin)
    exported = admin.get(f"/api/exports/workbook/{s['term']}").content
    wb = load_workbook(io.BytesIO(exported))
    assert "Course plan" in wb.sheetnames and "Teacher allocation" in wb.sheetnames
    rows = [[c.value for c in r] for r in wb["Course plan"].iter_rows(min_row=2)]
    f4 = next(r for r in rows if r[1] == "DC F4")
    assert f4[0] == "DM2 Sem III; DM1 Sem I" and f4[2] == "Elective F4" and f4[3] == "A; B+S3"
    done = upload(admin, s["term"], exported, commit=True)
    assert done.status_code == 200, done.text
    assert all(not x["errors"] for x in done.json()["sheets"]), done.json()
    assert counts(admin) == before


def test_teacher_allocation_says_in_the_preview_when_a_group_does_not_exist(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    head = ["Course", "Teacher(s)", "Part", "Class", "Group"]
    prev = preview_rows(
        admin, "teacher_allocation", s["term"], head, [["DC F3", "", "Lecture", "", "Section Z"]]
    ).json()
    assert prev["rows"][0]["status"] == "error"
    assert "No lecture group called" in prev["rows"][0]["errors"]["group"]
    assert prev["summary"]["error"] == 1
    bad = preview_rows(
        admin, "teacher_allocation", s["term"], head, [["DC F3", "", "Tutorial", "", "Tut 99"]]
    ).json()
    assert "No tutorial group called" in bad["rows"][0]["errors"]["group"]


def test_course_plan_export_skips_offerings_it_could_not_rebuild_exactly(admin: TestClient) -> None:
    from saarini.db.models import BatchTeacher

    s = two_classes(admin)
    # an old-style offering whose lecture batch has its own name and a teacher
    one = s["cohorts"]["two"]
    body = {
        "course_id": s["courses"]["H3"],
        "audience": {"any": [{"cohort": one}]},
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {"name": "H3 special", "periods_per_week": 3, "teacher_ids": [s["teachers"][0]]}
                ],
            }
        ],
    }
    assert admin.post(f"/api/terms/{s['term']}/offerings", json=body).status_code == 201
    exported = admin.get(f"/api/exports/workbook/{s['term']}").content
    wb = load_workbook(io.BytesIO(exported))
    plan = {str(r[1].value) for r in wb["Course plan"].iter_rows(min_row=2)}
    assert (
        "DC H3" not in plan and "DC F3" in plan
    )  # the automatic one is exported, the odd one is not
    before = counts(admin)
    done = upload(admin, s["term"], exported, commit=True)
    assert done.status_code == 200, done.text
    assert counts(admin) == before
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        names = {b.name for b in ses.scalars(select(Batch))}
        assert "H3 special" in names  # still there, teacher too
        assert len(list(ses.scalars(select(BatchTeacher)))) >= 1
