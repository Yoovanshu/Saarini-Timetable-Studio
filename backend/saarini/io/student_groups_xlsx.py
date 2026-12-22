"""Write a student-groups `Report` (domain.student_groups) to an Excel workbook.

Depends on: openpyxl, io.theme, domain.student_groups. Sheets: "Read me" (what the file is, the
rules, the checks, privacy), one "Students" sheet per class (one row per student, a pair of columns
per course part: the group, then its day and time), "Groups", "Differences" and "Not matched".
The file holds student names and roll numbers: it is built in memory and handed over, never kept.
"""

from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from saarini.domain.elective_match import CAUSES
from saarini.domain.student_groups import KIND_WORD, Report
from saarini.io.theme import colour
from saarini.messages import msg

FONT = "Calibri"
# the "Kind" column of Not matched: no groups / answer replaced by another row / given groups but see why
KINDS = {"not_matched": "Not matched", "replaced": "Replaced", "note": "Note"}


def reason_counts(s: dict[str, int]) -> list[tuple[str, int]]:
    """(reason label, rows) for every reason with at least one not-matched row: counts only."""
    out = []
    for c in (*CAUSES, ""):
        n = s.get(f"not_matched_{c or 'other'}", 0)
        if n:
            out.append((msg(f"cause_{c or 'other'}"), n))
    return out


def _reason_lines(s: dict[str, int]) -> list[tuple[str, str]]:
    got = reason_counts(s)
    lines = (
        [(msg("sg_rm_by_reason", text="; ".join(f"{t} {n}" for t, n in got)), "")] if got else []
    )
    if s.get("subjects_near", 0):
        lines.append((msg("sg_rm_near", n=s["subjects_near"]), ""))
    return lines


def _put(
    ws: Worksheet, row: int, col: int, value: Any, *, bold: bool = False, fill: str = ""
) -> None:
    cell = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str):
        cell.data_type = "s"  # never let a name starting with "=" become a formula
    cell.font = Font(name=FONT, bold=bold)
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    cell.alignment = Alignment(vertical="top", wrap_text=True)


def _table(ws: Worksheet, headers: list[str], rows: list[list[Any]], widths: list[int]) -> None:
    head = colour("p-100")
    for c, h in enumerate(headers, start=1):
        _put(ws, 1, c, h, bold=True, fill=head)
    for r, row in enumerate(rows, start=2):
        for c, v in enumerate(row, start=1):
            _put(ws, r, c, v)
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"


def _sheet_name(text: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "-", text).strip()[:31] or "Sheet"
    name, n = base, 2
    while name.lower() in used:
        tail = f" ({n})"
        name = base[: 31 - len(tail)] + tail
        n += 1
    used.add(name.lower())
    return name


def _read_me(ws: Worksheet, report: Report, timetable: str, limit: int) -> None:
    s = report.summary
    read, given = s.get("students_read", 0), s.get("matched", 0)
    total = f"{read} = {given} + {s.get('not_matched', 0)} + {s.get('replaced', 0)}"
    lines: list[tuple[str, str]] = [
        (msg("sg_rm_title"), "title"),
        (msg("sg_rm_timetable", name=timetable) if timetable else "", ""),
        ("", ""),
        (msg("sg_rm_private"), "bold"),
        (msg("sg_rm_private_body"), ""),
        ("", ""),
    ]
    if s.get("students_with_unplaced_sessions", 0):
        lines += [
            (
                msg(
                    "sg_rm_incomplete",
                    students=s["students_with_unplaced_sessions"],
                    sessions=s.get("sessions_unplaced", 0),
                ),
                "bold",
            ),
            ("", ""),
        ]
    lines += [
        (msg("sg_rm_what_h"), "bold"),
        (msg("sg_rm_what"), ""),
        ("", ""),
        (msg("sg_rm_how_h"), "bold"),
        (msg("sg_rm_seat_rule"), ""),
        (msg("sg_rm_uncut"), ""),
        (msg("sg_rm_same"), ""),
        (msg("sg_rm_other"), ""),
        ("", ""),
        (msg("sg_rm_checks_h"), "bold"),
        (msg("sg_rm_checks", limit=limit), ""),
        (msg("sg_rm_read", n=read), ""),
        (
            msg(
                "sg_rm_given",
                n=given,
                doc=s.get("matched_doc", 0),
                other=s.get("matched_other_college", 0),
            ),
            "",
        ),
        (msg("sg_rm_not_matched", n=s.get("not_matched", 0)), ""),
        *_reason_lines(s),
        (msg("sg_rm_replaced", n=s.get("replaced", 0)), ""),
        (msg("sg_rm_reconcile", text=total), ""),
        (msg("sg_rm_checked", n=s.get("students_checked", 0)), ""),
        (msg("sg_rm_clashes", n=s.get("clashes", 0)), "bold"),
        (
            msg(
                "sg_rm_unplaced",
                n=s.get("students_with_unplaced_sessions", 0),
                sessions=s.get("sessions_unplaced", 0),
            ),
            "",
        ),
        (msg("sg_rm_group_problems", n=s.get("group_problems", 0)), ""),
        (
            msg("sg_rm_groups", n=s.get("groups", 0), over=s.get("groups_over_limit", 0)),
            "",
        ),
        (msg("sg_rm_differences", n=s.get("differences", 0)), ""),
        (msg("sg_rm_notes", n=s.get("college_unrecognised", 0)), ""),
        ("", ""),
        (msg("sg_rm_notcover_h"), "bold"),
        (msg("sg_rm_notcover"), ""),
        ("", ""),
        (msg("sg_rm_colleges_h"), "bold"),
    ]
    row = 0
    for text, style in lines:
        row += 1
        _put(ws, row, 1, text, bold=style in ("bold", "title"))
        if style == "title":
            ws.cell(row=row, column=1).font = Font(name=FONT, bold=True, size=16)
    verdict = {
        "doc": msg("sg_rm_college_doc"),
        "other": msg("sg_rm_college_other"),
        "unrecognised": msg("sg_rm_college_unrecognised"),
    }
    for name, (n, how) in sorted(report.colleges.items()):
        row += 1
        _put(ws, row, 1, f"{name}: {n} ({verdict.get(how, how)})")
    ws.column_dimensions["A"].width = 120


def to_xlsx(report: Report, timetable: str = "", tutorial_max: int = 30) -> bytes:
    wb = Workbook()
    read_me = wb.active
    assert read_me is not None
    read_me.title = "Read me"
    _read_me(read_me, report, timetable, tutorial_max)
    used = {"read me", "groups", "differences", "not matched"}
    for block in report.blocks:
        ws = wb.create_sheet(_sheet_name(block.name, used))
        headers = [
            "Roll no.",
            "Name",
            "College",
            "Section",
            "Track",
            "Electives",
            "Elective names",
            "Combination code",
            "Group A or B (practical)",
            "Clash check",
            "Group check",
        ]
        widths = [14, 26, 24, 9, 9, 14, 40, 16, 20, 40, 30]
        for col in block.columns:
            headers += [
                f"{col.course}: {KIND_WORD.get(col.kind, col.kind)} group",
                f"{col.course}: {KIND_WORD.get(col.kind, col.kind)} day and time",
            ]
            widths += [24, 28]
        rows: list[list[Any]] = []
        for ln in block.lines:
            row: list[Any] = [
                ln.roll,
                ln.name,
                ln.college,
                ln.section,
                ln.track,
                ln.electives,
                ln.elective_names,
                ln.code,
                ln.letters,
                ln.clash,
                ln.group_check,
            ]
            for col in block.columns:
                g, w = ln.cells.get(col.key, ("", ""))
                row += [g, w]
            rows.append(row)
        _table(ws, headers, rows, widths)
        ws.freeze_panes = "C2"
    ws = wb.create_sheet("Groups")
    _table(
        ws,
        [
            "Class",
            "Course",
            "Part",
            "Group",
            "Group A or B",
            "Day and time",
            "Size in the app",
            "Students found",
            "Note",
        ],
        [
            [
                g.class_name,
                g.course,
                KIND_WORD.get(g.kind, g.kind),
                g.group,
                g.letter,
                g.when,
                g.app_size,
                g.found,
                g.note,
            ]
            for g in report.groups
        ],
        [22, 34, 11, 26, 12, 40, 14, 14, 40],
    )
    ws = wb.create_sheet("Differences")
    if report.differences:
        _table(
            ws,
            [
                "Class",
                "Code or section",
                "DOC students in the app",
                "DOC students on the sheet",
                "Other-college students on the sheet",
                "What it means",
            ],
            [
                [d.class_name, d.what, d.app_size, d.doc, d.other, d.note]
                for d in report.differences
            ],
            [22, 28, 14, 16, 18, 70],
        )
    else:
        _table(
            ws,
            ["Result"],
            [[msg("sg_rm_no_diff")]],
            [80],
        )
    ws = wb.create_sheet("Not matched")
    if report.not_matched:
        _table(
            ws,
            [
                "Roll no.",
                "Name",
                "College",
                "Class",
                "Section on the sheet",
                "Electives on the sheet",
                "Kind",
                "Why",
            ],
            [
                [
                    n.roll,
                    n.name,
                    n.college,
                    n.class_name,
                    n.sheet_section,
                    n.sheet_electives,
                    KINDS.get(n.kind, n.kind),
                    n.reason,
                ]
                for n in report.not_matched
            ],
            [14, 26, 24, 22, 12, 30, 20, 90],
        )
        counts = reason_counts(report.summary)
        if counts:  # how many rows per reason (counts only), beside the list
            _put(ws, 1, 10, msg("sg_nm_reasons_h"), bold=True, fill=colour("p-100"))
            _put(ws, 1, 11, msg("sg_nm_reasons_n"), bold=True, fill=colour("p-100"))
            for r, (label, n) in enumerate(counts, start=2):
                _put(ws, r, 10, label)
                _put(ws, r, 11, n)
            ws.column_dimensions["J"].width = 30
            ws.column_dimensions["K"].width = 8
    else:
        _table(ws, ["Result"], [[msg("sg_rm_all_matched")]], [60])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
