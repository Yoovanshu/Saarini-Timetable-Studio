"""Teachers, courses, programmes and availability (Phase 2)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_versions import demo_term


def test_teacher_defaults_from_designation(admin: TestClient) -> None:
    r = admin.post(
        "/api/teachers",
        json={"title": "Prof.", "full_name": "Demo  Teacher One", "designation": "professor"},
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["display_name"] == "Prof. Demo Teacher One"
    assert t["short_name"] == "Prof DTO"
    assert t["priority"] == "highest"
    guest = admin.post(
        "/api/teachers", json={"full_name": "Demo Guest", "designation": "guest_faculty"}
    )
    assert guest.json()["priority"] == "low"


def test_teacher_duplicates_and_merge(admin: TestClient) -> None:
    keep = admin.post("/api/teachers", json={"title": "Dr", "full_name": "Arun Kumar Demo"}).json()
    dup = admin.post("/api/teachers", json={"title": "Dr", "full_name": "A. K. Demo"}).json()
    hits = admin.post(
        "/api/teachers/check-duplicates", json={"name": "Dr. A.K. Demo", "exclude_id": dup["id"]}
    ).json()
    assert [h["id"] for h in hits] == [keep["id"]]
    grid = {"0": {"1": "unavailable"}}
    assert (
        admin.put(
            f"/api/availability/teacher/{dup['id']}", json={"rev": 0, "grid": grid}
        ).status_code
        == 200
    )
    r = admin.post("/api/teachers/merge", json={"keep_id": keep["id"], "merge_ids": [dup["id"]]})
    assert r.json()["merged"] == 1
    ids = [t["id"] for t in admin.get("/api/teachers").json()]
    assert dup["id"] not in ids
    moved = admin.get(f"/api/availability/teacher/{keep['id']}").json()
    assert moved["grid"] == grid


def test_teacher_stale_update(admin: TestClient) -> None:
    t = admin.post("/api/teachers", json={"full_name": "Demo Person"}).json()
    ok = admin.patch(f"/api/teachers/{t['id']}", json={"rev": t["rev"], "max_periods_week": 16})
    assert ok.status_code == 200 and ok.json()["max_periods_week"] == 16
    stale = admin.patch(f"/api/teachers/{t['id']}", json={"rev": t["rev"], "notes": "x"})
    assert stale.status_code == 409


def test_course_codes_unique_and_bulk(admin: TestClient) -> None:
    a = admin.post("/api/courses", json={"code": "dc 3.4", "name": "Demo Course 3.4"}).json()
    assert a["code"] == "DC 3.4"
    dup = admin.post("/api/courses", json={"code": "DC 3.4", "name": "Other"})
    assert dup.status_code == 409 and "code" in dup.json()["fields"]
    b = admin.post("/api/courses", json={"name": "Demo Course 3.5"}).json()
    hits = admin.post("/api/courses/check-duplicates", json={"name": "demo course 3.5"}).json()
    assert hits[0]["id"] == b["id"]
    r = admin.post(
        "/api/courses/bulk", json={"ids": [a["id"], b["id"]], "patch": {"is_active": False}}
    )
    assert all(not c["is_active"] for c in r.json())
    m = admin.post("/api/courses/merge", json={"keep_id": a["id"], "merge_ids": [b["id"]]})
    assert m.json()["merged"] == 1


def test_bulk_delete_courses_keeps_those_in_use(admin: TestClient) -> None:
    demo_term(admin)
    courses = admin.get("/api/courses").json()
    spare = [
        admin.post("/api/courses", json={"name": f"Spare Course {i}"}).json()["id"]
        for i in range(3)
    ]
    r = admin.post("/api/courses/bulk-delete", json={"ids": spare + [c["id"] for c in courses]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["deleted"] >= 3 and out["in_use"], out  # demo courses are offered, so kept
    names = {c["name"] for c in admin.get("/api/courses").json()}
    assert not any(n.startswith("Spare Course") for n in names)
    assert set(out["in_use"]) <= names
    assert admin.post("/api/courses/bulk-delete", json={"ids": []}).status_code == 422


def test_programme_colours_and_codes(admin: TestClient) -> None:
    p1 = admin.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA"}).json()
    p2 = admin.post("/api/programmes", json={"name": "Demo MCom", "code": "DMC"}).json()
    assert (p1["colour"], p2["colour"]) == (1, 2)
    assert admin.post("/api/programmes", json={"name": "X", "code": "dmba"}).status_code == 409


def test_availability_validation_and_terms(admin: TestClient) -> None:
    bad = admin.put("/api/availability/hall/1", json={"rev": 0, "grid": {"0": {"1": "maybe"}}})
    assert bad.status_code == 400
    assert admin.get("/api/availability/robot/1").status_code == 404
    saved = admin.put(
        "/api/availability/department/0",
        json={"rev": 0, "grid": {"2": {"9": "unavailable", "10": "unavailable", "3": "neutral"}}},
    ).json()
    assert saved["grid"] == {"2": {"9": "unavailable", "10": "unavailable"}}
    assert saved["counts"]["unavailable"] == 2
    again = admin.put("/api/availability/department/0", json={"rev": 0, "grid": {}})
    assert again.status_code == 409
    listed = admin.get("/api/availability/department").json()
    assert listed[0]["owner_id"] == 0
