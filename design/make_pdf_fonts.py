"""Make static TTF fonts for PDF export from the bundled Google Sans variable woff2 files.

Usage (developers only, once): cd backend && uv run python ../design/make_pdf_fonts.py
Writes backend/saarini/io/fonts/GoogleSans-{Regular,Bold}.ttf (OFL, see GoogleSans-OFL.txt).
ReportLab can't use variable or woff2 fonts, so we instance them at opsz 18, wght 400 and 700.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend/src/styles/fonts/google-sans-latin-opsz-normal.woff2"
OUT = ROOT / "backend/saarini/io/fonts"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, weight in (("Regular", 400), ("Bold", 700)):
        font = TTFont(SRC)
        font.flavor = None
        static = instantiateVariableFont(font, {"opsz": 18, "wght": weight}, updateFontNames=True)
        static.save(OUT / f"GoogleSans-{name}.ttf")
    shutil.copy(SRC.parent / "GoogleSans-OFL.txt", OUT / "GoogleSans-OFL.txt")
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
