"""A Google Forms results sheet as it really comes: subject cells with a code (an extra zero) and a
name, names in another case or with a near spelling, two columns with the same heading, a skill
column with a tag, an empty first row, answers that are free text. Student choices import, the
shared header and header-row helpers, and the student-groups reading. All data is synthetic.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import Workbook

from saarini.domain.colleges import find_header_row, rows_from_header
from saarini.io.importing.mapping import auto_map
from saarini.io.importing.structure_import import CHOICE_COLS, map_choice_headers
from saarini.services import student_groups as svc
from tests.test_classes_offerings import TERM
from tests.test_mcom_import import combos_of, preview_rows, put_rows

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

COURSES = [  # key, app code (two digits), full name, type
    ("F2", "DSEF02", "Demo Finance Course", "dse"),
    ("R1", "DSER01", "Demo Retail Formats", "dse"),
    ("U1", "DSEU01", "Demo Union Budgets", "dse"),
    ("B1", "DSEB01", "Demo Consumer Behavior", "dse"),
    ("A1", "DSEA01", "Demo Analytics Alpha", "dse"),
    ("A2", "DSEA02", "Demo Analytics Alphas", "dse"),
    ("S1", "SBC01", "Demo Skill Course", "skill"),
]
SEM2_HEAD = [
    "Timestamp",
    "College enrolled",
    "Name",
    "Exam Roll No.",
    "Section",
    "Discipline Specific Elective (Select one)",
    "Discipline Specific Elective (Select one)",
    "Skill-Based Course- (Select one)",
]


def sem2_class(c: TestClient) -> dict[str, Any]:
    """A class with sections A and B, six electives and a skill course (codes like DSEF02)."""
    term = c.post("/api/terms", json=TERM).json()
    prog = c.post("/api/programmes", json={"name": "Demo Sem Two", "code": "DS2"}).json()
    ids = {}
    for key, code, name, kind in COURSES:
        body = {"code": code, "name": name}
        if kind == "skill":
            body["type"] = "skill"
        ids[key] = c.post("/api/courses", json=body).json()["id"]
    cohort = c.post(
        f"/api/terms/{term['id']}/cohorts",
        json={
            "programme_id": prog["id"],
            "semester": 2,
            "sections": [{"name": "A", "strength": 20}, {"name": "B", "strength": 20}],
        },
    ).json()
    opts = [{"key": k, "course_id": ids[k]} for k, *_ in COURSES]
    assert (
        c.put(f"/api/cohorts/{cohort['id']}/elective-options", json={"options": opts}).status_code
        == 200
    )
    return {"term": term["id"], "cohort": cohort["id"]}


def sem2_row(n: int, section: str, e1: str, e2: str, skill: str, college: str = "") -> list[str]:
    return [
        f"2026/11/{1 + n % 20} 10:{n % 60:02d}:00 AM GMT+5:30",
        college,
        f"Student {n:03d}",
        f"R{n:04d}",
        section,
        e1,
        e2,
        skill,
    ]


# ---------------------------------------------------------------- the header row
def test_the_header_is_found_below_empty_or_title_rows_and_nothing_else_moves() -> None:
    head = ["Timestamp", "Name", "Exam Roll No.", "Section", "DSE Pref 1"]
    body = [["x", "Student 001", "R1", "A", "F2"]]
    assert find_header_row([head, *body]) == 0
    assert find_header_row([[""] * 5, head, *body]) == 1
    assert find_header_row([[""] * 5, ["Semester II answers", "", "", "", ""], head, *body]) == 2
    assert rows_from_header([[""] * 5, head, *body]) == [head, *body]
    # no recognisable header at all: the rows stay as they are
    odd = [["a", "b", "c"], ["d", "e", "f"]]
    assert find_header_row(odd) == 0 and rows_from_header(odd) == odd
    # a data row is never taken for a header
    assert find_header_row([head, ["Student 001", "A", "B", "C", "D"]]) == 0


# ---------------------------------------------------------------- the headings
def test_repeated_headings_map_in_order_and_the_skill_and_college_headings_are_read() -> None:
    got = map_choice_headers(SEM2_HEAD, CHOICE_COLS)
    assert got[5] == "e1" and got[6] == "e2" and got[7] == "skill"
    assert got[1] == "college" and got[4] == "section" and got[0] == "timestamp"
    for h in ("Skill course (Select one)", "SBC", "Skill-Based Course- (Select one)"):
        assert map_choice_headers(["Section", h], CHOICE_COLS)[1] == "skill"
    assert map_choice_headers(["Section", "College"], CHOICE_COLS)[1] == "college"
    # three of the same heading, with "Elective 3" typed on another column: the free numbers
    three = [
        "Section",
        "Elective 3",
        "Discipline Specific Elective",
        "Discipline Specific Elective",
    ]
    got = map_choice_headers(three, CHOICE_COLS)
    assert got[1] == "e3" and got[2] == "e1" and got[3] == "e2"


def test_a_semester_three_style_header_maps_exactly_as_before() -> None:
    head = [
        "S. No.",
        "Name",
        "Exam Roll No.",
        "Section",
        "Structure",
        "DSE Pref 1",
        "DSE Pref 2",
        "DSE Pref 3",
        "SBC Subject",
    ]
    assert map_choice_headers(head, CHOICE_COLS) == auto_map(head, CHOICE_COLS)
    plain = ["Programme", "Semester", "Timestamp", "Email Address", "Name", "Section", "Choice 1"]
    assert map_choice_headers(plain, CHOICE_COLS) == auto_map(plain, CHOICE_COLS)


# ---------------------------------------------------------------- the import
def test_the_import_reads_codes_with_a_zero_names_in_any_case_and_near_spellings(
    admin: TestClient,
) -> None:
    s = sem2_class(admin)
    head = ["Programme", "Semester", *SEM2_HEAD]
    rows = [
        # code with the extra zero and the name; name only in another case; the skill with a tag
        ["DS2", "2", *sem2_row(1, "A", "DSEF002 – Demo Finance Course", "demo retail formats", "")],
        ["DS2", "2", *sem2_row(2, "A", "DSEF002 – Demo Finance Course", "DSER001", "SBC001")],
        # near spellings (listed in the preview), "&"/"and", a tag
        ["DS2", "2", *sem2_row(3, "B", "Demo Retail Format", "Demo Union Budget (GE)", "")],
        ["DS2", "2", *sem2_row(4, "B", "Demo Consumer Behaviour", "DEMO FINANCE COURSE", "")],
    ]
    pre = preview_rows(admin, "student_choices", s["term"], head, rows).json()
    assert pre["missing_columns"] == []
    mapping = {int(k): v for k, v in pre["mapping"].items()}
    assert mapping[7] == "e1" and mapping[8] == "e2" and mapping[9] == "skill"
    assert pre["summary"]["error"] == 0 and pre["summary"]["new"] == 4, pre["summary"]
    warns = [w for r in pre["rows"] for w in r["warnings"]]
    assert any("Demo Retail Format" in w and "Demo Retail Formats" in w for w in warns)
    assert any("Demo Consumer Behaviour" in w and "Demo Consumer Behavior" in w for w in warns)
    assert sum("Demo Union Budget" in w for w in warns) == 1
    assert put_rows(admin, "student_choices", s["term"], head, rows).status_code == 200
    got = combos_of(admin, s["cohort"])
    assert got["AF2R1"]["strength"] == 1
    assert got["AF2R1S1"]["strength"] == 1
    assert got["BR1U1"]["strength"] == 1
    assert got["BB1F2"]["strength"] == 1


def test_an_ambiguous_near_spelling_stays_unmatched_with_suggestions_and_counts_by_reason(
    admin: TestClient,
) -> None:
    s = sem2_class(admin)
    head = ["Programme", "Semester", *SEM2_HEAD]
    rows = [
        ["DS2", "2", *sem2_row(1, "A", "DSEF002 – Demo Finance Course", "", "")],
        ["DS2", "2", *sem2_row(2, "A", "Demo Analytic Alpha", "", "")],  # ambiguous
        ["DS2", "2", *sem2_row(3, "A", "want to continue with my previous subject", "", "")],
        ["DS2", "2", *sem2_row(4, "", "DSEF002 – Demo Finance Course", "", "")],  # blank section
        ["DS2", "2", *sem2_row(5, "Z", "DSEF002 – Demo Finance Course", "", "")],  # not in class
        ["DS2", "2", *sem2_row(6, "A", "Demo Nonsense Subject", "", "")],
    ]
    pre = preview_rows(admin, "student_choices", s["term"], head, rows).json()
    sm = pre["summary"]
    assert sm["new"] == 1 and sm["error"] == 5, sm
    assert sm["reason_free_text"] == 1 and sm["reason_blank_section"] == 1
    assert sm["reason_section_not_in_class"] == 1 and sm["reason_subject_not_recognised"] == 2
    texts = [e for r in pre["rows"] for e in r["errors"].values()]
    ambiguous = next(t for t in texts if "demo analytic alpha" in t.lower())
    assert "Demo Analytics Alpha" in ambiguous  # "did you mean"
    # the report never prints a name or a roll number
    blob = repr(pre)
    assert "Student 0" not in blob and "R000" not in blob
    # skipping the problems imports the one clean row
    r = put_rows(admin, "student_choices", s["term"], head, rows, skip_errors=True)
    assert r.status_code == 200, r.text
    assert set(combos_of(admin, s["cohort"])) >= {"AF2"}


def test_a_sheet_without_any_unclear_cell_has_no_reason_counts(admin: TestClient) -> None:
    s = sem2_class(admin)
    head = ["Programme", "Semester", "Section", "Electives"]
    pre = preview_rows(
        admin, "student_choices", s["term"], head, [["DS2", "2", "A", "DSEF02, DSER01"]]
    ).json()
    assert pre["summary"] == {
        "new": 1,
        "update": 0,
        "unchanged": 0,
        "skip": 0,
        "error": 0,
        "delete": 0,
    }


# ---------------------------------------------------------------- a sheet with an empty first row
def _book(rows: list[list[str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_the_parse_step_drops_empty_rows_above_the_header_for_student_choices(
    admin: TestClient,
) -> None:
    body = [sem2_row(1, "A", "DSEF002 – Demo Finance Course", "", "")]
    data = _book([[], SEM2_HEAD, *body])
    r = admin.post(
        "/api/imports/parse",
        files={"file": ("answers.xlsx", data, XLSX)},
        params={"entity": "student_choices"},
    )
    assert r.status_code == 200, r.text
    table = r.json()["sheets"][0]["rows"]
    assert table[0] == SEM2_HEAD and len(table) == 2
    # other lists are not touched
    r = admin.post(
        "/api/imports/parse",
        files={"file": ("answers.xlsx", data, XLSX)},
        params={"entity": "halls"},
    )
    assert r.json()["sheets"][0]["rows"][0] != SEM2_HEAD


# ---------------------------------------------------------------- the student-groups reading
def _csv(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def test_the_student_groups_tool_reads_a_sheet_with_an_empty_first_row(admin: TestClient) -> None:
    s = sem2_class(admin)
    rows = [
        [""] * len(SEM2_HEAD),
        SEM2_HEAD,
        sem2_row(1, "A", "DSEF002 – Demo Finance Course", "Demo Retail Format", "", "Demo College"),
        sem2_row(2, "B", "demo finance course (GE)", "DSEU001", ""),
        sem2_row(3, "A", "Demo Analytic Alpha", "", ""),  # ambiguous
        sem2_row(4, "A", "want to continue with my previous subject", "", ""),
        sem2_row(5, "", "DSEF002 – Demo Finance Course", "", ""),  # blank section
        sem2_row(6, "Z", "DSEF002 – Demo Finance Course", "", ""),  # section not in the class
    ]
    sheet = svc.read_sheet("answers.csv", _csv(rows))
    assert sheet.headers == SEM2_HEAD and len(sheet.rows) == 6
    # a class with student codes: the combinations set must exist for the electives to be read
    codes = [{"code": "AF2R1", "strength": 1}, {"code": "BF2U1", "strength": 1}]
    assert (
        admin.put(f"/api/cohorts/{s['cohort']}/combinations", json={"rows": codes}).status_code
        == 200
    )
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        students, rejects, _used, read = svc.resolve_students(ses, s["term"], sheet, s["cohort"])
    assert read == 6
    assert sorted(st.section for st in students) == ["A", "B"]
    assert sorted(st.electives for st in students) == [("F2", "R1"), ("F2", "U1")]
    causes = sorted(r.cause for r in rejects if r.kind == "not_matched")
    assert causes == [
        "blank_section",
        "free_text",
        "section_not_in_class",
        "subject_not_recognised",
    ]
    notes = [r for r in rejects if r.kind == "note"]
    assert any("Demo Retail Format" in r.reason for r in notes)
    # no name and no roll number in any reason text
    assert all("Student 0" not in r.reason for r in rejects)


def test_the_student_groups_tool_reads_a_sem_three_sheet_as_before(admin: TestClient) -> None:
    s = sem2_class(admin)
    head = ["S. No.", "Name", "Exam Roll No.", "Section", "Structure", "DSE Pref 1", "SBC Subject"]
    rows = [
        head,
        ["1", "Student 001", "R1", "A", "", "F2", ""],
        ["2", "Student 002", "R2", "B", "", "R1", ""],
    ]
    sheet = svc.read_sheet("answers.csv", _csv(rows))
    assert sheet.headers == head and len(sheet.rows) == 2
    codes = [{"code": "AF2", "strength": 1}, {"code": "BR1", "strength": 1}]
    assert (
        admin.put(f"/api/cohorts/{s['cohort']}/combinations", json={"rows": codes}).status_code
        == 200
    )
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        students, rejects, _used, read = svc.resolve_students(ses, s["term"], sheet, s["cohort"])
    assert read == 2 and len(students) == 2 and rejects == []
    assert sorted(st.electives for st in students) == [("F2",), ("R1",)]
