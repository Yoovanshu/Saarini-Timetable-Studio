"""Health check, unknown API paths and the built-in solver self-test (the packaged-app checks).

Depends on: the `client` and `admin` fixtures in conftest.py, solver.selftest.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from saarini.solver.selftest import run_selftest


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_unknown_api_path_is_404(client: TestClient) -> None:
    assert client.get("/api/does-not-exist").status_code == 404


def test_spa_fallback_page_without_build(client: TestClient) -> None:
    r = client.get("/some/client/route")
    assert r.status_code == 200
    assert "Saarini" in r.text


def test_selftest_in_process() -> None:
    result = run_selftest()
    assert result["ok"]
    assert len(result["placements"]) == 4


def test_selftest_endpoint_uses_child_process(admin: TestClient) -> None:
    r = admin.get("/api/debug/solver-selftest")
    assert r.status_code == 200
    assert r.json()["ok"] is True
