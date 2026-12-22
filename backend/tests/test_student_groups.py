"""Student groups: the named-student tool (who is in Practical Group 1 or 2, which tutorial group)
and its per-student clash check, on synthetic M.Com and MBA-like terms.

Every name is generated ("Student 001"); no real data. The tool is read-only and keeps nothing.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from saarini.domain.colleges import college_verdict
from saarini.domain.student_groups import (
    OTHER_COLLEGE,
    ClassInput,
    Report,
    StudentRow,
    build_report,
    group_text,
    half_up,
    is_doc,
    roll_key,
)
from saarini.domain.students import CohortDef, GroupDef, GroupSetDef, SectionDef
from saarini.io.student_groups_xlsx import to_xlsx
from saarini.services import student_groups as svc
from tests.test_course_plan_screen import small_plain_term
from tests.test_mcom_term import add_halls, clashes_of, two_classes
from tests.test_solver import wait

DOC = "Department of Commerce"
OTHER = "Demo College of Arts"
CODES = {
    ("DM2", 3): {"AF3F4H3": 14, "AF3F5": 12, "BF3F4H3": 9, "BF3F5": 40, "S3F3": 4},
    ("DM1", 1): {"AF3F4H3": 6, "AF3F5": 5, "BF3F4H3": 3, "BF3F5": 4, "S3F3": 2},
}
KEYS = ["F3", "F4", "F5", "H3"]


# ---------------------------------------------------------------- pure pieces
def test_the_college_is_doc_only_for_the_department() -> None:
    assert is_doc("Department of Commerce") and is_doc("  department of commerce, DSE ")
    assert is_doc("") and is_doc("DOC") and is_doc("D.O.C.") and is_doc("Dept. of Commerce")
    assert not is_doc("Demo College of Commerce") and not is_doc("Hansraj College")


def test_roll_numbers_sort_as_numbers_and_group_names_print_like_the_timetable() -> None:
    rolls = ["21/10", "21/2", "21/1", "20/99"]
    assert sorted(rolls, key=roll_key) == ["20/99", "21/1", "21/2", "21/10"]
    assert group_text("practical", "Group A") == ("Practical Group 1", "A")
    assert group_text("practical", "Section A G2") == ("Section A, Practical Group 2", "B")
    assert group_text("tutorial", "Tut 3") == ("Tutorial Group 3", "")
    assert group_text("tutorial", "Section B Tut 1") == ("Section B, Tutorial Group 1", "")
    assert group_text("lecture", "Whole class") == ("Whole class", "")
    assert group_text("lecture", "Section A") == ("Section A", "")


# ---------------------------------------------------------------- building a sheet
def sheet_bytes(rows: list[dict[str, str]]) -> bytes:
    heads = list(dict.fromkeys(k for r in rows for k in r))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(heads)
    for r in rows:
        w.writerow([r.get(h, "") for h in heads])
    return out.getvalue().encode("utf-8")


def mcom_rows(extra_other: int = 2, plus: dict[str, int] | None = None) -> list[dict[str, str]]:
    """A student per seat of every code of both classes (DOC), plus a few students of another
    college on each code of the 2-year class. `plus` adds DOC students to a code of the 2-year class."""
    rows: list[dict[str, str]] = []
    n = 0
    for (prog, sem), codes in CODES.items():
        for code, count in codes.items():
            section = "S3" if code.startswith("S3") else code[0]
            keys = [k for k in KEYS if k in code[len(section) :]]
            extra = (plus or {}).get(code, 0) if prog == "DM2" else 0
            other = extra_other if prog == "DM2" and code.startswith("A") else 0
            for i in range(count + extra + other):
                n += 1
                rows.append(
                    {
                        "Programme": prog,
                        "Semester": str(sem),
                        "Roll no.": f"{prog}-{n:04d}",
                        "Name": f"Student {n:03d}",
                        "College enrolled": OTHER if i >= count + extra else DOC,
                        "Section": section,
                        "Electives": ", ".join(keys),
                    }
                )
    return rows


def run(c: TestClient, version: int, data: bytes, class_id: int | None = None) -> Report:
    sheet = svc.read_sheet("students.csv", data)
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        return svc.generate(ses, version, sheet, class_id)


def add_practical(c: TestClient, s: dict[str, Any]) -> None:
    """A practical for elective F4 in two lecture groups (the same shape as the grouping tests)."""
    t0, t1 = s["teachers"][0], s["teachers"][1]
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]

    def aud(*sections: str) -> dict[str, Any]:
        return {
            "any": [
                {"cohort": two, "electives": ["F4"], "sections": list(sections)},
                {"cohort": one, "electives": ["F4"], "sections": list(sections)},
            ]
        }

    body = {
        "course_id": s["courses"]["F4"],
        "audience": {
            "any": [{"cohort": two, "electives": ["F4"]}, {"cohort": one, "electives": ["F4"]}]
        },
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {
                        "name": "Section A",
                        "periods_per_week": 3,
                        "teacher_ids": [t0],
                        "audience": aud("A"),
                    },
                    {
                        "name": "Group 2",
                        "periods_per_week": 3,
                        "teacher_ids": [t1],
                        "audience": aud("B", "S3"),
                    },
                ],
            },
            {
                "kind": "practical",
                "chain_batches": True,
                "auto_group": {
                    "mode": "parts",
                    "parts": 2,
                    "scope": "lecture_batch",
                    "mix_cohorts": True,
                    "cabin": False,
                    "teacher_source": "lecture",
                    "periods": 1,
                },
                "batches": [],
            },
        ],
    }
    r = c.post(f"/api/terms/{s['term']}/offerings", json=body)
    assert r.status_code == 201, r.text


def mcom_world(c: TestClient) -> tuple[dict[str, Any], int]:
    s = two_classes(c)
    add_practical(c, s)
    add_halls(c, (200, 120, 60, 60, 60))
    vid = c.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft"}).json()["id"]
    r = c.post("/api/solver/jobs", json={"version_id": vid, "budget_seconds": 8})
    assert r.status_code == 201, r.text
    job = wait(c, r.json()["id"], timeout=120)
    assert job["status"] == "done", job
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0, job
    return s, job["version_id"]


def lines_of(report: Report, name: str) -> list[Any]:
    return next(b for b in report.blocks if b.name == name).lines


# ---------------------------------------------------------------- the M.Com term
def test_every_student_gets_one_group_per_course_and_no_clash(
    admin: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _s, vid = mcom_world(admin)
    assert clashes_of(admin, vid) == []  # the validator's view
    rows = mcom_rows()
    with caplog.at_level("DEBUG"):
        report = run(admin, vid, sheet_bytes(rows))
    assert "Student 0" not in caplog.text and "DM2-0" not in caplog.text  # nothing logged
    sm = report.summary
    doc_rows = [r for r in rows if r["College enrolled"] == DOC]
    assert sm["students_read"] == len(rows) and sm["matched"] == len(rows)
    assert sm["not_matched"] == 0 and report.not_matched == []
    assert sm["matched_doc"] == len(doc_rows) and sm["matched_other_college"] == len(rows) - len(
        doc_rows
    )
    # 1. no clash for any student, and every session was placed
    assert sm["clashes"] == 0 and sm["students_with_unplaced_sessions"] == 0
    assert sm["students_checked"] == len(rows)
    # 2. every student is in exactly one practical group per practical course (and one tutorial)
    assert sm["group_problems"] == 0 and sm["groups_over_limit"] == 0
    for block in report.blocks:
        prac = [c for c in block.columns if c.kind == "practical"]
        assert len(prac) == 1  # the F4 practical
        for ln in block.lines:
            if not ln.doc:
                continue
            assert ln.clash == "OK" and ln.group_check == "OK"
            has_f4 = "F4" in ln.electives.split()
            group, when = ln.cells.get(prac[0].key, ("", ""))
            assert bool(group) == has_f4 and " + " not in group
            if has_f4:
                assert (
                    group.endswith(("(A)", "Practical Group 1", "Practical Group 2"))
                    or "Practical Group" in group
                )
                assert ln.letters in ("A", "B") and when
            tut = [c for c in block.columns if c.kind == "tutorial"]
            assert len(tut) == 1 and ln.cells[tut[0].key][0].startswith(
                ("Tutorial Group", "Section")
            )
    # 3. group sizes equal the database: the app's size is the sessions' headcount, the found
    #    count is the sheet's DOC students; they agree for every lecture, tutorial and practical
    assert report.groups
    for g in report.groups:
        assert g.found == g.app_size, (g.course, g.kind, g.group)
    # 4. other-college students: their own rows, lectures only
    others = [ln for b in report.blocks for ln in b.lines if not ln.doc]
    assert others and all(ln.letters == OTHER_COLLEGE for ln in others)
    for ln in others:
        assert {v[0] for k, v in ln.cells.items() if k[1] in ("tutorial", "practical")} == {
            OTHER_COLLEGE
        }
        assert ln.group_check == "Not applicable"
    # the cut code (40 students) was split in two parts of 20: the first 20 by roll number are in
    # the first part, and the groups differ
    two = lines_of(report, "DM2 Sem III")
    cut = sorted(
        (ln for ln in two if ln.code == "BF3F5" and ln.doc), key=lambda ln: roll_key(ln.roll)
    )
    tut_key = next(k for k in report.blocks[0].columns if k.kind == "tutorial").key
    first = {ln.cells[tut_key][0] for ln in cut[:20]}
    second = {ln.cells[tut_key][0] for ln in cut[20:]}
    assert len(first) == 1 and len(second) == 1 and first != second
    # 5. the workbook: sheets, privacy note, names kept as text
    rows[0]["Name"] = "=SUM(1+1)"
    wb = load_workbook(io.BytesIO(to_xlsx(run(admin, vid, sheet_bytes(rows)), "Draft")))
    assert wb.sheetnames[0] == "Read me" and {"Groups", "Differences", "Not matched"} <= set(
        wb.sheetnames
    )
    readme = " ".join(str(c.value) for row in wb["Read me"].iter_rows() for c in row if c.value)
    assert "PRIVATE" in readme and "Students with a clash: 0" in readme and "roll number" in readme
    students = wb[wb.sheetnames[1]]
    assert students["B2"].data_type == "s" and students["B2"].value == "=SUM(1+1)"
    assert students.cell(row=1, column=10).value == "Clash check"


def test_a_clash_made_by_moving_one_session_is_found_and_the_validator_agrees(
    admin: TestClient,
) -> None:
    s, vid = mcom_world(admin)
    placed = {p["session_id"]: p for p in admin.get(f"/api/versions/{vid}/placements").json()}
    comps = admin.get(f"/api/offerings/{s['offering']['id']}").json()["components"]
    lecture = next(cm for cm in comps if cm["kind"] == "lecture")["batches"][0]["sessions"][0]
    tut_batch = next(cm for cm in comps if cm["kind"] == "tutorial")["batches"][0]
    tut = tut_batch["sessions"][0]
    target = placed[lecture["id"]]
    before = run(admin, vid, sheet_bytes(mcom_rows()))
    assert before.summary["clashes"] == 0
    r = admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {
                    "session_id": tut["id"],
                    "day": target["day"],
                    "start_period": target["start_period"],
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert clashes_of(admin, vid)  # the validator sees it too
    after = run(admin, vid, sheet_bytes(mcom_rows()))
    flagged = [ln for b in after.blocks for ln in b.lines if ln.clash.startswith("Clash")]
    assert after.summary["clashes"] == len(flagged) >= 1
    # every student of the moved tutorial group has the F3 lecture and is flagged, and no one else
    group_size = tut_batch["headcount"]
    assert len(flagged) == group_size
    assert all("F3" in ln.electives.split() for ln in flagged)
    assert all(
        "DC F3" in ln.clash and "tutorial" in ln.clash and "lecture" in ln.clash for ln in flagged
    )


def test_a_different_count_is_reported_not_invented(admin: TestClient) -> None:
    _s, vid = mcom_world(admin)
    # one extra DOC student on the cut code (40 seats), two missing from a whole code, one student
    # with a combination the app does not have
    rows = mcom_rows(plus={"BF3F5": 1})
    drop = [
        r["Roll no."]
        for r in rows
        if r["Programme"] == "DM2" and r["Section"] == "A" and r["Electives"] == "F3, F4, H3"
    ][:2]
    rows = [r for r in rows if r["Roll no."] not in drop]
    rows.append(
        {
            "Programme": "DM2",
            "Semester": "3",
            "Roll no.": "DM2-9999",
            "Name": "Student 999",
            "College enrolled": DOC,
            "Section": "A",
            "Electives": "F4, H3",
        }
    )
    report = run(admin, vid, sheet_bytes(rows))
    why = {n.name: n.reason for n in report.not_matched}
    assert len(report.not_matched) == 2
    assert "is not in" in why["Student 999"]  # the code AF4H3 does not exist
    seat = next(r for n, r in why.items() if n != "Student 999")
    assert "41 students" in seat and "40 seats" in seat  # the cut code has exactly 40 seats
    diffs = {d.what: d for d in report.differences}
    assert diffs["Code BF3F5"].app_size == 40 and diffs["Code BF3F5"].doc == 41
    assert diffs["Code AF3F4H3"].app_size == 14 and diffs["Code AF3F4H3"].doc == 12
    # a whole code with fewer students is still fully grouped
    short = [ln for ln in lines_of(report, "DM2 Sem III") if ln.code == "AF3F4H3" and ln.doc]
    assert len(short) == 12 and all(ln.group_check == "OK" for ln in short)
    assert report.summary["differences"] == 2 and report.summary["not_matched"] == 2


def test_the_tool_reads_a_class_from_a_sheet_without_programme_columns(
    admin: TestClient,
) -> None:
    s, vid = mcom_world(admin)
    two = s["cohorts"]["two"]
    rows = [
        {k: v for k, v in r.items() if k not in ("Programme", "Semester")}
        for r in mcom_rows()
        if r["Programme"] == "DM2"
    ]
    with pytest.raises(svc.StudentGroupsError, match="say which class"):
        run(admin, vid, sheet_bytes(rows))
    report = run(admin, vid, sheet_bytes(rows), class_id=two)
    assert report.summary["not_matched"] == 0 and [b.name for b in report.blocks] == ["DM2 Sem III"]


def test_the_command_line_tool_is_read_only_and_prints_counts_only(
    admin: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _s, vid = mcom_world(admin)
    live = admin.app.state.db.path  # type: ignore[attr-defined]
    copy = tmp_path / "copy.db"
    src, dst = sqlite3.connect(live), sqlite3.connect(copy)
    src.backup(dst)
    src.close()
    dst.close()
    sheet = tmp_path / "students.csv"
    sheet.write_bytes(sheet_bytes(mcom_rows()))
    before = hashlib.sha256(copy.read_bytes()).hexdigest()
    listing = sorted(p.name for p in tmp_path.iterdir())
    script = Path(__file__).resolve().parents[2] / "scripts" / "student_groups.py"
    spec = importlib.util.spec_from_file_location("student_groups_cli", script)
    assert spec and spec.loader
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    out = tmp_path / "groups.xlsx"
    code = cli.main(
        ["--db", str(copy), "--version", str(vid), "--sheet", str(sheet), "--out", str(out)]
    )
    shown = capsys.readouterr()
    assert code == 0 and out.stat().st_size > 5000
    assert "clashes: 0" in shown.out and "not_matched: 0" in shown.out
    assert "Student 0" not in shown.out + shown.err and "DM2-0" not in shown.out + shown.err
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == before  # the database was not touched
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([*listing, "groups.xlsx"])
    # a missing class sheet is a plain message, not a trace
    sheet.write_bytes(
        sheet_bytes([{k: v for k, v in r.items() if k != "Programme"} for r in mcom_rows()])
    )
    code = cli.main(
        ["--db", str(copy), "--version", str(vid), "--sheet", str(sheet), "--out", str(out)]
    )
    assert code == 1 and "say which class" in capsys.readouterr().err


# ---------------------------------------------------------------- a class without student codes
def test_a_class_with_sections_only_is_split_by_roll_number(admin: TestClient) -> None:
    s = small_plain_term(admin, (45, 35))
    version = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "V"}).json()["id"]
    r = admin.post("/api/solver/jobs", json={"version_id": version, "budget_seconds": 8})
    job = wait(admin, r.json()["id"], timeout=120)
    assert job["status"] == "done" and job["summary"]["unplaced"] == 0, job
    ver = job["version_id"]
    rows = []
    for section, n in (("A", 45), ("B", 35)):
        for i in range(n):
            # the roll numbers do not sort like the order of the sheet
            rows.append(
                {
                    "Roll no.": f"M{(1000 - i) if section == 'A' else (2000 + i)}",
                    "Name": f"Student {section}{i:02d}",
                    "Section": section,
                }
            )
    report = run(admin, ver, sheet_bytes(rows), class_id=s["cohort"])
    sm = report.summary
    assert sm["matched"] == 80 and sm["not_matched"] == 0 and sm["clashes"] == 0
    assert sm["group_problems"] == 0 and sm["groups_over_limit"] == 0
    lines = lines_of(report, report.blocks[0].name)
    # halves of a section of 45 are 23 and 22: the first 23 by roll number are in Group A
    sec_a = sorted((ln for ln in lines if ln.section == "A"), key=lambda ln: roll_key(ln.roll))
    assert [ln.letters for ln in sec_a] == ["A"] * 23 + ["B"] * 22
    sec_b = sorted((ln for ln in lines if ln.section == "B"), key=lambda ln: roll_key(ln.roll))
    assert [ln.letters for ln in sec_b] == ["A"] * 18 + ["B"] * 17
    for g in report.groups:
        assert g.found == g.app_size, (g.course, g.group)
    prac = [g for g in report.groups if g.kind == "practical"]
    assert sorted(g.group for g in prac) == ["Practical Group 1", "Practical Group 2"]
    # no sheet, no rows: a class with no students on the sheet is not printed at all
    only_a = run(admin, ver, sheet_bytes([r for r in rows if r["Section"] == "A"]), s["cohort"])
    assert only_a.summary["matched"] == 45 and len(only_a.blocks) == 1


def test_a_sheet_without_a_section_column_is_refused_in_plain_words() -> None:
    with pytest.raises(svc.StudentGroupsError, match="Section column"):
        svc.read_sheet("x.csv", b"Roll,Name\n1,Student 001\n")
    with pytest.raises(svc.StudentGroupsError, match="empty"):
        svc.read_sheet("x.csv", b"")


# ---------------------------------------------------------------- other colleges, counted apart
def test_seats_are_the_doc_strength_when_the_app_counts_other_colleges_apart(
    admin: TestClient,
) -> None:
    """The app holds the total (lectures) and, beside it, how many are from other colleges; the
    seats of a group and the Differences sheet use the department's own students only."""
    s = two_classes(admin)
    two = s["cohorts"]["two"]
    detail = admin.get(f"/api/cohorts/{two}").json()
    gs = next(g for g in detail["group_sets"] if g["kind"] == "combinations")
    rows = []
    for g in gs["groups"]:
        extra = 2 if g["name"].startswith("A") else 0  # two students of other colleges per A code
        rows.append({"code": g["name"], "strength": g["strength"] + extra, "outside": extra})
    assert admin.put(f"/api/cohorts/{two}/combinations", json={"rows": rows}).status_code == 200
    secs = [  # the section totals follow the codes, as they do in a real class
        {
            "id": x["id"],
            "name": x["name"],
            "strength": x["strength"] + (4 if x["name"] == "A" else 0),
        }
        for x in detail["sections"]
    ]
    assert admin.put(f"/api/cohorts/{two}/sections", json={"sections": secs}).status_code == 200
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft"}).json()["id"]
    report = run(admin, vid, sheet_bytes(mcom_rows(extra_other=2)))
    assert report.differences == []  # before this, the app's total made nearly every code differ
    assert report.summary["not_matched"] == 0
    assert report.summary["matched_other_college"] == 2 * 2  # two A codes, two students each
    # the seats of every tutorial group equal the department's students found in it
    for g in report.groups:
        if g.kind == "tutorial":
            assert g.found == g.app_size, (g.course, g.group)
    # a sheet with one DOC student fewer in a code is a real difference of one
    short = mcom_rows(extra_other=2)
    drop = next(
        r
        for r in short
        if r["Programme"] == "DM2"
        and r["College enrolled"] == DOC
        and r["Section"] == "A"
        and r["Electives"] == "F3, F5"
    )
    short.remove(drop)
    again = run(admin, vid, sheet_bytes(short))
    assert [(d.what, d.app_size, d.doc) for d in again.differences] == [("Code AF3F5", 12, 11)]


# ---------------------------------------------------------------- the review's findings (round 2)
def plain_draft(c: TestClient) -> tuple[dict[str, Any], int]:
    """A class with two sections and no student codes (45 and 35), an unsolved draft timetable."""
    s = small_plain_term(c, (45, 35))
    vid = c.post(f"/api/terms/{s['term']}/versions", json={"name": "V"}).json()["id"]
    return s, vid


def plain_sheet(rows: list[tuple[str, str, str, str, str]]) -> bytes:
    """(roll, name, section, college, time) rows of a sheet for the class without codes."""
    return sheet_bytes(
        [
            {"Roll no.": r, "Name": n, "Section": sec, "College": col, "Timestamp": t}
            for r, n, sec, col, t in rows
        ]
    )


def test_a_student_is_told_apart_by_roll_and_college_and_every_replaced_answer_is_listed(
    admin: TestClient,
) -> None:
    """Finding 1: the same roll in two colleges, and rolls written NA, 0 or left blank, are
    different students; a later answer replaces an earlier one and the earlier one is listed; a
    later answer that cannot be read is listed too, and the earlier one is not used instead."""
    s, vid = plain_draft(admin)
    other = "Demo College of Arts"
    early, late = "2026-01-01 10:00:00", "2026-01-02 10:00:00"
    rows = [
        ("R1", "Student 01", "A", DOC, ""),
        ("R1", "Student 02", "A", other, ""),
        ("NA", "Student 03", "A", DOC, ""),
        ("N/A", "Student 04", "A", DOC, ""),
        ("", "Student 05", "A", DOC, ""),
        ("0", "Student 06", "A", DOC, ""),
        ("-", "Student 07", "A", DOC, ""),
        ("R2", "Student 08 first", "A", DOC, early),
        ("R2", "Student 08 later", "B", DOC, late),
        ("R3", "Student 09 first", "A", DOC, early),
        ("R3", "Student 09 later", "Z", DOC, late),
    ]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    sm = report.summary
    kinds = {n.name: n.kind for n in report.not_matched}
    assert sm["students_read"] == len(rows)
    assert sm["matched"] + sm["not_matched"] + sm["replaced"] == sm["students_read"]
    assert (sm["matched_doc"], sm["matched_other_college"]) == (7, 1)
    assert sm["not_matched"] == 1 and kinds["Student 09 later"] == "not_matched"
    assert sm["replaced"] == 2 and kinds["Student 08 first"] == "replaced"
    assert kinds["Student 09 first"] == "replaced"
    why = {n.name: n.reason for n in report.not_matched}
    assert "replaced by a later answer for this roll" in why["Student 08 first"]
    assert "could not be read" in why["Student 09 first"]
    assert "Student 09 first" not in [ln.name for b in report.blocks for ln in b.lines]
    names = [ln.name for b in report.blocks for ln in b.lines]
    assert {"Student 01", "Student 02", "Student 03", "Student 04", "Student 05"} <= set(names)
    assert "Student 08 later" in names and "Student 08 first" not in names


def test_students_without_a_timestamp_who_share_a_roll_are_merged_and_listed(
    admin: TestClient,
) -> None:
    s, vid = plain_draft(admin)
    rows = [("R1", "Student 01", "A", DOC, ""), ("R1", "Student 01 again", "A", DOC, "")]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    assert report.summary["matched"] == 1 and report.summary["replaced"] == 1
    assert report.summary["students_read"] == 2
    assert "same roll" in report.not_matched[0].reason


def test_a_section_the_sheet_has_no_student_for_is_a_difference_of_zero(
    admin: TestClient,
) -> None:
    """Finding 2: only section A is on the sheet; section B (35 students) is reported."""
    s, vid = plain_draft(admin)
    rows = [(f"M{i:03d}", f"Student {i:03d}", "A", DOC, "") for i in range(45)]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    diffs = {d.what: d for d in report.differences}
    assert diffs["Section B"].app_size == 35 and diffs["Section B"].doc == 0
    assert "fewer students" in diffs["Section B"].note
    assert "Section A" not in diffs
    wb = load_workbook(io.BytesIO(to_xlsx(report, "V")))
    readme = " ".join(str(c.value) for row in wb["Read me"].iter_rows() for c in row if c.value)
    assert "counts match the app's for every" not in readme
    full = [(f"M{i:03d}", f"Student {i:03d}", "A", DOC, "") for i in range(45)]
    full += [(f"N{i:03d}", f"Student B{i:03d}", "B", DOC, "") for i in range(35)]
    ok = run(admin, vid, plain_sheet(full), s["cohort"])
    assert ok.differences == []
    wb = load_workbook(io.BytesIO(to_xlsx(ok, "V")))
    assert "match the app's for every" in " ".join(
        str(c.value) for row in wb["Differences"].iter_rows() for c in row if c.value
    )


def test_a_code_with_no_student_and_a_cut_code_with_too_few_are_reported(
    admin: TestClient,
) -> None:
    """Findings 2 and 3 on the M.Com term: a code nobody on the sheet has is a difference of 0;
    a cut code (40 seats in two parts of 20) with 25 DOC students on the sheet spreads them over
    the parts in proportion (13 and 12) instead of filling the first part and leaving the second
    empty, and the Differences sheet says so."""
    s = two_classes(admin)
    add_practical(admin, s)
    add_halls(admin, (200, 120, 60, 60, 60))
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft"}).json()["id"]
    rows = [
        r
        for r in mcom_rows(extra_other=0)
        if not (r["Programme"] == "DM2" and r["Section"] == "A" and r["Electives"] == "F3, F5")
    ]
    cut = [r for r in rows if r["Programme"] == "DM2" and r["Section"] == "B"]
    cut = [r for r in cut if r["Electives"] == "F3, F5"]
    assert len(cut) == 40
    drop = {r["Roll no."] for r in cut[25:]}
    rows = [r for r in rows if r["Roll no."] not in drop]
    report = run(admin, vid, sheet_bytes(rows))
    diffs = {d.what: d for d in report.differences}
    assert (diffs["Code AF3F5"].app_size, diffs["Code AF3F5"].doc) == (12, 0)
    assert "fewer students" in diffs["Code AF3F5"].note
    assert (diffs["Code BF3F5"].app_size, diffs["Code BF3F5"].doc) == (40, 25)
    assert "in proportion" in diffs["Code BF3F5"].note
    two = lines_of(report, "DM2 Sem III")
    mine = [ln for ln in two if ln.code == "BF3F5"]
    tut = next(c for c in report.blocks[0].columns if c.kind == "tutorial").key
    sizes = sorted(
        [sum(1 for ln in mine if ln.cells[tut][0] == g) for g in {ln.cells[tut][0] for ln in mine}]
    )
    assert sizes == [12, 13]


def test_college_names_for_the_department_and_for_other_colleges() -> None:
    """Finding 4: more spellings of the department; a name that mentions another college is not
    the department's; a name that is neither is reported as unrecognised."""
    for name in (
        "Delhi School of Economics",
        "DSE",
        "D.S.E.",
        "FCB",
        "Faculty of Commerce and Business",
        "Faculty of Commerce & Business",
        "Dept. of Commerce DSE",
        "Department of Commerce, Delhi School of Economics",
    ):
        assert is_doc(name), name
        assert college_verdict(name) == "doc", name
    for name in ("Deptt. of Commerce", "Dep. of Commerce", "Dept of Commerce", "DEPT OF COMMERCE"):
        assert is_doc(name), name
    for name in (
        "Demo College (Department of Commerce)",
        "Dept Of Commerce, Demo College",
        "DOC - Demo College",
        "Deptt. of Commerce, Demo College of Arts",
    ):
        assert not is_doc(name), name
        assert college_verdict(name) == "other", name
    assert not is_doc("Dept. of Commerce, Demo College of Arts")
    assert college_verdict("Dept. of Commerce, Demo College of Arts") == "other"
    assert college_verdict("Demo College of Arts") == "other"
    assert college_verdict("") == "doc"
    assert college_verdict("Mystery") == "unrecognised"
    assert not is_doc("Mystery")


def test_an_unrecognised_college_is_counted_as_other_and_listed_for_the_owner(
    admin: TestClient,
) -> None:
    s, vid = plain_draft(admin)
    rows = [
        ("1", "Student 01", "A", "Delhi School of Economics", ""),
        ("2", "Student 02", "A", "Demo College of Arts", ""),
        ("3", "Student 03", "A", "Mystery", ""),
        ("4", "Student 04", "A", "Mystery", ""),
    ]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    assert report.colleges["Delhi School of Economics"] == (1, "doc")
    assert report.colleges["Demo College of Arts"] == (1, "other")
    assert report.colleges["Mystery"] == (2, "unrecognised")
    sm = report.summary
    assert (sm["matched_doc"], sm["matched_other_college"], sm["college_unrecognised"]) == (1, 3, 2)
    notes = [n for n in report.not_matched if n.kind == "note"]
    assert sorted(n.name for n in notes) == ["Student 03", "Student 04"]
    assert "unrecognised, counted as other college" in notes[0].reason
    assert sm["not_matched"] == 0  # a note is not a student without groups
    wb = load_workbook(io.BytesIO(to_xlsx(report, "V")))
    readme = " ".join(str(c.value) for row in wb["Read me"].iter_rows() for c in row if c.value)
    assert "Mystery: 2 (unrecognised, counted as other college)" in readme


def test_group_names_print_as_the_timetable_prints_them() -> None:
    """Finding 5: the section is added when the group name has none, a class called "BA" does not
    eat part of another word, and the two sections' "Group A" are told apart."""
    sec_a = {"any": [{"cohort": 1, "sections": ["A"]}]}
    sec_b = {"any": [{"cohort": 1, "sections": ["B"]}]}
    names = ("BA",)
    assert group_text("practical", "Group A", names, sec_a) == ("Section A, Practical Group 1", "A")
    assert group_text("practical", "Group A", names, sec_b) == ("Section B, Practical Group 1", "A")
    assert group_text("tutorial", "BA Tut 2", names, sec_b) == ("Section B, Tutorial Group 2", "")
    # whole words only: "BA" inside "BAT" is left alone; a name with its own section is kept
    assert group_text("tutorial", "Section A Tut 1", names, sec_b) == (
        "Section A, Tutorial Group 1",
        "",
    )
    two = {"any": [{"cohort": 1, "sections": ["A", "B"]}]}
    assert group_text("tutorial", "Tut 3", names, two)[0] == "Sections A+B, Tutorial Group 3"
    assert group_text("tutorial", "Tut 3", names, None)[0] == "Tutorial Group 3"


def test_a_timetable_that_is_not_fully_placed_is_said_so_everywhere(admin: TestClient) -> None:
    """Finding 6: the headers, the summary and the Read me say how many students and sessions are
    not checked; the web route also sends the college counts."""
    s, vid = plain_draft(admin)
    rows = [("1", "Student 01", "A", DOC, ""), ("2", "Student 02", "A", "Mystery", "")]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    assert report.summary["students_with_unplaced_sessions"] == 2
    assert report.summary["sessions_unplaced"] > 0
    wb = load_workbook(io.BytesIO(to_xlsx(report, "V")))
    readme = " ".join(str(c.value) for row in wb["Read me"].iter_rows() for c in row if c.value)
    assert "this timetable is incomplete" in readme and "not a guarantee" in readme
    r = admin.post(
        f"/api/terms/{s['term']}/student-groups?version={vid}&cohort_id={s['cohort']}",
        files={"file": ("students.csv", plain_sheet(rows), "text/csv")},
    )
    assert r.status_code == 200, r.text
    assert r.headers["X-Students-Unplaced"] == "2"
    assert int(r.headers["X-Sessions-Unplaced"]) == report.summary["sessions_unplaced"]
    assert r.headers["X-Students-With-Clash"] == "0"
    assert (r.headers["X-Students-Doc"], r.headers["X-Students-Other-College"]) == ("1", "1")
    assert r.headers["X-Students-Unrecognised-College"] == "1"
    assert "Mystery" in unquote(r.headers["X-Colleges"])
    big = admin.post(
        f"/api/terms/{s['term']}/student-groups?version={vid}&cohort_id={s['cohort']}",
        files={"file": ("students.csv", b"x" * (25 * 1024 * 1024 + 5), "text/csv")},
    )
    assert big.status_code == 400 and "25 MB" in big.text


def test_the_command_line_leaves_nothing_beside_the_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Finding 7: a database in write-ahead mode is read without making -wal or -shm files, and
    the folder listing is the same afterwards."""
    script = Path(__file__).resolve().parents[2] / "scripts" / "student_groups.py"
    spec = importlib.util.spec_from_file_location("student_groups_cli2", script)
    assert spec and spec.loader
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    db = tmp_path / "copy.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE a (x INTEGER)")
    con.execute("INSERT INTO a VALUES (7)")
    con.commit()
    con.close()
    before = sorted(p.name for p in tmp_path.iterdir())
    with cli.open_readonly(db) as session:
        assert session.connection().exec_driver_sql("SELECT x FROM a").scalar() == 7
        with pytest.raises(Exception, match=r"readonly|read-only|query_only"):
            session.connection().exec_driver_sql("INSERT INTO a VALUES (8)")
    assert sorted(p.name for p in tmp_path.iterdir()) == before == ["copy.db"]
    capsys.readouterr()


def test_a_sheet_with_one_cell_far_away_is_refused_before_it_is_read() -> None:
    """Finding 8: one cell at row 200000 would be read as a table of millions of cells."""
    from openpyxl import Workbook

    from saarini.io import tables

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = "Section"
    ws.cell(row=200000, column=70, value="x")
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ValueError, match="too large"):
        tables.read_any("big.xlsx", buf.getvalue())
    wide = Workbook()
    ws = wide.active
    assert ws is not None
    ws.cell(row=1, column=90, value="x")
    buf = io.BytesIO()
    wide.save(buf)
    with pytest.raises(ValueError, match="too large"):
        tables.read_any("wide.xlsx", buf.getvalue())
    ok = Workbook()
    ws = ok.active
    assert ws is not None
    ws.append(["Roll no.", "Section"])
    ws.append(["1", "A"])
    ws.append([2, "B"])
    buf = io.BytesIO()
    ok.save(buf)
    got = tables.read_any("ok.xlsx", buf.getvalue())
    assert [(s.name, s.rows) for s in got] == [
        ("Sheet", [["Roll no.", "Section"], ["1", "A"], ["2", "B"]])
    ]


def test_small_things_seats_round_half_up_and_odd_digits_never_raise() -> None:
    """Finding 9: whole seats round half up (2.5 is 3, not 2); roll numbers with odd digits sort."""
    assert [half_up(x) for x in (0.5, 1.5, 2.5, 3.49, -1.0)] == [1, 2, 3, 3, 0]
    assert sorted(["21/2\u00b2", "21/1", "21/10"], key=roll_key)  # a superscript never raises
    assert roll_key("A\u00b2B3") and roll_key("\u0663")  # other digits compare too


def test_blank_rolls_come_last_and_the_read_me_says_so(admin: TestClient) -> None:
    s, vid = plain_draft(admin)
    rows = [
        ("", "Student 01", "A", DOC, ""),
        ("M2", "Student 02", "A", DOC, ""),
        ("M1", "Student 03", "A", DOC, ""),
    ]
    report = run(admin, vid, plain_sheet(rows), s["cohort"])
    names = [ln.name for ln in lines_of(report, report.blocks[0].name)]
    assert names == ["Student 03", "Student 02", "Student 01"]
    wb = load_workbook(io.BytesIO(to_xlsx(report, "V")))
    readme = " ".join(str(c.value) for row in wb["Read me"].iter_rows() for c in row if c.value)
    assert "no roll number" in readme and "come last" in readme


def test_a_student_of_another_college_is_not_rejected_for_a_blank_practical_group() -> None:
    """Finding 9: they take no seat in a practical group, so the column is not needed."""
    sections = (SectionDef(1, "A", 10, 1),)
    halves = GroupSetDef(
        7,
        "Practical halves",
        "practical",
        "per_section",
        (GroupDef(71, "Group A", 1, 5), GroupDef(72, "Group B", 1, 4)),
    )
    cohort = CohortDef(1, "BA Sem I", 10, sections, (halves,))
    rows = [
        StudentRow(0, "1", "Student 1", DOC, 1, "A", (), None, "Group A"),
        StudentRow(1, "2", "Student 2", OTHER, 1, "A", (), None, ""),
        StudentRow(2, "3", "Student 3", DOC, 1, "A", (), None, ""),
    ]
    report = build_report([ClassInput(cohort)], [], rows, lambda d, s, n: "")
    assert report.summary["matched_other_college"] == 1
    assert [n.name for n in report.not_matched] == ["Student 3"]  # a DOC student still needs one
