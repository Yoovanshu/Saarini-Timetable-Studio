"""The project keeps working when its folder is moved, renamed or copied to a new computer.

Covers scripts/doctor.py (spots a Python environment that was built in another folder) and a
guard that no tracked file hard-codes the path of one person's computer. The scripts for the
safe copy and the restore are shell and are tried end to end by hand.
Depends on: scripts/doctor.py, git (for the path guard; skipped outside a checkout).
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
posix_only = pytest.mark.skipif(os.name == "nt", reason="uv launcher scripts differ on Windows")


def load_doctor() -> ModuleType:
    spec = importlib.util.spec_from_file_location("doctor", REPO / "scripts" / "doctor.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def venv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Path]:
    """A fake backend/.venv inside tmp_path, with doctor pointed at it."""
    doctor = load_doctor()
    root = tmp_path / "My Saarini Folder"  # a space, like a real folder name
    bin_dir = root / "backend" / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    monkeypatch.setattr(doctor, "ROOT", root)
    monkeypatch.setattr(doctor, "VENV", root / "backend" / ".venv")
    monkeypatch.setattr(doctor, "BIN", bin_dir)
    monkeypatch.setattr(doctor, "MARKER", root / "backend" / ".venv" / ".saarini-root")
    return doctor, bin_dir


def write_launcher(bin_dir: Path, name: str, python: str) -> None:
    """A launcher the way uv writes it when the folder name contains a space."""
    (bin_dir / name).write_text(
        f"#!/bin/sh\n'''exec' '{python}' \"$0\" \"$@\"\n' '''\nimport sys\n"
    )


@posix_only
def test_launcher_target_reads_both_uv_formats(tmp_path: Path) -> None:
    doctor = load_doctor()
    spaced = tmp_path / "a"
    write_launcher(tmp_path, "a", "/some folder/.venv/bin/python")
    assert doctor.launcher_target(spaced) == "/some folder/.venv/bin/python"
    plain = tmp_path / "b"
    plain.write_text("#!/folder/.venv/bin/python3\nimport sys\n")
    assert doctor.launcher_target(plain) == "/folder/.venv/bin/python3"
    other = tmp_path / "c"
    other.write_text("#!/bin/sh\necho hello\n")
    assert doctor.launcher_target(other) is None
    assert doctor.launcher_target(tmp_path / "missing") is None


@posix_only
def test_stale_reason_spots_a_moved_environment(venv: tuple[ModuleType, Path]) -> None:
    doctor, bin_dir = venv
    write_launcher(bin_dir, "pytest", str(bin_dir / "python"))
    assert doctor.stale_reason() is None  # built here: fine

    write_launcher(bin_dir, "pytest", "/old place/backend/.venv/bin/python")
    reason = doctor.stale_reason()
    assert reason and "moved or renamed" in reason

    # copying the folder (the old one still exists) is just as stale
    other = bin_dir.parent.parent.parent.parent / "Other Folder" / ".venv" / "bin"
    other.mkdir(parents=True)
    write_launcher(bin_dir, "pytest", str(other / "python"))
    assert doctor.stale_reason() is not None


@posix_only
def test_stale_reason_other_cases(venv: tuple[ModuleType, Path]) -> None:
    doctor, bin_dir = venv
    (bin_dir / "python").unlink()
    (bin_dir / "python").symlink_to(bin_dir / "no-such-python")  # the Python is gone
    assert "missing" in (doctor.stale_reason() or "")

    shutil.rmtree(doctor.VENV)
    assert "not been set up" in (doctor.stale_reason() or "")


@posix_only
def test_marker_decides_when_there_are_no_launchers(venv: tuple[ModuleType, Path]) -> None:
    doctor, _ = venv
    assert doctor.stale_reason() is None  # nothing to compare, nothing recorded: assume fine
    doctor.MARKER.write_text("/somewhere/else", encoding="utf-8")
    assert "moved or renamed" in (doctor.stale_reason() or "")
    doctor.MARKER.write_text(str(doctor.ROOT), encoding="utf-8")
    assert doctor.stale_reason() is None


def test_no_tracked_file_hard_codes_a_computer_path() -> None:
    """Nothing in the repository may name one person's home folder, or the program would only
    work from the place it was written in."""
    git = shutil.which("git")
    if not git or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    files = subprocess.run(
        [git, "ls-files", "-z"], cwd=REPO, capture_output=True, check=True
    ).stdout.split(b"\0")
    pattern = re.compile(rb"/Users/[A-Za-z0-9_.-]+/|/home/[a-z][a-z0-9_-]*/(?!runner)")
    skip = (
        "docs/screens/",
        "package-lock.json",
        "uv.lock",
        "api-schema.d.ts",
        "openapi.json",
    )
    hits: list[str] = []
    for raw in files:
        name = raw.decode()
        if not name or name.startswith(skip) or any(s in name for s in skip):
            continue
        try:
            data = (REPO / name).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:2048]:
            continue  # binary
        if pattern.search(data):
            hits.append(name)
    assert not hits, f"hard-coded home paths in: {hits}"
