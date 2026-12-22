"""Timetable versions and placements through the API (Phase 4, before the validator)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def demo_term(c: TestClient) -> int:
    term = c.post(
        "/api/terms",
        json={
            "name": "T",
            "parity": "odd",
            "start_month": 7,
            "start_year": 2026,
            "end_month": 12,
            "end_year": 2026,
        },
    ).json()
    r = c.post("/api/demo/load", json={"term_id": term["id"], "scale": "tiny"})
    assert r.status_code == 200, r.text
    return term["id"]


def first_sessions(c: TestClient, term: int, n: int = 2) -> list[dict[str, Any]]:
    rows = c.get(f"/api/terms/{term}/sessions").json()
    assert len(rows) >= n
    return rows[:n]


def test_version_lifecycle(admin: TestClient) -> None:
    term = demo_term(admin)
    v = admin.post(f"/api/terms/{term}/versions", json={"name": "Draft 1"})
    assert v.status_code == 201, v.text
    vid = v.json()["id"]
    assert v.json()["status"] == "draft" and v.json()["sessions"] > 0 and v.json()["placed"] == 0
    assert admin.post(f"/api/terms/{term}/versions", json={"name": "draft 1"}).status_code == 409
    renamed = admin.patch(f"/api/versions/{vid}", json={"rev": v.json()["rev"], "name": "Plan A"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Plan A"
    stale = admin.patch(f"/api/versions/{vid}", json={"rev": 1, "name": "Plan B"})
    assert stale.status_code == 409
    assert [x["name"] for x in admin.get(f"/api/terms/{term}/versions").json()] == ["Plan A"]
    assert admin.delete(f"/api/versions/{vid}").status_code == 200
    assert admin.get(f"/api/versions/{vid}").status_code == 404


def test_placements_and_duplicate(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    s1, s2 = first_sessions(admin, term)
    hall = admin.get("/api/halls").json()[0]["id"]
    r = admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {"session_id": s1["id"], "day": 0, "start_period": 1, "hall_id": hall},
                {"session_id": s2["id"], "day": 1, "start_period": 3, "is_locked": True},
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2
    # moving a locked session is refused; the whole batch is rejected
    bad = admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {"session_id": s1["id"], "day": 2, "start_period": 1},
                {"session_id": s2["id"], "day": 2, "start_period": 5},
            ]
        },
    )
    assert bad.status_code == 400
    placed = {p["session_id"]: p for p in admin.get(f"/api/versions/{vid}/placements").json()}
    assert placed[s1["id"]]["day"] == 0  # unchanged by the rejected batch
    # unlock then move
    ok = admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {"session_id": s2["id"], "is_locked": False},
                {"session_id": s2["id"], "day": 2, "start_period": 5},
            ]
        },
    )
    assert ok.status_code == 200, ok.text
    dup = admin.post(f"/api/versions/{vid}/duplicate", json={})
    assert dup.status_code == 201 and dup.json()["placed"] == 2
    assert dup.json()["name"] == "A (copy)" and dup.json()["based_on"] == vid
    copied = admin.get(f"/api/versions/{dup.json()['id']}/placements").json()
    assert {p["source"] for p in copied} == {"clone"}
    # unplace
    gone = admin.patch(
        f"/api/versions/{vid}/placements", json={"ops": [{"session_id": s1["id"], "unplace": True}]}
    )
    assert [p["session_id"] for p in gone.json()] == [s2["id"]]


def test_structural_checks(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    (s1,) = first_sessions(admin, term, 1)

    def move(**kw: Any) -> int:
        body = {"session_id": s1["id"], "day": 0, "start_period": 1, **kw}
        return admin.patch(f"/api/versions/{vid}/placements", json={"ops": [body]}).status_code

    assert move(day=6) == 400  # not a teaching day
    assert move(start_period=40) == 400  # runs past the last period
    assert move(hall_id=999999) == 400
    assert move(session_id=999999) == 400
    assert move() == 200


# ------------------------------------------------------------------ issues and options API
def test_issues_options_suggestions_and_accept(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    r = admin.get(f"/api/versions/{vid}/issues")
    assert r.status_code == 200, r.text
    data = r.json()
    total = data["summary"]["sessions"]
    assert data["summary"]["unplaced"] == total and data["summary"]["clashes"] == total

    s1 = first_sessions(admin, term, 1)[0]
    sug = admin.get(f"/api/versions/{vid}/suggestions", params={"session": s1["id"]})
    assert sug.status_code == 200 and sug.json(), sug.text
    best = sug.json()[0]
    assert best["status"] != "clash"
    placed = admin.patch(
        f"/api/versions/{vid}/placements",
        json={
            "ops": [
                {
                    "session_id": s1["id"],
                    "day": best["day"],
                    "start_period": best["start"],
                    "hall_id": best["hall_id"],
                }
            ]
        },
    )
    assert placed.status_code == 200, placed.text
    after = admin.get(f"/api/versions/{vid}/issues").json()
    assert after["summary"]["unplaced"] == total - 1
    assert not [
        i for i in after["issues"] if s1["id"] in i["session_ids"] and i["severity"] == "clash"
    ]

    opts = admin.get(f"/api/versions/{vid}/placement-options", params={"session": s1["id"]})
    assert opts.status_code == 200
    slots = opts.json()["slots"]
    assert {s["status"] for s in slots} <= {"ok", "warning", "clash"} and slots[0]["halls"]

    # clashes can't be accepted; warnings can, and can be un-accepted
    clash = next(i for i in after["issues"] if i["severity"] == "clash")
    assert (
        admin.post(f"/api/versions/{vid}/issues/{clash['key']}/acknowledge", json={}).status_code
        == 400
    )
    assert (
        admin.post(f"/api/versions/{vid}/issues/no-such-key/acknowledge", json={}).status_code
        == 404
    )
    soft = [i for i in after["issues"] if i["severity"] != "clash"]
    if soft:
        key = soft[0]["key"]
        ok = admin.post(f"/api/versions/{vid}/issues/{key}/acknowledge", json={"note": "Fine"})
        assert ok.status_code == 200
        again = admin.get(f"/api/versions/{vid}/issues").json()
        item = next(i for i in again["issues"] if i["key"] == key)
        assert item["acknowledged"] and item["note"] == "Fine"
        assert again["summary"]["acknowledged"] == 1
        assert admin.delete(f"/api/versions/{vid}/issues/{key}/acknowledge").status_code == 200


def test_clash_appears_and_model_cache_follows_edits(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    rows = admin.get(f"/api/terms/{term}/sessions").json()
    # two sessions of the same batch share students: put them at the same time
    by_batch: dict[int, list[dict[str, Any]]] = {}
    for s in rows:
        by_batch.setdefault(s["batch_id"], []).append(s)
    a, b = next(v for v in by_batch.values() if len(v) >= 2 and v[0]["teacher_ids"])[:2]
    ops = [
        {"session_id": a["id"], "day": 0, "start_period": 1},
        {"session_id": b["id"], "day": 0, "start_period": 1},
    ]
    admin.patch(f"/api/versions/{vid}/placements", json={"ops": ops})
    keys = {i["key"] for i in admin.get(f"/api/versions/{vid}/issues").json()["issues"]}
    lo, hi = sorted((a["id"], b["id"]))
    assert f"students:{lo}:{hi}" in keys

    # renaming a teacher changes the wording without a restart (cache invalidated)
    tid = a["teacher_ids"][0]
    assert f"teacher:{tid}:{lo}:{hi}" in keys
    t = next(x for x in admin.get("/api/teachers").json() if x["id"] == tid)
    admin.patch(
        f"/api/teachers/{tid}",
        json={"rev": t["rev"], "full_name": "Renamed Demo 999", "display_name": ""},
    )
    msgs = " ".join(i["message"] for i in admin.get(f"/api/versions/{vid}/issues").json()["issues"])
    assert "Renamed Demo 999 has two classes at once" in msgs


def test_board_and_lenses(admin: TestClient) -> None:
    term = demo_term(admin)
    b = admin.get(f"/api/terms/{term}/board")
    assert b.status_code == 200, b.text
    data = b.json()
    assert data["sessions"] and data["cohorts"]
    s = data["sessions"][0]
    assert s["tag"] in {"L", "T", "P", "O"} and 1 <= s["colour"] <= 12 and s["valid_slots"] > 0
    cohort = data["cohorts"][0]["id"]
    lenses = admin.get(f"/api/cohorts/{cohort}/lenses").json()
    assert lenses[0]["key"] == "all" and lenses[0]["sessions"]
    whole = set(lenses[0]["sessions"])
    for lens in lenses[1:]:
        assert set(lens["sessions"]) <= whole


def test_placement_conflicts_are_detected(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    (s1,) = first_sessions(admin, term, 1)
    url = f"/api/versions/{vid}/placements"
    first = {"session_id": s1["id"], "day": 0, "start_period": 1, "expect_rev": 0}
    assert admin.patch(url, json={"ops": [first]}).status_code == 200
    # someone else placed it already: expecting "not placed" now conflicts
    assert admin.patch(url, json={"ops": [first]}).status_code == 409
    rev = admin.get(url).json()[0]["rev"]
    move = {"session_id": s1["id"], "day": 1, "start_period": 1, "expect_rev": rev}
    assert admin.patch(url, json={"ops": [move]}).status_code == 200
    assert admin.patch(url, json={"ops": [move]}).status_code == 409  # stale now
