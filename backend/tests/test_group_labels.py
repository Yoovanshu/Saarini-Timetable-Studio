"""Printed labels, round 2 (23 November 2026 audit): the tutorial and practical group of a MIXED
section prints without a section and is numbered over the whole course; a group of one section
keeps "Section A"; the class-page legend never ends a line with "..."; Excel tab names are short,
unique and never cut a word or a semester number; a hall whose building has its own name prints it
once. Synthetic data only.
"""

from __future__ import annotations

import io
import re
from collections import defaultdict
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import select

from saarini.db.models import Batch, Component, Hall, Offering, Placement, Version
from saarini.domain import export_doc as doc
from saarini.domain.group_labels import GroupRow, member_sections, plan_heads, plan_numbers
from saarini.domain.student_groups import _Reader
from saarini.domain.student_groups import group_text as student_group_text
from saarini.domain.students import evaluate
from saarini.io.export_excel import write_workbook
from saarini.io.export_pdf import write_pdf
from saarini.services import student_groups as sg_service
from saarini.services.export_data import live_export_input
from saarini.services.model_cache import get_compiled
from saarini.services.tutorial_sync import rename_groups, renumber_auto_groups
from tests.test_course_plan_screen import course, post_plan, term_with_mba
from tests.test_export import make_input, session
from tests.test_mcom_term import two_classes

TUT_NAME = re.compile(r"^(?P<head>(?:.*\s)?)Tut (?P<n>\d+)$")


def tut(batch: str, sections: tuple[str, ...] = (), no: int = 0, **kw: Any) -> doc.SessionText:
    return session(
        1,
        tag="T",
        course="Demo Course",
        batch=batch,
        whole_class=False,
        audience="DMCOM Sem III",
        audience_full="DMCOM Sem III",
        classes=("DMCOM Sem III",),
        sections=sections,
        group_no=no,
        component="Tutorial",
        **kw,
    )


# ------------------------------------------------------------------ 1. printing from the members
def test_a_group_of_several_sections_prints_without_a_section() -> None:
    assert doc.group_text(tut("Section A Tut 2", ("A", "B", "S3"))) == ("", "Tutorial Group 2")
    assert doc.group_text(tut("Section C Tut 1", ("A", "B"))) == ("", "Tutorial Group 1")
    # the same section of two classes is still a mixed group
    assert doc.group_text(tut("Tut 4", ("A", "A"))) == ("", "Tutorial Group 4")
    # a head with the class name in front of the section words goes the same way
    assert doc.group_text(tut("DMCOM Sem III Section A Tut 4", ("A", "B"), no=1)) == (
        "",
        "Tutorial Group 1",
    )


def test_a_group_of_one_section_prints_its_section_whatever_the_stored_head() -> None:
    assert doc.group_text(tut("Tut 3", ("B",))) == ("Section B", "Tutorial Group 3")
    assert doc.group_text(tut("Section A Tut 3", ("B",))) == ("Section B", "Tutorial Group 3")
    assert doc.group_text(tut("DMCOM Sem III Section A Tut 4", ("A",), no=2)) == (
        "Section A",
        "Tutorial Group 2",
    )


def test_the_number_is_the_one_worked_out_over_the_course() -> None:
    assert doc.group_text(tut("Section A Tut 9", ("A", "B"), no=3)) == ("", "Tutorial Group 3")
    assert doc.group_text(tut("Section A Tut 9", ("A", "B"))) == ("", "Tutorial Group 9")  # unknown


def test_practicals_follow_the_same_rule() -> None:
    def prac(batch: str, sections: tuple[str, ...], no: int = 0) -> doc.SessionText:
        return session(
            1,
            tag="P",
            course="Demo Course",
            batch=batch,
            whole_class=False,
            classes=("DMCOM Sem III",),
            sections=sections,
            group_no=no,
        )

    assert doc.group_text(prac("Group A", ("A", "B"))) == ("", "Practical Group 1")
    assert doc.group_text(prac("Section A Group B", ("A", "B", "C"))) == ("", "Practical Group 2")
    assert doc.group_text(prac("Section A Group B", ("A",))) == ("Section A", "Practical Group 2")
    assert doc.group_text(prac("Section A G2", ("B",))) == ("Section B", "Practical Group 2")
    assert doc.group_text(prac("Section A G1", ("A", "B"), no=3)) == ("", "Practical Group 3")


def test_a_mixed_group_reads_the_same_in_every_view() -> None:
    s = tut("Section A Tut 2", ("A", "B"), no=2)
    for view in ("class", "hall", "teacher", "day"):
        lines, _ = doc.cell_lines(s, view, "Hall 1", doc.Options())
        assert any(x == "DC 1: Demo Course (Tutorial Group 2)" for x in lines), (view, lines)
    assert doc.group_name(s) == "Tutorial Group 2"
    assert doc.group_name(tut("Tut 1", ("C",), no=1)) == "Section C, Tutorial Group 1"


def test_a_group_with_no_members_known_prints_as_before() -> None:
    plain = session(
        1,
        tag="T",
        course="Demo Course",
        batch="Section B Tut 2",
        whole_class=False,
        audience="DMBA Sem I, Section B",
        audience_full="DMBA Sem I, Section B",
    )
    assert doc.group_text(plain) == ("Section B", "Tutorial Group 2")
    bare = session(1, tag="T", course="Demo Course", batch="Tut 2")
    assert doc.group_text(bare) == ("", "Tutorial Group 2")


def test_a_snapshot_frozen_before_these_fields_loads_and_prints_as_before() -> None:
    inp = make_input([tut("Section A Tut 2", ("A", "B"), no=2)], [doc.Placement(1, 0, 1, 1)])
    frozen = doc.to_dict(inp)
    for s in frozen["sessions"].values():  # type: ignore[attr-defined]
        s.pop("sections")
        s.pop("group_no")
    old = doc.from_dict(frozen)
    assert old.sessions[1].sections == () and old.sessions[1].group_no == 0
    assert doc.group_text(old.sessions[1]) == ("Section A", "Tutorial Group 2")


# ------------------------------------------------------------------ the numbering, pure
def test_mixed_groups_are_numbered_over_the_whole_course_and_single_ones_per_section() -> None:
    rows = [
        GroupRow(1, "Section A", 1, (1, 1), ("A", "B")),
        GroupRow(2, "Section A", 2, (2, 2), ("A",)),
        GroupRow(3, "Section A", 3, (3, 3), ("A", "S3")),
        GroupRow(4, "Section B", 1, (4, 4), ("B", "S3")),
        GroupRow(5, "Section B", 2, (5, 5), ("B",)),
        GroupRow(6, "Section C", 1, (6, 6), ("C",)),
    ]
    got = plan_numbers(rows)
    assert got == {
        1: ("", 1),
        3: ("", 2),
        4: ("", 3),  # the mixed groups: one run
        2: ("Section A", 1),
        5: ("Section B", 1),
        6: ("Section C", 1),
    }
    assert plan_heads(rows)[""] == [1, 3, 4]
    # a name a hand-named group holds is skipped
    assert plan_numbers(rows, fixed=[("", 2)])[3] == ("", 3)
    # with nothing known the heads and numbers stay as the names say
    unknown = [GroupRow(1, "Section A", 5, (1, 1)), GroupRow(2, "Section A", 9, (2, 2))]
    assert plan_numbers(unknown) == {1: ("Section A", 1), 2: ("Section A", 2)}


class FakeBatch:
    def __init__(self, i: int, name: str, auto: bool = True) -> None:
        self.id, self.name, self.is_auto, self.sort_order = i, name, auto, i


def test_stored_names_follow_the_members_not_the_old_head() -> None:
    batches = [
        FakeBatch(1, "DM2 Sem III Tut 4"),  # mixed
        FakeBatch(2, "DM2 Sem III Tut 5"),  # one section
        FakeBatch(3, "DM2 Sem III Tut 6"),  # mixed
        FakeBatch(4, "DM1 Sem I Tut 2"),
        FakeBatch(5, "Odd name"),
        FakeBatch(6, "Section A Tut 1", auto=False),
    ]
    sections = {1: ("A", "B"), 2: ("B",), 3: ("A", "S3"), 4: ("A", "B")}
    assert renumber_auto_groups(batches, "tutorial", sections) == 4  # type: ignore[arg-type]
    assert [b.name for b in batches] == [
        "DM2 Sem III Tut 1",
        "DM2 Sem III Section B Tut 1",
        "DM2 Sem III Tut 2",
        "DM1 Sem I Tut 1",
        "Odd name",
        "Section A Tut 1",
    ]
    assert renumber_auto_groups(batches, "tutorial", sections) == 0  # type: ignore[arg-type]


def test_old_section_heads_of_mixed_groups_are_dropped_and_renumbered() -> None:
    batches = [
        FakeBatch(i, f"Section {s} Tut {n}")
        for i, (s, n) in enumerate(
            [("A", 1), ("A", 2), ("A", 3), ("B", 1), ("B", 2), ("C", 1)], start=1
        )
    ]
    sections = {1: ("A", "B"), 2: ("A",), 3: ("A", "S3"), 4: ("B", "S3"), 5: ("B",), 6: ("C",)}
    renumber_auto_groups(batches, "tutorial", sections)  # type: ignore[arg-type]
    assert [b.name for b in batches] == [
        "Tut 1",
        "Section A Tut 1",
        "Tut 2",
        "Tut 3",
        "Section B Tut 1",
        "Section C Tut 1",
    ]
    prac = [
        FakeBatch(1, "Section A G1"),
        FakeBatch(2, "Section A G2"),
        FakeBatch(3, "Section B G1"),
    ]
    renumber_auto_groups(prac, "practical", {1: ("A", "B"), 2: ("A", "B"), 3: ("B",)})  # type: ignore[arg-type]
    assert [b.name for b in prac] == ["Group 1", "Group 2", "Section B G1"]


def test_without_members_the_old_renumbering_is_unchanged() -> None:
    batches = [FakeBatch(1, "Section A Tut 4"), FakeBatch(2, "Section A Tut 9")]
    assert renumber_auto_groups(batches, "tutorial") == 2  # type: ignore[arg-type]
    assert [b.name for b in batches] == ["Section A Tut 1", "Section A Tut 2"]


# ------------------------------------------------------------------ with a database
def put_everything_somewhere(c: TestClient, term: int) -> doc.ExportInput:
    """A draft with every session placed (a printout does not mind clashes); its printable input."""
    vid = c.post(f"/api/terms/{term}/versions", json={"name": "Labels"}).json()["id"]
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        model, _index = get_compiled(ses, term)
        halls = [h.id for h in ses.scalars(select(Hall).where(Hall.is_active.is_(True)))]
        for n, s in enumerate(model.sessions.values()):
            ses.add(
                Placement(
                    version_id=vid,
                    session_id=s.id,
                    day=n % 5,
                    start_period=1 + (n // 5) % 6,
                    hall_id=None if s.hall_optional or not halls else halls[n % len(halls)],
                )
            )
        ses.commit()
        version = ses.get(Version, vid)
        assert version is not None
        return live_export_input(ses, version)


def make_groups(c: TestClient, size: int, mix: bool) -> dict[str, Any]:
    """The two X-year classes with automatic tutorial groups of at most `size` students: groups of
    each class apart (heads carry the class name) or shared by both classes (`mix`: no head)."""
    s = two_classes(c, tutorial={"max_size": size, "mix_cohorts": mix})
    r = c.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    assert r.status_code == 200, r.text
    return s


def facts(c: TestClient, term: int) -> list[tuple[int, str, str, tuple[str, ...]]]:
    """(batch id, stored name, class name, sections of its students) of every automatic tutorial
    group, read from the student units and not from any name."""
    out = []
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        _model, index = get_compiled(ses, term)
        for b, comp in ses.execute(
            select(Batch, Component).join(Component).where(Component.kind == "tutorial")
        ).all():
            off = ses.get(Offering, comp.offering_id)
            assert off is not None
            mask = evaluate(index, b.audience or off.audience)
            cls = {index.cohorts[u.cohort_id].name for u in index.units_in(mask)}
            out.append((b.id, b.name, ", ".join(sorted(cls)), member_sections(index, mask)))
    return out


def expected_head(cls: str, sections: tuple[str, ...], mix: bool) -> str:
    own = "" if mix else f"{cls} "
    return f"{own}Section {sections[0]} " if len(sections) == 1 else own


def age_the_names(c: TestClient, term: int, mix: bool) -> None:
    """Names as an older build left them: a section in every head (whatever the group holds) and
    numbers that do not start at 1."""
    cls = {i: name for i, _n, name, _s in facts(c, term)}
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        for n, b in enumerate(ses.scalars(select(Batch).where(Batch.is_auto.is_(True))).all()):
            head = "" if mix else f"{cls[b.id]} "
            b.name = f"{head}Section {'ABC'[n % 3]} Tut {20 + n}"
        ses.commit()


@pytest.mark.parametrize("mix", [False, True])
def test_stored_names_have_a_section_only_when_the_group_is_in_one_section(
    admin: TestClient, mix: bool
) -> None:
    s = make_groups(admin, 12, mix)
    got = facts(admin, s["term"])
    assert any(len(sec) > 1 for *_x, sec in got) and any(len(sec) == 1 for *_x, sec in got)
    per_head: dict[str, list[int]] = defaultdict(list)
    for _id, name, cls, sec in got:
        m = TUT_NAME.match(name)
        assert m, name
        assert m.group("head") == expected_head(cls, sec, mix), (name, sec)
        per_head[m.group("head")].append(int(m.group("n")))
    assert all(sorted(v) == list(range(1, len(v) + 1)) for v in per_head.values()), per_head
    # a second sync changes nothing, and a rebuild gives the same names
    again = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert again.json()["changed"] == 0 and again.json()["created"] == 0
    assert sorted(facts(admin, s["term"])) == sorted(got)
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    assert sorted(n for _i, n, _c, _s in facts(admin, s["term"])) == sorted(n for _i, n, *_ in got)


@pytest.mark.parametrize("mix", [False, True])
def test_a_sync_repairs_old_names_whose_head_names_a_section_the_group_is_not_in(
    admin: TestClient, mix: bool
) -> None:
    s = make_groups(admin, 12, mix)
    before = {i: (name, sec) for i, name, _c, sec in facts(admin, s["term"])}
    age_the_names(admin, s["term"], mix)
    r = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert r.json()["changed"] >= 1 and r.json()["created"] == 0 and r.json()["removed"] == 0
    after = {i: (name, sec) for i, name, _c, sec in facts(admin, s["term"])}
    assert set(after) == set(before)  # the same groups: only their names changed
    assert {n for n, _s in after.values()} == {n for n, _s in before.values()}
    again = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert again.json()["changed"] == 0


def test_a_regroup_renames_the_groups_it_changed_without_a_sync(admin: TestClient) -> None:
    s = make_groups(admin, 12, mix=False)
    right = sorted(name for _i, name, _c, _s in facts(admin, s["term"]))
    age_the_names(admin, s["term"], mix=False)
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        comps = set(ses.scalars(select(Batch.component_id).where(Batch.is_auto.is_(True))))
        assert rename_groups(ses, s["term"], comps) >= 1
        ses.commit()
    assert sorted(name for _i, name, _c, _s in facts(admin, s["term"])) == right


def printed_groups(inp: doc.ExportInput) -> dict[tuple[str, tuple[str, ...], str], tuple[str, str]]:
    """{(course code, classes, stored name): (head, printed)} of every tutorial group."""
    out: dict[tuple[str, tuple[str, ...], str], tuple[str, str]] = {}
    for s in inp.sessions.values():
        if s.tag == "T":
            got = doc.group_text(s)
            assert got is not None
            out[(s.code, s.classes, s.batch)] = got
    return out


@pytest.mark.parametrize("mix", [False, True])
def test_old_names_print_right_before_any_sync(admin: TestClient, mix: bool) -> None:
    """The real data still has names like "Section A Tut 7" on groups that hold three sections."""
    s = make_groups(admin, 12, mix)
    age_the_names(admin, s["term"], mix)
    inp = put_everything_somewhere(admin, s["term"])
    got = printed_groups(inp)
    mixed = single = 0
    by_course: dict[Any, list[tuple[str, str]]] = defaultdict(list)
    members = {name: sec for _i, name, _c, sec in facts(admin, s["term"])}
    for (code, classes, stored), (head, printed) in got.items():
        by_course[code if mix else (code, classes)].append((head, printed))
        sec = members[stored]
        if len(sec) > 1:
            mixed += 1
            assert head == "", (stored, sec, head)
        else:
            single += 1
            assert len(sec) == 1 and head == f"Section {sec[0]}", (stored, sec, head)
    assert mixed and single
    for key, rows in by_course.items():  # no number twice in one course of a class, none skipped
        per_head: dict[str, list[int]] = defaultdict(list)
        for head, printed in rows:
            per_head[head].append(int(printed.rsplit(" ", 1)[1]))
        assert all(sorted(v) == list(range(1, len(v) + 1)) for v in per_head.values()), (key, rows)
    # the list view (and so the Excel list) says the same, and no old shape is left in a cell
    pages = doc.build_pages(inp, doc.Options(views=("class", "list")))
    cells = [
        " | ".join(it.lines)
        for p in pages
        if isinstance(p, doc.GridPage)
        for c in p.cells
        for it in c.items
    ]
    assert cells and not [t for t in cells if re.search(r"Section [A-Z0-9]+ Tut|Tut \d", t)]
    listed = next(p for p in pages if isinstance(p, doc.TablePage))
    assert {r[8] for r in listed.rows if r[7] == "Tutorial"} == {
        f"{head}, {printed}" if head else printed for head, printed in got.values()
    }


@pytest.mark.parametrize("mix", [False, True])
def test_the_student_groups_tool_prints_the_names_the_timetable_prints(
    admin: TestClient, mix: bool
) -> None:
    s = make_groups(admin, 12, mix)
    age_the_names(admin, s["term"], mix)
    inp = put_everything_somewhere(admin, s["term"])
    printed = []
    for sess in inp.sessions.values():
        if sess.tag == "T":
            head, num = doc.group_text(sess) or ("", "")
            printed.append(f"{head}, {num}" if head else num)
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        vid = ses.scalars(select(Version).where(Version.term_id == s["term"])).one().id
        recs = [b for b in sg_service._batches(ses, s["term"], vid) if b.kind == "tutorial"]
    names = sorted({n for _i, _nm, n, _s in facts(admin, s["term"])})
    reader = _Reader(recs, {}, lambda _d, _s, _n: "", names)
    assert recs and len(recs) == len(printed)
    assert sorted(reader.printed(b)[0] for b in recs) == sorted(printed)


def test_a_class_with_sections_prints_each_groups_own_section_and_one_section_prints_none(
    admin: TestClient,
) -> None:
    """MBA-like classes (no student codes): a tutorial group and a practical half of Section A say
    so; where only one section has students there is no section to tell apart."""
    s = term_with_mba(admin, sections=(60, 50))
    c1 = course(admin, s, "MB 3.1", "2-1-1")
    assert post_plan(admin, s, [{"course_id": c1, "who": "Sections A+B"}]).status_code == 200
    inp = put_everything_somewhere(admin, s["term"])
    got = {(x.tag, x.batch): doc.group_text(x) for x in inp.sessions.values() if x.tag in "TP"}
    tutorials = sorted(v for (tag, _b), v in got.items() if tag == "T" and v)
    assert tutorials == [
        ("Section A", "Tutorial Group 1"),
        ("Section A", "Tutorial Group 2"),
        ("Section B", "Tutorial Group 1"),
        ("Section B", "Tutorial Group 2"),
    ]
    # practical halves cut every section in two: Group A is half of A and half of B (mixed)
    assert sorted(v for (tag, _b), v in got.items() if tag == "P" and v) == [
        ("", "Practical Group 1"),
        ("", "Practical Group 2"),
    ]


def test_a_class_with_one_populated_section_prints_no_section(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70, 0))  # section B has no students yet
    c1 = course(admin, s, "MB 3.1", "2-1-1")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    inp = put_everything_somewhere(admin, s["term"])
    got = [doc.group_text(x) for x in inp.sessions.values() if x.tag in "TP"]
    assert got and all(g is not None and g[0] == "" for g in got), got


def test_the_student_groups_name_function_takes_members_and_number() -> None:
    assert student_group_text("tutorial", "Section A Tut 3", ["M.Com Sem III"], None) == (
        "Section A, Tutorial Group 3",
        "",
    )
    assert student_group_text(
        "tutorial", "Section A Tut 3", ["M.Com Sem III"], None, sections=("A", "B"), number=2
    ) == ("Tutorial Group 2", "")
    assert student_group_text(
        "practical", "Section A Group B", [], None, sections=("A",), number=0
    ) == ("Section A, Practical Group 2", "B")
    assert student_group_text(
        "practical", "Section A G1", [], None, sections=("A", "B"), number=3
    ) == ("Practical Group 3", "C")


# ------------------------------------------------------------------ 2. the PDF legend
def legend_input(n_teachers: int = 14) -> doc.ExportInput:
    long_course = "Cross-Cultural Consumer Behaviour and Industrial Buying Behaviour Studies"
    teachers = tuple(f"Prof. Demo Teacher Surname {i:02d}" for i in range(n_teachers))
    sessions = []
    for i in range(1, 13):
        sessions.append(
            session(
                i,
                code=f"COMC0{i:02d}",
                course=long_course if i == 3 else f"Demo Course {i}",
                short=f"Demo {i}",
                teachers=teachers if i in (3, 4) else (f"Dr D{i:03}",),
                teachers_full=teachers if i in (3, 4) else (f"Dr Demo {i:03}",),
                teacher_ids=(i,),
            )
        )
    return make_input(
        sessions, [doc.Placement(s.id, (s.id - 1) % 5, 1 + (s.id - 1) // 5, 1) for s in sessions]
    )


def pdf_text(data: bytes) -> list[str]:
    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


@pytest.mark.parametrize("paper", ["A4", "A3"])
def test_the_class_page_legend_wraps_instead_of_cutting_with_dots(paper: str) -> None:
    inp = legend_input()
    opts = doc.Options(views=("class",), paper=paper)
    pages = doc.build_pages(inp, opts)
    assert pages[0].legend  # type: ignore[union-attr]
    text = squash(" ".join(pdf_text(write_pdf(pages, inp, opts))))
    assert "…" not in text and "..." not in text
    # the whole course name and every teacher of the long lists are there
    assert "Cross-Cultural Consumer Behaviour and Industrial Buying Behaviour Studies" in text
    for i in range(14):
        assert f"Surname {i:02d}" in text


def test_a_legend_too_long_for_the_page_continues_on_a_continued_sheet() -> None:
    teachers = tuple(f"Prof. Demo Teacher Surname {i:02d}" for i in range(40))
    sessions = [
        session(
            i,
            code=f"COMC{i:03d}",
            course=f"Demo Course {i} of a Long and Winding Title",
            teachers=teachers,
            teachers_full=teachers,
            teacher_ids=(i,),
        )
        for i in range(1, 41)
    ]
    inp = make_input(
        sessions, [doc.Placement(s.id, (s.id - 1) % 5, 1 + (s.id - 1) // 5, 1) for s in sessions]
    )
    opts = doc.Options(views=("class",), include_teachers=False)
    pages = doc.build_pages(inp, opts)
    data = write_pdf(pages, inp, opts)
    texts = pdf_text(data)
    joined = squash(" ".join(texts))
    assert "…" not in joined
    assert len(texts) >= 2 and any("(continued)" in t for t in texts[1:])
    for i in (1, 20, 40):
        assert f"COMC{i:03d}" in joined
    assert joined.count("Surname 39") >= 40  # every course lists every teacher in full


@pytest.mark.parametrize("scale", ["mcom", "tiny"])
def test_no_legend_of_the_synthetic_terms_is_cut(admin: TestClient, scale: str) -> None:
    from tests.test_export_labels import place_everything

    inp, _ = place_everything(admin, scale)
    opts = doc.Options(views=("class",))
    pages = doc.build_pages(inp, opts)
    texts = pdf_text(write_pdf(pages, inp, opts))
    assert texts and not [t for t in texts if "…" in t]


# ------------------------------------------------------------------ 3. Excel tab names
def tabs_input(class_names: list[str]) -> tuple[doc.ExportInput, doc.Options]:
    sessions = [
        session(i, classes=(n,), class_ids=(i,), audience=n, audience_full=n)
        for i, n in enumerate(class_names, start=1)
    ]
    inp = make_input(sessions, [doc.Placement(s.id, 0, 1, 1) for s in sessions])
    inp.classes = [(i, n) for i, n in enumerate(class_names, start=1)]
    return inp, doc.Options(views=("class",))


LONG_CLASSES = [
    f"MBA ({prog}) Sem {sem}"
    for prog in ("Business Analytics", "Human Resource Management", "International Business")
    for sem in ("I", "II", "III", "IV")
] + ["M.Com Sem I", "M.Com Sem III", "M.Com (1 Year) Sem I"]


def test_tab_names_are_short_unique_and_keep_the_semester() -> None:
    inp, opts = tabs_input(LONG_CLASSES)
    wb = load_workbook(io.BytesIO(write_workbook(doc.build_pages(inp, opts), inp, opts)))
    names = wb.sheetnames
    assert len(names) == len(LONG_CLASSES) == len({n.lower() for n in names})
    assert all(len(n) <= 31 for n in names)
    for cls, ws in zip(LONG_CLASSES, wb.worksheets, strict=True):
        heading = [c.value for row in ws.iter_rows() for c in row if c.value == cls]
        assert heading, (cls, ws.title)  # the sheet holds this very class
        assert ws.title.split()[-1] == cls.split()[-1]  # ... with its own semester number
        assert "Sem" in ws.title
    assert "MBA BA Sem III" in names and "MBA HRM Sem I" in names and "MBA IB Sem III" in names


def test_two_classes_that_would_get_the_same_short_name_are_told_apart() -> None:
    both = ["MBA (Business Analytics) Sem III", "MBA (Banking And Accounting) Sem III"]
    inp, opts = tabs_input(both)
    wb = load_workbook(io.BytesIO(write_workbook(doc.build_pages(inp, opts), inp, opts)))
    assert wb.sheetnames == ["MBA BA Sem III", "MBA BA Sem III (2)"]


def test_teacher_hall_and_day_tabs_that_are_too_long_never_cut_a_word() -> None:
    inp = make_input(
        [session(1), session(2, teacher_ids=(2,))],
        [doc.Placement(1, 0, 1, 1), doc.Placement(2, 1, 1, 1)],
    )
    long_a = "Prof. Venkatachalapathy Subramanian Krishnamurthy Iyer"
    long_b = "Prof. Venkatachalapathy Subramanian Krishnamurthy Iyengar"
    inp.teachers = [(1, long_a), (2, long_b)]
    inp.sessions[1] = session(1, teacher_ids=(1,))
    inp.sessions[2] = session(2, teacher_ids=(2,))
    inp.halls[0] = doc.HallText(
        1, "Demo Hall of the Faculty of Commerce and Business", "Main", True, 80
    )
    opts = doc.Options(views=("teacher", "hall"))
    pages = doc.build_pages(inp, opts)
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    names = wb.sheetnames
    assert len(names) == len({n.lower() for n in names}) and all(len(n) <= 31 for n in names)
    full_words = set(
        " ".join([long_a, long_b, inp.halls[0].name, "Hall 2"]).replace(".", "").split()
    )
    for n in names:
        for word in re.sub(r"\(\d+\)", "", n).replace(".", "").split():
            assert word in full_words or len(word) == 1, (n, word)  # whole words or initials


# ------------------------------------------------------------------ 4. the hall page title
def test_a_hall_named_like_its_building_is_titled_once() -> None:
    inp = make_input([session(1)], [doc.Placement(1, 0, 1, 1)])
    inp.halls = [
        doc.HallText(1, "Pragya Bhawan", "Pragya Bhawan", False, 40),
        doc.HallText(2, "Hall 2", "Annexe", False, 40),
        doc.HallText(3, "annexe 3", "Annexe 3 ", False, 40),
    ]
    opts = doc.Options(views=("hall",))
    pages = doc.build_pages(inp, opts)
    assert [p.heading for p in pages[:3]] == ["Pragya Bhawan", "Hall 2, Annexe", "annexe 3"]
    wb = load_workbook(io.BytesIO(write_workbook(pages, inp, opts)))
    flat = [c.value for row in wb.worksheets[0].iter_rows() for c in row if c.value]
    assert "Pragya Bhawan" in flat and "Pragya Bhawan, Pragya Bhawan" not in flat
