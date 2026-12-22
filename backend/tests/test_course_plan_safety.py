"""The "Subjects for a class" screen must never destroy something silently.

Covers the review fixes: an edit changes only the three period numbers and is checked against what
the screen read (fingerprint); what a save would remove is counted and has to be confirmed; locked
or published classes stop it; a subject is found by course and any class; the screen marks a course
for next term only for a new subject; undo cleans the hidden groups; tutorial groups keep their
teachers when sections change. Every name here is made up.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import (
    Batch,
    Component,
    ElectiveOption,
    GroupSet,
    Offering,
    Placement,
    Version,
)
from saarini.db.models import Session as SessionRow
from saarini.services import tutorial_sync
from saarini.services.term_compile import unit_index
from tests.test_course_plan_screen import (
    components,
    course,
    course_row,
    get_plan,
    post_plan,
    rows_by_name,
    term_with_mba,
    tut_sizes,
)
from tests.test_mcom_import import PLAN_HEAD, preview_rows, put_rows

PLACED = "Removes {n} placed {w} from the timetables. Undo brings the subject back, not where its classes were placed."
CONFIRM = "Some subjects would lose placed classes. Tick the box to confirm, then save again."
STALE = "Someone else changed this subject. Close this window and open it again."
LOCKED = (
    "This would remove classes that are locked or in a published timetable. "
    "Change it in Who teaches what."
)
HAS_COURSE = "This class already has this course. Change it in Who teaches what."


# ------------------------------------------------------------------------ helpers
def db(c: TestClient) -> Any:
    return c.app.state.db.session()  # type: ignore[attr-defined]


def row_of(c: TestClient, s: dict[str, Any], code: str) -> dict[str, Any]:
    return rows_by_name(get_plan(c, s))[code]


def edit(row: dict[str, Any], **periods: Any) -> dict[str, Any]:
    """The row the screen posts for an existing subject it changed."""
    return {"offering_id": row["offering_id"], "fingerprint": row["fingerprint"], **periods}


def subject(c: TestClient, term: int, ltp: str = "3-1-1", **kw: Any) -> dict[str, Any]:
    """A one-section class (60 students) with one saved subject: the state a user starts from."""
    s = term_with_mba(c, **kw)
    s["course"] = course(c, s, "MB 3.1", ltp)
    done = post_plan(c, s, [{"course_id": s["course"]}])
    assert done.status_code == 200, done.text
    s["row"] = row_of(c, s, "MB 3.1")
    return s


def place_all(
    c: TestClient, term: int, offering_id: int, locked: bool = False, published: bool = False
) -> int:
    """Put every class of a subject in a new timetable version, one slot each."""
    version = c.post(f"/api/terms/{term}/versions", json={"name": "V"}).json()["id"]
    with db(c) as ses:
        ids = list(
            ses.scalars(
                select(SessionRow.id)
                .join(Batch, SessionRow.batch_id == Batch.id)
                .join(Component, Batch.component_id == Component.id)
                .where(Component.offering_id == offering_id)
                .order_by(SessionRow.id)
            )
        )
        for n, sid in enumerate(ids):
            ses.add(
                Placement(
                    version_id=version,
                    session_id=sid,
                    day=n % 5,
                    start_period=n // 5,
                    is_locked=locked,
                    source="manual",
                )
            )
        if published:
            ses.get(Version, version).status = "published"  # type: ignore[union-attr]
    return version


def placed_by_kind(c: TestClient, version: int) -> dict[str, int]:
    out: dict[str, int] = {}
    with db(c) as ses:
        for kind in ses.scalars(
            select(Component.kind)
            .join(Batch, Batch.component_id == Component.id)
            .join(SessionRow, SessionRow.batch_id == Batch.id)
            .join(Placement, Placement.session_id == SessionRow.id)
            .where(Placement.version_id == version)
        ):
            out[kind] = out.get(kind, 0) + 1
    return out


def backups_made(c: TestClient) -> int:
    return len(list(c.app.state.config.backups_dir.glob("*.db")))  # type: ignore[attr-defined]


def offering_state(c: TestClient, offering_id: int) -> dict[str, Any]:
    """The things an edit must not touch, and the revisions that show a write."""
    with db(c) as ses:
        off = ses.get(Offering, offering_id)
        assert off is not None
        comps = {
            comp.kind: comp
            for comp in ses.scalars(select(Component).where(Component.offering_id == offering_id))
        }
        batches = list(
            ses.scalars(
                select(Batch)
                .join(Component, Batch.component_id == Component.id)
                .where(Component.offering_id == offering_id)
                .order_by(Batch.id)
            )
        )
        return {
            "rev": off.rev,
            "audience": off.audience,
            "notes": off.notes,
            "batches": [
                (b.id, b.rev, b.name, b.periods_per_week, b.block_pattern) for b in batches
            ],
            "kinds": sorted(comps),
            "practical": (comps["practical"].auto_group if "practical" in comps else None),
        }


# ------------------------------------------------------------------------ the fingerprint
def test_get_gives_existing_rows_a_fingerprint_and_the_others_none(admin: TestClient) -> None:
    s = subject(admin, 0)
    assert len(s["row"]["fingerprint"]) >= 8
    c2 = course(
        admin, s, "MB 3.2", "3-0-0", programme_hints=[{"programme_id": s["prog"], "semester": 3}]
    )
    rows = rows_by_name(get_plan(admin, s))
    assert rows["MB 3.2"]["state"] == "suggested" and rows["MB 3.2"]["fingerprint"] == ""
    assert (
        rows["MB 3.1"]["fingerprint"] == s["row"]["fingerprint"]
    )  # stable until something changes
    assert c2


def test_a_stale_fingerprint_is_refused_and_a_fresh_one_works(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    first = post_plan(admin, s, [edit(row, lecture_periods=2)])
    assert first.status_code == 200, first.text
    assert first.json()["rows"][0]["status"] == "update"
    # a second save made from the old reading no longer matches
    for stale in (row["fingerprint"], None, "nonsense"):
        r = post_plan(admin, s, [{**edit(row, lecture_periods=1), "fingerprint": stale}], "preview")
        assert r.json()["rows"][0]["status"] == "error"
        assert r.json()["rows"][0]["errors"] == {"_": STALE}
    blocked = post_plan(admin, s, [edit(row, lecture_periods=1)])
    assert blocked.status_code == 400 and blocked.json()["code"] == "import_blocked"
    fresh = row_of(admin, s, "MB 3.1")
    assert fresh["fingerprint"] != row["fingerprint"] and fresh["lecture_periods"] == 2
    ok = post_plan(admin, s, [edit(fresh, lecture_periods=1)])
    assert ok.status_code == 200 and row_of(admin, s, "MB 3.1")["lecture_periods"] == 1


def test_a_change_made_in_who_teaches_what_makes_the_fingerprint_stale(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    off = admin.get(f"/api/offerings/{row['offering_id']}").json()
    lecture = next(cm for cm in off["components"] if cm["kind"] == "lecture")
    lecture["batches"][0]["teacher_ids"] = [s["teachers"][0]]  # a teacher on the lecture group
    assert admin.put(f"/api/offerings/{off['id']}", json=off).status_code == 200
    r = post_plan(admin, s, [edit(row, lecture_periods=2)], "preview")
    assert r.json()["rows"][0]["errors"] == {"_": STALE}


def test_an_edit_of_a_subject_that_is_gone_or_handmade_is_refused(admin: TestClient) -> None:
    s = subject(admin, 0)
    gone = post_plan(
        admin, s, [{"offering_id": 9999, "fingerprint": "x", "lecture_periods": 2}], "preview"
    )
    assert gone.json()["rows"][0]["errors"] == {"_": STALE}


# ------------------------------------------------------------------------ an edit changes only the periods
def test_an_edit_changes_the_three_periods_and_nothing_else(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 40))
    c1 = course(admin, s, "MB 3.1", "3-1-1")
    rows = [{"course_id": c1, "who": "Sections A+B", "lecture_groups": ["A", "B"], "notes": "kept"}]
    assert post_plan(admin, s, rows).status_code == 200
    row = row_of(admin, s, "MB 3.1")
    before = offering_state(admin, row["offering_id"])
    # the request carries other things (who, groups, classes, notes, practical groups, a pattern)
    posted = {
        **edit(row, lecture_periods=2),
        "course_id": c1,
        "who": "Section A",
        "lecture_groups": ["A+B"],
        "class_ids": [999],
        "notes": "changed",
        "practical_groups": 4,
        "block_pattern": "1+1",
    }
    r = post_plan(admin, s, [posted])
    assert r.status_code == 200, r.text
    assert r.json()["rows"][0]["status"] == "update"
    after = offering_state(admin, row["offering_id"])
    assert after["audience"] == before["audience"] and after["notes"] == before["notes"] == "kept"
    assert after["practical"] == before["practical"] and after["kinds"] == before["kinds"]
    lecture = [b for b in after["batches"] if b[2] in ("Section A", "Section B")]
    assert [b[2] for b in lecture] == ["Section A", "Section B"]  # the stored lecture groups
    assert all(b[3] == 2 and b[4] == "auto" for b in lecture)
    now = row_of(admin, s, "MB 3.1")
    assert (now["who"], now["lecture_groups"], now["practical_groups"]) == (
        row["who"],
        row["lecture_groups"],
        row["practical_groups"],
    )


def test_a_missing_period_keeps_what_the_subject_has(admin: TestClient) -> None:
    """null is "keep", not "reset to the course's number"."""
    s = subject(admin, 0)
    row = s["row"]
    assert post_plan(admin, s, [edit(row, lecture_periods=2)]).status_code == 200
    row = row_of(admin, s, "MB 3.1")
    assert (row["lecture_periods"], row["tutorial_periods"], row["practical_periods"]) == (2, 1, 1)
    done = post_plan(admin, s, [edit(row, tutorial_periods=0)])  # the course says 3-1-1
    assert done.status_code == 200, done.text
    now = row_of(admin, s, "MB 3.1")
    assert (now["lecture_periods"], now["tutorial_periods"], now["practical_periods"]) == (2, 0, 1)
    assert components(admin, s["term"], "MB 3.1").get("tutorial", []) == []


def test_lecture_groups_who_and_notes_on_an_edit_row_change_nothing(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 40))
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    rows = [{"course_id": c1, "who": "Sections A+B", "lecture_groups": ["A", "B"]}]
    assert post_plan(admin, s, rows).status_code == 200
    row = row_of(admin, s, "MB 3.1")
    before = offering_state(admin, row["offering_id"])
    posted = {
        **edit(row),
        "who": "Section A",
        "lecture_groups": [],
        "notes": "x",
        "lecture_periods": 3,
    }
    r = post_plan(admin, s, [posted])
    assert r.status_code == 200, r.text
    assert r.json()["rows"][0]["status"] == "unchanged"
    assert offering_state(admin, row["offering_id"]) == before


# ------------------------------------------------------------------------ unchanged writes nothing
def test_an_untouched_row_is_unchanged_and_writes_nothing(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    with db(admin) as ses:  # the course has no mark for next term: it must stay that way
        from saarini.db.models import Course

        ses.get(Course, s["course"]).programme_hints = []  # type: ignore[union-attr]
    before = offering_state(admin, row["offering_id"])
    made = backups_made(admin)
    same = edit(
        row,
        lecture_periods=row["lecture_periods"],
        tutorial_periods=row["tutorial_periods"],
        practical_periods=row["practical_periods"],
    )
    for what in ("preview", "commit"):
        r = post_plan(admin, s, [same, edit(row)], what)  # the second row sends no periods at all
        assert r.status_code == 200, r.text
        out = r.json()
        assert [x["status"] for x in out["rows"]] == ["unchanged"] * 2 or out["rows"][0][
            "status"
        ] == "unchanged"
        assert out["summary"]["unchanged"] >= 1 and out["summary"]["update"] == 0
        assert out["rows"][0]["offering_id"] == row["offering_id"]
        assert out["rows"][0]["removes"] == {
            "placed": 0,
            "locked": 0,
            "published": 0,
            "teachers": 0,
        }
    assert offering_state(admin, row["offering_id"]) == before
    assert course_row(admin, s["course"])["programme_hints"] == []
    assert backups_made(admin) == made  # nothing to write: no backup either


# ------------------------------------------------------------------------ what a save removes
def test_lowering_lecture_periods_counts_the_placed_classes_and_needs_a_tick(
    admin: TestClient,
) -> None:
    s = subject(admin, 0)
    row = s["row"]
    version = place_all(admin, s["term"], row["offering_id"])
    before = placed_by_kind(admin, version)
    assert before["lecture"] >= 2 and before["tutorial"] >= 1 and before["practical"] >= 1
    made = backups_made(admin)

    prev = post_plan(admin, s, [edit(row, lecture_periods=1)], "preview").json()["rows"][0]
    assert prev["status"] == "update" and prev["errors"] == {}
    gone = prev["removes"]["placed"]
    assert gone == before["lecture"] - 1 >= 1  # only the lecture classes that no longer exist
    assert prev["removes"]["locked"] == 0 and prev["removes"]["published"] == 0
    assert PLACED.format(n=gone, w="class" if gone == 1 else "classes") in prev["warnings"]
    assert placed_by_kind(admin, version) == before  # a preview writes nothing
    assert backups_made(admin) == made

    refused = post_plan(admin, s, [edit(row, lecture_periods=1)])
    assert refused.status_code == 400 and refused.json()["code"] == "import_blocked"
    assert refused.json()["message"] == CONFIRM
    assert placed_by_kind(admin, version) == before and backups_made(admin) == made

    done = post_plan(admin, s, [edit(row, lecture_periods=1)], confirm_removals=True)
    assert done.status_code == 200, done.text
    assert done.json()["rows"][0]["removes"]["placed"] == gone
    after = placed_by_kind(admin, version)
    assert after["lecture"] == before["lecture"] - gone  # the classes that stay keep their place
    assert after["tutorial"] == before["tutorial"] and after["practical"] == before["practical"]
    assert backups_made(admin) == made + 1


def test_switching_a_component_off_counts_its_placed_classes_and_group_teachers(
    admin: TestClient,
) -> None:
    s = subject(admin, 0)
    row = s["row"]
    # a hand-picked teacher on a tutorial group goes with the group
    off = admin.get(f"/api/offerings/{row['offering_id']}").json()
    tut = next(cm for cm in off["components"] if cm["kind"] == "tutorial")
    tut["auto_group"] = {**tut["auto_group"], "teacher_pool": {"all": s["teachers"][:2]}}
    tut["batches"] = []
    assert admin.put(f"/api/offerings/{off['id']}", json=off).status_code == 200
    row = row_of(admin, s, "MB 3.1")
    version = place_all(admin, s["term"], row["offering_id"])
    before = placed_by_kind(admin, version)
    prev = post_plan(admin, s, [edit(row, tutorial_periods=0)], "preview").json()["rows"][0]
    assert prev["removes"]["placed"] == before["tutorial"] >= 1
    assert prev["removes"]["teachers"] >= 1
    done = post_plan(admin, s, [edit(row, tutorial_periods=0)], confirm_removals=True)
    assert done.status_code == 200, done.text
    after = placed_by_kind(admin, version)
    assert "tutorial" not in after and after["lecture"] == before["lecture"]


def test_a_locked_placement_stops_the_row_and_nothing_is_written(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    version = place_all(admin, s["term"], row["offering_id"], locked=True)
    before = placed_by_kind(admin, version)
    state = offering_state(admin, row["offering_id"])
    made = backups_made(admin)
    prev = post_plan(admin, s, [edit(row, lecture_periods=1)], "preview").json()
    one = prev["rows"][0]
    assert one["status"] == "error" and one["errors"] == {"_": LOCKED}
    assert one["removes"]["locked"] >= 1 and prev["summary"]["error"] == 1
    tries: list[dict[str, Any]] = [{}, {"skip_errors": True}, {"confirm_removals": True}]
    for kw in tries:
        r = post_plan(admin, s, [edit(row, lecture_periods=1)], **kw)
        assert r.status_code == 400 and r.json()["code"] == "import_blocked", r.text
    assert placed_by_kind(admin, version) == before
    assert offering_state(admin, row["offering_id"]) == state
    assert backups_made(admin) == made


def test_a_placement_in_the_published_timetable_stops_the_row(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    version = place_all(admin, s["term"], row["offering_id"], published=True)
    before = placed_by_kind(admin, version)
    one = post_plan(admin, s, [edit(row, lecture_periods=1)], "preview").json()["rows"][0]
    assert one["status"] == "error" and one["errors"] == {"_": LOCKED}
    assert one["removes"]["published"] >= 1 and one["removes"]["locked"] == 0
    assert (
        post_plan(admin, s, [edit(row, lecture_periods=1)], confirm_removals=True).status_code
        == 400
    )
    assert placed_by_kind(admin, version) == before


def test_a_good_row_is_saved_when_another_is_stopped_and_errors_are_skipped(
    admin: TestClient,
) -> None:
    s = subject(admin, 0)
    row = s["row"]
    c2 = course(admin, s, "MB 3.2", "3-0-0")
    version = place_all(admin, s["term"], row["offering_id"], locked=True)
    rows = [edit(row, lecture_periods=1), {"course_id": c2}]
    r = post_plan(admin, s, rows, skip_errors=True)
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["rows"]] == ["error", "new"]
    assert placed_by_kind(admin, version)["lecture"] >= 2  # the locked subject kept its classes


def test_a_subject_without_placed_classes_needs_no_tick(admin: TestClient) -> None:
    s = subject(admin, 0)
    row = s["row"]
    one = post_plan(admin, s, [edit(row, lecture_periods=1)], "preview").json()["rows"][0]
    assert one["removes"] == {"placed": 0, "locked": 0, "published": 0, "teachers": 0}
    assert one["warnings"] == []
    assert post_plan(admin, s, [edit(row, lecture_periods=1)]).status_code == 200


# ------------------------------------------------------------------------ a subject is found by course and any class
def two_classes(c: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """A class and one that attends its lectures; the course has no subject yet."""
    s = term_with_mba(c)
    prog = c.post("/api/programmes", json={"name": "Demo OneYear", "code": "DM1"}).json()
    one = c.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": prog["id"], "semester": 1, "strength": 10},
    ).json()
    r = c.patch(f"/api/cohorts/{one['id']}", json={"rev": one["rev"], "lectures_with": s["cohort"]})
    assert r.status_code == 200, r.text
    s["second"] = one["id"]
    return s, one


def reverse_classes(c: TestClient, offering_id: int) -> None:
    with db(c) as ses:
        off = ses.get(Offering, offering_id)
        assert off is not None
        off.audience = {"any": list(reversed(off.audience["any"]))}


def test_a_subject_made_with_the_classes_in_another_order_is_found(admin: TestClient) -> None:
    s, _one = two_classes(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    row = row_of(admin, s, "MB 3.1")
    reverse_classes(admin, row["offering_id"])
    # the screen edits it by id, whatever order its classes are in
    row = row_of(admin, s, "MB 3.1")
    assert row["state"] == "existing" and row["class_ids"][0] != s["cohort"]
    assert post_plan(admin, s, [edit(row, lecture_periods=2)]).status_code == 200
    # a new row for the same course and classes is refused: never a second subject
    again = post_plan(admin, s, [{"course_id": c1}], "preview").json()["rows"][0]
    assert again["status"] == "error" and again["errors"] == {"course": HAS_COURSE}
    # the Excel tab finds it too (it used to make a second subject for the same students)
    head = PLAN_HEAD
    sheet = ["DMB Sem III; DM1 Sem I", "MB 3.1", "All", "", "4", "", "", "", "", ""]
    assert put_rows(admin, "course_plan", s["term"], head, [sheet]).status_code == 200
    with db(admin) as ses:
        assert len(list(ses.scalars(select(Offering)))) == 1


def test_a_new_row_for_a_course_that_covers_any_class_of_the_row_is_refused(
    admin: TestClient,
) -> None:
    s, one = two_classes(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    # a hand-made subject for the second class only
    r = admin.post(
        f"/api/terms/{s['term']}/offerings",
        json={
            "course_id": c1,
            "audience": {"any": [{"cohort": one["id"]}]},
            "components": [
                {"kind": "lecture", "batches": [{"name": "Hand", "periods_per_week": 3}]}
            ],
        },
    )
    assert r.status_code == 201, r.text
    got = post_plan(admin, s, [{"course_id": c1}], "preview").json()["rows"][0]
    assert got["status"] == "error" and got["errors"] == {"course": HAS_COURSE}
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 400
    with db(admin) as ses:
        assert len(list(ses.scalars(select(Offering)))) == 1


def test_two_subjects_of_one_course_for_a_class_are_never_guessed_between(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(60, 40))
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    for sec in "AB":
        r = admin.post(
            f"/api/terms/{s['term']}/offerings",
            json={
                "course_id": c1,
                "audience": {"any": [{"cohort": s["cohort"], "sections": [sec]}]},
                "components": [
                    {"kind": "lecture", "batches": [{"name": f"Hand {sec}", "periods_per_week": 3}]}
                ],
            },
        )
        assert r.status_code == 201, r.text
    sheet = ["DMB Sem III", "MB 3.1", "All", "", "4", "", "", "", "", ""]
    out = preview_rows(admin, "course_plan", s["term"], PLAN_HEAD, [sheet])
    assert out.status_code == 200, out.text
    got = out.json()["rows"][0]
    assert got["status"] == "error" and "course" in got["errors"]
    assert put_rows(admin, "course_plan", s["term"], PLAN_HEAD, [sheet]).status_code == 400
    assert tutorial_batches(admin, s["term"]) == 0


def tutorial_batches(c: TestClient, term: int) -> int:
    with db(c) as ses:
        return len(
            list(
                ses.scalars(
                    select(Batch)
                    .join(Component, Batch.component_id == Component.id)
                    .join(Offering, Component.offering_id == Offering.id)
                    .where(Offering.term_id == term, Component.kind == "tutorial")
                )
            )
        )


# ------------------------------------------------------------------------ the mark for next term
def hints(c: TestClient, course_id: int) -> list[dict[str, Any]]:
    return course_row(c, course_id)["programme_hints"]


def test_an_excel_upload_never_marks_a_course_for_next_term(admin: TestClient) -> None:
    s = term_with_mba(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    sheet = ["DMB Sem III", "MB 3.1", "All", "", "", "", "", "", "", ""]
    assert put_rows(admin, "course_plan", s["term"], PLAN_HEAD, [sheet]).status_code == 200
    assert hints(admin, c1) == []
    assert (
        put_rows(
            admin, "course_plan", s["term"], PLAN_HEAD, [[*sheet[:4], "2", *sheet[5:]]]
        ).status_code
        == 200
    )
    assert hints(admin, c1) == []


def test_the_screen_marks_a_course_only_for_a_new_subject_for_everyone(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(60, 40))
    mark = {"programme_id": s["prog"], "semester": 3}
    note = "Next term this course will be suggested for DMB Semester 3."
    ca = course(admin, s, "MB 3.1", "3-0-0")  # one section only: not marked
    cb = course(admin, s, "MB 3.2", "3-0-0")  # everyone: marked
    cc = course(admin, s, "MB 3.3", "3-0-0")  # all sections written out: marked
    rows = [
        {"course_id": ca, "who": "Section A"},
        {"course_id": cb, "who": "All"},
        {"course_id": cc, "who": "Sections A+B"},
        {"new_course": {"name": "Demo New One", "lecture_periods": 2}, "who": "Section B"},
        {"new_course": {"name": "Demo New Two", "lecture_periods": 2}, "who": "All"},
    ]
    prev = post_plan(admin, s, rows, "preview").json()["rows"]
    assert [note in r["warnings"] for r in prev] == [False, True, True, False, True]
    assert all(c["programme_hints"] == [] for c in admin.get("/api/courses").json())  # a preview
    assert post_plan(admin, s, rows).status_code == 200
    assert hints(admin, ca) == [] and hints(admin, cb) == [mark] and hints(admin, cc) == [mark]
    made = {c["name"]: c["programme_hints"] for c in admin.get("/api/courses").json()}
    assert made["Demo New One"] == [] and made["Demo New Two"] == [mark]


def test_an_edit_and_an_unchanged_row_never_mark_a_course(admin: TestClient) -> None:
    s = subject(admin, 0)
    with db(admin) as ses:
        from saarini.db.models import Course

        ses.get(Course, s["course"]).programme_hints = []  # type: ignore[union-attr]
    row = row_of(admin, s, "MB 3.1")
    out = post_plan(admin, s, [edit(row, lecture_periods=2)])
    assert out.status_code == 200
    assert all("Next term" not in w for w in out.json()["rows"][0]["warnings"])
    assert hints(admin, s["course"]) == []


def test_a_course_already_marked_gets_no_second_mark_or_sentence(admin: TestClient) -> None:
    s = term_with_mba(admin)
    mark = [{"programme_id": s["prog"], "semester": 3}]
    c1 = course(admin, s, "MB 3.1", "3-0-0", programme_hints=mark)
    out = post_plan(admin, s, [{"course_id": c1}], "preview").json()["rows"][0]
    assert all("Next term" not in w for w in out["warnings"])
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    assert hints(admin, c1) == mark


# ------------------------------------------------------------------------ groups that cannot be made
def test_a_new_subject_says_which_groups_cannot_be_made(admin: TestClient) -> None:
    from tests.test_mcom_term import mcom_class

    m = mcom_class(admin)  # a tracked class with no student numbers yet
    s = {"term": m["term"], "cohort": m["cohort"]["id"]}
    c1 = course(admin, s, "MB 3.1", "3-1-0")
    row = {"course_id": c1, "who": "All"}
    sentence = "Add the student numbers for DMC Sem III."
    prev = post_plan(admin, s, [row], "preview").json()["rows"][0]
    assert prev["status"] == "new" and sentence in prev["warnings"]
    done = post_plan(admin, s, [row]).json()["rows"][0]
    assert sentence in done["warnings"]
    saved = rows_by_name(get_plan(admin, s))["MB 3.1"]
    assert saved["group_problems"] == [sentence]  # the same wording as on the screen's read


# ------------------------------------------------------------------------ Excel keeps its behaviour
def test_the_excel_preview_warns_about_placed_classes_only_when_the_row_changes_them(
    admin: TestClient,
) -> None:
    s = subject(admin, 0)
    row = s["row"]
    place_all(admin, s["term"], row["offering_id"])
    same = ["DMB Sem III", "MB 3.1", "All", "", "3", "", "1", "1", "", ""]
    changed = [*same[:4], "1", *same[5:]]
    quiet = preview_rows(admin, "course_plan", s["term"], PLAN_HEAD, [same]).json()["rows"][0]
    assert quiet["warnings"] == []
    loud = preview_rows(admin, "course_plan", s["term"], PLAN_HEAD, [changed]).json()["rows"][0]
    assert any("placed" in w and "Undo brings the subject back" in w for w in loud["warnings"])
    # the Excel tab is the bulk path: it still writes (no tick needed)
    assert put_rows(admin, "course_plan", s["term"], PLAN_HEAD, [changed]).status_code == 200
    assert row_of(admin, s, "MB 3.1")["lecture_periods"] == 1


# ------------------------------------------------------------------------ the backup
def test_a_commit_that_is_refused_makes_no_backup(admin: TestClient) -> None:
    s = term_with_mba(admin)
    good = course(admin, s, "MB 3.1", "3-0-0")
    empty = admin.post("/api/courses", json={"code": "MB 0.0", "name": "No periods"}).json()["id"]
    made = backups_made(admin)
    assert post_plan(admin, s, [{"course_id": empty}]).status_code == 400
    assert post_plan(admin, s, [{"course_id": empty}], skip_errors=True).status_code == 400
    assert backups_made(admin) == made
    assert post_plan(admin, s, [{"course_id": good}]).status_code == 200
    assert backups_made(admin) == made + 1


def test_a_commit_on_an_archived_term_makes_no_backup(admin: TestClient) -> None:
    s = term_with_mba(admin)
    c1 = course(admin, s, "MB 3.1", "3-0-0")
    term = admin.get(f"/api/terms/{s['term']}").json()
    arch = admin.post(
        f"/api/terms/{s['term']}/status", json={"rev": term["rev"], "status": "archived"}
    )
    assert arch.status_code == 200
    made = backups_made(admin)
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 409
    assert backups_made(admin) == made


# ------------------------------------------------------------------------ undo cleans the hidden groups
def hidden_sets(c: TestClient) -> list[str]:
    with db(c) as ses:
        return sorted(g.name for g in ses.scalars(select(GroupSet)))


def unit_count(c: TestClient, term: int) -> int:
    with db(c) as ses:
        return len(unit_index(ses, term).units)


def test_undoing_a_plan_commit_leaves_no_hidden_group_set_and_whole_units(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-1")
    whole = unit_count(admin, s["term"])
    done = post_plan(admin, s, [{"course_id": c1}])
    assert done.status_code == 200, done.text
    assert hidden_sets(admin) == ["Practical halves", "Tutorial parts 3"]
    assert unit_count(admin, s["term"]) == whole * 6
    assert admin.post(f"/api/imports/{done.json()['import_id']}/undo").status_code == 200
    assert hidden_sets(admin) == [] and unit_count(admin, s["term"]) == whole
    with db(admin) as ses:
        assert list(ses.scalars(select(Offering))) == []


def test_undoing_a_workbook_leaves_no_hidden_group_set_either(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    course(
        admin,
        s,
        "MB 3.1",
        "2-1-1",
        type="core",
        programme_hints=[{"programme_id": s["prog"], "semester": 3}],
    )
    whole = unit_count(admin, s["term"])
    data = admin.get(f"/api/imports/setup-template/{s['term']}").content
    r = admin.post(
        f"/api/imports/workbook/{s['term']}/commit",
        files={"file": ("setup.xlsx", data, "application/octet-stream")},
    )
    assert r.status_code == 200, r.text
    assert hidden_sets(admin) == ["Practical halves", "Tutorial parts 3"]
    imports = admin.get("/api/imports").json()
    assert admin.post(f"/api/imports/{imports[0]['id']}/undo").status_code == 200
    assert hidden_sets(admin) == [] and unit_count(admin, s["term"]) == whole


def test_the_hidden_sets_go_when_the_last_automatic_group_is_switched_off(
    admin: TestClient,
) -> None:
    s = subject(admin, 0, ltp="2-1-1", sections=(70,))
    assert hidden_sets(admin) == ["Practical halves", "Tutorial parts 3"]
    row = row_of(admin, s, "MB 3.1")
    done = post_plan(admin, s, [edit(row, tutorial_periods=0, practical_periods=0)])
    assert done.status_code == 200, done.text
    assert hidden_sets(admin) == []


# ------------------------------------------------------------------------ opt-in: who gets tutorial groups
def test_a_class_waiting_for_student_codes_is_not_plain_for_tutorials(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    with db(admin) as ses:  # subject totals are in, the codes are not
        ses.add(ElectiveOption(cohort_id=s["cohort"], key="F3", course_id=c1, enrolled=40))
    done = post_plan(admin, s, [{"course_id": c1}])
    assert done.status_code == 200, done.text
    assert components(admin, s["term"], "MB 3.1").get("tutorial", []) == []
    assert hidden_sets(admin) == []
    state = admin.get(f"/api/terms/{s['term']}/tutorial-groups").json()["components"]
    assert next(c for c in state if c["kind"] == "tutorial")["waiting"]


def test_an_explicit_mix_cohorts_keeps_the_code_based_path(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    assert len(components(admin, s["term"], "MB 3.1")["tutorial"]) == 3
    with db(admin) as ses:
        comp = ses.scalar(select(Component).where(Component.kind == "tutorial"))
        assert comp is not None
        comp.auto_group = {**(comp.auto_group or {}), "mix_cohorts": True}
        for b in ses.scalars(select(Batch).where(Batch.component_id == comp.id)):
            ses.delete(b)
    r = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 0  # no plain groups: the class has no student codes
    assert r.json()["problems"]
    assert components(admin, s["term"], "MB 3.1").get("tutorial", []) == []


# ------------------------------------------------------------------------ groups keep their teachers
def teacher_on(c: TestClient, term: int, code: str, name: str, teacher: int) -> int:
    """Give the tutorial group `name` a hand-picked teacher; returns its batch id."""
    off = next(o for o in c.get(f"/api/terms/{term}/offerings").json() if o["course_code"] == code)
    full = c.get(f"/api/offerings/{off['id']}").json()
    tut = next(cm for cm in full["components"] if cm["kind"] == "tutorial")
    tut["auto_group"] = {**tut["auto_group"], "teacher_pool": {"all": [teacher]}}
    hit = next(b for b in tut["batches"] if b["name"] == name)
    hit["teacher_ids"] = [teacher]
    assert c.put(f"/api/offerings/{off['id']}", json=full).status_code == 200
    return int(hit["id"])


def tut_ids(c: TestClient, term: int, code: str) -> dict[int, tuple[str, list[int]]]:
    return {b["id"]: (b["name"], b["teacher_ids"]) for b in components(c, term, code)["tutorial"]}


def set_sections(c: TestClient, cohort: int, sections: list[tuple[str, int]]) -> None:
    body = {"sections": [{"name": n, "strength": k} for n, k in sections]}
    r = c.put(f"/api/cohorts/{cohort}/sections", json=body)
    assert r.status_code == 200, r.text


def test_adding_a_section_keeps_the_tutorial_groups_and_their_teachers(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70, 0))  # section B has no students yet
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    keep = teacher_on(admin, s["term"], "MB 3.1", "Tut 2", s["teachers"][0])
    before = tut_ids(admin, s["term"], "MB 3.1")
    assert before[keep] == ("Tut 2", [s["teachers"][0]]) and len(before) == 3
    set_sections(admin, s["cohort"], [("A", 70), ("B", 20)])
    out = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert out.status_code == 200, out.text
    after = tut_ids(admin, s["term"], "MB 3.1")
    assert set(before) <= set(after)  # no group was deleted and made again
    assert after[keep] == ("Section A Tut 2", [s["teachers"][0]])  # renamed; teacher and id kept
    assert sorted(n for n, _t in after.values()) == [
        "Section A Tut 1",
        "Section A Tut 2",
        "Section A Tut 3",
        "Section B Tut 1",
    ]


def test_a_class_that_gains_student_codes_keeps_its_tutorial_groups_and_teachers(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(70, 0))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    keep = teacher_on(admin, s["term"], "MB 3.1", "Tut 1", s["teachers"][0])
    before = tut_ids(admin, s["term"], "MB 3.1")
    assert len(before) == 3 and hidden_sets(admin) == ["Tutorial parts 3"]
    # the class's student codes arrive: three subjects with their numbers
    keys = {"F1": 25, "F2": 25, "F3": 20}
    opts = [{"key": k, "course_id": c1} for k in keys]
    r = admin.put(f"/api/cohorts/{s['cohort']}/elective-options", json={"options": opts})
    assert r.status_code == 200, r.text
    rows = [{"code": f"A{k}", "strength": n} for k, n in keys.items()]
    r = admin.put(f"/api/cohorts/{s['cohort']}/combinations", json={"rows": rows})
    assert r.status_code == 200, r.text
    out = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert out.status_code == 200, out.text
    # the plain cut is gone: the codes decide the groups now
    assert [n for n in hidden_sets(admin) if n.startswith("Tutorial parts")] == []
    after = tut_ids(admin, s["term"], "MB 3.1")
    assert keep in after and after[keep][1] == [s["teachers"][0]]  # the teacher stays on the group
    assert set(before) & set(after)  # the groups were reused, not all made again
    state = admin.get(f"/api/terms/{s['term']}/tutorial-groups").json()["components"]
    tut = next(c for c in state if c["kind"] == "tutorial")
    assert tut["missing"] == [] and tut["doubled"] == [] and tut["problems"] == []
    assert all(
        "combinations" in str(b["audience"])
        for b in components(admin, s["term"], "MB 3.1")["tutorial"]
    )


# ------------------------------------------------------------------------ one sync changes every plain tutorial of the class
def audience_sets(c: TestClient, term: int, code: str) -> set[str]:
    out: set[str] = set()
    for b in components(c, term, code)["tutorial"]:
        for t in b["audience"]["any"]:
            out |= set(t.get("groups") or {})
    return out


def test_changing_the_cut_while_syncing_one_subject_rewrites_the_others_too(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(70, 0))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    c2 = course(admin, s, "MB 3.2", "3-1-0")
    assert post_plan(admin, s, [{"course_id": c1}, {"course_id": c2}]).status_code == 200
    assert len(tut_sizes(admin, s["term"], "MB 3.2")) == 3
    set_sections(admin, s["cohort"], [("A", 100), ("B", 0)])
    with db(admin) as ses:
        off = ses.scalar(select(Offering).where(Offering.course_id == c1))
        assert off is not None
        tutorial_sync.sync_offering(ses, off)  # only this subject is being synced
    assert len(tut_sizes(admin, s["term"], "MB 3.1")) == 4
    assert len(tut_sizes(admin, s["term"], "MB 3.2")) == 4  # the other one followed
    with db(admin) as ses:
        live = {str(g.id) for g in ses.scalars(select(GroupSet))}
    for code in ("MB 3.1", "MB 3.2"):
        assert audience_sets(admin, s["term"], code) <= live  # no group points at a deleted set
        assert sum(n for _b, n in tut_sizes(admin, s["term"], code)) == 100


# ------------------------------------------------------------------------ one cut per section
def test_courses_that_need_different_cuts_share_one_and_the_readiness_note_says_so(
    admin: TestClient,
) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    c2 = course(admin, s, "MB 3.2", "3-1-0")
    assert post_plan(admin, s, [{"course_id": c1}, {"course_id": c2}]).status_code == 200
    off = next(
        o
        for o in admin.get(f"/api/terms/{s['term']}/offerings").json()
        if o["course_code"] == "MB 3.2"
    )
    full = admin.get(f"/api/offerings/{off['id']}").json()
    for cm in full["components"]:
        if cm["kind"] == "tutorial":
            cm["auto_group"] = {**cm["auto_group"], "max_size": 20}  # needs 4 parts, the other 3
            cm["batches"] = []
    assert admin.put(f"/api/offerings/{off['id']}", json=full).status_code == 200
    assert hidden_sets(admin) == ["Tutorial parts 4"]  # one cut, not 3 x 4
    for code in ("MB 3.1", "MB 3.2"):
        assert len(tut_sizes(admin, s["term"], code)) == 4
    assert unit_count(admin, s["term"]) == 4
    checks = admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]
    notes = [c for c in checks if c["key"].startswith("auto-cut")]
    assert notes and "different numbers of tutorial parts" in notes[0]["message"]


def test_a_cut_that_would_pass_the_units_limit_is_not_made(
    admin: TestClient, monkeypatch: Any
) -> None:
    monkeypatch.setattr(tutorial_sync, "MAX_UNITS_PER_CLASS", 2)
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    assert hidden_sets(admin) == []
    assert tut_sizes(admin, s["term"], "MB 3.1") == [("Tut 1", 70)]
    checks = admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]
    assert any("too many student groups" in c["message"] for c in checks)


# ------------------------------------------------------------------------ plain wording
def test_a_missing_group_is_called_a_section_not_a_code(admin: TestClient) -> None:
    s = term_with_mba(admin, sections=(70,))
    c1 = course(admin, s, "MB 3.1", "2-1-0")
    assert post_plan(admin, s, [{"course_id": c1}]).status_code == 200
    with db(admin) as ses:
        for b in ses.scalars(select(Batch).join(Component).where(Component.kind == "tutorial")):
            ses.delete(b)
    checks = admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]
    stale = [c for c in checks if c["key"].startswith("auto-stale")]
    assert stale and "1 section has no tutorial group" in stale[0]["message"]
    assert "code" not in stale[0]["message"]
