"""Make every copy of the Saarini logo from one drawing: a rounded square in the primary colour
with a white timetable grid (some cells filled like booked sessions, the rest faint).

Usage (developers, any time the logo or the primary colour changes):
    cd backend && uv run --group build python ../design/make_icons.py
Writes, all from the same geometry:
    design/logo/saarini-icon.svg        the source drawing (edge to edge)
    design/logo/saarini-icon-1024.png   the same as a picture, for documents
    frontend/public/favicon.svg         the browser-tab icon
    backend/saarini/assets/icon.png     the tray icon (256 px)
    packaging/saarini.ico               Windows program and installer (several sizes)
    packaging/mac/Saarini.icns          the Mac app icon (Apple's grid: margin and soft shadow)
Colours come from backend/saarini/io/theme_tokens.json. The .icns needs macOS (`iconutil`).
Depends on: Pillow (the `build` dependency group).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
TOKENS = json.loads((ROOT / "backend/saarini/io/theme_tokens.json").read_text())["tokens"]

COLS, ROWS = 4, 3
FILLED = {(0, 0), (1, 0), (2, 1), (3, 1), (1, 2), (2, 2)}  # (column, row) of the "booked" cells
PAD, GAP, CELL_RADIUS, BODY_RADIUS = 0.2, 0.045, 0.03, 0.2  # all as a fraction of the square
SUPERSAMPLE = 4  # draw big, then shrink: smooth edges


def rgb(name: str) -> tuple[int, int, int]:
    h = TOKENS[name].lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def faint() -> tuple[int, int, int]:
    """The primary colour lightened towards white: the empty cells."""
    return tuple(int(c + (255 - c) * 0.28) for c in rgb("primary"))  # type: ignore[return-value]


def hexcolour(c: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*c)


def cells(size: float) -> list[tuple[float, float, float, float, bool]]:
    """Every grid cell as (x0, y0, x1, y1, filled) inside a square of the given size."""
    pad, gap = size * PAD, size * GAP
    cw = (size - 2 * pad - gap * (COLS - 1)) / COLS
    ch = (size - 2 * pad - gap * (ROWS - 1)) / ROWS
    out = []
    for r in range(ROWS):
        for c in range(COLS):
            x0, y0 = pad + c * (cw + gap), pad + r * (ch + gap)
            out.append((x0, y0, x0 + cw, y0 + ch, (c, r) in FILLED))
    return out


def draw(canvas: int, body: int | None = None, *, shadow: bool = False) -> Image.Image:
    """The logo on a transparent square canvas. `body` is the rounded square's size (default:
    the whole canvas); a smaller body leaves the margin Apple's icon grid asks for."""
    body = body or canvas
    big, bbody = canvas * SUPERSAMPLE, body * SUPERSAMPLE
    off = (big - bbody) / 2
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        dy = canvas * 0.012 * SUPERSAMPLE
        ImageDraw.Draw(sh).rounded_rectangle(
            (off, off + dy, off + bbody, off + bbody + dy),
            radius=bbody * BODY_RADIUS,
            fill=(0, 0, 0, 70),
        )
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(canvas * 0.014 * SUPERSAMPLE)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        (off, off, off + bbody - 1, off + bbody - 1),
        radius=bbody * BODY_RADIUS,
        fill=(*rgb("primary"), 255),
    )
    for x0, y0, x1, y1, filled in cells(bbody):
        d.rounded_rectangle(
            (off + x0, off + y0, off + x1, off + y1),
            radius=bbody * CELL_RADIUS,
            fill=(255, 255, 255, 255) if filled else (*faint(), 255),
        )
    return img.resize((canvas, canvas), Image.LANCZOS)


def svg() -> str:
    """The same drawing as an SVG (1024 units, edge to edge)."""
    n = 1024
    rects = "\n".join(
        f'  <rect x="{x0:.2f}" y="{y0:.2f}" width="{x1 - x0:.2f}" height="{y1 - y0:.2f}" '
        f'rx="{n * CELL_RADIUS:.2f}" fill="{"#ffffff" if filled else hexcolour(faint())}"/>'
        for x0, y0, x1, y1, filled in cells(n)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{n}" height="{n}" '
        'role="img" aria-label="Saarini">\n  <title>Saarini</title>\n'
        f'  <rect width="{n}" height="{n}" rx="{n * BODY_RADIUS:.2f}" '
        f'fill="{hexcolour(rgb("primary"))}"/>\n{rects}\n</svg>\n'
    )


def make_icns(out: Path) -> bool:
    """The Mac icon set (16 to 1024 px) packed with macOS's own `iconutil`."""
    if not shutil.which("iconutil"):
        print("skipped the Mac icon: iconutil is only on macOS")
        return False
    master = draw(1024, 824, shadow=True)
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Saarini.iconset"
        iconset.mkdir()
        for base in (16, 32, 128, 256, 512):
            master.resize((base, base), Image.LANCZOS).save(iconset / f"icon_{base}x{base}.png")
            master.resize((base * 2, base * 2), Image.LANCZOS).save(
                iconset / f"icon_{base}x{base}@2x.png"
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    return True


def main() -> None:
    (ROOT / "design/logo").mkdir(parents=True, exist_ok=True)
    text = svg()
    (ROOT / "design/logo/saarini-icon.svg").write_text(text, encoding="utf-8")
    (ROOT / "frontend/public/favicon.svg").write_text(text, encoding="utf-8")
    full = draw(1024)
    full.save(ROOT / "design/logo/saarini-icon-1024.png")
    tray = ROOT / "backend/saarini/assets/icon.png"
    tray.parent.mkdir(parents=True, exist_ok=True)
    full.resize((256, 256), Image.LANCZOS).save(tray)
    full.save(ROOT / "packaging/saarini.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    made = make_icns(ROOT / "packaging/mac/Saarini.icns")
    print("wrote the logo files" + (" and the Mac icon" if made else ""))


if __name__ == "__main__":
    main()
