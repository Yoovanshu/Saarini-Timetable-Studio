"""Phase 7: cloning a term, archiving, publishing with a snapshot, comparing versions, the
revision notice, reports and the free-hall finder."""

from __future__ import annotations

import io
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from tests.test_versions import demo_term

NEXT = {
    "name": "January-June 2027",
    "parity": "even",
    "start_month": 1,
    "start_year": 2027,
    "end_month": 6,
    "end_year": 2027,
}


def place_some(c: TestClient, vid: int, term: int, n: int = 6) -> list[dict[str, Any]]:
    rows = c.get(f"/api/terms/{term}/sessions").json()[:n]
    halls = [h["id"] for h in c.get("/api/halls").json()]
    for i, s in enumerate(rows):
        r = c.patch(
            f"/api/versions/{vid}/placements",
            json={
                "ops": [
                    {
                        "session_id": s["id"],
                        "day": i % 5,
                        "start_period": 1 + i,
                        "hall_id": halls[i % len(halls)],
                    }
                ]
            },
        )
        assert r.status_code == 200, r.text
    return rows


def test_clone_term_copies_structure_offerings_rules_and_flags_them(admin: TestClient) -> None:
    term = demo_term(admin)
    admin.post(
        f"/api/terms/{term}/rules",
        json={
            "type": "free_period",
            "scope": {"kind": "everyone"},
            "params": {"days": [2], "periods": [9]},
        },
    )
    src_board = admin.get(f"/api/terms/{term}/board").json()
    r = admin.post(f"/api/terms/{term}/clone", json={"term": NEXT, "include": {"timetable": False}})
    assert r.status_code == 201, r.text
    out = r.json()
    new = out["term"]["id"]
    assert out["term"]["cloned_from"] == term and out["cohorts"] == len(src_board["cohorts"])
    assert out["offerings"] > 0 and out["rules"] == 1
    board = admin.get(f"/api/terms/{new}/board").json()
    assert len(board["sessions"]) == len(src_board["sessions"])  # same sessions, new ids
    assert len(board["cohorts"]) == len(src_board["cohorts"])
    assert {c["id"] for c in board["cohorts"]}.isdisjoint({c["id"] for c in src_board["cohorts"]})
    review = admin.get(f"/api/terms/{new}/review").json()
    kinds = {i["kind"] for i in review}
    assert {"class", "course", "rule"} <= kinds
    # the copy compiles: every audience still resolves to students
    pre = admin.get(f"/api/terms/{new}/precheck").json()
    assert pre["counts"]["sessions"] == len(src_board["sessions"])
    assert not [c for c in pre["checks"] if c["key"].startswith("no-students")]
    # confirm one item, then all
    one = review[0]
    assert (
        admin.post(
            f"/api/terms/{new}/review/confirm",
            json={"items": [{"kind": one["kind"], "id": one["id"]}]},
        ).status_code
        == 200
    )
    assert len(admin.get(f"/api/terms/{new}/review").json()) == len(review) - 1
    admin.post(f"/api/terms/{new}/review/confirm", json={})
    assert admin.get(f"/api/terms/{new}/review").json() == []
    # the source term is untouched
    assert len(admin.get(f"/api/terms/{term}/board").json()["sessions"]) == len(
        src_board["sessions"]
    )


def test_clone_can_carry_the_last_timetable_as_hints(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    placed = place_some(admin, vid, term)
    admin.post(f"/api/versions/{vid}/publish")
    out = admin.post(
        f"/api/terms/{term}/clone", json={"term": NEXT, "include": {"timetable": True}}
    ).json()
    assert out["placements"] == len(placed)
    versions = admin.get(f"/api/terms/{out['term']['id']}/versions").json()
    assert (
        len(versions) == 1
        and versions[0]["status"] == "draft"
        and versions[0]["placed"] == len(placed)
    )


def test_archived_terms_are_read_only_until_reopened(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    sid = admin.get(f"/api/terms/{term}/sessions").json()[0]["id"]
    t = admin.get(f"/api/terms/{term}").json()
    arch = admin.post(f"/api/terms/{term}/status", json={"rev": t["rev"], "status": "archived"})
    assert arch.status_code == 200 and arch.json()["status"] == "archived"
    ops = {"ops": [{"session_id": sid, "day": 0, "start_period": 1}]}
    blocked = admin.patch(f"/api/versions/{vid}/placements", json=ops)
    assert blocked.status_code == 409 and blocked.json()["code"] == "read_only"
    assert admin.post(f"/api/terms/{term}/versions", json={"name": "B"}).status_code == 409
    assert admin.get(f"/api/terms/{term}/board").status_code == 200  # still viewable
    back = admin.post(
        f"/api/terms/{term}/status", json={"rev": arch.json()["rev"], "status": "active"}
    )
    assert back.status_code == 200
    assert admin.patch(f"/api/versions/{vid}/placements", json=ops).status_code == 200


def test_publish_snapshot_compare_and_notice(admin: TestClient) -> None:
    term = demo_term(admin)
    v1 = admin.post(f"/api/terms/{term}/versions", json={"name": "Plan 1"}).json()["id"]
    rows = place_some(admin, v1, term)
    pub = admin.post(f"/api/versions/{v1}/publish")
    assert pub.status_code == 200 and pub.json()["version"]["status"] == "published"
    assert admin.post(f"/api/versions/{v1}/publish").status_code == 409  # only drafts
    # a published version can't be edited, and prints from a frozen snapshot
    ops = {"ops": [{"session_id": rows[0]["id"], "day": 4, "start_period": 9}]}
    assert admin.patch(f"/api/versions/{v1}/placements", json=ops).status_code == 409
    # v2: duplicate, move exactly two sessions, drop one, publish
    v2 = admin.post(f"/api/versions/{v1}/duplicate", json={"name": "Plan 2"}).json()["id"]
    moved = [rows[0], rows[1]]
    for k, s in enumerate(moved):
        r = admin.patch(
            f"/api/versions/{v2}/placements",
            json={
                "ops": [{"session_id": s["id"], "day": 4, "start_period": 7 + k, "hall_id": None}]
            },
        )
        assert r.status_code == 200, r.text
    admin.patch(
        f"/api/versions/{v2}/placements",
        json={"ops": [{"session_id": rows[2]["id"], "unplace": True}]},
    )
    cmp = admin.get("/api/versions/compare", params={"a": v1, "b": v2}).json()
    assert cmp["moved"] == 2 and cmp["removed"] == 1 and cmp["added"] == 0
    assert sorted(c["session_id"] for c in cmp["changes"] if c["kind"] == "moved") == sorted(
        s["id"] for s in moved
    )
    pub2 = admin.post(f"/api/versions/{v2}/publish").json()
    assert pub2["archived"] == "Plan 1"
    statuses = {v["name"]: v["status"] for v in admin.get(f"/api/terms/{term}/versions").json()}
    assert statuses == {"Plan 1": "archived", "Plan 2": "published"}
    # the notice lists exactly those sessions, by teacher and by class
    pdf = admin.post("/api/exports/revision-notice", json={"a": v1, "b": v2, "format": "pdf"})
    assert pdf.status_code == 200
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
    assert "Plan 1 to Plan 2" in text and "Moved" in text and "Removed" in text
    xlsx = admin.post("/api/exports/revision-notice", json={"a": v1, "b": v2, "format": "xlsx"})
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert wb.sheetnames == ["By teacher", "By class"]
    labels = {str(r[1]) for r in wb["By class"].iter_rows(min_row=5, values_only=True) if r[1]}
    assert len(labels) <= 3
    # same version against itself: nothing to say
    assert admin.post("/api/exports/revision-notice", json={"a": v2, "b": v2}).status_code == 400
    # an archived version still prints as it was, even after the data changes
    teacher = next(t for t in admin.get("/api/teachers").json())
    admin.patch(
        f"/api/teachers/{teacher['id']}",
        json={"rev": teacher["rev"], "full_name": "Renamed Demo 999", "display_name": ""},
    )
    old = admin.post(
        "/api/exports/timetable", json={"version_id": v1, "views": ["list"], "format": "xlsx"}
    )
    names = " ".join(
        str(c)
        for row in load_workbook(io.BytesIO(old.content))["List"].iter_rows(values_only=True)
        for c in row
        if c
    )
    assert "Renamed Demo 999" not in names


def test_reports_and_free_hall_finder(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    rows = place_some(admin, vid, term)
    work = admin.get("/api/reports/workload", params={"version": vid}).json()
    assert sum(w["periods"] for w in work) >= len(rows)
    util = admin.get("/api/reports/utilisation", params={"version": vid}).json()
    assert util["hall_count"] == len(util["halls"]) and sum(
        h["used"] for h in util["halls"]
    ) >= len(rows)
    assert util["peak"] and util["overall_percent"] > 0
    load = admin.get("/api/reports/class-load", params={"version": vid}).json()
    assert load and all(r["week_max"] == sum(r["per_day"].values()) for r in load)
    assert isinstance(admin.get("/api/reports/preferences", params={"version": vid}).json(), list)

    # free halls: a placed hall isn't free at its time; a hall with enough seats is
    halls = admin.get("/api/halls").json()
    first = admin.get(f"/api/versions/{vid}/placements").json()[0]
    free = admin.get(
        "/api/tools/free-halls",
        params={"version": vid, "day": first["day"], "periods": str(first["start_period"])},
    ).json()
    assert first["hall_id"] not in {h["hall_id"] for h in free} and len(free) == len(halls) - 1
    big = admin.get(
        "/api/tools/free-halls",
        params={"version": vid, "day": 4, "periods": "10", "min_seats": 9999},
    ).json()
    assert big == []


def test_suggestion_moves_on_when_the_term_exists(admin: TestClient) -> None:
    first = admin.get("/api/terms/suggest", params={"today": "2026-10-01"}).json()
    assert first["name"] == "July-December 2026"
    admin.post(
        "/api/terms",
        json={
            k: first[k]
            for k in ("name", "parity", "start_month", "start_year", "end_month", "end_year")
        },
    )
    nxt = admin.get("/api/terms/suggest", params={"today": "2026-10-01"}).json()
    assert (nxt["name"], nxt["parity"]) == ("January-June 2027", "even")
