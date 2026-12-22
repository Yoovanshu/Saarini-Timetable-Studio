"""M.Com features through the API: tracks on combination codes, class structure fields, and
(later phases) automatic groups, checks, bulk upload and the full-term acceptance tests.

All names are synthetic.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.test_classes_offerings import TERM

STRUCTURE = {
    "credits": 22,
    "tracks": {
        "T1": {"electives": 3, "extra_credits": 0},
        "T2": {"electives": 2, "extra_credits": 6},
        "T3": {"electives": 1, "extra_credits": 10, "section": "S3"},
    },
}


def mcom_class(c: TestClient) -> dict[str, Any]:
    """A tracked class with sections A, B, S3 and five electives (one of them a skill)."""
    term = c.post("/api/terms", json=TERM).json()
    prog = c.post("/api/programmes", json={"name": "Demo M.Com", "code": "DMC"}).json()
    keys = ["F3", "F4", "F5", "H3", "SB2"]
    courses = {}
    for k in keys:
        body = {"code": f"DC {k}", "name": f"Demo Course {k}"}
        if k == "SB2":
            body["type"] = "skill"
        courses[k] = c.post("/api/courses", json=body).json()["id"]
    cohort = c.post(
        f"/api/terms/{term['id']}/cohorts",
        json={
            "programme_id": prog["id"],
            "semester": 3,
            "sections": [
                {"name": "A", "strength": 20},
                {"name": "B", "strength": 20},
                {"name": "S3", "strength": 4},
            ],
        },
    ).json()
    opts = [{"key": k, "course_id": courses[k]} for k in keys]
    r = c.put(f"/api/cohorts/{cohort['id']}/elective-options", json={"options": opts})
    assert r.status_code == 200, r.text
    r = c.patch(
        f"/api/cohorts/{cohort['id']}",
        json={"rev": r.json()["rev"], "track_rules": STRUCTURE},
    )
    assert r.status_code == 200, r.text
    return {"term": term["id"], "cohort": r.json(), "courses": courses}


def test_class_structure_fields_round_trip(admin: TestClient) -> None:
    s = mcom_class(admin)
    cohort = s["cohort"]
    assert cohort["track_rules"] == STRUCTURE
    assert cohort["tutorial_cabin_allowed"] is True and cohort["tutorial_halls"] == []
    other = admin.get(f"/api/terms/{s['term']}/cohorts").json()
    assert len(other) == 1
    r = admin.patch(
        f"/api/cohorts/{cohort['id']}",
        json={"rev": cohort["rev"], "tutorial_cabin_allowed": False, "lectures_with": cohort["id"]},
    )
    assert r.status_code == 400  # a class cannot attend lectures with itself
    r = admin.patch(
        f"/api/cohorts/{cohort['id']}",
        json={"rev": cohort["rev"], "tutorial_cabin_allowed": False},
    )
    assert r.json()["tutorial_cabin_allowed"] is False


def test_combinations_get_tracks_by_value_inference_and_section(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    rows = [
        {"code": "AF3F4H3", "strength": 10},  # 3 electives: Track 1 by count
        {"code": "AF3F5", "strength": 10},  # 2 electives: Track 2 by count
        {"code": "BF3F4H3SB2", "strength": 10},  # skill is not counted: still Track 1
        {"code": "BF3", "strength": 3, "track": "Track 3"},  # research listed under B
        {"code": "S3F4", "strength": 1},  # section rule: Track 3
        {"code": "AF3", "strength": 2},  # 1 elective in an ordinary section: fits nothing
        {"code": "AF4F5", "strength": 2, "track": "Track 9"},  # not a track
        {"code": "AF5H3", "strength": 2, "track": "T1"},  # a given track wins
    ]
    check = admin.post(f"/api/cohorts/{cid}/combinations/check", json={"rows": rows}).json()
    got = [(r["code"], r["track"], r["section"], bool(r["error"])) for r in check["rows"]]
    assert got == [
        ("AF3F4H3", "T1", "A", False),
        ("AF3F5", "T2", "A", False),
        ("BF3F4H3SB2", "T1", "B", False),
        ("S3F3", "T3", "S3", False),  # moved to the research section, code rewritten
        ("S3F4", "T3", "S3", False),
        ("AF3", None, "A", True),
        ("AF4F5", None, "A", True),
        ("AF5H3", "T1", "A", False),
    ]
    good = [r for r, c in zip(rows, check["rows"], strict=True) if not c["error"]]
    saved = admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": good})
    assert saved.status_code == 200, saved.text
    detail = admin.get(f"/api/cohorts/{cid}").json()
    combos = next(gs for gs in detail["group_sets"] if gs["kind"] == "combinations")
    assert {g["name"]: g["track"] for g in combos["groups"]}["S3F3"] == "T3"


def test_track_audience_headcount_and_planned_totals(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    rows = [
        {"code": "AF3F4H3", "strength": 20},
        {"code": "BF3F5", "strength": 20},
        {"code": "S3F3", "strength": 4},
    ]
    assert admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": rows}).status_code == 200
    aud = admin.post(
        "/api/audience/compile",
        json={"term_id": s["term"], "audience": {"any": [{"cohort": cid, "tracks": ["T1"]}]}},
    ).json()
    assert aud["headcount"] == 20 and aud["combinations"] == ["AF3F4H3"]


def test_subject_totals_give_an_estimated_headcount_and_keep_electives_apart(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    detail = admin.get(f"/api/cohorts/{cid}").json()
    options = [
        {
            "id": o["id"],
            "key": o["key"],
            "course_id": o["course_id"],
            "enrolled": {"F3": 15, "F4": 10}.get(o["key"]),
        }
        for o in detail["options"]
    ]
    r = admin.put(f"/api/cohorts/{cid}/elective-options", json={"options": options})
    assert r.status_code == 200, r.text
    assert {o["key"]: o["enrolled"] for o in r.json()["options"]}["F3"] == 15

    def offering(key: str) -> dict[str, Any]:
        body = {
            "course_id": s["courses"][key],
            "audience": {"any": [{"cohort": cid, "electives": [key]}]},
            "components": [
                {
                    "kind": "lecture",
                    "batches": [{"name": "Whole class", "periods_per_week": 3}],
                }
            ],
        }
        r = admin.post(f"/api/terms/{s['term']}/offerings", json=body)
        assert r.status_code == 201, r.text
        return r.json()

    f3 = offering("F3")
    batch = f3["components"][0]["batches"][0]
    assert batch["headcount"] == 15
    sessions = admin.get(f"/api/terms/{s['term']}/sessions").json()
    assert {x["headcount"] for x in sessions} == {15}
    assert all(x["estimated"] for x in sessions)


def test_new_generation_settings_default_and_are_left_alone_when_not_sent(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    got = admin.get(f"/api/terms/{s['term']}/solver-settings").json()
    assert (
        got["tutorial_max"],
        got["cabin_max"],
        got["cabin_usual"],
        got["min_elective_size"],
    ) == (
        30,
        15,
        12,
        20,
    )
    body = {"rev": got["rev"], "weights": got["weights"], "tutorial_max": 25, "cabin_usual": 10}
    put = admin.put(f"/api/terms/{s['term']}/solver-settings", json=body).json()
    assert (put["tutorial_max"], put["cabin_usual"], put["cabin_max"]) == (25, 10, 15)
    # the Rules page sends the old fields only: nothing is reset
    again = admin.put(
        f"/api/terms/{s['term']}/solver-settings", json={"rev": put["rev"], "weights": {}}
    ).json()
    assert (again["tutorial_max"], again["cabin_usual"]) == (25, 10)
    assert (
        admin.put(
            f"/api/terms/{s['term']}/solver-settings",
            json={"rev": again["rev"], "tutorial_max": 0},
        ).status_code
        == 422
    )


def test_a_new_terms_teacher_wait_limit_starts_at_two_and_can_be_switched_off(
    admin: TestClient,
) -> None:
    s = mcom_class(admin)
    got = admin.get(f"/api/terms/{s['term']}/solver-settings").json()
    assert got["max_teacher_gap"] == 2
    off = admin.put(
        f"/api/terms/{s['term']}/solver-settings",
        json={"rev": got["rev"], "max_teacher_gap": 0},
    ).json()
    assert off["max_teacher_gap"] == 0


# ---------------------------------------------------------------- automatic groups
from sqlalchemy import select  # noqa: E402

from saarini.db.models import Batch, Group, GroupSet  # noqa: E402


def two_classes(
    c: TestClient, *, tutorial: dict[str, Any] | None = None, with_offering: bool = True
) -> dict[str, Any]:
    """The 2-year and 1-year X-year classes (sections A, B, S3), the same codes in both, one
    shared lecture for elective F3 and an automatic tutorial. Section totals match the codes."""
    term = c.post("/api/terms", json=TERM).json()
    two = c.post("/api/programmes", json={"name": "Demo M.Com 2Y", "code": "DM2"}).json()
    one = c.post("/api/programmes", json={"name": "Demo M.Com 1Y", "code": "DM1"}).json()
    keys = ["F3", "F4", "F5", "H3"]
    courses = {
        k: c.post("/api/courses", json={"code": f"DC {k}", "name": f"Demo Course {k}"}).json()["id"]
        for k in keys
    }
    teachers = [
        c.post("/api/teachers", json={"full_name": f"Dr Demo {i:03}"}).json()["id"]
        for i in range(1, 5)
    ]
    codes = {
        "two": {"AF3F4H3": 14, "AF3F5": 12, "BF3F4H3": 9, "BF3F5": 40, "S3F3": 4},
        "one": {"AF3F4H3": 6, "AF3F5": 5, "BF3F4H3": 3, "BF3F5": 4, "S3F3": 2},
    }
    cohorts = {}
    for label, prog in (("two", two), ("one", one)):
        totals: dict[str, int] = {}
        for code, n in codes[label].items():
            sec = "S3" if code.startswith("S3") else code[0]
            totals[sec] = totals.get(sec, 0) + n
        cohort = c.post(
            f"/api/terms/{term['id']}/cohorts",
            json={
                "programme_id": prog["id"],
                "semester": 3 if label == "two" else 1,
                "sections": [{"name": k, "strength": v} for k, v in totals.items()],
            },
        ).json()
        opts = [{"key": k, "course_id": courses[k]} for k in keys]
        assert (
            c.put(
                f"/api/cohorts/{cohort['id']}/elective-options", json={"options": opts}
            ).status_code
            == 200
        )
        rows = [{"code": k, "strength": v} for k, v in codes[label].items()]
        assert (
            c.put(f"/api/cohorts/{cohort['id']}/combinations", json={"rows": rows}).status_code
            == 200
        )
        cohorts[label] = cohort["id"]
    audience = {
        "any": [
            {"cohort": cohorts["two"], "electives": ["F3"]},
            {"cohort": cohorts["one"], "electives": ["F3"]},
        ]
    }
    body = {
        "course_id": courses["F3"],
        "audience": audience,
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {"name": "Whole class", "periods_per_week": 3, "teacher_ids": [teachers[0]]}
                ],
            },
            {
                "kind": "tutorial",
                "auto_group": tutorial
                if tutorial is not None
                else {"teacher_pool": {"all": teachers[1:]}},
                "batches": [],
            },
        ],
    }
    offering: dict[str, Any] = {}
    if with_offering:
        r = c.post(f"/api/terms/{term['id']}/offerings", json=body)
        assert r.status_code == 201, r.text
        offering = r.json()
    return {
        "term": term["id"],
        "cohorts": cohorts,
        "courses": courses,
        "teachers": teachers,
        "offering": offering,
        "body": body,
    }


def tutorial_batches(c: TestClient, offering_id: int) -> list[dict[str, Any]]:
    off = c.get(f"/api/offerings/{offering_id}").json()
    return next(cm for cm in off["components"] if cm["kind"] == "tutorial")["batches"]


def test_creating_an_offering_builds_groups_that_never_mix_the_two_classes(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    batches = tutorial_batches(admin, s["offering"]["id"])
    assert batches and all(b["is_auto"] for b in batches)
    for b in batches:
        classes = {t["cohort"] for t in b["audience"]["any"]}
        assert len(classes) == 1  # R7
        assert b["headcount"] <= 30  # R8
    # every code of every class is in exactly one group (parts of a cut code, one each)
    seen: dict[tuple[int, str], int] = {}
    for b in batches:
        for t in b["audience"]["any"]:
            for code in t["combinations"]:
                part = repr(sorted((t.get("groups") or {}).items()))
                seen[(t["cohort"], code, part)] = seen.get((t["cohort"], code, part), 0) + 1  # type: ignore[index]
    assert all(n == 1 for n in seen.values())
    codes = {(cid, code) for cid, code, _p in seen}  # type: ignore[misc]
    assert len(codes) == 10
    # the over-limit code (40) was cut in two hidden parts and the sizes add up
    two = s["cohorts"]["two"]
    detail = admin.get(f"/api/cohorts/{two}").json()
    split = next(g for g in detail["group_sets"] if g["kind"] == "local_split")
    assert split["is_hidden"] and [g["name"] for g in split["groups"]] == ["Part 1", "Part 2"]
    parts = [
        b
        for b in batches
        for t in b["audience"]["any"]
        if t["cohort"] == two and t["combinations"] == ["BF3F5"]
    ]
    assert len(parts) == 2
    assert sum(b["headcount"] for b in parts) >= 40  # parts hold 20 each, with their groupmates


def test_sync_twice_changes_nothing(admin: TestClient) -> None:
    s = two_classes(admin)
    db = admin.app.state.db  # type: ignore[attr-defined]

    def snapshot() -> list[tuple[Any, ...]]:
        with db.session() as ses:
            rows = [
                (b.id, b.rev, b.updated_at, b.name)
                for b in ses.scalars(select(Batch).order_by(Batch.id))
            ]
            rows += [
                (g.id, g.rev, g.updated_at) for g in ses.scalars(select(Group).order_by(Group.id))
            ]
            rows += [
                (x.id, x.rev, x.updated_at)
                for x in ses.scalars(select(GroupSet).order_by(GroupSet.id))
            ]
            return rows

    before = snapshot()
    r = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["created"], out["changed"], out["removed"], out["splits_changed"]) == (0, 0, 0, 0)
    assert snapshot() == before
    # a rebuild from scratch on unchanged data also keeps the batch ids
    ids = [b["id"] for b in tutorial_batches(admin, s["offering"]["id"])]
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    assert [b["id"] for b in tutorial_batches(admin, s["offering"]["id"])] == ids


def test_removing_a_code_keeps_the_other_groups(admin: TestClient) -> None:
    s = two_classes(admin)
    ids = {b["id"] for b in tutorial_batches(admin, s["offering"]["id"])}
    two = s["cohorts"]["two"]
    rows = [
        {"code": k, "strength": v}
        for k, v in {"AF3F4H3": 14, "AF3F5": 12, "BF3F4H3": 9, "BF3F5": 40}.items()
    ]
    assert admin.put(f"/api/cohorts/{two}/combinations", json={"rows": rows}).status_code == 200
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    after = tutorial_batches(admin, s["offering"]["id"])
    assert {b["id"] for b in after} <= ids
    flat = {c for b in after for t in b["audience"]["any"] for c in t["combinations"]}
    assert flat  # the rest are still grouped
    assert not any(
        "S3F3" in t["combinations"]
        for b in after
        for t in b["audience"]["any"]
        if t["cohort"] == two
    )


def test_a_manual_group_keeps_its_codes_out_of_automatic_packing(admin: TestClient) -> None:
    s = two_classes(admin)
    off = admin.get(f"/api/offerings/{s['offering']['id']}").json()
    comps = []
    for cm in off["components"]:
        batches = [
            {**b, "teacher_ids": b["teacher_ids"]}
            for b in cm["batches"]
            if cm["kind"] != "tutorial"
        ]
        if cm["kind"] == "tutorial":
            batches = [
                {
                    "name": "Special",
                    "periods_per_week": 1,
                    "audience": {
                        "any": [{"cohort": s["cohorts"]["two"], "combinations": ["AF3F5"]}]
                    },
                    "teacher_ids": [],
                    "is_auto": False,
                }
            ]
        comps.append({**cm, "batches": batches})
    r = admin.put(
        f"/api/offerings/{off['id']}", json={**s["body"], "rev": off["rev"], "components": comps}
    )
    assert r.status_code == 200, r.text
    after = tutorial_batches(admin, off["id"])
    autos = [b for b in after if b["is_auto"]]
    assert [b["name"] for b in after if not b["is_auto"]] == ["Special"]
    assert not any(
        "AF3F5" in t["combinations"]
        for b in autos
        for t in b["audience"]["any"]
        if t["cohort"] == s["cohorts"]["two"]
    )


def test_archived_term_cannot_sync(admin: TestClient) -> None:
    s = two_classes(admin)
    term = admin.get(f"/api/terms/{s['term']}").json()
    r = admin.patch(f"/api/terms/{s['term']}", json={"rev": term["rev"], "status": "archived"})
    assert r.status_code == 200, r.text
    bad = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    assert bad.status_code == 409 and bad.json()["code"] == "read_only"


def add_halls(c: TestClient, caps: tuple[int, ...] = (200, 120, 60, 60)) -> list[int]:
    return [
        c.post("/api/halls", json={"name": f"Demo Hall {i + 1}", "capacity": cap}).json()["id"]
        for i, cap in enumerate(caps)
    ]


def test_hand_picked_teacher_survives_and_lecture_teacher_is_avoided(admin: TestClient) -> None:
    s = two_classes(admin)
    t0, t1, t2, t3 = s["teachers"]
    batches = tutorial_batches(admin, s["offering"]["id"])
    chosen = [b["teacher_ids"] for b in batches]
    assert all(len(x) == 1 and t0 not in x for x in chosen)  # never the lecture teacher
    assert {x[0] for x in chosen} <= {t1, t2, t3}
    # load is spread: nobody is far ahead of the others
    counts = [sum(1 for x in chosen if x[0] == t) for t in (t1, t2, t3)]
    assert max(counts) - min(counts) <= 1
    # hand-pick t3 on the first group; a rebuild keeps it while still on the list
    off = admin.get(f"/api/offerings/{s['offering']['id']}").json()
    comps = []
    for cm in off["components"]:
        bs = cm["batches"]
        if cm["kind"] == "tutorial":
            bs = [{**bs[0], "teacher_ids": [t3]}, *bs[1:]]
        comps.append({**cm, "batches": bs})
    r = admin.put(
        f"/api/offerings/{off['id']}", json={**s["body"], "rev": off["rev"], "components": comps}
    )
    assert r.status_code == 200, r.text
    first_id = tutorial_batches(admin, off["id"])[0]["id"]
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True})
    after = {b["id"]: b for b in tutorial_batches(admin, off["id"])}
    assert after[first_id]["teacher_ids"] == [t3]


def test_an_empty_teacher_list_leaves_groups_tba(admin: TestClient) -> None:
    s = two_classes(admin, tutorial={})
    assert all(b["teacher_ids"] == [] for b in tutorial_batches(admin, s["offering"]["id"]))


def test_practical_groups_come_in_pairs_per_lecture_group_with_the_lecture_teacher(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    t0 = s["teachers"][0]
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]
    body = {
        "course_id": s["courses"]["F4"],
        "audience": {
            "any": [
                {"cohort": two, "electives": ["F4"]},
                {"cohort": one, "electives": ["F4"]},
            ]
        },
        "components": [
            {
                "kind": "lecture",
                "batches": [
                    {
                        "name": "Section A",
                        "periods_per_week": 3,
                        "teacher_ids": [t0],
                        "audience": {
                            "any": [
                                {"cohort": two, "electives": ["F4"], "sections": ["A"]},
                                {"cohort": one, "electives": ["F4"], "sections": ["A"]},
                            ]
                        },
                    },
                    {
                        "name": "Group 2",
                        "periods_per_week": 3,
                        "teacher_ids": [s["teachers"][1]],
                        "audience": {
                            "any": [
                                {"cohort": two, "electives": ["F4"], "sections": ["B", "S3"]},
                                {"cohort": one, "electives": ["F4"], "sections": ["B", "S3"]},
                            ]
                        },
                    },
                ],
            },
            {
                "kind": "practical",
                "chain_batches": True,
                "auto_group": {
                    "mode": "parts",
                    "parts": 2,
                    "scope": "lecture_batch",
                    "mix_cohorts": True,
                    "cabin": False,
                    "teacher_source": "lecture",
                    "periods": 1,
                },
                "batches": [],
            },
        ],
    }
    r = admin.post(f"/api/terms/{s['term']}/offerings", json=body)
    assert r.status_code == 201, r.text
    off = r.json()
    prac = next(cm for cm in off["components"] if cm["kind"] == "practical")["batches"]
    assert [b["chain_group"] for b in prac] == ["Section A", "Section A", "Group 2", "Group 2"]
    # a group whose students all sit in ONE section carries that section in its name (the head
    # "Group 2" is the lecture group's own label; its students are all in section B)
    assert [b["name"] for b in prac] == [
        "Section A G1",
        "Section A G2",
        "Group 2 Section B G1",
        "Group 2 Section B G2",
    ]
    assert all(b["is_auto"] and b["periods_per_week"] == 1 for b in prac)
    assert [b["teacher_ids"] for b in prac] == [[t0], [t0], [s["teachers"][1]], [s["teachers"][1]]]
    # a lecture group holds both classes, so its practical groups together cover both
    # (they may share a group: only tutorials are kept apart)
    assert {t["cohort"] for b in prac[:2] for t in b["audience"]["any"]} == {one, two}
    # same data again: nothing changes, ids stay
    ids = [b["id"] for b in prac]
    admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False})
    off2 = admin.get(f"/api/offerings/{off['id']}").json()
    prac2 = next(cm for cm in off2["components"] if cm["kind"] == "practical")["batches"]
    assert [b["id"] for b in prac2] == ids


def test_split_lecture_keeps_the_same_sections_of_both_classes_together(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    add_halls(admin, (200, 100))
    one, two = s["cohorts"]["one"], s["cohorts"]["two"]
    body = {
        "course_id": s["courses"]["H3"],
        "audience": {"any": [{"cohort": two}, {"cohort": one}]},
        "components": [
            {"kind": "lecture", "batches": [{"name": "Whole class", "periods_per_week": 3}]}
        ],
    }
    off = admin.post(f"/api/terms/{s['term']}/offerings", json=body).json()
    comp = off["components"][0]["id"]
    r = admin.post(f"/api/offerings/{off['id']}/components/{comp}/split-lecture", json={"parts": 2})
    assert r.status_code == 200, r.text
    batches = r.json()["components"][0]["batches"]
    assert len(batches) == 2
    letters = []
    for b in batches:
        per_class = {t["cohort"]: sorted(t["sections"]) for t in b["audience"]["any"]}
        assert set(per_class) == {one, two}
        assert per_class[one] == per_class[two]  # R6: the same letters in both classes
        letters.append(per_class[two])
    assert sorted(x for ls in letters for x in ls) == ["A", "B", "S3"]
    assert {b["name"] for b in batches} <= {"Section A", "Section B", "Group 1", "Group 2"}
    again = admin.post(
        f"/api/offerings/{off['id']}/components/{comp}/split-lecture", json={"parts": 2}
    )
    assert again.status_code == 400  # no longer a single group


def clashes_of(c: TestClient, version: int) -> list[str]:
    out = c.get(f"/api/versions/{version}/issues").json()
    return [i["key"] for i in out["issues"] if i["severity"] == "clash" and i["type"] != "unplaced"]


def test_split_unplaced_places_tutorials_around_the_lectures_without_a_clash(
    admin: TestClient,
) -> None:
    s = two_classes(admin)
    add_halls(admin, (200, 120, 60))
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft"}).json()["id"]
    r = admin.post(f"/api/versions/{vid}/tutorial-groups/split-unplaced")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["placed"] >= 1 and out["still_unplaced"] == 0 and out["stuck_codes"] == []
    assert clashes_of(admin, vid) == []
    placements = admin.get(f"/api/versions/{vid}/placements").json()
    sessions = admin.get(f"/api/terms/{s['term']}/sessions").json()
    tut_ids = {
        x["id"]
        for x in sessions
        if x["batch_id"] in {b["id"] for b in tutorial_batches(admin, s["offering"]["id"])}
    }
    assert tut_ids <= {p["session_id"] for p in placements}


def test_split_unplaced_refuses_a_published_timetable(admin: TestClient) -> None:
    s = two_classes(admin)
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Draft"}).json()["id"]
    assert admin.post(f"/api/versions/{vid}/publish").status_code == 200
    r = admin.post(f"/api/versions/{vid}/tutorial-groups/split-unplaced")
    assert r.status_code == 409


def test_generate_regroups_first_and_reports_it(admin: TestClient) -> None:
    from tests.test_solver import wait

    s = two_classes(admin)
    add_halls(admin, (200, 120, 60, 60))
    vid = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "A"}).json()["id"]
    r = admin.post("/api/solver/jobs", json={"version_id": vid, "budget_seconds": 5})
    assert r.status_code == 201, r.text
    job = wait(admin, r.json()["id"])
    assert job["status"] == "done", job
    assert "tutorial_groups" in job["summary"]
    assert job["summary"]["tutorial_groups"]["groups"] >= 3
    assert job["summary"]["clashes"] == 0 and job["summary"]["unplaced"] == 0
    # improve must not change groups: no report
    r2 = admin.post(
        "/api/solver/jobs",
        json={
            "version_id": job["version_id"],
            "mode": "improve",
            "budget_seconds": 5,
            "target": "new",
        },
    )
    assert r2.status_code == 201, r2.text
    job2 = wait(admin, r2.json()["id"])
    assert "tutorial_groups" not in job2["summary"]


def test_missing_numbers_are_reported_and_totals_only_classes_wait(admin: TestClient) -> None:
    s = mcom_class(admin)  # a class with sections and options but no codes yet
    cid = s["cohort"]["id"]
    body = {
        "course_id": s["courses"]["F3"],
        "audience": {"any": [{"cohort": cid}]},
        "components": [
            {"kind": "lecture", "batches": [{"name": "Whole class", "periods_per_week": 3}]},
            {"kind": "tutorial", "auto_group": {}, "batches": []},
        ],
    }
    r = admin.post(f"/api/terms/{s['term']}/offerings", json=body)
    assert r.status_code == 201, r.text
    out = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False}).json()
    assert out["problems"] and "student numbers" in out["problems"][0] and out["groups"] == 0
    # with subject totals instead of codes the class waits (no error); lectures still count
    detail = admin.get(f"/api/cohorts/{cid}").json()
    options = [
        {
            "id": o["id"],
            "key": o["key"],
            "course_id": o["course_id"],
            "enrolled": 30 if o["key"] == "F3" else None,
        }
        for o in detail["options"]
    ]
    admin.put(f"/api/cohorts/{cid}/elective-options", json={"options": options})
    out = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": False}).json()
    assert (
        out["problems"] == [] and out["waiting"] == [detail["display_name"]] and out["groups"] == 0
    )
    groups = admin.get(f"/api/terms/{s['term']}/tutorial-groups").json()["components"]
    assert groups[0]["waiting"] == [detail["display_name"]] and groups[0]["groups"] == []


def test_a_code_without_a_number_blocks_only_its_component(admin: TestClient) -> None:
    s = two_classes(admin)
    two = s["cohorts"]["two"]
    detail = admin.get(f"/api/cohorts/{two}").json()
    combos = next(g for g in detail["group_sets"] if g["kind"] == "combinations")
    groups = [
        {
            "id": g["id"],
            "name": g["name"],
            "section_id": g["section_id"],
            "strength": None if g["name"] == "AF3F5" else g["strength"],
            "electives": g["electives"],
        }
        for g in combos["groups"]
    ]
    r = admin.put(f"/api/group-sets/{combos['id']}/groups", json={"groups": groups})
    assert r.status_code == 200, r.text
    before = {b["id"] for b in tutorial_batches(admin, s["offering"]["id"])}
    out = admin.post(f"/api/terms/{s['term']}/tutorial-groups/sync", json={"rebuild": True}).json()
    assert any("AF3F5" in p and "number of students" in p for p in out["problems"])
    assert {b["id"] for b in tutorial_batches(admin, s["offering"]["id"])} == before  # untouched


def test_readiness_flags_a_seeded_mistake_and_keeps_quiet_otherwise(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    detail = admin.get(f"/api/cohorts/{cid}").json()
    options = [
        {
            "id": o["id"],
            "key": o["key"],
            "course_id": o["course_id"],
            "enrolled": 40 if o["key"] == "F3" else None,
        }
        for o in detail["options"]
    ]
    admin.put(f"/api/cohorts/{cid}/elective-options", json={"options": options})
    keys = {c["key"] for c in admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]}
    assert f"planning:{cid}" in keys  # totals but no codes yet
    rows = [
        {"code": "AF3F4H3", "strength": 20},
        {"code": "BF3F5", "strength": 20},
        {"code": "S3F3", "strength": 4},
    ]
    assert admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": rows}).status_code == 200
    got = admin.get(f"/api/terms/{s['term']}/precheck").json()["checks"]
    keys = {c["key"] for c in got}
    assert f"planning:{cid}" not in keys
    assert f"enrolled-mismatch:{cid}:F3" in keys  # 40 enrolled, the list says 44
    assert not [c for c in got if c["severity"] == "error"]


# ---------------------------------------------------------------- clone, merge, lenses
def test_clone_keeps_the_mcom_structure_and_a_cloned_split_still_works(admin: TestClient) -> None:
    s = two_classes(admin)
    two, one = s["cohorts"]["two"], s["cohorts"]["one"]
    detail = admin.get(f"/api/cohorts/{two}").json()
    rules = {"credits": 22, "tracks": {"T1": {"electives": 3, "extra_credits": 0}}}
    admin.patch(
        f"/api/cohorts/{two}",
        json={"rev": detail["rev"], "track_rules": rules, "tutorial_cabin_allowed": False},
    )
    d1 = admin.get(f"/api/cohorts/{one}").json()
    admin.patch(f"/api/cohorts/{one}", json={"rev": d1["rev"], "lectures_with": two})
    r = admin.post(
        f"/api/terms/{s['term']}/clone",
        json={
            "term": {
                **TERM,
                "name": "Next",
                "parity": "even",
                "start_month": 1,
                "start_year": 2027,
                "end_month": 6,
                "end_year": 2027,
            },
            "include": {"timetable": False},
        },
    )
    assert r.status_code == 201, r.text
    new_term = r.json()["term"]["id"]
    cohorts = {c["display_name"]: c for c in admin.get(f"/api/terms/{new_term}/cohorts").json()}
    new_two, new_one = cohorts["DM2 Sem III"], cohorts["DM1 Sem I"]
    assert new_two["track_rules"] == rules and new_two["tutorial_cabin_allowed"] is False
    assert new_one["lectures_with"] == new_two["id"]
    detail = admin.get(f"/api/cohorts/{new_two['id']}").json()
    split = next(g for g in detail["group_sets"] if g["kind"] == "local_split")
    assert (
        split["applies_to"]["any"][0]["cohort"] == new_two["id"]
    )  # the old bug: it kept the old id
    offs = admin.get(f"/api/terms/{new_term}/offerings").json()
    tut = next(c for c in offs[0]["components"] if c["kind"] == "tutorial")
    assert tut["auto_group"] is not None and all(b["is_auto"] for b in tut["batches"])
    # the cloned groups can be rebuilt without error and still cover the cut code
    out = admin.post(f"/api/terms/{new_term}/tutorial-groups/sync", json={"rebuild": True})
    assert out.status_code == 200, out.text
    assert out.json()["problems"] == []


def test_merging_teachers_rewrites_tutorial_lists(admin: TestClient) -> None:
    s = two_classes(admin, tutorial={"teacher_pool": {"all": []}})
    t1, t2 = s["teachers"][1], s["teachers"][2]
    off = admin.get(f"/api/offerings/{s['offering']['id']}").json()
    comps = []
    for cm in off["components"]:
        if cm["kind"] == "tutorial":
            cm = {**cm, "auto_group": {**cm["auto_group"], "teacher_pool": {"all": [t2]}}}
        comps.append(cm)
    r = admin.put(
        f"/api/offerings/{off['id']}", json={**s["body"], "rev": off["rev"], "components": comps}
    )
    assert r.status_code == 200, r.text
    m = admin.post("/api/teachers/merge", json={"keep_id": t1, "merge_ids": [t2]})
    assert m.status_code == 200, m.text
    after = admin.get(f"/api/offerings/{off['id']}").json()
    pool = next(c for c in after["components"] if c["kind"] == "tutorial")["auto_group"][
        "teacher_pool"
    ]
    assert pool == {"all": [t1]}


def test_track_lenses_appear_when_codes_have_tracks(admin: TestClient) -> None:
    s = mcom_class(admin)
    cid = s["cohort"]["id"]
    rows = [{"code": "AF3F4H3", "strength": 20}, {"code": "AF3F5", "strength": 10}]
    assert admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": rows}).status_code == 200
    lenses = admin.get(f"/api/cohorts/{cid}/lenses").json()
    tracks = [x for x in lenses if x["kind"] == "track"]
    assert [x["label"] for x in tracks] == ["Track 1", "Track 2"]


# ---------------------------------------------------------------- the whole term
import time  # noqa: E402
from collections import Counter, defaultdict  # noqa: E402

from saarini.db.models import Course, Placement  # noqa: E402
from saarini.services.model_cache import get_compiled  # noqa: E402
from tests.test_solver import wait  # noqa: E402


def mcom_term(c: TestClient) -> int:
    term = c.post("/api/terms", json=TERM).json()["id"]
    r = c.post("/api/demo/load", json={"term_id": term, "scale": "mcom"})
    assert r.status_code == 200, r.text
    return term


def generate(c: TestClient, version: int, **kw: Any) -> dict[str, Any]:
    r = c.post("/api/solver/jobs", json={"version_id": version, "budget_seconds": 40, **kw})
    assert r.status_code == 201, r.text
    job = wait(c, r.json()["id"], timeout=240)
    assert job["status"] == "done", job
    return job


def world(c: TestClient, term: int, version: int) -> tuple[Any, Any, dict[int, tuple[int, int]]]:
    """(model, unit index, session id -> (day, start)) read straight from the database."""
    with c.app.state.db.session() as ses:  # type: ignore[attr-defined]
        model, index = get_compiled(ses, term)
        placed = {
            p.session_id: (p.day, p.start_period)
            for p in ses.scalars(select(Placement).where(Placement.version_id == version))
        }
        return model, index, placed


def no_overlap_per_unit(model: Any, placed: dict[int, tuple[int, int]]) -> None:
    """The office's top rule, checked without the validator: no student unit is ever in two
    places at once, in any class, section or code."""
    busy: dict[tuple[int, int, int], int] = {}
    for sid, (day, start) in placed.items():
        s = model.sessions[sid]
        for unit in model.session_units(s):
            for k in range(s.duration):
                key = (unit, day, start + k)
                assert key not in busy, (sid, busy[key], unit, day, start + k)
                busy[key] = sid


def test_full_term(admin: TestClient) -> None:
    term = mcom_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Full"}).json()["id"]
    job = generate(admin, vid)
    ver = job["version_id"]
    summary = job["summary"]
    assert summary["unplaced"] == 0 and summary["clashes"] == 0
    # 1. the validator sees no clash of any kind
    assert clashes_of(admin, ver) == []
    model, index, placed = world(admin, term, ver)
    assert len(placed) == len(model.sessions)
    # 2. independent R1: no unit in two places at once
    no_overlap_per_unit(model, placed)
    names = {c["id"]: c["display_name"] for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    by_name = {v: k for k, v in names.items()}
    x2, x1, y1 = by_name["DMCOM2 Sem III"], by_name["DMCOM1 Sem I"], by_name["DMCOM2 Sem I"]
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        courses = {c.id: c for c in ses.scalars(select(Course))}
    # what each unit attends, by course
    attends: dict[int, dict[int, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for s in model.sessions.values():
        for unit in model.session_units(s):
            attends[unit][s.course_id].append(s)
    track_of: dict[int, str | None] = {}
    code_of: dict[int, str] = {}
    for u in index.units:
        cdef = index.cohorts[u.cohort_id]
        cset = next((g for g in cdef.group_sets if g.kind == "combinations"), None)
        gid = u.group_in(cset.id) if cset else None
        track_of[u.index] = index.groups[gid].track if gid else None
        code_of[u.index] = index.groups[gid].name if gid else ""
    week = {"T1": 22, "T2": 16, "T3": 12}
    for u in index.units:
        if u.size <= 0 or u.cohort_id not in (x2, x1, y1):
            continue  # (the MBA-like classes only have lectures)
        mine = attends[u.index]
        # 3. every course of a code has its lecture, and a tutorial or practical exactly once
        for cid, sessions in mine.items():
            course = courses[cid]
            for kind, default in (
                ("lecture", course.default_lecture_periods or 0),
                ("tutorial", course.default_tutorial_periods or 0),
                ("practical", course.default_practical_periods or 0),
            ):
                got = [x for x in sessions if x.kind == kind]
                assert sum(x.duration for x in got) == default, (
                    code_of[u.index],
                    course.code,
                    kind,
                )
                if kind != "lecture" and default:
                    assert len(got) == 1, (code_of[u.index], course.code, kind)
        # 8. weekly periods per code match the track tables
        total = sum(x.duration for ss in mine.values() for x in ss)
        if u.cohort_id == y1:
            assert total == 22, (code_of[u.index], total)
        else:
            assert total == week[track_of[u.index] or ""], (code_of[u.index], total)
        section = index.sections[u.section_id].name
        codes = {courses[cid].code for cid in mine}
        if u.cohort_id != y1:
            # 4. Track 1 has the skill course; Tracks 2 and 3 do not; Track 3 has the research
            #    courses and no ordinary core course
            assert ("DS 3" in codes) == (track_of[u.index] == "T1")
            assert ("DR 3.1" in codes) == (track_of[u.index] == "T3")
            assert bool(codes & {"DC 3.1", "DC 3.2"}) == (track_of[u.index] != "T3")
            # 9. research students (section S3) are in no section lecture
            if section == "S3":
                assert not codes & {"DC 3.1", "DC 3.2", "DS 3"}
    # 5. an X-year lecture has both classes; a tutorial group may too (the 1-year numbers
    #    arrive late), so the two X-year classes share some tutorial groups
    mixed = 0
    for s in model.sessions.values():
        code = courses[s.course_id].code
        if s.kind == "lecture" and code.startswith(("DC 3", "DE 3")):
            assert {x2, x1} <= set(s.cohort_ids), code
        if s.kind == "tutorial":
            mixed += {x2, x1} <= set(s.cohort_ids)
        # 6. tutorials hold at most 30 students; a cabin session at most 15
        if s.kind == "tutorial":
            assert s.headcount <= 30
        if s.hall_optional and s.id in placed:
            with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
                row = ses.scalar(
                    select(Placement).where(
                        Placement.version_id == ver, Placement.session_id == s.id
                    )
                )
                if row is not None and row.hall_id is None:
                    assert s.headcount <= 15
    assert mixed, "the two X-year classes should share some tutorial groups"
    # 7. tutorials of the 1-year class alone sit in the annexe when it is free (shared groups
    #    may use any hall)
    halls = {h["id"]: h["name"] for h in admin.get("/api/halls").json()}
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        rows = list(ses.scalars(select(Placement).where(Placement.version_id == ver)))
    y = [
        halls[p.hall_id]
        for p in rows
        if p.hall_id
        and model.sessions[p.session_id].kind == "tutorial"
        and model.sessions[p.session_id].cohort_ids == (x1,)
    ]
    assert not y or sum(1 for n in y if n.startswith("Annexe")) >= len(y) / 2
    assert Counter(model.sessions[p.session_id].kind for p in rows)["tutorial"] > 40


def test_lectures_first(admin: TestClient) -> None:
    term = mcom_term(admin)
    cohorts = {c["display_name"]: c["id"] for c in admin.get(f"/api/terms/{term}/cohorts").json()}
    saved: dict[int, list[dict[str, Any]]] = {}
    for cid in cohorts.values():
        detail = admin.get(f"/api/cohorts/{cid}").json()
        sets = [g for g in detail["group_sets"] if g["kind"] == "combinations"]
        if not sets:
            continue  # an MBA-like class
        combos = sets[0]["groups"]
        sec = {s["id"]: s["name"] for s in detail["sections"]}
        saved[cid] = [
            {
                "section": sec[g["section_id"]],
                "code": g["name"],
                "strength": g["strength"],
                "track": g["track"],
            }
            for g in combos
        ]
        # Path B: only the subject totals are known, no student codes yet
        options = [
            {
                "id": o["id"],
                "key": o["key"],
                "course_id": o["course_id"],
                "enrolled": sum(g["strength"] for g in combos if o["key"] in g["electives"]),
            }
            for o in detail["options"]
        ]
        assert (
            admin.put(f"/api/cohorts/{cid}/elective-options", json={"options": options}).status_code
            == 200
        )
        assert admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": []}).status_code == 200
    admin.post(f"/api/terms/{term}/tutorial-groups/sync", json={"rebuild": False})
    checks = admin.get(f"/api/terms/{term}/precheck").json()["checks"]
    keys = {c["key"] for c in checks}
    assert {f"planning:{cid}" for cid in saved} <= keys
    assert not [c for c in checks if c["severity"] == "error"], checks
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Lectures"}).json()["id"]
    job = generate(admin, vid)
    ver = job["version_id"]
    assert job["summary"]["unplaced"] == 0 and job["summary"]["clashes"] == 0
    model, _index, before = world(admin, term, ver)
    assert not any(s.kind in ("tutorial",) for s in model.sessions.values())
    # elective lectures sit pairwise apart, so any combination the students end up with is safe
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        code = {c.id: c.code for c in ses.scalars(select(Course))}
    elective = [s for s in model.sessions.values() if (code[s.course_id] or "").startswith("DE 3")]
    cells: dict[tuple[int, int, int], int] = {}
    for s in elective:
        day, start = before[s.id]
        for k in range(s.duration):
            assert (day, start + k, 0) not in cells
            cells[(day, start + k, 0)] = s.id
    no_overlap_per_unit(model, before)
    # the final lists arrive: place tutorials and practicals around the fixed lectures
    for cid, rows in saved.items():
        r = admin.put(f"/api/cohorts/{cid}/combinations", json={"rows": rows})
        assert r.status_code == 200, r.text
    job2 = generate(admin, ver, mode="place_selected", session_ids=[], target="new", regroup=True)
    ver2 = job2["version_id"]
    model2, _index2, after = world(admin, term, ver2)
    tutorials = [s for s in model2.sessions.values() if s.kind == "tutorial"]
    assert tutorials
    for sid, slot in before.items():
        assert after.get(sid) == slot, sid  # lectures did not move
    no_overlap_per_unit(model2, after)
    missing = [s.id for s in model2.sessions.values() if s.id not in after]
    if missing:
        t0 = time.time()
        out = admin.post(f"/api/versions/{ver2}/tutorial-groups/split-unplaced").json()
        assert out["still_unplaced"] == 0 or out["stuck_codes"], out
        assert time.time() - t0 < 120
        model3, _i3, final = world(admin, term, ver2)
        no_overlap_per_unit(model3, final)
