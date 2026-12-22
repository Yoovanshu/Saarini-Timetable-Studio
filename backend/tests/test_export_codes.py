"""The export option "Show the students' codes in tutorial cells" (off by default).

Like the department's own sheet, a tutorial cell then ends with the combination codes of the
group's students in brackets, after the teacher and the hall, in a slightly smaller font; the
`Tutorial Group n` label stays. Lectures, practicals and groups without codes get
nothing extra, the default export is unchanged, and every view and both file formats print the
same codes. Synthetic data only (the demo loader's M.Com term has tutorial groups with codes)."""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from pypdf import PdfReader

from saarini.api.exports import ExportIn
from saarini.domain import export_doc as doc
from saarini.domain.export_doc import (
    CODES_HEADER,
    GridPage,
    Options,
    Placement,
    build_pages,
    cell_lines,
    codes_line,
    codes_size,
)
from saarini.io.export_excel import write_workbook
from saarini.io.export_pdf import _Writer, write_pdf
from tests.test_export import make_input, session
from tests.test_export_labels import place_everything, written_items

CODES = ("AF3F5M3", "AF10F5M3", "AI3I5M3", "S3H3M3")  # natural order, as the service sorts them
BAD_WORDS = re.compile(r"Combos|taking |…|\.\.\.")
VIEWS = ("class", "teacher", "hall", "day")


def tutorial(sid: int = 1, codes: tuple[str, ...] = CODES, **kw: Any) -> doc.SessionText:
    base: dict[str, Any] = dict(
        tag="T", component="Tutorial", short="SMM", course="Strategic Marketing", batch="Tut 3",
        codes=codes,
    )  # fmt: skip
    base.update(kw)
    return session(sid, **base)


def line_of(codes: tuple[str, ...]) -> str:
    return "(" + " ".join(codes) + ")"


def one_tutorial(**kw: Any) -> doc.ExportInput:
    return make_input([tutorial(**kw)], [Placement(1, 0, 1, 1)])


def xlsx_texts(data: bytes) -> list[str]:
    wb = load_workbook(io.BytesIO(data))
    return [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value]


def pdf_text(data: bytes) -> str:
    """The text of every page with all white space made single (a wrapped line reads on)."""
    return " ".join(" ".join(p.extract_text().split()) for p in PdfReader(io.BytesIO(data)).pages)


def both_files(inp: doc.ExportInput, opts: Options) -> tuple[bytes, bytes]:
    pages = build_pages(inp, opts)
    return write_workbook(pages, inp, opts), write_pdf(pages, inp, opts)


def sheet_xml(data: bytes) -> bytes:
    z = zipfile.ZipFile(io.BytesIO(data))
    parts = [n for n in sorted(z.namelist()) if n.startswith("xl/worksheets") or "sharedStr" in n]
    return b"".join(z.read(n) for n in parts)


# ------------------------------------------------------------------ the option and the default
def test_the_option_is_off_and_a_request_without_it_is_valid() -> None:
    assert Options().show_codes is False
    assert ExportIn(version_id=1).show_codes is False
    body = ExportIn.model_validate({"version_id": 1, "views": ["hall"], "format": "xlsx"})
    assert body.show_codes is False
    assert ExportIn.model_validate({"version_id": 1, "show_codes": True}).show_codes is True


def test_the_default_export_has_no_codes_anywhere() -> None:
    inp = one_tutorial()
    for opts in (Options(views=VIEWS), Options(views=VIEWS, show_codes=False)):
        pages = build_pages(inp, opts)
        for p in pages:
            assert isinstance(p, GridPage)
            assert all(it.codes == "" for c in p.cells for it in c.items)
        xlsx, pdf = both_files(inp, opts)
        assert not any(code in t for t in xlsx_texts(xlsx) for code in CODES)
        assert not any(code in pdf_text(pdf) for code in CODES)
    lines, note = cell_lines(inp.sessions[1], "hall", "Hall 1", Options(show_codes=True))
    assert lines == ["DMBA Sem I", "DC 1: Strategic Marketing (Tutorial Group 3)", "Dr Demo 001"]
    assert note is None  # the text lines never change: the codes are a separate, smaller line


def test_off_and_absent_give_the_same_files() -> None:
    inp = one_tutorial()
    a = both_files(inp, Options(views=("hall", "class", "list")))
    b = both_files(inp, Options(views=("hall", "class", "list"), show_codes=False))
    assert sheet_xml(a[0]) == sheet_xml(b[0])
    assert pdf_text(a[1]) == pdf_text(b[1])
    # and a plain cell stays a plain string (no rich text) when the option is off
    wb = load_workbook(io.BytesIO(a[0]), rich_text=True)
    assert not any(
        isinstance(c.value, CellRichText) for ws in wb for r in ws.iter_rows() for c in r
    )


# ------------------------------------------------------------------ what a tutorial cell gets
def test_a_tutorial_cell_ends_with_one_codes_line_in_every_view() -> None:
    inp = one_tutorial()
    opts = Options(views=VIEWS, show_codes=True)
    seen = 0
    for p in build_pages(inp, opts):
        assert isinstance(p, GridPage)
        for c in p.cells:
            for it in c.items:
                seen += 1
                assert it.codes == line_of(CODES)
                assert any("Tutorial Group 3" in x for x in it.lines)  # the label stays
    assert seen >= 4
    s = inp.sessions[1]
    assert codes_line(s, opts) == "(AF3F5M3 AF10F5M3 AI3I5M3 S3H3M3)"
    assert codes_line(s, Options()) == ""


def test_excel_and_pdf_print_the_label_and_every_code_in_every_view() -> None:
    inp = one_tutorial()
    for view in VIEWS:
        opts = Options(views=(view,), show_codes=True)
        xlsx, pdf = both_files(inp, opts)
        cell = next(t for t in xlsx_texts(xlsx) if "Tutorial Group 3" in t)
        assert cell.split("\n")[-1] == line_of(CODES), view  # the last line of the cell
        assert "Dr Demo 001" in cell.split("\n")[-2] or "Hall" in cell.split("\n")[-2]
        text = pdf_text(pdf)
        assert "Tutorial Group 3)" in text and line_of(CODES) in text, view
        assert not BAD_WORDS.search(cell) and not BAD_WORDS.search(text)


def test_the_codes_come_after_the_hall_in_the_cell() -> None:
    inp = one_tutorial()
    opts = Options(views=("class",), show_codes=True)
    cell = next(t for t in xlsx_texts(both_files(inp, opts)[0]) if "Tutorial Group 3" in t)
    assert cell.split("\n") == [
        "DC 1: Strategic Marketing (Tutorial Group 3)", "Dr Demo 001", "Hall 1", line_of(CODES),
    ]  # fmt: skip
    no_teachers = Options(views=("class",), show_codes=True, include_teachers=False)
    cell = next(t for t in xlsx_texts(both_files(inp, no_teachers)[0]) if "Tutorial Group" in t)
    assert cell.split("\n")[-2:] == ["Hall 1", line_of(CODES)]


def test_the_codes_line_is_a_slightly_smaller_font() -> None:
    inp = one_tutorial()
    opts = Options(views=("hall",), show_codes=True, font_size=9.5)
    xlsx, pdf = both_files(inp, opts)
    wb = load_workbook(io.BytesIO(xlsx), rich_text=True)
    rich = next(
        c.value for ws in wb for r in ws.iter_rows() for c in r if isinstance(c.value, CellRichText)
    )
    sizes = [(b.font.sz, str(b)) for b in rich if isinstance(b, TextBlock)]
    assert sizes[0][0] == 9.5 and sizes[-1] == (8.5, line_of(CODES))

    def pdf_sizes(data: bytes) -> set[float]:
        stream = PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data().decode("latin-1")  # type: ignore[union-attr]
        return {float(x) for x in re.findall(r"/\S+ ([\d.]+) Tf", stream)}

    # 8.5 is used nowhere else on the page: it is the codes line, a point under the 9.5 cell text
    assert {9.5, 8.5} <= pdf_sizes(pdf)
    off = Options(views=("hall",), font_size=9.5)
    assert 8.5 not in pdf_sizes(both_files(inp, off)[1])
    # the size rule: one point smaller, never under the minimum, small text keeps its size
    assert [codes_size(x) for x in (14, 10, 8, 7, 6, 5.5, 5)] == [13, 9, 7, 6, 5.5, 5.5, 5]


def test_the_codes_are_the_same_text_in_the_class_teacher_hall_and_day_views() -> None:
    inp = one_tutorial()
    got: dict[str, set[str]] = {}
    for view in VIEWS:
        opts = Options(views=(view,), show_codes=True)
        xlsx, pdf = both_files(inp, opts)
        found = {t.split("\n")[-1] for t in xlsx_texts(xlsx) if "Tutorial Group 3" in t}
        got[view] = found | set(re.findall(r"\(AF3F5M3[^)]*\)", pdf_text(pdf)))
    assert all(v == {line_of(CODES)} for v in got.values()), got


def test_no_extra_line_for_lectures_practicals_and_groups_without_codes_but_cabin_tutorials_get_it() -> (
    None
):
    sessions = [
        session(1, tag="L", codes=CODES),  # a lecture is never given codes
        session(2, tag="P", component="Practical", batch="Group A", codes=CODES),
        tutorial(3, codes=CODES, cabin=True),  # a tutorial in a faculty cabin: still a tutorial
        tutorial(4, codes=()),  # a class whose students have no codes
        tutorial(5),  # the one that gets them
    ]
    inp = make_input(sessions, [Placement(i, 0, i, 1) for i in range(1, 6)])
    opts = Options(views=("class", "hall"), show_codes=True)
    pages = build_pages(inp, opts)
    printed = {
        it.session_id: it.codes
        for p in pages
        if isinstance(p, GridPage)
        for c in p.cells
        for it in c.items
    }
    assert printed == {1: "", 2: "", 3: line_of(CODES), 4: "", 5: line_of(CODES)}
    xlsx, pdf = both_files(inp, opts)
    cells = [t for t in xlsx_texts(xlsx) if "DC " in t]
    # the class page (sessions 3 and 5), the hall page (5) and the cabin page (3)
    assert sum(t.count(line_of(CODES)) for t in cells) == 4
    # the same text with the option off, for every cell that has no codes
    plain = {
        c.row * 100 + c.col: [it.lines for it in c.items]
        for p in build_pages(inp, Options(views=("class", "hall")))
        if isinstance(p, GridPage)
        for c in p.cells
    }
    lines = {
        c.row * 100 + c.col: [it.lines for it in c.items]
        for p in pages
        if isinstance(p, GridPage)
        for c in p.cells
    }
    assert lines == plain
    assert pdf_text(pdf).count(line_of(CODES)) == 4


def test_a_double_tutorial_prints_its_codes_once_per_cell() -> None:
    inp = make_input([tutorial(1)], [Placement(1, 0, 3, 1)])
    inp.sessions[1] = tutorial(1, duration=2)
    merged = build_pages(inp, Options(views=("hall",), show_codes=True))[0]
    assert isinstance(merged, GridPage)
    assert [(c.span, [it.codes for it in c.items]) for c in merged.cells] == [(2, [line_of(CODES)])]
    repeated = build_pages(inp, Options(views=("hall",), show_codes=True, merge_doubles=False))[0]
    assert isinstance(repeated, GridPage)
    assert [(c.span, [it.codes for it in c.items]) for c in repeated.cells] == [
        (1, [line_of(CODES)]),
        (1, [line_of(CODES)]),
    ]


def test_parallel_sessions_in_one_cell_each_keep_their_own_codes() -> None:
    a, b = (
        tutorial(1, codes=("AAA", "AAB"), batch="Tut 1"),
        tutorial(2, codes=("BBA",), batch="Tut 2"),
    )
    inp = make_input([a, b], [Placement(1, 0, 1, 1), Placement(2, 0, 1, 1)])
    opts = Options(views=("hall",), show_codes=True)
    xlsx, pdf = both_files(inp, opts)
    cell = next(t for t in xlsx_texts(xlsx) if "Tutorial Group 1" in t)
    assert cell.split("\n\n")[0].endswith("(AAA AAB)") and cell.split("\n\n")[1].endswith("(BBA)")
    assert "(AAA AAB)" in pdf_text(pdf) and "(BBA)" in pdf_text(pdf)


# ------------------------------------------------------------------ long lists are never cut
def many_codes(n: int) -> tuple[str, ...]:
    return doc.student_codes(
        [f"{a}{b}{i}M{j}" for a in "AB" for b in "FGHI" for i in (3, 5) for j in range(1, 9)][:n]
    )


def test_forty_codes_wrap_whole_and_the_row_grows() -> None:
    codes = many_codes(40)
    assert len(codes) == 40
    plain = one_tutorial(codes=())
    inp = one_tutorial(codes=codes)
    on, off = Options(views=("hall",), show_codes=True), Options(views=("hall",))
    xlsx, pdf = both_files(inp, on)
    cell = next(t for t in xlsx_texts(xlsx) if "Tutorial Group 3" in t)
    assert cell.split("\n")[-1] == line_of(codes)  # the whole list, one cell line, wrapped by Excel
    assert not BAD_WORDS.search(cell)
    assert line_of(codes) in pdf_text(pdf) and not BAD_WORDS.search(pdf_text(pdf))
    heights_on = [
        d.height
        for d in load_workbook(io.BytesIO(xlsx)).worksheets[0].row_dimensions.values()
        if d.height
    ]
    base = write_workbook(build_pages(plain, off), plain, off)
    heights_off = [
        d.height
        for d in load_workbook(io.BytesIO(base)).worksheets[0].row_dimensions.values()
        if d.height
    ]
    assert max(heights_on) > max(heights_off) and max(heights_on) <= 409
    wr = _Writer(inp, on)
    for p in build_pages(inp, on):
        assert isinstance(p, GridPage)
        wr.grid(p)
    assert wr.cut_cells == 0
    assert len(PdfReader(io.BytesIO(pdf)).pages) == len(build_pages(inp, on))  # one page per hall


def test_an_old_snapshot_without_codes_prints_no_codes_line() -> None:
    from saarini.domain.export_doc import from_dict, to_dict

    old = to_dict(one_tutorial())
    for s in old["sessions"].values():  # type: ignore[attr-defined]
        s.pop("codes")
        s.pop("electives")
    inp = from_dict(old)
    opts = Options(views=("class", "hall", "list"), show_codes=True)
    xlsx, pdf = both_files(inp, opts)
    assert not any(code in t for t in xlsx_texts(xlsx) for code in CODES)
    assert "Tutorial Group 3" in pdf_text(pdf)
    assert not any(
        it.codes
        for p in build_pages(inp, opts)
        if isinstance(p, GridPage)
        for c in p.cells
        for it in c.items
    )


# ------------------------------------------------------------------ the list view
def test_the_list_view_gets_a_student_codes_column_only_when_asked() -> None:
    sessions = [tutorial(1), session(2, tag="L", codes=CODES), tutorial(3, codes=())]
    inp = make_input(sessions, [Placement(i, 0, i, 1) for i in (1, 2, 3)])
    off = build_pages(inp, Options(views=("list",)))[0]
    on = build_pages(inp, Options(views=("list",), show_codes=True))[0]
    assert isinstance(off, doc.TablePage) and isinstance(on, doc.TablePage)
    assert CODES_HEADER not in off.header and len(off.header) == 12
    assert on.header == [*off.header, CODES_HEADER]
    assert [r[:-1] for r in on.rows] == off.rows  # nothing else changes
    assert [r[-1] for r in on.rows] == [" ".join(CODES), "", ""]
    ws = load_workbook(
        io.BytesIO(write_workbook([on], inp, Options(views=("list",), show_codes=True)))
    ).worksheets[0]
    cell = next(c for row in ws.iter_rows() for c in row if c.value == " ".join(CODES))
    assert cell.alignment.wrap_text


# ------------------------------------------------------------------ the API
def a_version(c: TestClient) -> int:
    term = c.get("/api/terms").json()[0]["id"]
    return c.get(f"/api/terms/{term}/versions").json()[0]["id"]


def test_api_default_is_unchanged_and_the_option_adds_the_codes(admin: TestClient) -> None:
    inp, _ = place_everything(admin, "mcom")
    vid = a_version(admin)
    want = {line_of(s.codes) for s in inp.sessions.values() if s.tag == "T" and s.codes}
    assert len(want) > 20

    def get(**extra: Any) -> bytes:
        body = {"version_id": vid, "views": ["class", "teacher"], "format": "xlsx", **extra}
        r = admin.post("/api/exports/timetable", json=body)
        assert r.status_code == 200, r.text
        return r.content

    absent, off, on = get(), get(show_codes=False), get(show_codes=True)
    assert sheet_xml(absent) == sheet_xml(off)  # an old client's request: the same file
    assert not any(line in t for t in xlsx_texts(absent) for line in want)
    text = "\n".join(xlsx_texts(on))
    assert all(line in text for line in want)
    assert not BAD_WORDS.search(text)
    # PDF, and both formats in one zip
    r = admin.post(
        "/api/exports/timetable",
        json={"version_id": vid, "views": ["hall"], "format": "both", "show_codes": True},
    )
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    pdf = next(z.read(n) for n in z.namelist() if n.endswith(".pdf"))
    assert sum(line in pdf_text(pdf) for line in want) > len(want) // 2
    assert any(c in pdf_text(pdf) for c in next(iter(want)).strip("()").split())


# ------------------------------------------------------------------ the synthetic M.Com term
def expected_line(s: doc.SessionText) -> str:
    return line_of(s.codes) if s.tag == "T" and s.codes else ""


def test_every_view_prints_the_same_codes_for_a_session(admin: TestClient) -> None:
    inp, _ = place_everything(admin, "mcom")
    tutorials = [s for s in inp.sessions.values() if s.tag == "T"]
    assert len(tutorials) > 50 and sum(1 for s in tutorials if s.cabin) >= 1
    assert max(len(s.codes) for s in tutorials) >= 20
    per_view: dict[str, dict[int, set[str]]] = {}
    for view in VIEWS:
        opts = Options(views=(view,), show_codes=True)
        got: dict[int, set[str]] = {}
        for p in build_pages(inp, opts):
            assert isinstance(p, GridPage)
            for c in p.cells:
                for it in c.items:
                    got.setdefault(it.session_id, set()).add(it.codes)
        for sid, texts in got.items():
            assert texts == {expected_line(inp.sessions[sid])}, (view, sid)
        per_view[view] = got
    assert sum(1 for v in per_view["class"].values() if v != {""}) > 50
    both = set(per_view["class"]) & set(per_view["teacher"])
    assert both and all(per_view["class"][s] == per_view["teacher"][s] for s in both)


@pytest.mark.parametrize("view", VIEWS)
def test_the_term_in_excel_has_every_codes_line_and_nothing_forbidden(
    admin: TestClient, view: str
) -> None:
    inp, _ = place_everything(admin, "mcom")
    opts = Options(views=(view,), show_codes=True)
    pages = build_pages(inp, opts)
    data = write_workbook(pages, inp, opts)
    wb = load_workbook(io.BytesIO(data))
    expected = sum(len(c.items) for p in pages if isinstance(p, GridPage) for c in p.cells)
    assert sum(written_items(ws) for ws in wb.worksheets) == expected  # no session lost
    assert all(
        d.height <= 409 for ws in wb.worksheets for d in ws.row_dimensions.values() if d.height
    )
    text = "\n".join(xlsx_texts(data))
    wanted = {it.codes for p in pages if isinstance(p, GridPage) for c in p.cells for it in c.items}
    assert len(wanted) > 20 and all(w in text for w in wanted if w)
    assert not BAD_WORDS.search(text)


@pytest.mark.parametrize("view", VIEWS)
def test_the_crowded_term_in_pdf_cuts_and_loses_nothing(admin: TestClient, view: str) -> None:
    """With the codes on, every cell is longer; the text still shrinks, the rows share the height
    and a crowded page goes on to another sheet: no line is cut (`cut_cells` stays 0) and every
    codes line and every session title is in the file, whole."""
    inp, _ = place_everything(admin, "mcom")
    opts = Options(views=(view,), show_codes=True)
    pages = build_pages(inp, opts)
    wr = _Writer(inp, opts)
    for p in pages:
        assert isinstance(p, GridPage)
        wr.grid(p)
    assert wr.cut_cells == 0 and wr.page_no >= len(pages)
    text = pdf_text(wr.finish())
    items = [it for p in pages if isinstance(p, GridPage) for c in p.cells for it in c.items]
    assert items and not BAD_WORDS.search(text)
    for it in items:
        if it.codes:
            assert it.codes in text, it.session_id
        s = inp.sessions[it.session_id]
        assert (s.label or s.course)[:30].split()[0] in text
    # nothing was cut that was printed without the option
    base = _Writer(inp, Options(views=(view,)))
    for p in build_pages(inp, Options(views=(view,))):
        assert isinstance(p, GridPage)
        base.grid(p)
    assert wr.page_no >= base.page_no


def test_a_class_without_codes_prints_no_extra_line(admin: TestClient) -> None:
    inp, _ = place_everything(admin, "tiny")  # the MBA term: its groups have no student codes
    on, off = Options(views=VIEWS, show_codes=True), Options(views=VIEWS)
    assert not any(s.codes for s in inp.sessions.values())
    a, b = build_pages(inp, on), build_pages(inp, off)
    assert [
        (p.key, [(c.row, c.col, [it.lines for it in c.items]) for c in p.cells])
        for p in a
        if isinstance(p, GridPage)
    ] == [
        (p.key, [(c.row, c.col, [it.lines for it in c.items]) for c in p.cells])
        for p in b
        if isinstance(p, GridPage)
    ]
    assert not any(
        it.codes for p in a if isinstance(p, GridPage) for c in p.cells for it in c.items
    )
    assert sheet_xml(write_workbook(a, inp, on)) == sheet_xml(write_workbook(b, inp, off))
