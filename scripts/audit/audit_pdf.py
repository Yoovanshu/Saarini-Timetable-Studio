"""audit_pdf: read a timetable PDF with macOS PDFKit (via a compiled Swift helper) and rebuild cell blocks.

The helper `pdfpos` prints every text line of every page with its position.  Cells are centred,
so lines of one cell share the same horizontal centre and sit about 8 points apart; a bigger gap
(about 11 points) starts a new block inside the same cell.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
SWIFT_SRC = os.path.join(HERE, "pdfpos.swift")


def ensure_helper() -> str:
    """Compile pdfpos.swift once (next to this file) and return the binary path."""
    exe = os.path.join(HERE, "pdfpos")
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(SWIFT_SRC):
        subprocess.run(["swiftc", "-O", SWIFT_SRC, "-o", exe], check=True)
    return exe


def read_lines(pdf_path: str):
    """Return {page: [dict(x,y,w,h,text)]}."""
    exe = ensure_helper()
    out = subprocess.run([exe, pdf_path], capture_output=True, text=True, check=True).stdout
    pages = defaultdict(list)
    for ln in out.splitlines():
        p = ln.split("\t")
        if p[0] == "L" and len(p) >= 7:
            pages[int(p[1])].append(
                dict(x=float(p[2]), y=float(p[3]), w=float(p[4]), h=float(p[5]), text=p[6])
            )
    return pages


TIME_RE = re.compile(r"^\d{1,2}:\d\d-\d{1,2}:\d\d\s*$")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


TITLE_BAND = (6.0, 32.0)  # the title line sits 6 to 32 points below the "TIME TABLE ..." line
CENTRE_TOL = 4.0  # points: the title is centred on the same axis as the "TIME TABLE ..." line


def page_title(lines):
    """Return (title, hy): the name printed under the page header and the y of the period-times line.

    The printed header is UNIVERSITY OF DELHI / FACULTY OF COMMERCE & BUSINESS / TIME TABLE ... (3 lines
    since 24 Nov 2026, 4 before), then the centred title (class, teacher, hall or day, with " (continued)"
    on later pages), then the period-times line.  Positions decide, never the order of the lines (PDFKit
    returns them scrambled) and never a heading: the title is the centred line just under "TIME TABLE ...".
    A page of the legend only (a class page whose grid ended on the page before) has no period-times line,
    but still has the header block and the title.  Title "" means it could not be read.
    """
    hdr = [ln for ln in lines if TIME_RE.match(ln["text"])]
    hy = min((h["y"] for h in hdr), default=None)
    anchors = [
        ln for ln in lines if ln["text"].strip().upper().startswith("TIME TABLE") and ln["y"] < 120
    ]
    if anchors:
        a = min(anchors, key=lambda ln: ln["y"])
        axis = a["x"] + a["w"] / 2
        lo, hi = a["y"] + TITLE_BAND[0], a["y"] + TITLE_BAND[1]
        if hy is None:
            hy = a["y"] + 35.0  # where the period-times line would be (93.3 under 58.4)
    elif hy is not None:
        # no header block found: fall back to the line(s) just above the period-times line, any x
        axis = None
        lo, hi = hy - 27, hy - 12
    else:
        return "", None
    cand = [
        ln
        for ln in lines
        if lo < ln["y"] < hi
        and not TIME_RE.match(ln["text"])
        and (axis is None or abs(ln["x"] + ln["w"] / 2 - axis) <= CENTRE_TOL)
        and not ln["text"]
        .strip()
        .upper()
        .startswith(("TIME TABLE", "UNIVERSITY OF", "FACULTY OF COMMERCE"))
    ]
    cand.sort(key=lambda ln: (ln["y"], ln["x"]))
    title = " ".join(ln["text"].strip() for ln in cand).strip()
    if title.startswith("Course code"):
        title = ""  # the legend heading is never a page owner
    return title, hy


def page_model(lines):
    """Split one page's lines into header (title, columns), row labels, and cell blocks."""
    hdr = [l for l in lines if TIME_RE.match(l["text"])]
    cols = sorted(h["x"] + h["w"] / 2 for h in hdr)
    title, hy = page_title(lines)
    if hy is None:
        hy = 93.3  # header not found at all: the title is then reported as unreadable by the caller
    rowlab = [
        l
        for l in lines
        if l["x"] < 60
        and (
            l["text"].strip() in DAYS or l["text"].strip().startswith(("Hall", "Pragya", "Faculty"))
        )
    ]
    body = [
        l
        for l in lines
        if l["y"] > hy + 2.7 and l["y"] < 800 and l["x"] >= 60 and not TIME_RE.match(l["text"])
    ]
    body.sort(key=lambda l: (l["y"], l["x"]))
    blocks = []  # each: dict(xc, y0, y1, lines)
    open_blocks = []
    for l in body:
        xc = l["x"] + l["w"] / 2
        placed = False
        for b in open_blocks:
            if abs(b["xc"] - xc) < 1.6 and 0 < l["y"] - b["y1"] <= 1.1 * l["h"]:
                b["lines"].append(l["text"].strip())
                b["y1"] = l["y"]
                placed = True
                break
        if not placed:
            nb = dict(xc=xc, y0=l["y"], y1=l["y"], lines=[l["text"].strip()])
            open_blocks.append(nb)
            blocks.append(nb)
    for b in blocks:
        b["text"] = re.sub(r"\s+", " ", " ".join(b["lines"])).strip()
        # period column(s): nearest header centre(s)
        if cols:
            i = min(range(len(cols)), key=lambda k: abs(cols[k] - b["xc"]))
            b["col"] = i + 1
            gap = cols[1] - cols[0] if len(cols) > 1 else 100
            b["spans2"] = abs(cols[i] - b["xc"]) > gap * 0.25
        else:
            b["col"] = None
            b["spans2"] = False
    return dict(title=title, cols=cols, rowlab=rowlab, blocks=blocks)
