"""Shared pytest fixtures: an isolated data folder per test and a client for it (no sign-in).

A migrated template database is built once per test session and copied into each test's
data folder, so tests start fast from a realistic, fully migrated state.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saarini.config import AppConfig
from saarini.main import create_app


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    data = tmp_path_factory.mktemp("template")
    app = create_app(AppConfig(data_dir=data, static_dir=None))
    app.state.db.dispose()
    return data / "saarini.db"


@pytest.fixture
def config(tmp_path: Path, template_db: Path) -> AppConfig:
    data = tmp_path / "data"
    data.mkdir()
    shutil.copyfile(template_db, data / "saarini.db")
    return AppConfig(data_dir=data, static_dir=None)


@pytest.fixture
def client(config: AppConfig) -> Iterator[TestClient]:
    app = create_app(config)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c
    app.state.db.dispose()


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    """The same client: there is no sign-in, every request is the built-in local administrator.
    Kept under this name so older tests read the same."""
    return client
