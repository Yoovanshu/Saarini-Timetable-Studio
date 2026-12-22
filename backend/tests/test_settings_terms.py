"""Settings (with optimistic concurrency), lookups, terms and time grids."""

from __future__ import annotations

from fastapi.testclient import TestClient

TERM = {
    "name": "July-December 2026",
    "parity": "odd",
    "start_month": 7,
    "start_year": 2026,
    "end_month": 12,
    "end_year": 2026,
}


def test_settings_update_and_stale_rev(admin: TestClient) -> None:
    s = admin.get("/api/settings").json()
    assert s["header_lines"] == ["UNIVERSITY OF DELHI", "FACULTY OF COMMERCE & BUSINESS"]
    r = admin.put(
        "/api/settings",
        json={"rev": s["rev"], "department_name": "Department of Demo", "header_lines": ["A", " "]},
    )
    assert r.status_code == 200
    assert r.json()["header_lines"] == ["A"]
    assert r.json()["rev"] == s["rev"] + 1
    stale = admin.put("/api/settings", json={"rev": s["rev"], "department_name": "Other"})
    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict"


def test_default_lookups_and_replace(admin: TestClient) -> None:
    sizes = admin.get("/api/lookups/size_class").json()
    assert [x["label"] for x in sizes] == ["Small", "Medium", "Medium-High", "Max"]
    assert [x["data"]["min_capacity"] for x in sizes] == [0, 41, 76, 121]
    items = [{**x} for x in sizes]
    items[3]["data"] = {"min_capacity": 130}
    r = admin.put("/api/lookups/size_class", json={"items": items})
    assert r.status_code == 200
    assert r.json()[3]["data"]["min_capacity"] == 130
    bad = admin.put("/api/lookups/size_class", json={"items": [{"label": "Tiny", "data": {}}]})
    assert bad.status_code == 400
    assert admin.get("/api/lookups/nope").status_code == 404


def test_term_gets_default_time_grid(admin: TestClient) -> None:
    r = admin.post("/api/terms", json=TERM)
    assert r.status_code == 201
    term = r.json()
    assert term["printed_title"] == "TIME TABLE - JULY, 2026 TO DECEMBER 2026"
    t = admin.get(f"/api/terms/{term['id']}/time-template").json()
    assert len(t["periods"]) == 10
    assert t["periods"][0] == {"index": 1, "label": "P1", "start": "08:25", "end": "09:20"}
    kinds = {b["after"]: b["kind"] for b in t["boundaries"]}
    assert kinds[1] == "none" and kinds[2] == "soft" and kinds[4] == "hard"
    assert t["pairs"] == [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]]


def test_time_grid_validation(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()
    t = admin.get(f"/api/terms/{term['id']}/time-template").json()
    bad = admin.put(
        f"/api/terms/{term['id']}/time-template",
        json={"rev": t["rev"], "periods": [{"start": "09:00", "end": "08:00"}]},
    )
    assert bad.status_code == 400
    overlap = admin.put(
        f"/api/terms/{term['id']}/time-template",
        json={
            "rev": t["rev"],
            "periods": [{"start": "09:00", "end": "10:00"}, {"start": "09:30", "end": "10:30"}],
        },
    )
    assert overlap.status_code == 400
    ok = admin.put(
        f"/api/terms/{term['id']}/time-template",
        json={
            "rev": t["rev"],
            "periods": [{"start": "9:00", "end": "10:00"}, {"start": "10:00", "end": "11:00"}],
        },
    )
    assert ok.status_code == 200
    assert ok.json()["periods"][0]["start"] == "09:00"


def test_new_term_copies_latest_time_grid(admin: TestClient) -> None:
    first = admin.post("/api/terms", json=TERM).json()
    t = admin.get(f"/api/terms/{first['id']}/time-template").json()
    admin.put(
        f"/api/terms/{first['id']}/time-template",
        json={"rev": t["rev"], "periods": [{"start": "09:00", "end": "10:00"}]},
    )
    second = admin.post(
        "/api/terms", json={**TERM, "name": "Next", "parity": "even", "start_month": 1}
    ).json()
    t2 = admin.get(f"/api/terms/{second['id']}/time-template").json()
    assert len(t2["periods"]) == 1


def test_teaching_days_required(admin: TestClient) -> None:
    r = admin.post("/api/terms", json={**TERM, "teaching_days": []})
    assert r.status_code == 422


def test_suggest_term(admin: TestClient) -> None:
    r = admin.get("/api/terms/suggest", params={"today": "2026-09-30"}).json()
    assert r["name"] == "July-December 2026" and r["parity"] == "odd"
    r = admin.get("/api/terms/suggest", params={"today": "2026-12-15"}).json()
    assert r["name"] == "January-June 2027" and r["parity"] == "even"
    assert (r["start_month"], r["end_month"]) == (1, 6)


def test_halls_bulk_with_buildings_and_sizes(admin: TestClient) -> None:
    r = admin.post(
        "/api/halls/bulk",
        json={
            "halls": [
                {"name": "Hall 1", "capacity": 30, "building_name": "Main building"},
                {"name": "Hall 2", "capacity": 60, "building_name": "Main building"},
                {"name": "Hall 3", "capacity": 100, "building_name": "Annexe"},
                {"name": "Hall 4", "capacity": 150},
            ]
        },
    )
    assert r.status_code == 201, r.text
    halls = r.json()
    assert [h["size_class_effective"] for h in halls] == ["small", "medium", "medium_high", "max"]
    assert [h["size_rank"] for h in halls] == [1, 2, 3, 4]
    buildings = admin.get("/api/buildings").json()
    assert {b["name"] for b in buildings} == {"Main building", "Annexe"}
    dup = admin.post("/api/halls", json={"name": "hall 1", "capacity": 20})
    assert dup.status_code == 409
    assert "name" in dup.json()["fields"]


def test_audit_log_records_changes(admin: TestClient) -> None:
    admin.post("/api/buildings", json={"name": "Main"})
    entries = admin.get("/api/audit").json()
    actions = [(e["action"], e["entity"]) for e in entries]
    assert ("create", "building") in actions
