# PyInstaller spec for Saarini (one-folder build).
# Build from the repository root:
#   cd backend && uv run --group build pyinstaller ../packaging/saarini.spec --noconfirm \
#       --distpath ../packaging/dist --workpath ../packaging/build
# Requires frontend/dist to exist (npm run build) - it is bundled as web/.
# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
WEB = ROOT / "frontend" / "dist"
if not (WEB / "index.html").exists():
    raise SystemExit("frontend/dist is missing. Run `npm run build` in frontend/ first.")

datas = [(str(WEB), "web")]
binaries = []
hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("saarini")
    + collect_submodules("pystray")  # picks the Windows/macOS tray backend at run time
    + ["PIL.Image", "reportlab.pdfbase.ttfonts"]
)

for pkg in ("ortools",):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

migrations = ROOT / "backend" / "saarini" / "db" / "migrations"
if migrations.exists():
    datas.append((str(migrations), "saarini/db/migrations"))
PKG = ROOT / "backend" / "saarini"
for src, dest in (
    (PKG / "io" / "fonts", "saarini/io/fonts"),  # PDF fonts
    (PKG / "io" / "theme_tokens.json", "saarini/io"),  # export colours
    (PKG / "assets", "saarini/assets"),  # tray icon
):
    if src.exists():
        datas.append((str(src), dest))

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "backend")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "numpy.tests", "pytest", "hypothesis"],
    noarchive=False,
)
pyz = PYZ(a.pure)
ICON = ROOT / "packaging" / "saarini.ico"
icon = str(ICON) if sys.platform == "win32" and ICON.exists() else None
# Saarini: no console window (the tray icon is the status). Saarini-Tools: a console version of
# the same program for maintenance commands (backup, diagnostics, ...).
app = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Saarini", console=False, icon=icon)
tools = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Saarini-Tools", console=True, icon=icon)
coll = COLLECT(app, tools, a.binaries, a.datas, name="Saarini")
