"""Fixes after the review of the "other colleges" change (every name and number is made up).

"No college information" keeps the stored number (never 0); one source for a section's count
(its codes); a rounding that cannot lose a department student; the joined all-colleges sheet is
offered only where it fits; the outside <= strength invariant; the "no choices yet" headcount; and
two students with the same roll number from different colleges are not merged.
"""

from __future__ import annotations

import io
import random
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import Workbook

from saarini.api.cohorts import GroupIn
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    compile_units,
    planned_headcount,
)
from saarini.services.term_compile import cohort_defs
from tests.test_mcom_import import combos_of, put_rows
from tests.test_mcom_term import mcom_class
from tests.test_other_colleges import counts_of, workbook_per_college

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def put_codes(c: TestClient, cohort: int, rows: list[dict[str, Any]]) -> None:
    r = c.put(f"/api/cohorts/{cohort}/combinations", json={"rows": rows})
    assert r.status_code == 200, r.text


def section_outside(c: TestClient, cohort: int) -> dict[str, int]:
    detail = c.get(f"/api/cohorts/{cohort}").json()
    return {s["name"]: s["outside_strength"] for s in detail["sections"]}


# ---------------------------------------------------------------- 1. unknown is not zero
def test_the_count_from_a_choice_sheet_without_college_information_keeps_the_stored_number(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 20, "outside": 15}])
    assert section_outside(admin, cid)["A"] == 15
    rows = [{"section": "A", "electives": ["F3", "F4", "H3"]} for _ in range(20)]
    r = admin.post(f"/api/cohorts/{cid}/derive-combinations", json={"rows": rows, "apply": True})
    assert r.status_code == 200, r.text
    assert counts_of(admin, cid) == {"AF3F4H3": (20, 15)}
    assert section_outside(admin, cid)["A"] == 15  # the section was not reset to 0


def test_a_choice_sheet_that_names_the_colleges_does_set_the_numbers(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 20, "outside": 15}])
    rows = [
        {"section": "A", "electives": ["F3", "F4", "H3"], "other_college": i < 4} for i in range(20)
    ]
    r = admin.post(f"/api/cohorts/{cid}/derive-combinations", json={"rows": rows, "apply": True})
    assert r.status_code == 200, r.text
    assert counts_of(admin, cid) == {"AF3F4H3": (20, 4)}
    assert section_outside(admin, cid)["A"] == 4
    # every student marked as DOC is a known 0
    rows = [{"section": "A", "electives": ["F3", "F4", "H3"], "other_college": False}] * 20
    admin.post(f"/api/cohorts/{cid}/derive-combinations", json={"rows": rows, "apply": True})
    assert counts_of(admin, cid) == {"AF3F4H3": (20, 0)}


def test_a_choices_import_without_a_college_column_keeps_the_stored_number(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 20, "outside": 15}])
    head = ["Programme", "Semester", "Roll no.", "Section", "Electives"]
    rows = [["DMC", "3", f"R{i}", "A", "F3, F4, H3"] for i in range(20)]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    assert counts_of(admin, cid) == {"AF3F4H3": (20, 15)}
    assert section_outside(admin, cid)["A"] == 15
    # a College column that says everyone is from the department is a known 0
    head = ["Programme", "Semester", "Roll no.", "College", "Section", "Electives"]
    rows = [["DMC", "3", f"R{i}", "Department of Commerce", "A", "F3, F4, H3"] for i in range(20)]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    assert counts_of(admin, cid) == {"AF3F4H3": (20, 0)}
    assert section_outside(admin, cid)["A"] == 0


# ---------------------------------------------------------------- 2. one source for a section
def test_a_combinations_import_sets_the_section_number_from_its_codes(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Section", "Code", "Strength", "Other colleges"]
    rows = [["DMC", "3", "A", "AF3F4H3", "12", "5"], ["DMC", "3", "A", "AF3F5", "8", "4"]]
    assert put_rows(admin, "combinations", term, head, rows).status_code == 200
    assert section_outside(admin, cid)["A"] == 9
    rows = [["DMC", "3", "A", "AF3F5", "8", "1"]]  # one code changes: the section follows
    assert put_rows(admin, "combinations", term, head, rows).status_code == 200
    assert section_outside(admin, cid)["A"] == 6


def test_a_class_with_no_other_college_students_keeps_its_sections_as_they_were(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Section", "Code", "Strength"]
    assert put_rows(admin, "combinations", term, head, [["DMC", "3", "A", "AF3F5", "8"]])
    assert set(section_outside(admin, cid).values()) == {0}


def test_codes_are_the_only_source_for_a_section_that_has_codes(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    put_codes(admin, cid, [{"code": "AF3F5", "strength": 8, "outside": 0}])  # A has a code, B none
    detail = admin.get(f"/api/cohorts/{cid}").json()
    secs = [
        {"id": x["id"], "name": x["name"], "strength": x["strength"], "outside_strength": 3}
        for x in detail["sections"]
    ]
    assert admin.put(f"/api/cohorts/{cid}/sections", json={"sections": secs}).status_code == 200
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        (c,) = [c for c in cohort_defs(ses, s["term"]) if c.id == cid]
    by_name = {sec.name: sec.outside for sec in c.sections}
    assert by_name["A"] == 0  # its code says 0: the stale section number does not win
    assert by_name["B"] == 3  # no code in B: its own number is the only one there is


# ---------------------------------------------------------------- 3. rounding
def _cut(totals: list[int], doc: list[int], parts: int) -> list[Any]:
    """Cut each code in `parts` as the tutorial parts do; return the units of every code."""
    codes = tuple(
        GroupDef(10 + i, f"C{i}", 1, t, (), None, t - d)
        for i, (t, d) in enumerate(zip(totals, doc, strict=True))
    )
    split = GroupSetDef(
        9,
        "Tutorial parts demo",
        "local_split",
        "whole_class",
        tuple(GroupDef(90 + k, f"Part {k + 1}", None, None) for k in range(parts)),
        {"any": [{"cohort": 1}]},
    )
    sec = SectionDef(1, "A", sum(totals), sum(totals) - sum(doc))
    idx = compile_units(
        [
            CohortDef(
                1,
                "Demo",
                sum(totals),
                (sec,),
                (GroupSetDef(5, "Codes", "combinations", "per_section", codes), split),
            )
        ]
    )
    return [[u for u in idx.units if u.group_in(5) == 10 + i] for i in range(len(totals))]


def test_a_balanced_cut_never_loses_a_department_student() -> None:
    cut = _cut([37, 32, 8, 25], [24, 13, 8, 0], 3)  # the case that lost one
    assert [(sum(u.size for u in m), sum(u.doc_size for u in m)) for m in cut] == [
        (37, 24),
        (32, 13),
        (8, 8),
        (25, 0),
    ]


def test_balanced_cuts_keep_every_total_over_random_classes() -> None:
    rng = random.Random(20261123)
    for _ in range(300):
        parts = rng.randint(2, 4)
        totals = [rng.randint(1, 60) for _ in range(rng.randint(1, 6))]
        doc = [rng.randint(0, t) for t in totals]
        cut = _cut(totals, doc, parts)
        for mine, t, d in zip(cut, totals, doc, strict=True):
            assert len(mine) == parts
            assert sum(u.size for u in mine) == t, (totals, doc, parts)
            assert sum(u.doc_size for u in mine) == d, (totals, doc, parts)
            assert sum(u.outside for u in mine) == t - d
            for u in mine:
                assert u.doc_size <= u.size and u.size == u.doc_size + u.outside
                assert u.size >= 0 and u.outside >= 0


# ---------------------------------------------------------------- 4. the joined sheet
def _two_semester_workbook() -> bytes:
    head = ["S. No.", "Name", "Exam Roll No.", "Section", "Structure", "DSE Pref 1"]
    wb = Workbook()
    first = wb.active
    assert first is not None
    wb.remove(first)
    for title, n in (("Sem III", 1), ("Sem IV", 2)):
        ws = wb.create_sheet(title)
        ws.append(["Demo list"])
        ws.append(head)
        ws.append([n, f"Student {n}", f"R{n}", "A", "", "F3"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def parse(c: TestClient, data: bytes, entity: str | None = None) -> dict[str, Any]:
    r = c.post(
        "/api/imports/parse",
        files={"file": ("book.xlsx", data, XLSX)},
        params={"entity": entity} if entity else None,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_a_workbook_of_semester_sheets_is_read_exactly_as_before(admin: TestClient) -> None:
    for entity in (None, "student_choices", "combinations"):
        got = parse(admin, _two_semester_workbook(), entity)
        names = [x["name"] for x in got["sheets"]]
        assert names[:2] == ["Sem III", "Sem IV"], entity  # never a joined table first
        assert not any(x.get("joined") for x in got["sheets"][:2])
    assert [x["name"] for x in parse(admin, _two_semester_workbook())["sheets"]] == [
        "Sem III",
        "Sem IV",
    ]  # no entity: the plain list


def test_the_joined_sheet_is_offered_first_only_for_choices_with_college_titles(
    admin: TestClient,
) -> None:
    got = parse(admin, workbook_per_college(), "student_choices")
    first = got["sheets"][0]
    assert first["name"].startswith("All colleges") and first["joined"] is True
    assert all(not x.get("joined") for x in got["sheets"][1:])
    for entity in (None, "combinations", "classes"):
        plain = parse(admin, workbook_per_college(), entity)
        assert not any(x.get("joined") for x in plain["sheets"]), entity


def test_the_joined_sheet_is_never_first_when_no_title_looks_like_a_college(
    admin: TestClient,
) -> None:
    got = parse(admin, _two_semester_workbook(), "student_choices")
    marked = [i for i, x in enumerate(got["sheets"]) if x.get("joined")]
    assert marked in ([], [len(got["sheets"]) - 1])  # offered last, or not at all


# ---------------------------------------------------------------- 7. outside <= strength
def test_group_in_has_no_dead_outside_field() -> None:
    assert "outside_strength" not in GroupIn.model_fields


def test_lowering_a_strength_never_leaves_more_outsiders_than_students(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 20, "outside": 15}])
    # a row that does not say the number (an old client) and lowers the strength: clamped
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 10}])
    assert counts_of(admin, cid) == {"AF3F4H3": (10, 10)}
    assert section_outside(admin, cid)["A"] == 10
    # a number that is typed and too big is refused with a plain message
    bad = admin.put(
        f"/api/cohorts/{cid}/combinations",
        json={"rows": [{"code": "AF3F4H3", "strength": 10, "outside": 11}]},
    )
    assert bad.status_code == 400
    # the combinations import does the same
    put_codes(admin, cid, [{"code": "AF3F4H3", "strength": 20, "outside": 15}])
    head = ["Programme", "Semester", "Section", "Code", "Strength"]
    assert put_rows(admin, "combinations", term, head, [["DMC", "3", "A", "AF3F4H3", "9"]])
    assert counts_of(admin, cid) == {"AF3F4H3": (9, 9)}
    assert section_outside(admin, cid)["A"] == 9


def test_an_old_client_may_lower_a_section_strength_without_failing(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    detail = admin.get(f"/api/cohorts/{cid}").json()
    secs = [
        {"id": x["id"], "name": x["name"], "strength": x["strength"], "outside_strength": 3}
        for x in detail["sections"]
    ]
    assert admin.put(f"/api/cohorts/{cid}/sections", json={"sections": secs}).status_code == 200
    old = [{"id": x["id"], "name": x["name"], "strength": 2} for x in detail["sections"]]
    r = admin.put(f"/api/cohorts/{cid}/sections", json={"sections": old})
    assert r.status_code == 200, r.text
    assert all(x["outside_strength"] <= x["strength"] for x in r.json()["sections"])
    typed = [
        {"id": x["id"], "name": x["name"], "strength": 2, "outside_strength": 3}
        for x in detail["sections"]
    ]
    assert admin.put(f"/api/cohorts/{cid}/sections", json={"sections": typed}).status_code == 400


def test_the_classes_import_and_the_groups_screen_keep_the_invariant(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    detail = admin.get(f"/api/cohorts/{cid}").json()
    secs = [
        {"id": x["id"], "name": x["name"], "strength": x["strength"], "outside_strength": 15}
        for x in detail["sections"]
        if x["name"] == "A"
    ]
    others = [
        {"id": x["id"], "name": x["name"], "strength": x["strength"]}
        for x in detail["sections"]
        if x["name"] != "A"
    ]
    assert (
        admin.put(f"/api/cohorts/{cid}/sections", json={"sections": [*secs, *others]}).status_code
        == 200
    )
    head = ["Programme", "Semester", "Sections"]
    r = put_rows(admin, "classes", term, head, [["DMC", "3", "A:10, B:20, S3:4"]])
    assert r.status_code == 200, r.text
    assert section_outside(admin, cid)["A"] == 10
    # a group set's groups: lowering a strength clamps the stored number of that group
    put_codes(admin, cid, [{"code": "AF3F5", "strength": 8, "outside": 6}])
    gs = next(g for g in admin.get(f"/api/cohorts/{cid}").json()["group_sets"])
    g = gs["groups"][0]
    body = {
        "groups": [{"id": g["id"], "name": g["name"], "section_id": g["section_id"], "strength": 4}]
    }
    assert admin.put(f"/api/group-sets/{gs['id']}/groups", json=body).status_code == 200
    assert counts_of(admin, cid) == {"AF3F5": (4, 4)}


# ---------------------------------------------------------------- 8. no choices yet
def test_the_department_headcount_in_the_no_choices_state_leaves_the_outsiders_out() -> None:
    cohort = CohortDef(
        1,
        "Demo",
        60,
        (SectionDef(1, "A", 40, 10), SectionDef(2, "B", 20, 0)),
        (),
        (("F3", 30),),
    )
    idx = compile_units([cohort])
    term = {"any": [{"cohort": 1, "electives": ["F3"]}]}
    assert planned_headcount(idx, term) == 30
    assert planned_headcount(idx, term, doc=True) == 25  # 30 x 50 DOC students of 60
    only_a = {"any": [{"cohort": 1, "electives": ["F3"], "sections": ["A"]}]}
    assert planned_headcount(idx, only_a) == 20  # 30 x 40/60
    assert planned_headcount(idx, only_a, doc=True) == 15  # 30 x 30/60
    plain = CohortDef(
        1, "Demo", 60, (SectionDef(1, "A", 40), SectionDef(2, "B", 20)), (), (("F3", 30),)
    )
    pidx = compile_units([plain])
    assert planned_headcount(pidx, only_a, doc=True) == planned_headcount(pidx, only_a)


# ---------------------------------------------------------------- 9. the same roll, two colleges
def test_two_students_with_the_same_roll_number_from_different_colleges_are_two(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Roll no.", "College", "Section", "Electives"]
    rows = [
        ["DMC", "3", "R1", "Department of Commerce", "A", "F3, F4, H3"],
        ["DMC", "3", "R1", "Demo College One", "A", "F3, F4, H3"],
        ["DMC", "3", "R1", "Demo College Two", "A", "F3, F4, H3"],
        ["DMC", "3", "R2", "Demo College One", "A", "F3, F5"],
        ["DMC", "3", "R2", "demo  college one", "A", "F3, F5"],  # the same student, twice
    ]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    assert counts_of(admin, cid) == {"AF3F4H3": (3, 2), "AF3F5": (1, 1)}


def test_a_blank_or_na_roll_number_never_merges_two_students(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Roll no.", "Section", "Electives"]
    rows = [["DMC", "3", r, "A", "F3, F4, H3"] for r in ("NA", "na", "N/A", "", "-", "NA")]
    assert put_rows(admin, "student_choices", term, head, rows).status_code == 200
    assert counts_of(admin, cid) == {"AF3F4H3": (6, 0)}


def test_combos_of_is_still_importable() -> None:
    assert callable(combos_of)
