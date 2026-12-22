"""The security checklist that still applies to an app with no sign-in.

Saarini has no accounts or passwords: it listens on this computer only and answers only pages
served from it (that guard is tested in test_no_login.py). What is checked here: the default bind,
the audit trail of exports, publishes and restores, no outbound network use, and a web app that
loads nothing from the internet."""

from __future__ import annotations

import re
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saarini.config import AppConfig
from tests.test_versions import demo_term


def test_default_bind_is_this_computer_only() -> None:
    assert AppConfig().host == "127.0.0.1"


def test_the_audit_log_records_exports_publishes_and_restores(admin: TestClient) -> None:
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    sid = admin.get(f"/api/terms/{term}/sessions").json()[0]["id"]
    admin.patch(
        f"/api/versions/{vid}/placements",
        json={"ops": [{"session_id": sid, "day": 0, "start_period": 1}]},
    )
    admin.post(
        "/api/exports/timetable", json={"version_id": vid, "views": ["list"], "format": "xlsx"}
    )
    admin.post(f"/api/versions/{vid}/publish")
    backup = admin.post("/api/backups").json()
    admin.post("/api/backups/restore", json={"name": backup["name"], "confirm": "RESTORE"})
    actions = {e["action"] for e in admin.get("/api/audit", params={"limit": 500}).json()}
    assert {"export", "publish", "backup"} <= actions
    assert {e["username"] for e in admin.get("/api/audit").json()} <= {"local", "system"}


def test_nothing_in_the_app_reaches_the_internet(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Block every non-local connection, then use the app (including a generation and exports)."""
    real_connect = socket.socket.connect

    def guarded(self, address):  # type: ignore[no-untyped-def]
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in ("127.0.0.1", "::1", "localhost", "0.0.0.0"):
            raise AssertionError(f"outbound connection attempted to {host}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    term = demo_term(admin)
    vid = admin.post(f"/api/terms/{term}/versions", json={"name": "A"}).json()["id"]
    admin.post(
        "/api/solver/jobs", json={"version_id": vid, "budget_seconds": 4, "target": "current"}
    )
    import time

    for _ in range(40):
        if admin.get(f"/api/terms/{term}/solver/latest").json()["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    assert (
        admin.post(
            "/api/exports/timetable", json={"version_id": vid, "views": ["hall"], "format": "both"}
        ).status_code
        == 200
    )


def test_the_web_app_loads_nothing_from_the_internet() -> None:
    """No CDNs, web fonts or analytics: only same-site URLs (and XML namespaces) in the source."""
    root = Path(__file__).resolve().parents[2] / "frontend"
    allowed = ("http://www.w3.org/", "https://www.w3.org/", "http://localhost", "http://127.0.0.1")
    offenders: list[str] = []
    files = [
        root / "index.html",
        *(root / "src").rglob("*.ts"),
        *(root / "src").rglob("*.tsx"),
        *(root / "src").rglob("*.css"),
    ]
    for f in files:
        if f.name in ("api-schema.d.ts", "openapi.json"):
            continue
        for m in re.finditer(r"https?://[^\s'\"`)>]+", f.read_text(encoding="utf-8")):
            if not m.group(0).startswith(allowed) and "${" not in m.group(0):
                offenders.append(f"{f.relative_to(root)}: {m.group(0)}")
    assert offenders == []


def test_the_student_groups_route_stores_nothing_and_keeps_names_out_of_logs(
    admin: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """POST /api/terms/{id}/student-groups reads a student sheet and returns an Excel file with
    names in it. Nothing is written: no row in any table (not even the audit log), no new file in
    the data folder, nothing in the logs, and the reply is not cacheable."""
    import io

    from openpyxl import load_workbook
    from sqlalchemy import func, select

    from saarini.db.base import Base
    from tests.test_student_groups import DOC, mcom_rows, mcom_world, sheet_bytes

    s, vid = mcom_world(admin)
    db = admin.app.state.db  # type: ignore[attr-defined]
    data_dir = db.path.parent

    def counts() -> dict[str, int]:
        with db.session() as ses:
            return {
                t.name: ses.scalar(select(func.count()).select_from(t)) or 0
                for t in Base.metadata.sorted_tables
            }

    files = sorted(p.name for p in data_dir.rglob("*") if p.is_file() and p.suffix != ".db-wal")
    before = counts()
    rows = mcom_rows()
    with caplog.at_level("DEBUG"):
        r = admin.post(
            f"/api/terms/{s['term']}/student-groups",
            params={"version": vid},
            files={"file": ("students.csv", sheet_bytes(rows), "text/csv")},
        )
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store" and r.headers["x-students-with-clash"] == "0"
    assert r.headers["x-students-not-matched"] == "0"
    assert int(r.headers["x-students-matched"]) == len(rows)
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[0] == "Read me" and "Not matched" in wb.sheetnames
    assert counts() == before
    assert (
        sorted(p.name for p in data_dir.rglob("*") if p.is_file() and p.suffix != ".db-wal")
        == files
    )
    assert "Student 0" not in caplog.text and rows[0]["Roll no."] not in caplog.text
    # plain refusals, never a trace
    bad = admin.post(
        f"/api/terms/{s['term']}/student-groups",
        params={"version": vid},
        files={"file": ("x.csv", b"Roll,Name\n1,Student 001\n", "text/csv")},
    )
    assert bad.status_code == 400 and "Section column" in bad.json()["message"]
    assert (
        admin.post(
            f"/api/terms/{s['term']}/student-groups",
            params={"version": 9999},
            files={"file": ("x.csv", b"Section\nA\n", "text/csv")},
        ).status_code
        == 404
    )
    assert DOC  # the sheet used the department's own spelling
