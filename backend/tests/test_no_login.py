"""Saarini has no sign-in: every request is the one built-in local administrator, and only pages
on this computer may use the API.

Walks the route table (like the old security checklist), so a new endpoint cannot sneak in a
sign-in again. Also covers the built-in local user, the Host and Origin guard, and the
127.0.0.1-only bind.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini import app_launcher, smoke
from saarini.config import AppConfig
from saarini.db.models import AuditEntry, User
from saarini.main import create_app

# routes that have no sign-in answer 401/403 for lack of credentials; none may.
NO_CREDENTIALS = {401, 403}
# writes that need a real request body, a file or an existing archive: reaching the handler is
# enough here (a 4xx about the body is fine), a missing sign-in would show as 401 or 403.


def routes(app) -> list[tuple[str, str, str]]:  # type: ignore[no-untyped-def]
    """Every (method, template path, concrete path) from the app's OpenAPI description."""
    out = []
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                out.append((method.upper(), path, re.sub(r"\{[^}]+\}", "1", path)))
    return sorted(out)


def test_no_route_asks_for_credentials(client: TestClient) -> None:
    checked = 0
    for method, template, concrete in routes(client.app):
        r = client.request(method, concrete, json={} if method != "GET" else None)
        assert r.status_code not in NO_CREDENTIALS, (
            f"{method} {template} answered {r.status_code} to a request with no credentials"
        )
        checked += 1
    assert checked > 120


def test_everyday_routes_work_with_no_credentials(client: TestClient) -> None:
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/settings").status_code == 200
    assert client.get("/api/halls").status_code == 200
    assert client.post("/api/buildings", json={"name": "Main"}).status_code == 201
    s = client.get("/api/settings").json()
    r = client.put("/api/settings", json={"rev": s["rev"], "app_name": "Dept"})
    assert r.status_code == 200
    assert client.get("/api/backups").status_code == 200
    assert client.get("/api/audit").status_code == 200
    assert client.get("/api/system/diagnostics").status_code == 200


def test_the_local_user_is_created_once_and_is_an_admin(client: TestClient) -> None:
    db = client.app.state.db  # type: ignore[union-attr]
    for _ in range(3):
        assert client.get("/api/halls").status_code == 200
    client.post("/api/buildings", json={"name": "Main"})
    with db.session() as s:
        users = list(s.scalars(select(User)))
        assert [u.username for u in users] == ["local"]
        local = users[0]
        assert local.role == "admin" and local.is_active and local.display_name == "Saarini"
        assert not local.password_hash.startswith("$argon2")  # nobody can sign in as it
        audited = s.scalars(select(AuditEntry).where(AuditEntry.entity == "building")).all()
        assert audited and all(a.username == "local" and a.user_id == local.id for a in audited)


def test_a_demoted_or_switched_off_local_user_is_restored(client: TestClient) -> None:
    client.get("/api/halls")
    db = client.app.state.db  # type: ignore[union-attr]
    with db.session() as s:
        local = s.scalar(select(User).where(User.username == "local"))
        assert local is not None
        local.role = "viewer"
        local.is_active = False
    assert client.post("/api/buildings", json={"name": "Again"}).status_code == 201
    with db.session() as s:
        local = s.scalar(select(User).where(User.username == "local"))
        assert local is not None and local.role == "admin" and local.is_active


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/auth/me"),
        ("POST", "/api/auth/change-password"),
        ("GET", "/api/users"),
        ("POST", "/api/users"),
        ("POST", "/api/setup/admin"),
    ],
)
def test_the_account_routes_are_gone(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code in (404, 405)


def test_setup_status_has_the_new_shape(client: TestClient) -> None:
    body = client.get("/api/setup/status").json()
    assert set(body) == {"setup_completed", "app_name"}
    assert body["setup_completed"] is False
    assert client.post("/api/setup/complete").status_code == 200
    assert client.get("/api/setup/status").json()["setup_completed"] is True


def test_a_page_on_another_host_name_is_refused(client: TestClient) -> None:
    """DNS rebinding: another site's name pointed at this computer must not reach the API."""
    for host in ("evil.example", "evil.example:8765", "192.168.1.20:8765", "0.0.0.0:8765"):
        r = client.get("/api/halls", headers={"Host": host})
        assert r.status_code == 403, host
        assert r.json()["code"] == "bad_host" and r.json()["message"]
    for host in ("127.0.0.1:8765", "localhost:5173", "localhost", "[::1]:8765"):
        assert client.get("/api/halls", headers={"Host": host}).status_code == 200, host


def test_a_change_from_another_website_is_refused(client: TestClient) -> None:
    r = client.post("/api/buildings", json={"name": "Main"}, headers={"Origin": "http://evil.test"})
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    assert client.get("/api/buildings").json() == []  # nothing was saved
    same = client.post(
        "/api/buildings", json={"name": "Main"}, headers={"Origin": "http://127.0.0.1:8765"}
    )
    assert same.status_code == 201
    dev = client.post(
        "/api/buildings",
        json={"name": "Dev"},
        headers={"Origin": "http://localhost:5173", "Host": "localhost:5173"},
    )
    assert dev.status_code == 201
    for method in ("PUT", "PATCH", "DELETE"):
        r = client.request(method, "/api/halls/1", headers={"Origin": "http://evil.test"})
        assert r.status_code == 403, method
    # reading is not a change, so an Origin header does not matter there
    assert client.get("/api/halls", headers={"Origin": "http://evil.test"}).status_code == 200


def test_the_guard_leaves_the_web_app_alone(tmp_path: Path) -> None:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<html>Saarini web</html>", encoding="utf-8")
    config = AppConfig(data_dir=tmp_path / "data", static_dir=web)
    app = create_app(config)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        r = c.get("/", headers={"Host": "anything.example"})
        assert r.status_code == 200 and "Saarini web" in r.text
    app.state.db.dispose()


def test_saarini_only_listens_on_this_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SAARINI_HOST", "0.0.0.0")  # an old setting must change nothing
    monkeypatch.setenv("SAARINI_DATA_DIR", str(tmp_path / "data"))
    assert AppConfig().host == "127.0.0.1"
    assert not hasattr(AppConfig(), "network_mode")

    import uvicorn

    seen: list[str] = []
    real_config = uvicorn.Config

    def spy(*args: object, **kwargs: object) -> uvicorn.Config:
        seen.append(str(kwargs.get("host")))
        return real_config(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(uvicorn, "Config", spy)
    monkeypatch.setattr(smoke, "run", lambda url: {"ok": True, "steps": []})
    port = app_launcher.pick_port("127.0.0.1", 18900)
    assert app_launcher.main(["--smoke-test", "--port", str(port)]) == 0
    assert seen == ["127.0.0.1"]
    with pytest.raises(SystemExit):
        app_launcher.main(["--host", "0.0.0.0"])
