"""Students of other colleges count for lectures and hall sizes only, never for DOC tutorial or
practical groups ("DOC" is the Department of Commerce). Every name and number is made up.

Covers: domain/students.py (Unit.outside, doc headcount), domain/colleges.py, services/
tutorial_sync.py (DOC strengths), services/session_sync.py (session headcounts by kind), the
0008 migration, the Combinations paste/API/export, and the Student choices import in both sheet
shapes (a College column; one worksheet per college).
"""

from __future__ import annotations

import io
from typing import Any

import sqlalchemy as sa
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from saarini.db.models import Batch, Component, Offering
from saarini.db.models import Session as SessionRow
from saarini.domain.colleges import college_sheets, header_row, is_doc
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    compile_units,
    headcount,
)
from saarini.services import tutorial_sync
from saarini.services.model_cache import get_compiled
from saarini.services.term_compile import unit_index
from tests.test_mcom_import import combos_of, put_rows
from tests.test_mcom_term import mcom_class, tutorial_batches, two_classes
from tests.test_migrations import _engine, _upgrade
from tests.test_student_groups import add_practical

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---------------------------------------------------------------- pure pieces
def one_class(total: int, outside: int, with_codes: bool = True) -> CohortDef:
    sec = SectionDef(1, "A", total, outside)
    if not with_codes:
        return CohortDef(1, "Demo Sem III", total, (sec,))
    g = GroupDef(10, "AF3", 1, total, ("F3",), None, outside)
    return CohortDef(
        1,
        "Demo Sem III",
        total,
        (sec,),
        (GroupSetDef(5, "Codes", "combinations", "per_section", (g,)),),
    )


def test_a_code_counts_everyone_for_lectures_and_only_doc_students_for_groups() -> None:
    idx = compile_units([one_class(20, 8)])
    (u,) = idx.units
    assert u.size == 20 and u.outside == 8 and u.doc_size == 12
    mask = idx.mask(idx.units)
    assert headcount(idx, mask).count == 20
    assert headcount(idx, mask, doc=True).count == 12
    sections_only = compile_units([one_class(20, 8, with_codes=False)])
    assert headcount(sections_only, sections_only.mask(sections_only.units), doc=True).count == 12


def test_nothing_changes_when_no_other_college_student_is_recorded() -> None:
    idx = compile_units([one_class(20, 0), one_class(33, 0, with_codes=False)])
    assert all(u.outside == 0 and u.doc_size == u.size for u in idx.units)
    for u in idx.units:
        m = 1 << u.index
        assert headcount(idx, m, doc=True) == headcount(idx, m)


def test_a_cut_code_shares_out_its_doc_students_not_the_total() -> None:
    cohort = one_class(20, 7)
    cut = GroupSetDef(
        9,
        "Auto split AF3",
        "local_split",
        "whole_class",
        (GroupDef(91, "Part 1", None, None), GroupDef(92, "Part 2", None, None)),
        {"any": [{"cohort": 1, "combinations": ["AF3"]}]},
    )
    idx = compile_units([CohortDef(1, "Demo", 20, cohort.sections, (*cohort.group_sets, cut))])
    assert [u.size for u in idx.units] == [10, 10]
    assert (
        sorted(u.doc_size for u in idx.units) == [6, 7] and sum(u.doc_size for u in idx.units) == 13
    )


def test_one_definition_of_doc_and_the_college_sheets() -> None:
    assert is_doc("Department of Commerce") and is_doc("Dept of Commerce") and is_doc("DOC")
    assert is_doc("") and not is_doc("Demo College of Commerce")
    head = ["S. No.", "Name", "Exam Roll No.", "Section", "Structure", "DSE Pref 1"]
    one = [["Demo list"], head, ["1", "Student 1", "R1", "A", "1", "F3"]]
    two = [["Demo list"], head, ["1", "Student 2", "R2", "B", "2", "F4"], ["", "", "", "", "", ""]]
    assert header_row(one) == 1
    got = college_sheets([("Department of Commerce", one), ("Demo College", two)])
    assert got is not None
    header, rows = got
    assert header[0] == "College enrolled" and "Section" in header
    assert [r[0] for r in rows] == ["Department of Commerce", "Demo College"]
    assert college_sheets([("Only one", one)]) is None  # an ordinary workbook is left alone
    assert college_sheets([("A", [["x", "y"]]), ("B", [["x", "y"]])]) is None


# ---------------------------------------------------------------- the engine
def set_outside(c: TestClient, cohort: int, outside: dict[str, int]) -> None:
    detail = c.get(f"/api/cohorts/{cohort}").json()
    gs = next(g for g in detail["group_sets"] if g["kind"] == "combinations")
    rows = [
        {"code": g["name"], "strength": g["strength"], "outside": outside.get(g["name"], 0)}
        for g in gs["groups"]
    ]
    r = c.put(f"/api/cohorts/{cohort}/combinations", json={"rows": rows})
    assert r.status_code == 200, r.text


def tutorial_total(c: TestClient, offering: int, cohort: int) -> int:
    return sum(
        b["headcount"]
        for b in tutorial_batches(c, offering)
        if all(t["cohort"] == cohort for t in b["audience"]["any"])
    )


def test_tutorial_groups_are_made_for_doc_students_and_lectures_keep_everyone(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    two, off = s["cohorts"]["two"], s["offering"]["id"]
    before = tutorial_total(admin, off, two)
    assert before == 79  # every student of the 2-year class, before any outside count
    set_outside(admin, two, {"AF3F4H3": 6, "BF3F5": 30})  # 14 -> 8 and 40 -> 10
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert tutorial_total(admin, off, two) == 79 - 36  # the tutorial groups hold DOC students
    out = admin.get(f"/api/offerings/{off}").json()
    lecture = next(cm for cm in out["components"] if cm["kind"] == "lecture")["batches"][0]
    assert lecture["headcount"] == 99  # the lecture still counts all 79 + 20
    detail = admin.get(f"/api/cohorts/{two}").json()
    assert not [g for g in detail["group_sets"] if g["kind"] == "local_split"] or all(
        len(g["groups"]) < 3 for g in detail["group_sets"] if g["kind"] == "local_split"
    )  # the 40 code (10 DOC students now) is no longer cut into two parts
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        lecture_rows = [
            r.headcount
            for r in ses.scalars(select(SessionRow))
            if ses.get(Component, ses.get(Batch, r.batch_id).component_id).kind == "lecture"  # type: ignore[union-attr]
        ]
        assert lecture_rows and set(lecture_rows) == {99}


def test_a_small_doc_group_may_use_a_cabin_even_though_the_total_is_bigger(
    admin: TestClient,
) -> None:
    s = two_classes(admin, tutorial={"max_size": 12, "teacher_pool": {}})
    two = s["cohorts"]["two"]
    set_outside(admin, two, {"BF3F5": 33, "AF3F5": 9, "AF3F4H3": 10})  # DOC: 7, 3, 4
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    model, index = get_compiled(admin.app.state.db.session().__enter__(), s["term"])  # type: ignore[attr-defined]
    tut = [x for x in model.sessions.values() if x.kind == "tutorial" and x.cohort_ids == (two,)]
    assert tut
    for x in tut:
        total = headcount(index, x.mask).count
        assert x.headcount == headcount(index, x.mask, doc=True).count <= total
        assert x.hall_optional == (x.headcount <= 15)  # the cabin rule uses DOC students
    assert any(x.hall_optional and headcount(index, x.mask).count > 15 for x in tut)


def test_a_code_whose_students_are_all_from_other_colleges_has_no_tutorial_or_practical(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    add_practical(admin, s)
    two = s["cohorts"]["two"]
    set_outside(admin, two, {"S3F3": 4})  # all 4 students of the research code are from outside
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        for off in ses.scalars(select(Offering)):
            for comp in ses.scalars(select(Component).where(Component.offering_id == off.id)):
                for b in ses.scalars(select(Batch).where(Batch.component_id == comp.id)):
                    codes = {
                        code
                        for t in (b.audience or {}).get("any", [])
                        if t.get("cohort") == two
                        for code in t.get("combinations") or []
                    }
                    if comp.kind in ("tutorial", "practical") and b.is_auto:
                        assert "S3F3" not in codes, (comp.kind, b.name)
        index = unit_index(ses, s["term"])
        table = tutorial_sync.unit_table(index)
        assert {i.key[1] for i in table.values() if i.strength} >= {"AF3F4H3"}
        doc = {m.code for m in tutorial_sync.members_in(index, -1)[0] if m.cohort_id == two}
        everyone = tutorial_sync.members_in(index, -1, everyone=True)[0]
        assert "S3F3" not in doc
        assert "S3F3" in {m.code for m in everyone if m.cohort_id == two}
    groups = admin.get(f"/api/terms/{s['term']}/tutorial-groups").json()
    assert all(row["missing"].count("S3F3") <= 1 for row in groups["components"])  # the 1-year one
    assert all(not row["problems"] for row in groups["components"])


def test_practical_halves_of_a_section_are_cut_from_its_doc_students() -> None:
    # a plain class (sections only): 20 in the section, 8 from outside -> halves of 6 and 6
    cohort = one_class(20, 8, with_codes=False)
    halves = GroupSetDef(
        7,
        "Practical halves",
        "local_split",
        "whole_class",
        (GroupDef(71, "Group A", None, None), GroupDef(72, "Group B", None, None)),
        {"any": [{"cohort": 1}]},
    )
    idx = compile_units([CohortDef(1, "Demo", 20, cohort.sections, (halves,))])
    assert [u.doc_size for u in idx.units] == [6, 6]
    assert sum(u.size for u in idx.units) == 20  # the lecture of the whole section still has 20


def test_a_class_with_no_outside_count_gets_the_same_groups_as_before(admin: TestClient) -> None:
    s = two_classes(admin)
    off = s["offering"]["id"]
    snapshot = [(b["name"], b["headcount"], b["audience"]) for b in tutorial_batches(admin, off)]
    set_outside(admin, s["cohorts"]["two"], {})  # explicit zeros
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert [
        (b["name"], b["headcount"], b["audience"]) for b in tutorial_batches(admin, off)
    ] == snapshot
    model, _ = get_compiled(admin.app.state.db.session().__enter__(), s["term"])  # type: ignore[attr-defined]
    assert model.unit_doc_sizes == ()  # nothing recorded: the model is built as before


# ---------------------------------------------------------------- screens' data: API and files
def test_combinations_api_keeps_and_checks_the_other_college_number(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    two = s["cohorts"]["two"]
    set_outside(admin, two, {"BF3F5": 30})
    got = combos_of(admin, two)
    assert got["BF3F5"]["outside_strength"] == 30 and got["AF3F5"]["outside_strength"] == 0
    # a row that leaves the number out keeps it
    rows = [{"code": k, "strength": v["strength"]} for k, v in got.items()]
    assert admin.put(f"/api/cohorts/{two}/combinations", json={"rows": rows}).status_code == 200
    assert combos_of(admin, two)["BF3F5"]["outside_strength"] == 30
    rows[0]["outside"] = rows[0]["strength"] + 1
    bad = admin.put(f"/api/cohorts/{two}/combinations", json={"rows": rows})
    assert bad.status_code == 400
    # the section follows its codes
    detail = admin.get(f"/api/cohorts/{two}").json()
    # (the stored section number is its own; the engine reads the codes: see term_compile)
    assert all("outside_strength" in sec for sec in detail["sections"])
    # sections can carry the number too (a class without codes)
    secs = [
        {"id": x["id"], "name": x["name"], "strength": x["strength"], "outside_strength": 1}
        for x in detail["sections"]
    ]
    r = admin.put(f"/api/cohorts/{two}/sections", json={"sections": secs})
    assert r.status_code == 200 and all(x["outside_strength"] == 1 for x in r.json()["sections"])


def test_the_combinations_download_has_the_column_only_when_it_is_used(
    admin: TestClient,
) -> None:
    s = two_classes(admin, with_offering=False)
    url = f"/api/exports/combinations?term_id={s['term']}"

    def header() -> list[str]:
        wb = load_workbook(io.BytesIO(admin.get(url).content))
        return [c.value for c in wb.active[1]]  # type: ignore[union-attr]

    assert "Other colleges" not in header()
    set_outside(admin, s["cohorts"]["two"], {"BF3F5": 30})
    assert header()[-1] == "Other colleges"


def test_combinations_import_reads_the_optional_third_number(admin: TestClient) -> None:
    s = two_classes(admin, with_offering=False)
    two = s["cohorts"]["two"]
    head = ["Programme", "Semester", "Section", "Code", "Strength", "Other colleges"]
    rows = [["DM2", "3", "B", "BF3F5", "40", "25"]]
    assert put_rows(admin, "combinations", s["term"], head, rows).status_code == 200
    assert combos_of(admin, two)["BF3F5"]["outside_strength"] == 25
    bad = [["DM2", "3", "B", "BF3F5", "40", "41"]]
    r = put_rows(admin, "combinations", s["term"], head, bad)
    assert r.status_code == 400  # more from other colleges than students in the code


# ---------------------------------------------------------------- the import, both shapes
ANSWERS = [  # (college, section, electives)
    ("Department of Commerce", "A", "F3, F4, H3"),
    ("Department of Commerce", "A", "F3, F4, H3"),
    ("Department of Commerce", "A", "F3, F5"),
    ("Demo College One", "A", "F3, F4, H3"),
    ("Demo College One", "A", "F3, F5"),
    ("Demo College Two", "A", "F3, F4, H3"),
]


def counts_of(c: TestClient, cohort: int) -> dict[str, tuple[int, int]]:
    return {k: (v["strength"], v["outside_strength"]) for k, v in combos_of(c, cohort).items()}


def test_choices_with_a_college_column_count_other_colleges_apart(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    head = ["Programme", "Semester", "Roll no.", "College enrolled", "Section", "Electives"]
    rows = [["DMC", "3", f"R{i}", col, sec, el] for i, (col, sec, el) in enumerate(ANSWERS)]
    r = put_rows(admin, "student_choices", term, head, rows)
    assert r.status_code == 200, r.text
    assert counts_of(admin, cid) == {"AF3F4H3": (4, 2), "AF3F5": (2, 1)}
    detail = admin.get(f"/api/cohorts/{cid}").json()
    assert {x["name"]: x["outside_strength"] for x in detail["sections"]}["A"] == 3
    # no names or roll numbers are kept anywhere
    dump = admin.get(f"/api/cohorts/{cid}").text
    assert "Demo College" not in dump and "Student" not in dump


def workbook_per_college() -> bytes:
    head = [
        "S. No.",
        "Name",
        "Exam Roll No.",
        "Section",
        "Structure",
        "DSE Pref 1",
        "DSE Pref 2",
        "DSE Pref 3",
    ]
    wb = Workbook()
    first = wb.active
    assert first is not None
    wb.remove(first)
    by: dict[str, list[tuple[str, str]]] = {}
    for col, sec, el in ANSWERS:
        by.setdefault(col, []).append((sec, el))
    n = 0
    for col, answers in by.items():
        ws = wb.create_sheet(col)
        ws.append(["Demo list of students"])  # a title row
        ws.append(head)
        for sec, el in answers:
            n += 1
            keys = [k.strip() for k in el.split(",")]
            ws.append([n, f"Student {n}", f"R{n}", sec, "", *[*keys, "", "", ""][:3]])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_choices_from_one_worksheet_per_college_give_the_same_counts(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid, term = s["cohort"]["id"], s["term"]
    r = admin.post(
        "/api/imports/parse",
        files={"file": ("colleges.xlsx", workbook_per_college(), XLSX)},
        params={"entity": "student_choices"},
    )
    assert r.status_code == 200, r.text
    sheets = r.json()["sheets"]
    assert sheets[0]["name"].startswith("All colleges") and sheets[0]["joined"]  # first
    table = sheets[0]["rows"]
    head, body = table[0], table[1:]
    assert head[0] == "College enrolled" and len(body) == len(ANSWERS)
    head = [*head, "Programme", "Semester"]
    body = [[*row, "DMC", "3"] for row in body]
    res = put_rows(admin, "student_choices", term, head, body)
    assert res.status_code == 200, res.text
    assert counts_of(admin, cid) == {"AF3F4H3": (4, 2), "AF3F5": (2, 1)}


def test_the_structure_column_is_read_as_the_track(admin: TestClient) -> None:
    s = mcom_class(admin)
    head = ["Programme", "Semester", "Section", "Structure", "Electives"]
    rows = [["DMC", "3", "A", "Structure 2", "F3, F5"], ["DMC", "3", "A", "1", "F3, F4, H3"]]
    assert put_rows(admin, "student_choices", s["term"], head, rows).status_code == 200
    got = combos_of(admin, s["cohort"]["id"])
    assert got["AF3F5"]["track"] == "T2" and got["AF3F4H3"]["track"] == "T1"


# ---------------------------------------------------------------- the migration
def test_0008_adds_the_two_columns_at_zero_and_is_safe_to_run_again(tmp_path: Any) -> None:
    engine = _engine(tmp_path)
    _upgrade(engine, "0007")
    insp = sa.inspect(engine)
    assert "outside_strength" not in {c["name"] for c in insp.get_columns("sections")}
    _upgrade(engine, "head")
    _upgrade(engine, "head")  # nothing to do the second time
    insp = sa.inspect(engine)
    for table in ("sections", "groups"):
        cols = {c["name"]: c for c in insp.get_columns(table)}
        assert "outside_strength" in cols and cols["outside_strength"]["nullable"] is False
