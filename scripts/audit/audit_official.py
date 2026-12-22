"""audit_official: read the OFFICIAL hall-wise timetable PDF (free text) into cell blocks, using PDFKit text lines.

The official sheet is typed by hand: cell text is centred or left-aligned, rows have different
heights, and a hall's table can spill onto following pages.  So the reader does not try to find
rows exactly.  A "block" is a group of text lines that sit one under the other and overlap
horizontally (one cell, or one of several stacked cells).  One block is counted as one period
slot of one cell; the sheet repeats a class's cell in every period it occupies.  The column of
a block is found from the left edge of the table (taken from the header line).
"""
from __future__ import annotations

import re
from collections import defaultdict

import audit_pdf as P

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
CODE_RE = re.compile(r"\b(COM[A-Z]{1,3}\d{2,3}|DSE ?[A-Z] ?\d{2}|MB(?:IB|HR|ABA)(?:CC|EC)\d{3}|MBABA\d{3}|MB[A-Z]{2,4}[A-Z]{2}\d{3})\b")
HDR_RE = re.compile(r"\d+:\d\d-\d+:\d\d \d+:\d\d-\d+:\d\d")


def norm_code(c: str) -> str:
    c = c.replace(" ", "")
    m = re.match(r"^MBABA(\d{3})$", c)
    if m:
        return "MBABACC" + m.group(1)  # the sheet's short form for the Business Analytics courses
    m = re.match(r"^DSE([A-Z])(\d)$", c)
    return c


def squash(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def read_blocks(pdf_path: str):
    pages = P.read_lines(pdf_path)
    out = []
    title = ""
    left = 219.4
    colw = 75.7
    for pg, lines in sorted(pages.items()):
        hdr = [l for l in lines if HDR_RE.search(l["text"])]
        if hdr:
            title = " ".join(l["text"] for l in lines if 100 < l["y"] < 118 and l["x"] > 300).strip()
        body = [l for l in lines if l["x"] > 200 and not HDR_RE.search(l["text"]) and l["y"] > (133 if hdr else 40)]
        body.sort(key=lambda l: (l["y"], l["x"]))
        comps = []  # list of lists of lines
        for l in body:
            joined = None
            for comp in comps:
                last = comp[-1]
                gap = l["y"] - last["y"]
                if 0 < gap <= 1.45 * l["h"] or (gap == 0 and False):
                    ov = _overlap(l["x"], l["x"] + l["w"], min(c["x"] for c in comp), max(c["x"] + c["w"] for c in comp))
                    if ov >= 0.35 * min(l["w"], max(c["x"] + c["w"] for c in comp) - min(c["x"] for c in comp)):
                        joined = comp
                        break
            if joined is None:
                comps.append([l])
            else:
                joined.append(l)
        for comp in comps:
            comp.sort(key=lambda l: l["y"])
            text = re.sub(r"\s+", " ", " ".join(c["text"].strip() for c in comp)).strip()
            x0 = min(c["x"] for c in comp)
            x1 = max(c["x"] + c["w"] for c in comp)
            col = int((x0 + 0.5 * (x1 - x0) * 0 - (left - 4)) // colw) if False else int(((x0 + x1) / 2 - left) // colw)
            out.append(dict(page=pg, title=title, text=text, x0=x0, x1=x1, y0=comp[0]["y"], y1=comp[-1]["y"], col=col))
    return out


def course_hits(text: str, names: dict, shorts: dict | None = None):
    hits = set(norm_code(c) for c in CODE_RE.findall(text))
    sq = squash(text)
    for code, nm in names.items():
        if code in hits:
            continue
        key = squash(nm)
        if len(key) >= 9 and key in sq:
            hits.add(code)
        elif shorts and shorts.get(code):
            sk = squash(shorts[code])
            if len(sk) >= 3 and sk in sq:
                hits.add(code)
    return hits
