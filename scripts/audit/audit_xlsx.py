"""audit_xlsx: parse a Saarini timetable workbook (Excel export) into facts.

A fact is one (view, owner, day, period, class, course line, teachers, hall) tuple, one per period
a session occupies.  The four views are:
  class sheets   (title = class name; cell = course line, teacher line, hall line; sessions repeated per period)
  teacher sheets (title = teacher name; cell = class line, course line, teacher line, hall line; merged for 2 periods)
  hall sheets    (title = hall name; cell = class line, course line, teacher line; "Faculty cabins" = no hall)
  day sheets     (title = weekday; one row per hall)
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

import openpyxl

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
COURSE_RE = re.compile(r"^(?P<code>[A-Za-z0-9]+): (?P<name>.*?)(?: \((?P<label>[^()]*)\))?$")


@dataclass(frozen=True)
class Fact:
    view: str  # class | teacher | hall | day | cabin
    owner: str  # sheet title / row label (class name, teacher, hall, day)
    day: int
    period: int  # 1-based
    cls: str  # class line ("" in class view: the owner is the class)
    code: str
    name: str
    label: str
    teachers: str
    hall: str  # "" when the sheet gives none
    raw: str = ""


def _split_blocks(value: str):
    return [b for b in str(value).split("\n\n") if b.strip()]


def parse_course_line(line: str):
    m = COURSE_RE.match(line.strip())
    if not m:
        return None
    return m.group("code"), m.group("name"), m.group("label") or ""


TIME_CELL = re.compile(r"^\d{1,2}:\d\d-\d{1,2}:\d\d$")


def header_row(ws):
    """Row that holds the period times (row 6 in the old layout, row 5 since the header lost its 'Department' line).

    None when the sheet has no such row; callers then read it as the new layout and parse_workbook records the
    sheet in info["no_header"], which chk_print reports (a sheet is never read silently with a guessed layout).
    """
    for r in range(1, 12):
        for c in range(2, 6):
            v = ws.cell(row=r, column=c).value
            if v is not None and TIME_CELL.match(str(v).strip()):
                return r
    return None


def classify_sheets(wb):
    """Return {sheet_title: (kind, owner_name)}; owner name from cell A5 (full, untruncated)."""
    out = {}
    seen_teacher = False
    for ws in wb.worksheets:
        a5 = ws.cell(row=(header_row(ws) or 5) - 1, column=1).value
        title = ws.title
        a5s = str(a5) if a5 is not None else title
        if a5s in DAYS:
            kind = "day"
        elif a5s == "Faculty cabins":
            kind = "cabin"
        elif re.match(r"^(Hall \d+|Pragya Bhawan|Hall [A-Z])", a5s):
            kind = "hall"
        elif re.search(r"\bSem (I|II|III|IV)\b", a5s):
            kind = "class"
        else:
            kind = "teacher"
        out[title] = (kind, a5s)
    return out


def _cell_span(ws):
    """Map top-left coordinate -> (rowspan, colspan) for merged ranges."""
    span = {}
    for rng in ws.merged_cells.ranges:
        span[(rng.min_row, rng.min_col)] = (
            rng.max_row - rng.min_row + 1,
            rng.max_col - rng.min_col + 1,
        )
    return span


def parse_workbook(path: str):
    """Returns (facts, info) where info has sheet titles, kinds, headers, footers, overflow rows."""
    wb = openpyxl.load_workbook(path)
    kinds = classify_sheets(wb)
    facts: list[Fact] = []
    info = {"sheets": kinds, "headers": {}, "footers": {}, "continued_rows": {}, "cells_text": []}
    for ws in wb.worksheets:
        kind, owner = kinds[ws.title]
        span = _cell_span(ws)
        hr = header_row(ws)
        if hr is None:
            info.setdefault("no_header", []).append(ws.title)
            hr = 5
        info["headers"][ws.title] = [ws.cell(row=r, column=1).value for r in range(1, hr)]
        # row labels in column A below the header row
        rows = []
        for r in range(hr + 1, ws.max_row + 1):
            lab = ws.cell(row=r, column=1).value
            if lab is None:
                continue
            lab = str(lab)
            if kind == "day":
                if lab.startswith(("Hall", "Pragya", "Faculty")):
                    rows.append((r, lab, None))
            else:
                base = lab.replace(" (continued)", "")
                if base in DAYS:
                    rows.append((r, lab, DAYS.index(base)))
        footer = []
        for r in range(hr + 1, ws.max_row + 1):
            v = ws.cell(row=r, column=1).value
            if v and str(v).startswith("Generated on"):
                footer.append(str(v))
        info["footers"][ws.title] = footer
        for r, lab, dayidx in rows:
            if "(continued)" in lab:
                info["continued_rows"].setdefault(ws.title, []).append(lab)
            for col in range(2, 12):
                v = ws.cell(row=r, column=col).value
                if v is None:
                    continue
                info["cells_text"].append((ws.title, r, col, str(v)))
                rs, cs = span.get((r, col), (1, 1))
                if kind == "day":
                    day = DAYS.index(owner)
                    rowowner = lab
                else:
                    day = dayidx
                    rowowner = owner
                for blk in _split_blocks(v):
                    lines = [x for x in blk.split("\n")]
                    f = _blk_to_fact(kind, rowowner, day, col - 1, lines, ws.title)
                    if f is None:
                        continue
                    for k in range(cs):
                        facts.append(
                            Fact(
                                f.view,
                                f.owner,
                                f.day,
                                f.period + k,
                                f.cls,
                                f.code,
                                f.name,
                                f.label,
                                f.teachers,
                                f.hall,
                                f.raw,
                            )
                        )
    return facts, info


# The export option "Show the students' codes in tutorial cells" adds one last line such as
# "(AI3M3 AI5M3 AM3M5)" after the hall; it is not part of the course, teacher or hall lines.
CODES_LINE = re.compile(r"^\([A-Z0-9]+(?: [A-Z0-9]+)*\)$")


def _blk_to_fact(kind, owner, day, period, lines, title):
    """Turn one text block into a Fact with period=col-1 (1-based period index)."""
    if len(lines) > 1 and CODES_LINE.match(lines[-1].strip()):
        lines = lines[:-1]
    if kind == "class":
        cls = ""
        cl, rest = lines[0], lines[1:]
    else:
        cls = lines[0]
        cl, rest = lines[1] if len(lines) > 1 else "", lines[2:]
    pc = parse_course_line(cl)
    if not pc:
        return Fact(kind, owner, day, period, cls, "?", cl, "", "", "", "\n".join(lines))
    code, name, label = pc
    teachers = rest[0] if rest else ""
    hall = rest[1] if len(rest) > 1 else ""
    return Fact(kind, owner, day, period, cls, code, name, label, teachers, hall, "\n".join(lines))


def base_class(cls: str) -> str:
    """'M.Com Sem III, Section A' -> 'M.Com Sem III'."""
    return cls.split(", Section")[0].strip()
