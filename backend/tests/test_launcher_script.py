"""The Mac start script must never point this copy at the original Saarini's data by accident.

`scripts/mac/start_saarini.command` is run here on a copy of the script inside a temporary fake
project, with a stand-in for the built app that only prints the data folder it was given. No real
data folder, no real app and no network are touched. Depends on: bash.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "mac" / "start_saarini.command"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="a bash script for the Mac")

MISSING = "its data folder setting is missing"


def fake_project(tmp_path: Path) -> Path:
    """A project folder with the real script and an app that prints what it was given."""
    project = tmp_path / "Project Files"  # a space, like a real folder name
    (project / "scripts" / "mac").mkdir(parents=True)
    shutil.copy(SCRIPT, project / "scripts" / "mac" / "start_saarini.command")
    app = project / "packaging" / "dist" / "Saarini" / "Saarini"
    app.parent.mkdir(parents=True)
    app.write_text('#!/bin/bash\necho "APP data=[${SAARINI_DATA_DIR-unset}] args=[$*]"\n')
    app.chmod(0o755)
    return project


def run(project: Path, *args: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    full = {k: v for k, v in os.environ.items() if k != "SAARINI_DATA_DIR"}
    full.update(env or {})
    r = subprocess.run(
        ["bash", str(project / "scripts" / "mac" / "start_saarini.command"), *args],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env=full,
        timeout=60,
    )
    return r.returncode, r.stdout + r.stderr


def test_the_folder_on_the_first_line_is_used(tmp_path: Path) -> None:
    project = fake_project(tmp_path)
    (project / ".data-folder").write_text("~/Library/Application Support/Saarini Copy\nignored\n")
    code, out = run(project, "--no-browser")
    assert code == 0, out
    assert "APP data=[~/Library/Application Support/Saarini Copy] args=[--no-browser]" in out


@pytest.mark.parametrize(
    ("content", "wanted"),
    [
        ("/data/Copy\r\n", "/data/Copy"),  # a Windows line ending
        ("   /data/My Folder  \n", "/data/My Folder"),  # blanks around, a space inside
        ("/data/NoNewline", "/data/NoNewline"),  # no final newline at all
        ("\t/data/Tab\t\r\n", "/data/Tab"),
    ],
)
def test_the_first_line_is_cleaned(tmp_path: Path, content: str, wanted: str) -> None:
    project = fake_project(tmp_path)
    (project / ".data-folder").write_bytes(content.encode())
    code, out = run(project)
    assert code == 0, out
    assert f"APP data=[{wanted}] " in out


@pytest.mark.parametrize("content", ["", "\n", "\r\n", "   \n", "\n/data/second-line\n"])
def test_an_empty_setting_stops_the_start_with_a_clear_message(
    tmp_path: Path, content: str
) -> None:
    project = fake_project(tmp_path)
    (project / ".data-folder").write_bytes(content.encode())
    code, out = run(project)
    assert code == 1, out
    assert "APP data" not in out  # the app was never started
    assert "data folder setting of this copy is empty" in out


def test_a_missing_setting_stops_the_start_instead_of_using_the_default_folder(
    tmp_path: Path,
) -> None:
    project = fake_project(tmp_path)
    code, out = run(project)
    assert code == 1, out
    assert "APP data" not in out
    assert (
        "This copy keeps its own data, but its data folder setting is missing. "
        "Write the folder's path into Project-Files/.data-folder."
    ) in out


def test_an_explicit_data_folder_in_the_environment_still_wins(tmp_path: Path) -> None:
    project = fake_project(tmp_path)  # no .data-folder at all
    code, out = run(project, env={"SAARINI_DATA_DIR": "/somewhere/else"})
    assert code == 0, out
    assert "APP data=[/somewhere/else]" in out
    (project / ".data-folder").write_text("/data/Copy\n")
    code, out = run(project, env={"SAARINI_DATA_DIR": "/somewhere/else"})
    assert "APP data=[/somewhere/else]" in out


def test_the_smoke_test_makes_its_own_folder_and_is_not_stopped(tmp_path: Path) -> None:
    project = fake_project(tmp_path)  # no .data-folder
    code, out = run(project, "--smoke-test", "--smoke-out", "x.json")
    assert code == 0, out
    assert "APP data=[unset] args=[--smoke-test --smoke-out x.json]" in out
