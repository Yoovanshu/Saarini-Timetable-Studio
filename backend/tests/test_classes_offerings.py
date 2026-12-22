"""Classes, groups, electives, combinations, audiences and offerings through the API (Phase 3)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

TERM = {
    "name": "T",
    "parity": "odd",
    "start_month": 7,
    "start_year": 2026,
    "end_month": 12,
    "end_year": 2026,
}


def setup_term(c: TestClient) -> dict[str, Any]:
    term = c.post("/api/terms", json=TERM).json()
    mba = c.post("/api/programmes", json={"name": "Demo MBA", "code": "DMBA"}).json()
    mcom = c.post("/api/programmes", json={"name": "Demo MCom", "code": "DMC"}).json()
    courses = {
        code: c.post("/api/courses", json={"code": code, "name": f"Demo {code}"}).json()["id"]
        for code in ["C1", "C2", "F3", "F5", "I5"]
    }
    t1 = c.post("/api/teachers", json={"full_name": "Demo Teacher 001"}).json()["id"]
    t2 = c.post("/api/teachers", json={"full_name": "Demo Teacher 002"}).json()["id"]
    return {
        "term": term["id"],
        "mba": mba["id"],
        "mcom": mcom["id"],
        "courses": courses,
        "t1": t1,
        "t2": t2,
    }


def test_class_with_sections_groups_combinations(admin: TestClient) -> None:
    s = setup_term(admin)
    r = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={
            "programme_id": s["mcom"],
            "semester": 3,
            "sections": [{"name": "A", "strength": 60}, {"name": "B", "strength": 40}],
        },
    )
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["display_name"] == "DMC Sem III" and c["strength"] == 100
    dup = admin.post(
        f"/api/terms/{s['term']}/cohorts", json={"programme_id": s["mcom"], "semester": 3}
    )
    assert dup.status_code == 409
    opts = [{"key": k, "course_id": s["courses"][k]} for k in ("F3", "F5", "I5")]
    assert (
        admin.put(f"/api/cohorts/{c['id']}/elective-options", json={"options": opts}).status_code
        == 200
    )

    rows = [
        {"code": "AF3F5", "strength": 25},
        {"code": "AF3I5", "strength": 35},
        {"code": "BF5I5", "strength": 30},
        {"code": "BQQ", "strength": 5},
    ]
    check = admin.post(f"/api/cohorts/{c['id']}/combinations/check", json={"rows": rows}).json()
    assert check["rows"][0]["electives"] == ["F3", "F5"] and check["rows"][0]["section"] == "A"
    assert "not elective keys" in check["rows"][3]["error"]
    bad = admin.put(f"/api/cohorts/{c['id']}/combinations", json={"rows": rows})
    assert bad.status_code == 400 and "3" in bad.json()["fields"]
    ok = admin.put(f"/api/cohorts/{c['id']}/combinations", json={"rows": rows[:3]}).json()
    assert ok["warnings"] == [
        "Combinations in section B add up to 30, but the section has 40 students."
    ]
    detail = admin.get(f"/api/cohorts/{c['id']}").json()
    assert detail["combination_count"] == 3 and detail["unit_count"] == 3

    aud = admin.post(
        "/api/audience/compile",
        json={
            "term_id": s["term"],
            "audience": {"any": [{"cohort": c["id"], "electives": ["F3"]}]},
        },
    ).json()
    assert (
        aud["headcount"] == 60
        and aud["combinations"] == ["AF3F5", "AF3I5"]
        and not aud["estimated"]
    )


def test_derive_combinations_from_choices(admin: TestClient) -> None:
    s = setup_term(admin)
    c = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mcom"], "semester": 1, "sections": [{"name": "A", "strength": 3}]},
    ).json()
    admin.put(
        f"/api/cohorts/{c['id']}/elective-options",
        json={
            "options": [
                {"key": "F3", "course_id": s["courses"]["F3"]},
                {"key": "I5", "course_id": s["courses"]["I5"]},
            ]
        },
    )
    choices = [
        {"section": "A", "electives": ["I5", "F3"], "practical_group": "G1"},
        {"section": "A", "electives": ["F3", "I5"], "practical_group": "G2"},
        {"section": "A", "electives": ["F3"], "practical_group": "G1"},
    ]
    pre = admin.post(f"/api/cohorts/{c['id']}/derive-combinations", json={"rows": choices}).json()
    assert [(r["code"], r["strength"]) for r in pre["combinations"]] == [("AF3", 1), ("AF3I5", 2)]
    admin.post(f"/api/cohorts/{c['id']}/derive-combinations", json={"rows": choices, "apply": True})
    detail = admin.get(f"/api/cohorts/{c['id']}").json()
    kinds = sorted(g["kind"] for g in detail["group_sets"])
    assert kinds == ["combinations", "practical"]
    assert detail["unit_count"] == 4  # 2 combinations x 2 practical groups


def test_offering_with_practical_groups_and_sessions(admin: TestClient) -> None:
    s = setup_term(admin)
    c = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 3, "strength": 60},
    ).json()
    gs = admin.post(
        f"/api/cohorts/{c['id']}/group-sets",
        json={"name": "Practical groups", "kind": "practical", "scope": "whole_class"},
    ).json()
    admin.put(
        f"/api/group-sets/{gs['id']}/groups",
        json={"groups": [{"name": "G1", "strength": 30}, {"name": "G2", "strength": 30}]},
    )
    whole = {"any": [{"cohort": c["id"]}]}
    body = {
        "course_id": s["courses"]["C1"],
        "audience": whole,
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {"name": "Whole class", "periods_per_week": 3, "teacher_ids": [s["t1"]]}
                ],
            },
            {
                "kind": "practical",
                "chain_batches": True,
                "batches": [
                    {
                        "name": "G1",
                        "periods_per_week": 2,
                        "teacher_ids": [s["t2"]],
                        "audience": {
                            "any": [{"cohort": c["id"], "groups": {str(gs["id"]): ["G1"]}}]
                        },
                    },
                    {
                        "name": "G2",
                        "periods_per_week": 2,
                        "teacher_ids": [s["t2"]],
                        "audience": {
                            "any": [{"cohort": c["id"], "groups": {str(gs["id"]): ["G2"]}}]
                        },
                    },
                ],
            },
        ],
    }
    pre = admin.post(f"/api/terms/{s['term']}/offerings/preview", json=body).json()
    assert [(x["batch"], x["duration"]) for x in pre["sessions"]] == [
        ("Whole class", 2),
        ("Whole class", 1),
        ("G1", 2),
        ("G2", 2),
    ]
    r = admin.post(f"/api/terms/{s['term']}/offerings", json=body)
    assert r.status_code == 201, r.text
    off = r.json()
    assert off["session_count"] == 4 and off["total_periods"] == 7 and off["status"] == "ok"
    lec = off["components"][0]["batches"][0]
    assert lec["headcount"] == 60 and off["components"][1]["batches"][0]["headcount"] == 30
    session_ids = [x["id"] for x in lec["sessions"]]

    # change periods 3 -> 4: first two sessions keep their ids
    body2 = {**body, "rev": off["rev"]}
    body2["components"] = [dict(cm) for cm in body["components"]]
    body2["components"][0] = {
        **body["components"][0],
        "id": off["components"][0]["id"],
        "batches": [
            {**body["components"][0]["batches"][0], "id": lec["id"], "periods_per_week": 4}
        ],
    }
    body2["components"][1] = {
        **body["components"][1],
        "id": off["components"][1]["id"],
        "batches": [
            {**b, "id": ob["id"]}
            for b, ob in zip(
                body["components"][1]["batches"], off["components"][1]["batches"], strict=True
            )
        ],
    }
    up = admin.put(f"/api/offerings/{off['id']}", json=body2).json()
    new_ids = [x["id"] for x in up["components"][0]["batches"][0]["sessions"]]
    assert new_ids[:2] == session_ids and len(new_ids) == 2  # 2+2

    load = admin.get(f"/api/terms/{s['term']}/class-load").json()[0]
    assert load["max_periods"] == 6 and load["available_periods"] == 50

    # a batch outside the course audience is refused
    other = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mcom"], "semester": 1, "strength": 40},
    ).json()
    body3 = {
        **body,
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {
                        "name": "X",
                        "periods_per_week": 1,
                        "audience": {"any": [{"cohort": other["id"]}]},
                    }
                ],
            }
        ],
    }
    bad = admin.post(f"/api/terms/{s['term']}/offerings", json=body3)
    assert bad.status_code == 400 and "outside" in bad.json()["message"]


def test_tba_status_and_teacher_merge_repoints_batches(admin: TestClient) -> None:
    s = setup_term(admin)
    c = admin.post(
        f"/api/terms/{s['term']}/cohorts",
        json={"programme_id": s["mba"], "semester": 1, "strength": 50},
    ).json()
    body = {
        "course_id": s["courses"]["C2"],
        "audience": {"any": [{"cohort": c["id"]}]},
        "components": [
            {"kind": "lecture", "batches": [{"name": "Whole class", "periods_per_week": 2}]}
        ],
    }
    off = admin.post(f"/api/terms/{s['term']}/offerings", json=body).json()
    assert off["status"] == "tba"
    body["components"][0]["batches"][0]["teacher_ids"] = [s["t2"]]
    off = admin.put(f"/api/offerings/{off['id']}", json={**body, "rev": off["rev"]}).json()
    admin.post("/api/teachers/merge", json={"keep_id": s["t1"], "merge_ids": [s["t2"]]})
    after = admin.get(f"/api/offerings/{off['id']}").json()
    assert after["components"][0]["batches"][0]["teacher_ids"] == [s["t1"]]
    assert after["components"][0]["batches"][0]["sessions"][0]["teacher_ids"] == [s["t1"]]
