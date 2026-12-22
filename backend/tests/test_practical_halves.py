"""Practicals of a plain class (sections only, as in MBA): Group A and Group B, whatever the size.

Each practical credit is one class per week for each of the two groups, so a course with 3 lecture
periods and 1 practical gets 3 + 1 + 1 = 5 periods booked. All names are synthetic.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.test_classes_offerings import TERM
from tests.test_mcom_term import add_halls, clashes_of, generate, no_overlap_per_unit, world

AUTO_PRACTICAL = {
    "mode": "parts",
    "parts": 2,
    "scope": "lecture_batch",
    "mix_cohorts": True,
    "cabin": False,
    "teacher_source": "lecture",
    "periods": 1,
}


def plain_class(c: TestClient, sections: tuple[int, ...] = (60,)) -> dict[str, Any]:
    term = c.post("/api/terms", json=TERM).json()
    prog = c.post("/api/programmes", json={"name": "Demo MBA BA", "code": "DBA"}).json()
    teachers = [
        c.post("/api/teachers", json={"full_name": f"Dr Demo {i:03d}"}).json()["id"]
        for i in range(1, 5)
    ]
    body: dict[str, Any] = {"programme_id": prog["id"], "semester": 3}
    if len(sections) == 1:
        body["strength"] = sections[0]
    else:
        body["sections"] = [{"name": "AB"[i], "strength": n} for i, n in enumerate(sections)]
    cohort = c.post(f"/api/terms/{term['id']}/cohorts", json=body)
    assert cohort.status_code in (200, 201), cohort.text
    return {"term": term["id"], "cohort": cohort.json()["id"], "teachers": teachers}


def offering(c: TestClient, s: dict[str, Any], code: str, lecture: int, practical: int) -> Any:
    course = c.post("/api/courses", json={"code": code, "name": f"Demo Course {code}"}).json()
    comps: list[dict[str, Any]] = [
        {
            "kind": "lecture",
            "batches": [
                {
                    "name": "Whole class",
                    "periods_per_week": lecture,
                    "teacher_ids": [s["teachers"][0]],
                }
            ],
        }
    ]
    if practical:
        comps.append(
            {
                "kind": "practical",
                "chain_batches": True,
                "auto_group": {**AUTO_PRACTICAL, "periods": practical},
                "batches": [],
            }
        )
    r = c.post(
        f"/api/terms/{s['term']}/offerings",
        json={
            "course_id": course["id"],
            "audience": {"any": [{"cohort": s["cohort"]}]},
            "components": comps,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def practical_batches(off: dict[str, Any]) -> list[dict[str, Any]]:
    return next(cm for cm in off["components"] if cm["kind"] == "practical")["batches"]


def test_a_plain_class_gets_group_a_and_group_b_for_every_practical(admin: TestClient) -> None:
    s = plain_class(admin)
    off = offering(admin, s, "DP1", lecture=3, practical=1)
    prac = practical_batches(off)
    assert [b["name"] for b in prac] == ["Group A", "Group B"]
    assert all(b["is_auto"] and b["periods_per_week"] == 1 for b in prac)
    assert [b["teacher_ids"] for b in prac] == [[s["teachers"][0]]] * 2  # the lecture teacher
    assert prac[0]["chain_group"] == prac[1]["chain_group"]
    # 3 lecture periods + 1 for each group = 5 periods booked per week
    sessions = admin.get(f"/api/terms/{s['term']}/offerings").json()
    assert sessions  # the list endpoint answers
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        from sqlalchemy import select

        from saarini.db.models import Session as SessionRow

        rows = list(ses.scalars(select(SessionRow).where(SessionRow.term_id == s["term"])))
        assert sum(r.duration_periods for r in rows) == 5
        sizes = sorted(r.headcount for r in rows if r.duration_periods == 1)
        # the single lecture period (60) and one practical period for each half (30 + 30)
        assert sizes == [30, 30, 60]


def test_the_halves_are_the_same_students_in_every_course(admin: TestClient) -> None:
    s = plain_class(admin, sections=(60, 40))
    first = practical_batches(offering(admin, s, "DP1", 3, 1))
    second = practical_batches(offering(admin, s, "DP2", 2, 2))
    assert [b["name"] for b in first] == ["Group A", "Group B"]
    assert [b["audience"] for b in first] == [b["audience"] for b in second]
    assert all(b["periods_per_week"] == 2 for b in second)  # 2 practical credits
    # one hidden set serves the whole class; no extra groups appear on the Classes screen
    detail = admin.get(f"/api/cohorts/{s['cohort']}").json()
    visible = [g for g in detail["group_sets"] if not g.get("is_hidden")]
    assert visible == []


def test_running_the_sync_again_changes_nothing(admin: TestClient) -> None:
    s = plain_class(admin)
    off = offering(admin, s, "DP1", 3, 1)
    ids = [b["id"] for b in practical_batches(off)]
    r = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert r.status_code == 200, r.text
    again = admin.get(f"/api/offerings/{off['id']}").json()
    assert [b["id"] for b in practical_batches(again)] == ids
    rb = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    assert rb.status_code == 200, rb.text
    assert [
        b["id"] for b in practical_batches(admin.get(f"/api/offerings/{off['id']}").json())
    ] == ids


def test_generate_places_all_five_periods_without_a_clash(admin: TestClient) -> None:
    s = plain_class(admin, sections=(60, 40))
    add_halls(admin, (120, 60, 60))
    for code, lec, pra in (("DP1", 3, 1), ("DP2", 2, 2), ("DP3", 4, 0)):
        offering(admin, s, code, lec, pra)
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "V"}).json()["id"]
    job = generate(admin, vid)
    ver = job["version_id"]
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    assert clashes_of(admin, ver) == []
    model, _index, placed = world(admin, s["term"], ver)
    assert len(placed) == len(model.sessions)
    no_overlap_per_unit(model, placed)
