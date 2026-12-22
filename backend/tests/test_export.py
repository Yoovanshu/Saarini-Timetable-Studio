"""Export (Phase 6): the printable document model, the Excel workbook, the PDF, and the API.

Structural "golden" checks: every hall fits on one page, double periods merge (or repeat in the
office format), long audience lists get a "+N" and a footnote, drafts carry a watermark and a
title mark, the layout follows Appendix B, and the files open with standard readers."""

from __future__ import annotations

import io
import time
import zipfile

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from saarini.domain.export_doc import (
    ExportInput,
    GridPage,
    HallText,
    Options,
    PeriodCol,
    Placement,
    SessionText,
    build_pages,
    cell_lines,
)
from saarini.io.export_excel import write_workbook
from saarini.io.export_pdf import write_pdf
from tests.test_versions import demo_term

PERIODS = tuple(
    PeriodCol(i, f"P{i}", f"{7 + i}:25", f"{8 + i}:20", hard_break_after=i == 4)
    for i in range(1, 9)
)


def session(sid: int, duration: int = 1, **kw: object) -> SessionText:
    base: dict[str, object] = dict(
        id=sid, code=f"DC {sid}", short=f"Demo Course {sid}", course=f"Demo Course {sid}",
        tag="L", batch="", teachers=(f"Dr D{sid:03}",), teachers_full=(f"Dr Demo {sid:03}",),
        teacher_ids=(sid,), classes=("DMBA Sem I",), class_ids=(1,), audience="DMBA Sem I",
        audience_full="DMBA Sem I", whole_class=True, headcount=50, duration=duration,
        component="Lecture",
    )  # fmt: skip
    base.update(kw)
    return SessionText(**base)  # type: ignore[arg-type]


def make_input(
    sessions: list[SessionText], placements: list[Placement], draft: bool = True
) -> ExportInput:
    return ExportInput(
        days=(0, 1, 2, 3, 4),
        periods=PERIODS,
        sessions={s.id: s for s in sessions},
        placements=placements,
        halls=[
            HallText(1, "Hall 1", "Main", True, 80),
            HallText(2, "Hall 2", "Annexe", False, 40),
        ],
        classes=[(1, "DMBA Sem I")],
        teachers=[(s.teacher_ids[0], s.teachers_full[0]) for s in sessions],
        header_lines=["UNIVERSITY OF DEMO", "DEPARTMENT OF DEMOS"],
        title="TIME TABLE - JULY, 2026 TO DECEMBER 2026",
        signatory_lines=["Name", "Designation"],
        version_label="Draft 1",
        is_draft=draft,
        generated_on="01 Oct 2026",
    )


def test_cell_text_follows_the_default_template() -> None:
    s = session(1, batch="G1", classes=("DMBA Sem I", "DMBA Sem II"))
    lines, note = cell_lines(s, "hall", "Hall 1", Options())
    assert (
        lines == ["DMBA Sem I, DMBA Sem II", "DC 1: Demo Course 1 (G1)", "Dr Demo 001"]
        and note is None
    )
    lines, _ = cell_lines(s, "day", "Hall 1", Options())
    assert lines[-1] == "Hall 1"  # the hall appears in non-hall views
    lines, _ = cell_lines(s, "class", "Hall 1", Options(include_teachers=False))
    assert lines == ["DC 1: Demo Course 1 (G1)", "Hall 1"]  # no class line in class views


def test_long_audiences_are_cut_with_a_footnote() -> None:
    tracks = ", ".join(f"DMCOM{i} Sem III, Section A" for i in range(1, 9))
    s = session(1, whole_class=False, audience=tracks, audience_full=tracks)
    page = build_pages(make_input([s], [Placement(1, 0, 1, 1)]), Options(views=("hall",)))[0]
    text = page.cells[0].items[0].lines[0]  # type: ignore[union-attr]
    assert "+" in text and "[1]" in text and len(text) < 90
    assert page.footnotes == [tracks]  # type: ignore[union-attr]


def test_student_codes_and_taking_never_reach_a_cell() -> None:
    aud = "DMCOM Sem III, taking I3 + DMCOM2 Sem I, Combos: AAF, AAG, AAH +3"
    s = session(1, whole_class=False, audience=aud, audience_full=aud)
    lines, note = cell_lines(s, "hall", None, Options())
    assert lines[0] == "DMCOM Sem III + DMCOM2 Sem I" and note is None


def test_doubles_merge_or_repeat() -> None:
    inp = make_input([session(1, 2)], [Placement(1, 0, 3, 1)])
    merged = build_pages(inp, Options(views=("hall",)))[0]
    assert [(c.col, c.span) for c in merged.cells] == [(2, 2)]  # type: ignore[union-attr]
    repeated = build_pages(inp, Options(views=("hall",), merge_doubles=False))[0]
    assert [(c.col, c.span) for c in repeated.cells] == [(2, 1), (3, 1)]  # type: ignore[union-attr]


def test_parallel_sessions_share_a_cell() -> None:
    inp = make_input(
        [session(1), session(2, classes=("DMBA Sem II",))],
        [Placement(1, 0, 1, 1), Placement(2, 0, 1, 1)],
    )
    cells = build_pages(inp, Options(views=("hall",)))[0].cells  # type: ignore[union-attr]
    assert len(cells) == 1 and len(cells[0].items) == 2


def test_views_make_one_page_per_entity() -> None:
    inp = make_input([session(1), session(2)], [Placement(1, 0, 1, 1), Placement(2, 1, 2, 2)])
    pages = build_pages(
        inp, Options(views=("hall", "day", "class", "teacher", "list", "workload", "utilisation"))
    )
    assert [p.view for p in pages] == ["hall"] * 2 + ["day"] * 5 + ["class"] + ["teacher"] * 2 + [
        "list",
        "workload",
        "utilisation",
    ]
    hall2 = pages[1]
    assert (
        hall2.heading == "Hall 2, Annexe"
    )  # building shown when not the main one  # type: ignore[union-attr]
    util = pages[-1]
    assert util.rows[0][:5] == ["Hall 1", "Main", 80, 1, 40]  # type: ignore[union-attr]


def test_excel_follows_appendix_b() -> None:
    inp = make_input([session(1, 2)], [Placement(1, 0, 3, 1)])
    opts = Options(views=("hall", "list"))
    wb = load_workbook(io.BytesIO(write_workbook(build_pages(inp, opts), inp, opts)))
    assert wb.sheetnames == ["Hall 1", "Hall 2", "List"]
    ws = wb["Hall 1"]
    assert ws["A1"].value == "UNIVERSITY OF DEMO" and ws["A2"].value == "DEPARTMENT OF DEMOS"
    assert ws["A3"].value == "TIME TABLE - JULY, 2026 TO DECEMBER 2026 (DRAFT)"
    assert ws["A4"].value == "Hall 1"
    assert ws["B5"].value == "8:25-9:20" and ws["I5"].value == "15:25-16:20"  # no leading zero
    assert ws["A6"].value == "Monday"
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert {"A1:I1", "A2:I2", "A3:I3", "A4:I4", "D6:E6"} <= merged  # header rows + the double
    assert "DC 1: Demo Course 1" in ws["D6"].value
    assert ws.freeze_panes == "B6" and ws.print_title_rows == "$1:$5"
    assert ws.page_setup.orientation == "landscape" and ws.page_setup.fitToHeight == 1
    assert ws.sheet_properties.pageSetUpPr is not None
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True
    lst = wb["List"]
    assert [c.value for c in lst[4]][:4] == ["Day", "Start", "End", "Hall"]
    assert [c.value for c in lst[5]][:7] == [
        "Monday",
        "10:25",
        "12:20",
        "Hall 1",
        "Main",
        "DC 1",
        "Demo Course 1",
    ]
    assert lst.auto_filter.ref


def test_excel_match_office_format_repeats_cells_without_colour() -> None:
    inp = make_input([session(1, 2)], [Placement(1, 0, 3, 1)])
    opts = Options(views=("hall",), merge_doubles=False, colour=False, footer_extras=False)
    ws = load_workbook(io.BytesIO(write_workbook(build_pages(inp, opts), inp, opts)))["Hall 1"]
    assert ws["D6"].value == ws["E6"].value
    assert ws["D6"].fill.fgColor.rgb in ("00000000", None) or ws["D6"].fill.fill_type is None
    assert not any("Generated on" in str(c.value) for row in ws.iter_rows() for c in row)


def test_pdf_one_page_per_hall_with_watermark_and_bookmarks() -> None:
    sessions = [session(i, 2 if i % 2 else 1) for i in range(1, 9)]
    placements = [Placement(i, (i - 1) % 5, 1 + (i % 3) * 2, 1 + i % 2) for i in range(1, 9)]
    inp = make_input(sessions, placements)
    opts = Options(views=("hall",))
    data = write_pdf(build_pages(inp, opts), inp, opts)
    r = PdfReader(io.BytesIO(data))
    assert len(r.pages) == 2  # one page per hall
    first = r.pages[0].extract_text()
    for needle in (
        "UNIVERSITY OF DEMO",
        "TIME TABLE - JULY, 2026",
        "(DRAFT)",
        "Hall 1",
        "8:25-9:20",
        "Monday",
        "Page 1 of 2",
        "Generated on 01 Oct 2026, Draft 1",
        "Designation",
    ):
        assert needle in first, needle
    assert "DRAFT" in first and r.outline  # watermark text and bookmarks by view
    final = write_pdf(
        build_pages(make_input(sessions, placements, draft=False), opts),
        make_input(sessions, placements, draft=False),
        opts,
    )
    assert "(DRAFT)" not in PdfReader(io.BytesIO(final)).pages[0].extract_text()
    assert r.pages[0].mediabox.width > r.pages[0].mediabox.height  # landscape
    a3 = write_pdf(
        build_pages(inp, Options(views=("hall",), paper="A3")),
        inp,
        Options(views=("hall",), paper="A3"),
    )
    assert float(PdfReader(io.BytesIO(a3)).pages[0].mediabox.width) > float(
        r.pages[0].mediabox.width
    )


def test_pdf_never_spills_a_crowded_hall_onto_a_second_page() -> None:
    sessions = [
        session(i, teachers=(f"Dr D{i:03}",), classes=(f"DMBA Sem {i}",)) for i in range(1, 25)
    ]
    placements = [Placement(i, 0, 1 + (i % 8), 1) for i in range(1, 25)]  # 3 per cell
    inp = make_input(sessions, placements)
    opts = Options(views=("hall",), hall_ids=(1,))
    r = PdfReader(io.BytesIO(write_pdf(build_pages(inp, opts), inp, opts)))
    assert len(r.pages) == 1


def test_pdf_table_pages_split_across_pages_with_header_repeated() -> None:
    sessions = [session(i) for i in range(1, 121)]
    placements = [Placement(i, i % 5, 1 + (i % 8), 1) for i in range(1, 121)]
    inp = make_input(sessions, placements)
    opts = Options(views=("list",))
    r = PdfReader(io.BytesIO(write_pdf(build_pages(inp, opts), inp, opts)))
    assert len(r.pages) >= 2
    assert all("Course code" in p.extract_text() for p in r.pages)


# ------------------------------------------------------------------ API
def ready_version(admin: TestClient) -> tuple[int, int]:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Plan A"}).json()["id"]
    rows = admin.get(f"/api/terms/{term}/sessions").json()
    halls = [h["id"] for h in admin.get("/api/halls").json()]
    for i, s in enumerate(rows[:6]):
        admin.patch(
            f"/api/versions/{vid}/placements",
            json={
                "ops": [
                    {
                        "session_id": s["id"],
                        "day": i % 5,
                        "start_period": 1 + i,
                        "hall_id": halls[i % len(halls)],
                    }
                ]
            },
        )
    return term, vid


def test_export_api_formats(admin: TestClient) -> None:
    _, vid = ready_version(admin)
    check = admin.get(f"/api/versions/{vid}/export-check").json()
    assert check["is_draft"] is True and "clashes" in check

    pdf = admin.post(
        "/api/exports/timetable",
        json={"version_id": vid, "views": ["hall", "class"], "format": "pdf"},
    )
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert "plan-a-draft.pdf" in pdf.headers["content-disposition"]
    assert len(PdfReader(io.BytesIO(pdf.content)).pages) >= 2

    xlsx = admin.post(
        "/api/exports/timetable",
        json={"version_id": vid, "views": ["list", "workload", "utilisation"], "format": "xlsx"},
    )
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert set(wb.sheetnames) == {"List", "Teacher workload", "Hall utilisation"}

    both = admin.post(
        "/api/exports/timetable",
        json={
            "version_id": vid,
            "views": ["day"],
            "format": "both",
            "paper": "A3",
            "office_format": True,
        },
    )
    assert both.headers["content-type"] == "application/zip"
    assert sorted(zipfile.ZipFile(io.BytesIO(both.content)).namelist()) == [
        "timetable-plan-a-draft.pdf",
        "timetable-plan-a-draft.xlsx",
    ]


def test_export_needs_placements(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Empty"}).json()["id"]
    assert admin.post("/api/exports/timetable", json={"version_id": vid}).status_code == 400
    _, ready = ready_version(admin)
    assert admin.post("/api/exports/timetable", json={"version_id": ready}).status_code == 200


def test_department_scale_export_is_fast(admin: TestClient) -> None:
    term = admin.post(
        "/api/terms",
        json={
            "name": "T",
            "parity": "odd",
            "start_month": 7,
            "start_year": 2026,
            "end_month": 12,
            "end_year": 2026,
        },
    ).json()["id"]
    admin.post("/api/demo/load", json={"term_id": term, "scale": "small"})
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    job = admin.post(
        "/api/solver/jobs", json={"version_id": vid, "budget_seconds": 5, "target": "current"}
    ).json()
    for _ in range(60):
        if admin.get(f"/api/solver/jobs/{job['id']}").json()["status"] in (
            "done",
            "stopped",
            "failed",
        ):
            break
        time.sleep(0.5)
    t0 = time.perf_counter()
    r = admin.post(
        "/api/exports/timetable",
        json={
            "version_id": vid,
            "views": ["hall", "day", "class", "teacher", "list", "workload", "utilisation"],
            "format": "both",
        },
    )
    assert r.status_code == 200 and time.perf_counter() - t0 < 20


def test_class_pages_stack_parallel_groups_and_carry_a_legend() -> None:
    sessions = [
        session(1, batch="G1", teachers=("Dr D001",), teachers_full=("Dr Demo 001",)),
        session(2, batch="G2", teachers=("Dr D002",), teachers_full=("Dr Demo 002",)),
        session(3, classes=("DMBA Sem II",), class_ids=(2,)),
    ]
    inp = make_input(
        sessions, [Placement(1, 0, 1, 1), Placement(2, 0, 1, 2), Placement(3, 0, 2, 1)]
    )
    inp.classes = [(1, "DMBA Sem I"), (2, "DMBA Sem II")]
    opts = Options(views=("class", "teacher"))
    pages = build_pages(inp, opts)
    sem1 = pages[0]
    assert isinstance(sem1, GridPage)
    assert sem1.heading == "DMBA Sem I" and len(sem1.cells[0].items) == 2
    assert [x for x in sem1.cells[0].items[0].lines] == [
        "DC 1: Demo Course 1 (G1)",
        "Dr Demo 001",
        "Hall 1",
    ]  # type: ignore[union-attr]
    assert sem1.legend == [
        ("DC 1", "Demo Course 1", "Dr Demo 001"),
        ("DC 2", "Demo Course 2", "Dr Demo 002"),
    ]
    assert [p.view for p in pages].count("class") == 2 and [p.view for p in pages].count(
        "teacher"
    ) == 3
    pdf = PdfReader(io.BytesIO(write_pdf(pages, inp, opts)))
    assert len(pdf.pages) == 5
    text = pdf.pages[0].extract_text()
    assert "Course code" in text and "Dr Demo 001" in text and "(G2)" in text
    ws = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))["DMBA Sem I"]
    flat = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert "Course code" in flat and "Dr Demo 002" in flat


# ---------------------------------------------------------------- faculty cabins (M.Com)
def test_cabin_tutorials_appear_in_hall_and_day_prints_and_the_list() -> None:
    from saarini.domain.export_doc import from_dict, to_dict

    cab = session(3, tag="T", component="Tutorial", cabin=True)
    inp = make_input([session(1), cab], [Placement(1, 0, 1, 1), Placement(3, 1, 2, None)])
    hall_pages = build_pages(inp, Options(views=("hall",)))
    assert [p.key for p in hall_pages] == ["Hall 1", "Hall 2", "Faculty cabins"]
    cab_page = hall_pages[-1]
    assert isinstance(cab_page, GridPage) and len(cab_page.cells) == 1  # nothing is lost
    day_pages = build_pages(inp, Options(views=("day",)))
    assert day_pages[1].row_labels[-1] == "Faculty cabins" and len(day_pages[1].cells) == 1  # type: ignore[union-attr]
    lines, _ = cell_lines(cab, "class", None, Options())
    assert lines[-1] == "Cabin"
    assert "Cabin" not in cell_lines(cab, "hall", None, Options())[0]
    rows = build_pages(inp, Options(views=("list",)))[0].rows  # type: ignore[union-attr]
    assert any(r[3] == "Cabin" for r in rows)
    # a snapshot frozen before cabins existed still loads, with cabin off
    old = to_dict(inp)
    for s in old["sessions"].values():  # type: ignore[attr-defined]
        s.pop("cabin")
    assert not any(s.cabin for s in from_dict(old).sessions.values())
    # both file formats write it
    opts = Options(views=("hall", "day"))
    pages = build_pages(inp, opts)
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    assert "Faculty cabins" in wb.sheetnames
    assert PdfReader(io.BytesIO(write_pdf(pages, inp, opts))).pages


# ---------------------------------------------------------------- official-style cell text
def test_tutorial_cell_never_lists_student_codes() -> None:
    from saarini.domain.export_doc import student_codes

    raw = ["AI3I5M3SB2", "AF3F5M3", "AF3F5M3SB1", "AF10F5M3", "AF3F5M3SB2SB3", "S3H3M3"]
    codes = student_codes(raw)
    assert codes == ("AF3F5M3", "AF10F5M3", "AI3I5M3", "S3H3M3")  # stripped, unique, natural order
    t = session(
        1, tag="T", component="Tutorial", short="SMM", course="Strategic Marketing",
        batch="Tut 3", codes=codes, whole_class=False, audience="Combos: AI3I5M3 +3",
        audience_full="Combos: x",
    )  # fmt: skip
    lines, note = cell_lines(t, "hall", "Hall 2", Options())
    assert lines == ["DMBA Sem I", "DC 1: Strategic Marketing (Tutorial Group 3)", "Dr Demo 001"]
    assert note is None
    lines, _ = cell_lines(t, "day", "Hall 2", Options())
    assert lines[-2:] == ["Dr Demo 001", "Hall 2"]
    two = session(
        2, tag="T", short="SMM", course="Strategic Marketing", batch="Tut 1", codes=("AF3F5M3",),
        classes=("A", "B"), class_ids=(1, 2),
    )  # fmt: skip
    assert cell_lines(two, "hall", None, Options())[0][0] == "A, B"  # the classes are named
    assert cell_lines(two, "class", None, Options())[0][0] == (
        "DC 2: Strategic Marketing (Tutorial Group 1)"
    )
    # the same text reaches both file formats
    inp = make_input([t], [Placement(1, 0, 1, 1)])
    opts = Options(views=("hall",))
    pages = build_pages(inp, opts)
    ws = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))["Hall 1"]
    flat = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert any("Strategic Marketing (Tutorial Group 3)" in x for x in flat)
    assert not any("AF10F5M3" in x for x in flat)
    assert (
        "AF10F5M3" not in PdfReader(io.BytesIO(write_pdf(pages, inp, opts))).pages[0].extract_text()
    )


def test_tutorial_without_codes_has_full_course_and_a_plain_group_name() -> None:
    t = session(1, tag="T", short="SMM", course="Strategic Marketing", batch="Tut 3")
    assert cell_lines(t, "class", None, Options(include_teachers=False))[0] == [
        "DC 1: Strategic Marketing (Tutorial Group 3)"
    ]


def test_practical_and_lecture_titles() -> None:
    p = session(1, tag="P", short="DV", course="Data Visualisation", batch="Group 1")
    assert (
        cell_lines(p, "class", None, Options())[0][0]
        == "DC 1: Data Visualisation (Practical Group 1)"
    )
    done = session(2, tag="P", course="Data Visualisation", batch="Practical Group 2")
    assert cell_lines(done, "class", None, Options())[0][0] == (
        "DC 2: Data Visualisation (Practical Group 2)"
    )
    lec = session(3, tag="L", short="MM", course="Marketing Management")
    assert cell_lines(lec, "class", None, Options())[0][0] == "DC 3: Marketing Management"
    over = session(4, tag="L", short="MM2", course="Marketing Management", label="Mkt Mgmt A")
    assert cell_lines(over, "class", None, Options())[0][0] == "DC 4: Mkt Mgmt A"


def test_teacher_style_name_or_initials() -> None:
    s = session(1)
    assert cell_lines(s, "class", None, Options())[0][-1] == "Dr Demo 001"
    assert cell_lines(s, "class", None, Options(teacher_style="initials"))[0][-1] == "Dr D001"
    inp = make_input([s], [Placement(1, 0, 1, 1)])
    name = build_pages(inp, Options(views=("class",)))[0]
    short = build_pages(inp, Options(views=("class",), teacher_style="initials"))[0]
    assert isinstance(name, GridPage) and isinstance(short, GridPage)
    assert name.legend[0][2] == "Dr Demo 001" and short.legend[0][2] == "Dr D001"


def test_old_snapshot_without_codes_or_label_still_builds_pages() -> None:
    from saarini.domain.export_doc import from_dict, to_dict

    t = session(1, tag="T", short="SMM", batch="Tut 3", codes=("AF3F5M3",))
    old = to_dict(make_input([t], [Placement(1, 0, 1, 1)]))
    for s in old["sessions"].values():  # type: ignore[attr-defined]
        s.pop("codes")
        s.pop("label")
        s.pop("electives")
    inp = from_dict(old)
    assert inp.sessions[1].codes == () and inp.sessions[1].label == ""
    page = build_pages(inp, Options(views=("hall",)))[0]
    assert isinstance(page, GridPage)
    assert page.cells[0].items[0].lines[0:2] == [
        "DMBA Sem I",
        "DC 1: Demo Course 1 (Tutorial Group 3)",
    ]
    new = from_dict(to_dict(make_input([t], [Placement(1, 0, 1, 1)])))  # round trip keeps codes
    assert new.sessions[1].codes == ("AF3F5M3",)


def test_service_reads_combinations_from_every_audience_term() -> None:
    from saarini.domain.export_doc import student_codes
    from saarini.services.export_data import _combinations

    aud = {
        "any": [
            {"cohort": 1, "combinations": ["AI3I5M3SB2"]},
            {"cohort": 1},
            {"combinations": ["AF3"]},
        ]
    }
    assert student_codes(_combinations(aud)) == ("AF3", "AI3I5M3")
    assert _combinations(None) == [] and _combinations({"any": []}) == []
