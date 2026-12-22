"""audit_students: read the "Student groups" workbook and check every student against the timetable.

PRIVACY: this module holds student rows in memory but never returns or prints a name, roll
number, e-mail or phone; callers get counts and anonymous row numbers only.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import openpyxl

DAYS3 = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
RANGE_RE = re.compile(r"\s*(\w{3}) (\d{1,2}:\d\d)-(\d{1,2}:\d\d)")
HDR_RE = re.compile(r"^(?P<code>[A-Za-z0-9]+) (?P<short>.*?): (?P<kind>Lecture|Tutorial|Practical) (?P<what>group|day and time)$")


def norm_time(t: str) -> str:
    h, m = t.split(":")
    return f"{int(h):02d}:{m}"


def parse_cell_times(cell, periods):
    """'Tue 12:45-14:35; Fri 13:40-14:35' -> set of (day, period 1-based) using the time template rows."""
    out = set()
    if cell in (None, "", "None"):
        return out
    for part in str(cell).split(";"):
        m = RANGE_RE.match(part)
        if not m:
            continue
        d = DAYS3.index(m.group(1))
        a, b = norm_time(m.group(2)), norm_time(m.group(3))
        for p in periods:
            if p["start"] >= a and p["end"] <= b:
                out.add((d, p["index"]))
    return out


def read_students(path: str, sheet_prefix: str = "M.Com"):
    """Return (rows, columns, meta).  rows: list of dict(rownum, college, section, code, half, cells{(code,kind):(group,timestr)})."""
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = next(w for w in wb.worksheets if w.title.startswith(sheet_prefix))
    allrows = list(ws.iter_rows(values_only=True))
    hdr = allrows[0]
    fixed = {h: i for i, h in enumerate(hdr) if h in (
        "College", "Section", "Track", "Electives", "Combination code", "Group A or B (practical)", "Clash check", "Group check")}
    groups = []  # (code, kind, idx_group, idx_time)
    tmp = {}
    for i, h in enumerate(hdr):
        m = HDR_RE.match(str(h)) if h else None
        if not m:
            continue
        key = (m.group("code"), m.group("kind"))
        tmp.setdefault(key, {})[m.group("what")] = i
    for (code, kind), d in tmp.items():
        groups.append((code, kind, d.get("group"), d.get("day and time")))
    rows = []
    for rn, r in enumerate(allrows[1:], start=2):
        if r[0] is None and r[1] is None and r[2] is None:
            continue
        rows.append(dict(
            rownum=rn, college=r[fixed["College"]], section=r[fixed["Section"]], track=r[fixed["Track"]],
            electives=r[fixed["Electives"]], code=r[fixed["Combination code"]], half=r[fixed["Group A or B (practical)"]],
            clash=r[fixed["Clash check"]], gcheck=r[fixed["Group check"]],
            cells={(c, k): (r[gi] if gi is not None else None, r[ti] if ti is not None else None) for c, k, gi, ti in groups}))
    # The department's own students are the ones who have a real tutorial/practical group: their college is the
    # most common college among such rows (nothing is hard-coded).
    cnt = Counter(r["college"] for r in rows if any(k[1] in ("Tutorial", "Practical") and g not in (None, "") and not str(g).startswith("Not applicable")
                                                    for k, (g, t) in r["cells"].items()))
    doc_name = cnt.most_common(1)[0][0] if cnt else None
    for r in rows:
        r["is_doc"] = (r["college"] == doc_name)
    meta = {"groups": groups, "sheet": ws.title, "doc_name": doc_name}
    # the "Groups" sheet of the workbook is the tool's own summary: deliberately not used.
    return rows, meta
