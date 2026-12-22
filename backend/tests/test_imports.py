"""Imports and exports (spec section 12): templates, mapping, preview, commit, undo, round trips."""

from __future__ import annotations

import io
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import Workbook

from saarini.io.importing.columns import Column
from saarini.io.importing.mapping import auto_map


def xlsx(rows: list[list[Any]], title: str = "Sheet") -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = title
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def parse(c: TestClient, name: str, data: bytes) -> dict:
    r = c.post("/api/imports/parse", files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()


def body(headers: list[str], rows: list[list[str]], **kw: Any) -> dict:
    return {"headers": headers, "rows": rows, **kw}


def test_auto_map_uses_synonyms_and_fuzzy() -> None:
    cols = [
        Column("name", "Name", True, synonyms=("hall",)),
        Column("capacity", "Capacity", True, synonyms=("seats",)),
    ]
    assert auto_map(["Hall", "Seats", "Colour"], cols) == {0: "name", 1: "capacity"}
    assert auto_map(["✱ Name", "Capacty"], cols) == {0: "name", 1: "capacity"}


def test_template_downloads_and_reads_back(admin: TestClient) -> None:
    for entity in [
        "halls",
        "teachers",
        "courses",
        "programmes",
        "teacher_availability",
        "hall_availability",
    ]:
        r = admin.get(f"/api/imports/templates/{entity}")
        assert r.status_code == 200, entity
        sheets = parse(admin, "t.xlsx", r.content)["sheets"]
        assert sheets[0]["name"] == "Instructions"
        assert len(sheets) == 3
        example = sheets[2]["rows"]
        pre = admin.post(f"/api/imports/{entity}/preview", json=body(example[0], []))
        assert pre.json()["missing_columns"] == [], entity


def test_halls_import_preview_commit_undo(admin: TestClient) -> None:
    data = xlsx(
        [
            ["Hall", "Seats", "Building", "Features"],
            ["Hall 1", 60, "Main building", "Projector"],
            ["Hall 2", "abc", "Annexe", ""],
            ["Hall 3", 150, "Annexe", "Projector; Lift"],
        ]
    )
    sheet = parse(admin, "halls.xlsx", data)["sheets"][0]["rows"]
    pre = admin.post("/api/imports/halls/preview", json=body(sheet[0], sheet[1:])).json()
    assert pre["summary"]["new"] == 2 and pre["summary"]["error"] == 1
    assert pre["rows"][1]["errors"]["capacity"] == "Enter a whole number."
    unknown = {(u["kind"], u["value"]): u for u in pre["unknown"]}
    assert unknown[("building", "Annexe")]["resolution"] == "create"
    assert ("lookup:hall_feature", "Lift") in unknown

    blocked = admin.post("/api/imports/halls/commit", json=body(sheet[0], sheet[1:]))
    assert blocked.status_code == 400 and blocked.json()["code"] == "import_blocked"
    ok = admin.post(
        "/api/imports/halls/commit",
        json=body(sheet[0], sheet[1:], skip_errors=True, filename="halls.xlsx"),
    )
    assert ok.status_code == 200, ok.text
    halls = {h["name"]: h for h in admin.get("/api/halls").json()}
    assert set(halls) == {"Hall 1", "Hall 3"}
    assert "lift" in halls["Hall 3"]["features"]
    assert {b["name"] for b in admin.get("/api/buildings").json()} == {"Main building", "Annexe"}
    assert any(b["reason"] == "pre-import" for b in admin.get("/api/backups").json())

    imp = admin.get("/api/imports").json()[0]
    assert imp["label"] == "Halls" and imp["stats"]["new"] == 2
    undo = admin.post(f"/api/imports/{imp['id']}/undo")
    assert undo.status_code == 200 and undo.json()["undone_at"]
    assert admin.get("/api/halls").json() == []
    assert admin.get("/api/buildings").json() == []
    assert admin.post(f"/api/imports/{imp['id']}/undo").status_code == 400


def test_upsert_add_only_and_replace(admin: TestClient) -> None:
    admin.post("/api/halls", json={"name": "Hall 1", "capacity": 40})
    admin.post("/api/halls", json={"name": "Old hall", "capacity": 30})
    headers = ["Name", "Capacity"]
    rows = [["hall 1", "45"], ["Hall 9", "90"]]
    up = admin.post("/api/imports/halls/preview", json=body(headers, rows)).json()["summary"]
    assert (up["new"], up["update"]) == (1, 1)
    add = admin.post("/api/imports/halls/preview", json=body(headers, rows, mode="add")).json()[
        "summary"
    ]
    assert (add["new"], add["skip"]) == (1, 1)
    rep = admin.post("/api/imports/halls/commit", json=body(headers, rows, mode="replace")).json()
    assert rep["summary"]["delete"] == 1
    halls = {h["name"]: h["capacity"] for h in admin.get("/api/halls").json()}
    assert halls == {"Hall 1": 45, "Hall 9": 90}
    imp = admin.get("/api/imports").json()[0]
    admin.post(f"/api/imports/{imp['id']}/undo")
    halls = {h["name"]: h["capacity"] for h in admin.get("/api/halls").json()}
    assert halls == {"Hall 1": 40, "Old hall": 30}


def test_teachers_import_warns_about_lookalikes(admin: TestClient) -> None:
    admin.post("/api/teachers", json={"title": "Dr", "full_name": "Arun Kumar Demo"})
    headers = ["Title", "Full name", "Designation"]
    rows = [["Dr", "A. K. Demo", "Professor"], ["", "Demo Guest", "Visiting Fellow"]]
    pre = admin.post("/api/imports/teachers/preview", json=body(headers, rows)).json()
    assert pre["rows"][0]["status"] == "new"
    assert "Looks like Arun Kumar Demo" in pre["rows"][0]["warnings"][0]
    match_id = pre["rows"][0]["similar"][0]["id"]
    pre2 = admin.post(
        "/api/imports/teachers/preview", json=body(headers, rows, row_matches={"0": match_id})
    ).json()
    assert pre2["rows"][0]["status"] == "update"
    assert any(u["value"] == "Visiting Fellow" for u in pre2["unknown"])
    res = admin.post(
        "/api/imports/teachers/commit", json=body(headers, rows, row_matches={"0": match_id})
    ).json()
    assert res["summary"]["update"] == 1 and res["summary"]["new"] == 1
    teachers = {t["full_name"]: t for t in admin.get("/api/teachers").json()}
    assert teachers["A. K. Demo"]["priority"] == "highest"
    designations = [d["label"] for d in admin.get("/api/lookups/designation").json()]
    assert "Visiting Fellow" in designations


def test_availability_import_and_export(admin: TestClient) -> None:
    admin.post(
        "/api/terms",
        json={
            "name": "T",
            "parity": "odd",
            "start_month": 7,
            "start_year": 2026,
            "end_month": 12,
            "end_year": 2026,
        },
    )
    t = admin.post("/api/teachers", json={"full_name": "Demo Teacher 017", "title": "Dr"}).json()
    headers = ["Teacher", "Day", "Periods", "State"]
    rows = [
        ["Dr Demo Teacher 017", "Mon", "P1-P3", "Unavailable"],
        ["Demo Teacher 017", "friday", "16:45-18:35", "avoid"],
        ["Nobody Here", "Tue", "P1", "Avoid"],
        ["Demo Teacher 017", "Tue", "P20", "Avoid"],
    ]
    pre = admin.post("/api/imports/teacher_availability/preview", json=body(headers, rows)).json()
    assert [r["status"] for r in pre["rows"]] == ["update", "update", "error", "error"]
    admin.post(
        "/api/imports/teacher_availability/commit", json=body(headers, rows, skip_errors=True)
    )
    grid = admin.get(f"/api/availability/teacher/{t['id']}").json()["grid"]
    assert grid == {
        "0": {"1": "unavailable", "2": "unavailable", "3": "unavailable"},
        "4": {"9": "avoid", "10": "avoid"},
    }
    exported = parse(admin, "a.xlsx", admin.get("/api/exports/teacher_availability").content)[
        "sheets"
    ][0]["rows"]
    assert exported[1:] == [
        ["Demo Teacher 017", "Monday", "P1-P3", "Unavailable"],
        ["Demo Teacher 017", "Friday", "P9-P10", "Avoid"],
    ]


def test_export_then_import_round_trips_without_changes(admin: TestClient) -> None:
    admin.post(
        "/api/halls/bulk",
        json={
            "halls": [
                {
                    "name": "Hall 1",
                    "capacity": 60,
                    "building_name": "Main",
                    "features": ["projector"],
                },
                {"name": "Hall 2", "capacity": 150},
            ]
        },
    )
    admin.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA", "level": "pg"})
    pid = admin.get("/api/programmes").json()[0]["id"]
    admin.post(
        "/api/courses",
        json={
            "code": "DC 1.1",
            "name": "Demo Course 1.1",
            "type": "core",
            "credits": 4,
            "default_lecture_periods": 3,
            "programme_hints": [{"programme_id": pid, "semester": 1}],
        },
    )
    admin.post(
        "/api/teachers",
        json={
            "title": "Dr",
            "full_name": "Demo Teacher 001",
            "designation": "professor",
            "max_periods_week": 12,
            "email": "demo001@example.test",
        },
    )
    for entity in ["halls", "programmes", "courses", "teachers"]:
        sheet = parse(admin, "e.xlsx", admin.get(f"/api/exports/{entity}").content)["sheets"][0][
            "rows"
        ]
        summary = admin.post(
            f"/api/imports/{entity}/preview", json=body(sheet[0], sheet[1:])
        ).json()["summary"]
        assert summary["unchanged"] == len(sheet) - 1, (entity, summary)
        assert summary["new"] == summary["update"] == summary["error"] == 0, (entity, summary)


def test_csv_and_bad_files(admin: TestClient) -> None:
    sheets = parse(admin, "h.csv", b"Name,Capacity\nHall 1,40\n")["sheets"]
    assert sheets[0]["rows"] == [["Name", "Capacity"], ["Hall 1", "40"]]
    bad = admin.post("/api/imports/parse", files={"file": ("x.pdf", b"%PDF")})
    assert bad.status_code == 400
    broken = admin.post("/api/imports/parse", files={"file": ("x.xlsx", b"not really")})
    assert broken.status_code == 400


def test_entity_list_includes_structured_imports(admin: TestClient) -> None:
    r = admin.get("/api/imports/entities")
    assert r.status_code == 200
    by_key = {e["entity"]: e for e in r.json()}
    assert {"classes", "groups", "offerings"} <= set(by_key)
    assert by_key["classes"]["term_scoped"] is True


def test_offerings_import_without_teachers(admin: TestClient) -> None:
    """Timetables are made before teachers are chosen: a blank or TBA teacher cell is fine,
    commits, and leaves the course offering marked 'teacher to be decided'."""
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
    prog = admin.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA"}).json()["id"]
    admin.post(
        f"/api/terms/{term}/cohorts", json={"programme_id": prog, "semester": 1, "strength": 40}
    )
    admin.post("/api/courses", json={"code": "DC 1", "name": "Demo Course 1"})
    admin.post("/api/courses", json={"code": "DC 2", "name": "Demo Course 2"})
    headers = ["Programme", "Semester", "Course", "Audience", "Component", "Teacher(s)", "Periods"]
    rows = [
        ["DMBA", "1", "DC 1", "All", "Lecture", "", "3"],
        ["DMBA", "1", "DC 2", "All", "Lecture", "TBA", "2"],
    ]
    payload = body(headers, rows, term_id=term)
    ok = admin.post("/api/imports/offerings/commit", json=payload)
    assert ok.status_code == 200, ok.text
    offerings = admin.get(f"/api/terms/{term}/offerings").json()
    assert len(offerings) == 2 and all(o["status"] == "tba" for o in offerings)
