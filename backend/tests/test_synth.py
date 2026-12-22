"""Synthetic data (spec 17.3): the department-scale workbook imports cleanly, and demo data is
removable in one click."""

from __future__ import annotations

from fastapi.testclient import TestClient

from saarini.services.synth import generate, workbook_bytes

TERM = {
    "name": "T",
    "parity": "odd",
    "start_month": 7,
    "start_year": 2026,
    "end_month": 12,
    "end_year": 2026,
}


def test_names_are_obviously_fake() -> None:
    ds = generate("dept", 7)
    assert all(r[1].startswith("Demo ") for r in ds.sheets["teachers"])
    assert all(r[1].startswith("Demo ") for r in ds.sheets["courses"])
    assert len(ds.sheets["teachers"]) == 110 and len(ds.sheets["halls"]) == 14


def test_dept_workbook_imports_cleanly_and_is_ready(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()
    r = admin.post(
        f"/api/imports/workbook/{term['id']}/commit",
        files={"file": ("dept.xlsx", workbook_bytes("dept"))},
    )
    assert r.status_code == 200, r.text
    for sheet in r.json()["sheets"]:
        assert sheet["errors"] == [], sheet
    pre = admin.get(f"/api/terms/{term['id']}/precheck").json()
    assert pre["errors"] == 0, [c["message"] for c in pre["checks"] if c["severity"] == "error"]
    assert pre["counts"]["sessions"] > 280
    cohorts = {c["display_name"]: c for c in admin.get(f"/api/terms/{term['id']}/cohorts").json()}
    sem3 = cohorts["DMCOM2 Sem III"]
    assert 50 <= sem3["combination_count"] <= 90
    assert sem3["unit_count"] == 2 * sem3["combination_count"]  # combinations x research track
    # the workbook exports back and re-imports without changes
    exported = admin.get(f"/api/exports/workbook/{term['id']}")
    again = admin.post(
        f"/api/imports/workbook/{term['id']}/preview",
        files={"file": ("again.xlsx", exported.content)},
    ).json()
    for sheet in again["sheets"]:
        assert sheet["errors"] == [], sheet
        assert sheet["summary"].get("new", 0) == 0, sheet


def test_demo_data_loads_and_removes(admin: TestClient) -> None:
    term = admin.post("/api/terms", json=TERM).json()
    admin.post("/api/halls", json={"name": "Real hall", "capacity": 50})
    assert admin.get("/api/demo").json()["has_demo"] is False
    out = admin.post("/api/demo/load", json={"term_id": term["id"], "scale": "small"}).json()
    assert out["marked"] > 50
    assert admin.get("/api/demo").json()["has_demo"] is True
    removed = admin.delete(f"/api/demo/{term['id']}").json()["removed"]
    assert removed == out["marked"]
    assert [h["name"] for h in admin.get("/api/halls").json()] == ["Real hall"]
    assert admin.get("/api/teachers").json() == []
    assert admin.get(f"/api/terms/{term['id']}/cohorts").json() == []
