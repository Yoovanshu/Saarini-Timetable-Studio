"""Printed labels: one plain style for tutorial and practical groups, full course lines on the
teacher pages, and every session of a class on that class's page (Excel and PDF).

Synthetic data only. The M.Com and MBA terms come from the demo loader; every session is put
on some day and period straight in the database (a printout does not mind clashes)."""

from __future__ import annotations

import io
import re
import textwrap
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from saarini.db.models import Hall, Placement, Version
from saarini.domain import export_doc as doc
from saarini.domain.names import group_parts
from saarini.io.export_excel import write_workbook
from saarini.io.export_pdf import _Writer
from saarini.services.export_data import live_export_input
from saarini.services.model_cache import get_compiled
from tests.test_classes_offerings import TERM
from tests.test_export import make_input, session

OLD_STYLE = re.compile(r"Combos|taking |\bG\d|\bPart \d|\bTut \d|Group [AB]\b")


def place_everything(c: TestClient, scale: str) -> tuple[doc.ExportInput, dict[int, set[int]]]:
    """Demo data of `scale` with every session placed; the printable input, and for every class
    the sessions its students attend (read from the student units, not from the printout)."""
    term = c.post("/api/terms", json=TERM).json()["id"]
    r = c.post("/api/demo/load", json={"term_id": term, "scale": scale})
    assert r.status_code == 200, r.text
    vid = c.post(f"/api/terms/{term}/versions", json={"name": "Labels"}).json()["id"]
    attends: dict[int, set[int]] = {}
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        model, index = get_compiled(ses, term)
        halls = [h.id for h in ses.scalars(select(Hall).where(Hall.is_active.is_(True)))]
        for n, s in enumerate(model.sessions.values()):
            ses.add(
                Placement(
                    version_id=vid,
                    session_id=s.id,
                    day=n % 5,
                    start_period=1 + (n // 5) % 6,
                    hall_id=None if s.hall_optional else halls[n % len(halls)],
                )
            )
            for u in index.units_in(s.mask):
                attends.setdefault(u.cohort_id, set()).add(s.id)
        ses.commit()
        version = ses.get(Version, vid)
        assert version is not None
        return live_export_input(ses, version), attends


def printed_text(pages: list[doc.Page]) -> list[str]:
    out: list[str] = []
    for p in pages:
        if isinstance(p, doc.GridPage):
            out.extend(" | ".join(it.lines) for cell in p.cells for it in cell.items)
            out.extend(p.footnotes)
        else:
            out.extend(str(v) for row in p.rows for v in row)
    return out


# ------------------------------------------------------------------ one plain group style
@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("Tut 2", ("", 2)),
        ("Section A Tut 1", ("Section A", 1)),
        ("Group A", ("", 1)),
        ("Group B", ("", 2)),
        ("Section A Group B", ("Section A", 2)),
        ("Section A G2", ("Section A", 2)),
        ("Group 2 G1", ("Group 2", 1)),
        ("Group 1", ("", 1)),
        ("G1", ("", 1)),
        ("Part 3", ("", 3)),
        ("Practical Group 2", ("", 2)),
        ("Tutorial 2", ("", 2)),  # typed by the office
        ("Practical 1", ("", 1)),
        ("Section A Tutorial 3", ("Section A", 3)),
        ("Section B Practical 2", ("Section B", 2)),
        ("Tutorial", None),
        ("Section A", None),
        ("Apart 3", None),
        ("Whole class", None),
    ],
)
def test_stored_group_names_are_read(stored: str, expected: tuple[str, int] | None) -> None:
    assert group_parts(stored) == expected


def test_every_group_style_prints_one_way() -> None:
    def title(tag: str, batch: str, **kw: Any) -> str:
        s = session(1, tag=tag, course="Demo Course", batch=batch, **kw)
        return doc.cell_lines(s, "class", None, doc.Options(include_teachers=False))[0][0]

    assert title("T", "Tut 4") == "DC 1: Demo Course (Tutorial Group 4)"
    assert title("T", "Section A Tut 2") == "DC 1: Demo Course (Section A, Tutorial Group 2)"
    assert title("T", "DMBA Sem I Section B Tut 3") == (
        "DC 1: Demo Course (Section B, Tutorial Group 3)"  # the class is named elsewhere
    )
    assert title("P", "Group A") == "DC 1: Demo Course (Practical Group 1)"
    assert title("P", "Section A Group B") == "DC 1: Demo Course (Section A, Practical Group 2)"
    assert title("P", "Group 2 G1") == "DC 1: Demo Course (Group 2, Practical Group 1)"
    assert title("P", "Group 1") == "DC 1: Demo Course (Practical Group 1)"
    assert title("L", "Section A") == "DC 1: Demo Course (Section A)"
    assert title("T", "Lab batch") == "DC 1: Demo Course (Lab batch)"  # a typed name stays


def test_a_typed_tutorial_or_practical_number_prints_in_the_one_style() -> None:
    def title(tag: str, batch: str) -> str:
        s = session(1, tag=tag, course="Demo Course", batch=batch)
        return doc.cell_lines(s, "class", None, doc.Options(include_teachers=False))[0][0]

    assert title("T", "Tutorial 2") == "DC 1: Demo Course (Tutorial Group 2)"
    assert title("P", "Practical 1") == "DC 1: Demo Course (Practical Group 1)"


def test_class_names_are_removed_longest_first() -> None:
    # "M.Com Sem I" is a prefix of "M.Com Sem III": replacing it first left "II Section A"
    s = session(
        1, tag="T", course="Demo Course", batch="M.Com Sem III Section A Tut 2",
        classes=("M.Com Sem I", "M.Com Sem III"),
    )  # fmt: skip
    assert doc.group_text(s) == ("Section A", "Tutorial Group 2")
    # a class that is only part of a longer word is left alone
    only_one = session(
        1, tag="T", course="Demo Course", batch="M.Com Sem III Section A Tut 2",
        classes=("M.Com Sem I",),
    )  # fmt: skip
    head = doc.group_text(only_one)
    assert head is not None and "Sem III" in head[0]


def test_a_group_of_one_section_keeps_its_section_in_every_view() -> None:
    def practical(section: str, batch: str = "Group A") -> doc.SessionText:
        aud = f"DMBA Sem I, {section}"
        return session(
            1, tag="P", course="Demo Course", batch=batch, whole_class=False,
            audience=aud, audience_full=aud,
        )  # fmt: skip

    b, a = practical("Section B"), practical("Section A")
    for view in ("class", "hall", "teacher", "day"):
        opts = doc.Options()
        got_b = doc.cell_lines(b, view, "Hall 1", opts)[0]
        got_a = doc.cell_lines(a, view, "Hall 1", opts)[0]
        assert got_a != got_b, view  # A and B can be told apart
        assert any(x == "DC 1: Demo Course (Section B, Practical Group 1)" for x in got_b), view
    # the second half of the same section, and sections taught together
    both = practical("Sections A+B", "Group B")
    assert doc.cell_lines(both, "class", None, doc.Options())[0][0] == (
        "DC 1: Demo Course (Sections A+B, Practical Group 2)"
    )
    # a whole class, or a batch name that already names its section, is not changed
    whole = session(1, tag="P", course="Demo Course", batch="Group A")
    assert doc.cell_lines(whole, "class", None, doc.Options())[0][0] == (
        "DC 1: Demo Course (Practical Group 1)"
    )
    named = practical("Section B", "Section B Group A")
    assert doc.cell_lines(named, "class", None, doc.Options())[0][0] == (
        "DC 1: Demo Course (Section B, Practical Group 1)"
    )


def test_part_and_tutorial_numbers_are_never_printed_twice() -> None:
    s = session(
        1, tag="T", course="Demo Course", batch="Section A Tut 4", whole_class=False,
        audience="DMBA Sem I, Section A, Part 4", audience_full="DMBA Sem I, Section A, Part 4",
    )  # fmt: skip
    lines, _ = doc.cell_lines(s, "hall", "Hall 1", doc.Options())
    assert lines[:2] == ["DMBA Sem I", "DC 1: Demo Course (Section A, Tutorial Group 4)"]
    assert "Part" not in " ".join(lines)


# ------------------------------------------------------------------ no "taking X"
def test_taking_is_dropped_when_the_course_is_named() -> None:
    aud = "M.Com Sem III, taking I3"
    s = session(1, code="DSEI03", course="International Trade", whole_class=False, audience=aud)
    s = session(
        1, code="DSEI03", course="International Trade", whole_class=False, audience=aud,
        audience_full=aud, classes=("M.Com Sem III",),
    )  # fmt: skip
    lines, _ = doc.cell_lines(s, "teacher", "Hall 1", doc.Options())
    assert lines[:2] == ["M.Com Sem III", "DSEI03: International Trade"]
    assert "taking" not in " ".join(lines)
    # a class page says which elective it is, in words
    lines, _ = doc.cell_lines(s, "class", "Hall 1", doc.Options())
    assert lines[0] == "DSEI03: International Trade (Elective I3)"


# ------------------------------------------------------------------ the synthetic terms
@pytest.mark.parametrize("scale", ["mcom", "tiny"])
def test_no_old_style_label_in_any_view_or_format(admin: TestClient, scale: str) -> None:
    inp, _ = place_everything(admin, scale)
    opts = doc.Options(views=("class", "teacher", "hall", "day", "list"))
    pages = doc.build_pages(inp, opts)
    bad = [t for t in printed_text(pages) if OLD_STYLE.search(t)]
    assert not bad, bad[:5]
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    flat = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value]
    assert not [t for t in flat if OLD_STYLE.search(t)]


def test_teacher_cells_name_the_course_in_full(admin: TestClient) -> None:
    inp, _ = place_everything(admin, "mcom")
    seen = 0
    for page in doc.build_pages(inp, doc.Options(views=("teacher",))):
        assert isinstance(page, doc.GridPage)
        for cell in page.cells:
            for it in cell.items:
                s = inp.sessions[it.session_id]
                seen += 1
                title = next(x for x in it.lines if (s.label or s.course) in x)
                assert s.code in title
                if s.tag in ("T", "P"):
                    assert "Group " in title or "(" not in title
                    assert "(" not in title.split(s.course)[0]  # never a code list after a short
                assert it.lines[0] != title  # a class line comes first
    assert seen > 100


def test_every_session_of_a_class_is_on_its_page(admin: TestClient) -> None:
    inp, attends = place_everything(admin, "mcom")
    pages = doc.build_pages(inp, doc.Options(views=("class",)))
    by_name = {c: n for c, n in inp.classes}
    assert len(pages) == len(inp.classes)
    for page in pages:
        assert isinstance(page, doc.GridPage)
        cid = next(c for c, n in by_name.items() if n == page.key)
        printed = {it.session_id for cell in page.cells for it in cell.items}
        assert printed == attends[cid], page.key
    # electives are labelled with their key; the Sem I page has them too
    sem1 = next(p for p in pages if p.key.endswith("Sem I") and "COM2" in p.key)
    assert isinstance(sem1, doc.GridPage)
    text = printed_text([sem1])
    assert any("(Elective " in t for t in text), "elective cells carry their key"


@pytest.mark.parametrize("scale", ["mcom", "tiny"])
@pytest.mark.parametrize("view", ["class", "hall", "teacher", "day"])
def test_crowded_pdf_keeps_every_session(admin: TestClient, scale: str, view: str) -> None:
    """The old PDF cut a crowded cell after a fixed number of lines (so a class page silently
    lost courses). Now the text shrinks, the rows share the height unevenly and a very crowded
    page continues on a second sheet; nothing is cut (`cut_cells` counts a block that still
    drops lines, and stays 0)."""
    inp, _ = place_everything(admin, scale)
    opts = doc.Options(views=(view,))
    pages = doc.build_pages(inp, opts)
    wr = _Writer(inp, opts)
    for page in pages:
        assert isinstance(page, doc.GridPage)
        wr.grid(page)
    assert wr.cut_cells == 0
    assert wr.page_no >= len(pages)


def written_items(ws: Any) -> int:
    """The sessions written in a sheet's cells (they are separated by one blank line)."""
    n = 0
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.count("\n") >= 1 and ": " in c.value:
                n += len(c.value.split("\n\n"))
    return n


def test_excel_rows_are_tall_enough_for_wrapped_text() -> None:
    long = "Demo Course of a Very Long Name about Everything in the Department"
    s = session(1, course=long, short=long, label=long)
    inp = make_input([s], [doc.Placement(1, 0, 1, 1)])
    opts = doc.Options(views=("hall",))
    wb = load_workbook(io.BytesIO(write_workbook(doc.build_pages(inp, opts), inp, opts)))
    ws = wb.worksheets[0]
    heights = [d.height for d in ws.row_dimensions.values() if d.height]
    wrapped = sum(
        len(textwrap.wrap(x, 20))
        for x in next(
            c.value
            for row in ws.iter_rows()
            for c in row
            if isinstance(c.value, str) and long in c.value
        ).split("\n")
    )
    assert wrapped >= 5 and max(heights) >= 12 * wrapped  # the long name wraps; the row grows


def crowded_input(n: int) -> doc.ExportInput:
    sessions = [
        session(i, course=f"Demo Course {i}", classes=("DMBA Sem I",)) for i in range(1, n + 1)
    ]
    return make_input(sessions, [doc.Placement(s.id, 0, 1, 1) for s in sessions])


def test_excel_never_hides_a_session_in_a_crowded_cell() -> None:
    inp = crowded_input(40)  # forty sessions in one cell: far above Excel's tallest row
    opts = doc.Options(views=("hall",), include_teachers=True)
    pages = doc.build_pages(inp, opts)
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    ws = wb.worksheets[0]
    assert all(d.height <= 409 for d in ws.row_dimensions.values() if d.height)
    assert written_items(ws) == 40
    text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    assert all(f"DC {i}:" in text for i in range(1, 41))
    assert "(continued)" in text  # the rest of the cell goes on rows below, labelled


@pytest.mark.parametrize("view", ["class", "hall", "teacher", "day"])
def test_excel_of_the_synthetic_mcom_term_never_loses_a_session(
    admin: TestClient, view: str
) -> None:
    inp, _ = place_everything(admin, "mcom")
    opts = doc.Options(views=(view,))
    pages = doc.build_pages(inp, opts)
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    expected = sum(len(c.items) for p in pages if isinstance(p, doc.GridPage) for c in p.cells)
    got = sum(written_items(ws) for ws in wb.worksheets)
    assert got == expected and expected > 100
    for ws in wb.worksheets:
        assert all(d.height <= 409 for d in ws.row_dimensions.values() if d.height)


def test_mba_practicals_read_naturally(admin: TestClient) -> None:
    inp, _ = place_everything(admin, "tiny")
    lines = [t for t in printed_text(doc.build_pages(inp, doc.Options(views=("class",))))]
    practicals = [t for t in lines if "Practical" in t]
    assert practicals and all(re.search(r"Practical Group \d\)", t) for t in practicals)


def test_make_input_helper_still_builds_pages() -> None:
    inp = make_input([session(1)], [doc.Placement(1, 0, 1, 1)])
    assert doc.build_pages(inp, doc.Options(views=("class",)))


def test_a_class_named_by_the_audience_keeps_the_session_on_its_page() -> None:
    from saarini.services.export_data import class_ids_of

    aud = {"any": [{"cohort": 7, "electives": ["I3"]}, {"cohort": 9}]}
    # nobody of class 7 has chosen the elective yet: the session is still on class 7's page
    assert class_ids_of((9,), aud, {7, 9}) == (7, 9)
    assert class_ids_of((), aud, {7, 9}) == (7, 9)
    assert class_ids_of((9,), aud, {9}) == (9,)  # a class outside this term is ignored
    assert class_ids_of((3,), None, {3}) == (3,)
