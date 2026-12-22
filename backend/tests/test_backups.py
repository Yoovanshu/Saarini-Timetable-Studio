"""Backups: manual, daily, restore round trip, upload validation."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from saarini.config import AppConfig
from saarini.services import backups


def test_backup_restore_round_trip(admin: TestClient) -> None:
    admin.post("/api/halls", json={"name": "Before", "capacity": 40})
    made = admin.post("/api/backups").json()
    assert made["reason"] == "manual"
    admin.post("/api/halls", json={"name": "After", "capacity": 40})
    assert {h["name"] for h in admin.get("/api/halls").json()} == {"Before", "After"}

    refused = admin.post(f"/api/backups/{made['name']}/restore", json={"confirm": "yes"})
    assert refused.status_code == 400

    r = admin.post(f"/api/backups/{made['name']}/restore", json={"confirm": "RESTORE"})
    assert r.status_code == 200
    # the app keeps working straight after a restore (there is nothing to sign in to)
    assert {h["name"] for h in admin.get("/api/halls").json()} == {"Before"}
    reasons = {b["reason"] for b in admin.get("/api/backups").json()}
    assert {"manual", "pre-restore", "daily"} <= reasons
    assert any(e["action"] == "restore" for e in admin.get("/api/audit").json())


def test_download_and_upload(admin: TestClient, tmp_path: Path) -> None:
    made = admin.post("/api/backups").json()
    r = admin.get(f"/api/backups/{made['name']}/download")
    assert r.status_code == 200
    file = tmp_path / "copy.db"
    file.write_bytes(r.content)
    up = admin.post("/api/backups/upload", files={"file": ("copy.db", file.read_bytes())})
    assert up.status_code == 201
    assert up.json()["reason"] == "uploaded"
    junk = admin.post("/api/backups/upload", files={"file": ("junk.db", b"not a database")})
    assert junk.status_code == 400


def test_bad_backup_names_are_refused(admin: TestClient) -> None:
    assert admin.get("/api/backups/..%2Fsaarini.db/download").status_code == 404
    r = admin.post("/api/backups/nope.db/restore", json={"confirm": "RESTORE"})
    assert r.status_code == 404


def test_prune_keeps_manual(config: AppConfig) -> None:
    d = config.backups_dir
    d.mkdir(parents=True, exist_ok=True)
    start = datetime(2026, 1, 1, 9, 0, 0)
    for i in range(6):
        backups.create_backup(config.db_path, d, "daily", start + timedelta(days=i))
    backups.create_backup(config.db_path, d, "manual", start)
    removed = backups.prune(d, keep=3)
    assert len(removed) >= 3
    left = backups.list_backups(d)
    assert sum(1 for b in left if b.reason == "daily") == 3
    assert any(b.reason == "manual" for b in left)
