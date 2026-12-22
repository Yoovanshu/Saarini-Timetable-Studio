"""The half-year is the one master choice for a term: it decides the parity."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from saarini.domain.terms import following_term, parity_for_start, suggest_term

JUL = {
    "name": "July-December 2026",
    "start_month": 7,
    "start_year": 2026,
    "end_month": 12,
    "end_year": 2026,
}
JAN = {
    "name": "January-June 2027",
    "start_month": 1,
    "start_year": 2027,
    "end_month": 6,
    "end_year": 2027,
}
WHY = "A term that starts in July is an odd term (Semesters I and III); one that starts in January is an even term (II and IV)."


def test_parity_follows_the_start_month() -> None:
    assert [parity_for_start(m) for m in (1, 6, 7, 12)] == ["even", "even", "odd", "odd"]


def test_suggest_and_following_term_use_the_two_half_years() -> None:
    s = suggest_term(date(2026, 9, 1))
    assert (s.name, s.parity, s.start_month, s.end_month) == ("July-December 2026", "odd", 7, 12)
    nxt = following_term(s)
    assert (nxt.name, nxt.parity, nxt.start_year) == ("January-June 2027", "even", 2027)
    assert (nxt.start_month, nxt.end_month, nxt.end_year) == (1, 6, 2027)
    back = following_term(nxt)
    assert (back.name, back.parity, back.start_month, back.end_month) == (
        "July-December 2027",
        "odd",
        7,
        12,
    )
    assert suggest_term(date(2026, 12, 15)).name == "January-June 2027"
    assert suggest_term(date(2027, 3, 1)).end_month == 6


def test_parity_is_worked_out_when_left_out(admin: TestClient) -> None:
    assert admin.post("/api/terms", json=JUL).json()["parity"] == "odd"
    assert admin.post("/api/terms", json=JAN).json()["parity"] == "even"


def test_a_matching_parity_is_accepted(admin: TestClient) -> None:
    assert admin.post("/api/terms", json={**JUL, "parity": "odd"}).status_code == 201
    assert admin.post("/api/terms", json={**JAN, "parity": "even"}).status_code == 201


def test_a_parity_that_disagrees_with_the_start_month_is_refused(admin: TestClient) -> None:
    for body in ({**JUL, "parity": "even"}, {**JAN, "parity": "odd"}):
        r = admin.post("/api/terms", json=body)
        assert r.status_code == 400
        assert r.json()["message"] == WHY
    assert admin.get("/api/terms").json() == []


def test_update_rederives_parity_when_only_the_start_month_changes(admin: TestClient) -> None:
    t = admin.post("/api/terms", json=JUL).json()
    r = admin.patch(
        f"/api/terms/{t['id']}",
        json={
            "rev": t["rev"],
            "start_month": 1,
            "start_year": 2027,
            "end_month": 6,
            "end_year": 2027,
        },
    )
    assert r.status_code == 200
    assert r.json()["parity"] == "even"
    r2 = admin.patch(f"/api/terms/{t['id']}", json={"rev": r.json()["rev"], "start_month": 8})
    assert r2.json()["parity"] == "odd"


def test_update_refuses_a_disagreeing_parity(admin: TestClient) -> None:
    t = admin.post("/api/terms", json=JUL).json()
    both = admin.patch(
        f"/api/terms/{t['id']}", json={"rev": t["rev"], "start_month": 7, "parity": "even"}
    )
    assert both.status_code == 400 and both.json()["message"] == WHY
    only = admin.patch(f"/api/terms/{t['id']}", json={"rev": t["rev"], "parity": "even"})
    assert only.status_code == 400
    same = admin.patch(
        f"/api/terms/{t['id']}", json={"rev": t["rev"], "parity": "odd", "name": "Renamed"}
    )
    assert same.status_code == 200 and same.json()["name"] == "Renamed"


def test_other_updates_leave_parity_alone(admin: TestClient) -> None:
    t = admin.post("/api/terms", json=JUL).json()
    r = admin.patch(f"/api/terms/{t['id']}", json={"rev": t["rev"], "status": "active"})
    assert r.status_code == 200 and r.json()["parity"] == "odd"


def test_clone_derives_and_checks_parity_too(admin: TestClient) -> None:
    src = admin.post("/api/terms", json=JUL).json()
    bad = admin.post(f"/api/terms/{src['id']}/clone", json={"term": {**JAN, "parity": "odd"}})
    assert bad.status_code == 400 and bad.json()["message"] == WHY
    ok = admin.post(f"/api/terms/{src['id']}/clone", json={"term": JAN})
    assert ok.status_code == 201 and ok.json()["term"]["parity"] == "even"
