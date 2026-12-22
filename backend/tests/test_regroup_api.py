"""The "Fit tutorial groups to this timetable" endpoint on whole demo terms: it changes who sits in
which automatic tutorial group and nothing else, keeps every rule, refuses where it must, and does
nothing for a term without automatic groups (MBA is untouched)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import Placement
from tests.test_mcom_term import clashes_of, generate, mcom_term, two_classes, world
from tests.test_versions import demo_term


def coverage(model: Any) -> dict[tuple[int, int], set[int]]:
    """(unit, tutorial component) -> the groups that unit sits in: always exactly one."""
    out: dict[tuple[int, int], set[int]] = defaultdict(set)
    for s in model.sessions.values():
        if s.kind == "tutorial" and s.auto_group:
            for unit in model.session_units(s):
                out[(unit, s.component_id)].add(s.batch_id)
    return out


def test_regroup_fits_groups_to_the_timetable_and_changes_nothing_else(admin: TestClient) -> None:
    term = mcom_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Full"}).json()["id"]
    ver = generate(admin, vid)["version_id"]
    model0, _index0, placed0 = world(admin, term, ver)
    seats0 = coverage(model0)
    assert all(len(v) == 1 for v in seats0.values())

    r = admin.post(f"/api/versions/{ver}/tutorial-groups/regroup")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["groups_changed"] > 0 and out["students_moved"] > 0
    assert out["cost_after"] < out["cost_before"]
    assert out["other_drafts"] == (1 if ver != vid else 0)  # the draft Generate started from

    model1, _index1, placed1 = world(admin, term, ver)
    # no class, teacher or hall moved: the same sessions sit at the same times
    assert placed1 == placed0
    with admin.app.state.db.session() as ses:  # type: ignore[attr-defined]
        halls = {
            p.session_id: p.hall_id
            for p in ses.scalars(select(Placement).where(Placement.version_id == ver))
        }
    assert len(halls) == len(placed1)
    # every student still has every tutorial exactly once; groups stay within their size limit
    seats1 = coverage(model1)
    assert seats1.keys() == seats0.keys() and all(len(v) == 1 for v in seats1.values())
    for s in model1.sessions.values():
        if s.kind == "tutorial" and s.auto_group and s.max_group_size:
            assert s.headcount <= s.max_group_size + 1, (s.id, s.headcount)
    assert clashes_of(admin, ver) == []
    # lectures and teachers are exactly as they were
    for sid, s0 in model0.sessions.items():
        s1 = model1.sessions[sid]
        assert s1.teacher_ids == s0.teacher_ids
        if s0.kind != "tutorial":
            assert s1.mask == s0.mask

    # fitted once is fitted: a second run finds nothing more to change
    again = admin.post(f"/api/versions/{ver}/tutorial-groups/regroup").json()
    assert again["groups_changed"] == 0


def test_regroup_does_nothing_for_a_term_without_automatic_groups(admin: TestClient) -> None:
    term = demo_term(admin)  # plain MBA-style demo: no automatic tutorial groups
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "Draft"}).json()["id"]
    r = admin.post(f"/api/versions/{vid}/tutorial-groups/regroup")
    assert r.status_code == 200, r.text
    assert r.json()["groups_changed"] == 0 and r.json()["students_moved"] == 0


def test_regroup_refuses_a_published_timetable_and_a_term_with_one(admin: TestClient) -> None:
    s = two_classes(admin)
    first = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "One"}).json()["id"]
    second = admin.post(f"/api/terms/{s['term']}/versions", json={"name": "Two"}).json()["id"]
    assert admin.post(f"/api/versions/{first}/publish").status_code == 200
    # the published timetable itself
    assert admin.post(f"/api/versions/{first}/tutorial-groups/regroup").status_code == 409
    # a draft of a term that has a published timetable: groups are shared, so it must wait
    r = admin.post(f"/api/versions/{second}/tutorial-groups/regroup")
    assert r.status_code == 409
    assert "published" in r.text
