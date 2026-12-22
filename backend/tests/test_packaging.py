"""Phase 8: diagnostics, what's new, the launcher's helpers, and the packaged-app smoke test run
against a live server."""

from __future__ import annotations

import io
import json
import threading
import time
import zipfile
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from saarini import __version__, app_launcher, smoke
from saarini.config import AppConfig
from saarini.main import create_app
from saarini.services import diagnostics
from saarini.whatsnew import notes_for


def test_system_info_and_settings_have_no_network_switch(admin: TestClient) -> None:
    info = admin.get("/api/system/info").json()
    assert set(info) == {
        "version",
        "data_dir",
        "db_size_bytes",
        "host",
        "port",
        "platform",
        "python",
    }
    assert info["host"] == "127.0.0.1"
    settings = admin.get("/api/settings").json()
    assert "network_mode" not in settings and "idle_timeout_hours" not in settings


def test_the_launcher_has_no_way_to_share_over_the_network() -> None:
    assert not hasattr(app_launcher, "saved_network_mode")
    with pytest.raises(SystemExit):
        app_launcher.main(["--host", "0.0.0.0"])


def test_running_instance_uses_this_folders_lock_only(config: AppConfig) -> None:
    assert app_launcher.running_instance(config) is None
    (config.data_dir / app_launcher.LOCK_FILE).write_text(json.dumps({"port": 1, "pid": 1}))
    assert app_launcher.running_instance(config) is None  # stale lock: nothing answers there
    (config.data_dir / app_launcher.LOCK_FILE).write_text("not json")
    assert app_launcher.running_instance(config) is None


def test_pick_port_skips_busy_ports() -> None:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        busy = s.getsockname()[1]
        s.listen()
        assert app_launcher.pick_port("127.0.0.1", busy) != busy


def test_diagnostics_contain_counts_but_no_personal_data(
    admin: TestClient, config: AppConfig
) -> None:
    admin.post("/api/teachers", json={"full_name": "Dr Secret Name 777"})
    data = diagnostics.collect(config)
    assert data["saarini"] == __version__ and data["integrity"] == "ok"
    assert data["counts"]["teachers"] == 1
    r = admin.get("/api/system/diagnostics")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["diagnostics.json", "saarini-log-tail.txt"]
    blob = " ".join(z.read(n).decode() for n in z.namelist())
    assert "Secret Name" not in blob


def test_whats_new_shows_once(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("saarini.api.system.__version__", "1.0.0")
    first = admin.get("/api/system/whats-new").json()
    assert first["unseen"] is True and first["notes"]
    assert admin.post("/api/system/whats-new/seen").status_code == 200
    assert admin.get("/api/system/whats-new").json()["unseen"] is False
    assert notes_for("9.9.9") == []


def test_smoke_test_passes_against_a_live_server(tmp_path: Path) -> None:
    """The same check CI runs on the packaged Windows and macOS builds."""
    port = app_launcher.pick_port("127.0.0.1", 18765)
    config = AppConfig(data_dir=tmp_path / "data", port=port)
    config.ensure_dirs()
    server = uvicorn.Server(
        uvicorn.Config(create_app(config), host="127.0.0.1", port=port, log_config=None)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if app_launcher.health(port):
            break
        time.sleep(0.1)
    try:
        report = smoke.run(f"http://127.0.0.1:{port}/")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert report["ok"] is True, report
    assert [s["step"] for s in report["steps"]][-4:] == [
        "generated timetable",
        "pdf export",
        "excel export",
        "diagnostics",
    ]
