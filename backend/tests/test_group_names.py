"""Automatic tutorial and practical group names restart at 1 for every course, after a rebuild and
after a plain sync, whatever number the old groups reached. Names only: a group keeps its id, its
students, sessions, placements and teachers. Hand-named groups are never renamed. Synthetic data.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import Batch, BatchTeacher, Component, Placement
from saarini.db.models import Session as SessionRow
from saarini.domain import export_doc as doc
from saarini.services.tutorial_sync import renumber_auto_groups
from tests.test_course_plan_screen import components, course, post_plan, term_with_mba
from tests.test_export import session as export_session
from tests.test_mcom_term import two_classes
from tests.test_student_groups import add_practical

TUT = re.compile(r"^(?P<head>(?:.*\s)?)Tut (?P<n>\d+)$")
PRAC = re.compile(r"^(?:Group (?P<n>\d+)|(?P<head>.+) G(?P<m>\d+))$")


def sync(c: TestClient, term: int, rebuild: bool) -> dict[str, Any]:
    r = c.post(f"/api/terms/{term}/tutorial-groups/sync", json={"rebuild": rebuild})
    assert r.status_code == 200, r.text
    return r.json()


def db(c: TestClient) -> Any:
    return c.app.state.db.session()  # type: ignore[attr-defined]


def numbers(names: list[str], kind: str) -> dict[str, list[int]]:
    """{head: sorted numbers} of the stored names of one component."""
    out: dict[str, list[int]] = defaultdict(list)
    for name in names:
        if kind == "tutorial":
            m = TUT.match(name)
            assert m, name
            out[m.group("head")].append(int(m.group("n")))
        else:
            m = PRAC.match(name)
            assert m, name
            out[m.group("head") or ""].append(int(m.group("n") or m.group("m")))
    return {h: sorted(v) for h, v in out.items()}


def restarts_at_one(names: list[str], kind: str) -> bool:
    got = numbers(names, kind)
    return bool(got) and all(v == list(range(1, len(v) + 1)) for v in got.values())


def comp_names(c: TestClient, kind: str) -> dict[int, list[str]]:
    """{component id: names of its automatic batches in sort order}"""
    with db(c) as ses:
        out: dict[int, list[str]] = {}
        for comp in ses.scalars(select(Component).where(Component.kind == kind)):
            rows = ses.scalars(
                select(Batch)
                .where(Batch.component_id == comp.id, Batch.is_auto.is_(True))
                .order_by(Batch.sort_order, Batch.id)
            )
            out[comp.id] = [b.name for b in rows]
        return out


def identity(c: TestClient, kind: str) -> list[tuple[Any, ...]]:
    """Everything about the automatic batches of a kind except their names."""
    with db(c) as ses:
        rows = []
        for b in ses.scalars(
            select(Batch).join(Component).where(Component.kind == kind, Batch.is_auto.is_(True))
        ).all():
            sessions = sorted(
                s.id for s in ses.scalars(select(SessionRow).where(SessionRow.batch_id == b.id))
            )
            teachers = [
                t.teacher_id
                for t in ses.scalars(
                    select(BatchTeacher)
                    .where(BatchTeacher.batch_id == b.id)
                    .order_by(BatchTeacher.position)
                )
            ]
            placed = sorted(
                (p.session_id, p.day, p.start_period, p.is_locked)
                for p in ses.scalars(select(Placement).where(Placement.session_id.in_(sessions)))
            )
            rows.append((b.id, repr(b.audience), sessions, teachers, placed, b.sort_order))
        return sorted(rows)


def climb(c: TestClient, kind: str, by: int = 7) -> None:
    """Make the names climb as an old rebuild left them: add `by` to every number."""
    with db(c) as ses:
        for b in ses.scalars(
            select(Batch).join(Component).where(Component.kind == kind, Batch.is_auto.is_(True))
        ):
            m = TUT.match(b.name) if kind == "tutorial" else PRAC.match(b.name)
            assert m, b.name
            if kind == "tutorial":
                b.name = f"{m.group('head')}Tut {int(m.group('n')) + by}"
            elif m.group("n"):
                b.name = f"Group {int(m.group('n')) + by}"
            else:
                b.name = f"{m.group('head')} G{int(m.group('m')) + by}"
        ses.commit()


def place_one(c: TestClient, term: int, kind: str) -> None:
    """A version with a locked placement on one session of each automatic batch of a kind."""
    vid = c.post(f"/api/terms/{term}/versions", json={"name": "Names"}).json()["id"]
    with db(c) as ses:
        for n, b in enumerate(
            ses.scalars(
                select(Batch).join(Component).where(Component.kind == kind, Batch.is_auto.is_(True))
            ).all()
        ):
            row = ses.scalars(select(SessionRow).where(SessionRow.batch_id == b.id)).first()
            assert row is not None
            ses.add(
                Placement(
                    version_id=vid, session_id=row.id, day=n % 5, start_period=1 + n % 6,
                    hall_id=None, is_locked=bool(n % 2),
                )
            )  # fmt: skip
        ses.commit()


# ---------------------------------------------------------------- tutorials with student codes
def test_a_rebuild_restarts_the_tutorial_names_at_one_each_time(admin: TestClient) -> None:
    s = two_classes(admin)
    for n in range(3):
        sync(admin, s["term"], rebuild=True)
        (names,) = comp_names(admin, "tutorial").values()
        assert len(names) >= 3
        assert restarts_at_one(names, "tutorial"), (n, names)


def test_a_rebuild_with_new_group_sizes_restarts_at_one(admin: TestClient) -> None:
    s = two_classes(admin)
    for size in (12, 25, 9, 30):
        with db(admin) as ses:
            comp = ses.scalars(select(Component).where(Component.kind == "tutorial")).one()
            comp.auto_group = {**(comp.auto_group or {}), "max_size": size}
            ses.commit()
        sync(admin, s["term"], rebuild=True)
        (names,) = comp_names(admin, "tutorial").values()
        assert restarts_at_one(names, "tutorial"), (size, names)


def test_a_plain_sync_renames_a_course_whose_names_climb_and_keeps_everything_else(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    place_one(admin, s["term"], "tutorial")
    before = identity(admin, "tutorial")
    (good,) = comp_names(admin, "tutorial").values()
    climb(admin, "tutorial")
    (bad,) = comp_names(admin, "tutorial").values()
    assert bad != good and not restarts_at_one(bad, "tutorial")
    out = sync(admin, s["term"], rebuild=False)
    assert out["created"] == 0 and out["removed"] == 0
    (names,) = comp_names(admin, "tutorial").values()
    assert names == good  # the same group has the same place in the list
    assert identity(admin, "tutorial") == before  # ids, students, sessions, placements, teachers


def test_a_second_sync_changes_nothing(admin: TestClient) -> None:
    s = two_classes(admin)
    climb(admin, "tutorial")
    first = sync(admin, s["term"], rebuild=False)
    assert first["changed"] >= 1 and first["created"] == 0 and first["removed"] == 0
    with db(admin) as ses:
        stamp = [(b.id, b.rev, b.updated_at, b.name) for b in ses.scalars(select(Batch))]
    again = sync(admin, s["term"], rebuild=False)
    assert again["changed"] == 0 and again["created"] == 0 and again["removed"] == 0
    with db(admin) as ses:
        assert [(b.id, b.rev, b.updated_at, b.name) for b in ses.scalars(select(Batch))] == stamp


def test_hand_named_groups_are_never_renamed_and_their_names_are_taken(admin: TestClient) -> None:
    s = two_classes(admin)
    (first,) = comp_names(admin, "tutorial").values()
    head = TUT.match(first[0]).group("head")  # type: ignore[union-attr]
    taken = f"{head}Tut 2"
    with db(admin) as ses:
        comp = ses.scalars(select(Component).where(Component.kind == "tutorial")).one()
        for name in (taken, "Lab batch"):
            ses.add(
                Batch(
                    component_id=comp.id,
                    name=name,
                    periods_per_week=1,
                    is_auto=False,
                    sort_order=0,
                )
            )
        ses.commit()
    climb(admin, "tutorial")
    sync(admin, s["term"], rebuild=False)
    sync(admin, s["term"], rebuild=True)
    with db(admin) as ses:
        hand = sorted(b.name for b in ses.scalars(select(Batch).where(Batch.is_auto.is_(False))))
        assert hand == sorted(["Lab batch", taken, "Whole class"])  # the lecture is a hand batch
    (names,) = comp_names(admin, "tutorial").values()
    assert taken not in names  # the hand-named "Tut 2" is respected
    nums = numbers(names, "tutorial")[head]
    assert nums == [1, *range(3, len(nums) + 2)]  # no gap but the taken number, no duplicate
    assert len(set(names)) == len(names)


# ---------------------------------------------------------------- practicals
def test_practical_names_restart_at_one_for_each_lecture_group(admin: TestClient) -> None:
    s = two_classes(admin)
    add_practical(admin, s)
    sync(admin, s["term"], rebuild=True)
    (names,) = comp_names(admin, "practical").values()
    assert len(names) >= 4 and restarts_at_one(names, "practical"), names
    for _ in range(2):
        sync(admin, s["term"], rebuild=True)
        (again,) = comp_names(admin, "practical").values()
        assert restarts_at_one(again, "practical"), again
    place_one(admin, s["term"], "practical")
    before = identity(admin, "practical")
    (good,) = comp_names(admin, "practical").values()
    climb(admin, "practical", by=5)
    (bad,) = comp_names(admin, "practical").values()
    assert not restarts_at_one(bad, "practical")
    sync(admin, s["term"], rebuild=False)
    (fixed,) = comp_names(admin, "practical").values()
    assert fixed == good
    assert identity(admin, "practical") == before
    assert any(" G" in n for n in fixed)  # "<label> G<n>"


def test_whole_class_practicals_are_called_group_n() -> None:
    """The renumbering on its own: "Group n" and "<label> G<n>" restart per head."""

    class B:
        def __init__(self, i: int, name: str, auto: bool = True) -> None:
            self.id, self.name, self.is_auto, self.sort_order = i, name, auto, i

    batches = [
        B(1, "Group 4"),
        B(2, "Group 9"),
        B(3, "Section A G3"),
        B(4, "Section A G8"),
        B(5, "Section B G2"),
        B(6, "Group 7", auto=False),
        B(7, "Odd name"),
    ]
    renamed = renumber_auto_groups(batches, "practical")  # type: ignore[arg-type]
    assert renamed == 5
    assert [b.name for b in batches] == [
        "Group 1",
        "Group 2",
        "Section A G1",
        "Section A G2",
        "Section B G1",
        "Group 7",  # typed by hand: left, and its number is taken
        "Odd name",
    ]
    assert renumber_auto_groups(batches, "practical") == 0  # type: ignore[arg-type]


def test_the_number_a_hand_named_group_holds_is_skipped() -> None:
    class B:
        def __init__(self, i: int, name: str, auto: bool = True) -> None:
            self.id, self.name, self.is_auto, self.sort_order = i, name, auto, i

    batches = [B(1, "Group 1", auto=False), B(2, "Group 5"), B(3, "Group 6")]
    assert renumber_auto_groups(batches, "practical") == 2  # type: ignore[arg-type]
    assert [b.name for b in batches] == ["Group 1", "Group 2", "Group 3"]


# ---------------------------------------------------------------- MBA classes (sections only)
def test_mba_classes_are_renumbered_the_same_way(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 50))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1, "who": "Sections A+B"}]).status_code == 200
    (good,) = comp_names(admin, "tutorial").values()
    assert restarts_at_one(good, "tutorial") and len(good) == 4
    before = identity(admin, "tutorial")
    climb(admin, "tutorial")
    sync(admin, s["term"], rebuild=False)
    (names,) = comp_names(admin, "tutorial").values()
    assert names == good and identity(admin, "tutorial") == before
    assert sync(admin, s["term"], rebuild=True)["created"] == 0
    assert identity(admin, "tutorial") == before
    assert [b["name"] for b in components(admin, s["term"], "MB 3.1")["tutorial"]] == good


# ---------------------------------------------------------------- what is printed
def test_the_printed_names_are_tutorial_group_one_to_n(admin: TestClient) -> None:
    s = two_classes(admin)
    sync(admin, s["term"], rebuild=True)
    sync(admin, s["term"], rebuild=True)
    (names,) = comp_names(admin, "tutorial").values()
    per_head: dict[str, list[int]] = defaultdict(list)
    for name in names:
        t = export_session(1, tag="T", course="Demo Course", batch=name, whole_class=False)
        line = doc.cell_lines(t, "class", None, doc.Options(include_teachers=False))[0][0]
        m = re.fullmatch(
            r"DC 1: Demo Course \((?:(?P<head>.+), )?Tutorial Group (?P<n>\d+)\)", line
        )
        assert m, line
        per_head[m.group("head") or ""].append(int(m.group("n")))
    assert per_head and all(v == list(range(1, len(v) + 1)) for v in per_head.values()), per_head
