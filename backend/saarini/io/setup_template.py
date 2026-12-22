"""The pre-filled setup workbook: one Excel file the office downloads, fills in and uploads.

Depends on: openpyxl, io.{workbook,templates,theme}, db.models. Every tab carries the importer's
own label as its name and is filled from the current state of the term, so the file always
reflects what is in Saarini (the Course plan and Teacher allocation tabs are drafted for every class
that has no rows yet).
Dropdowns point at a hidden Lists sheet by range, which avoids Excel's 255-character limit, and
they never reject a value, so pasting stays free: the importer does the real checking.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Cohort, Course, Hall, Teacher
from saarini.io.importing.specs import SPECS
from saarini.io.importing.structure_import import STRUCT_SPECS, trim_unused
from saarini.io.templates import _header, _typed
from saarini.io.theme import colour
from saarini.io.workbook import LABELS, columns, export_rows

TABS = [
    "programmes",
    "halls",
    "teachers",
    "courses",
    "classes",
    "elective_options",
    "student_choices",
    "combinations",
    "course_plan",
    "teacher_allocation",
    "teacher_availability",
    "hall_availability",
]
OPTIONAL = {"teacher_availability", "hall_availability"}
# list name -> column on the hidden Lists sheet
LIST_COLUMN = {"courses": "A", "classes": "B", "teachers": "C", "halls": "D", "tracks": "E"}
# (tab, column key) -> list the dropdown offers
DROPDOWNS = {
    ("elective_options", "course"): "courses",
    ("classes", "lectures_with"): "classes",
    ("classes", "tutorial_halls"): "halls",
    ("combinations", "track"): "tracks",
    ("student_choices", "track"): "tracks",
    ("course_plan", "course"): "courses",
    ("course_plan", "classes"): "classes",
    ("teacher_allocation", "course"): "courses",
    ("teacher_allocation", "class"): "classes",
    ("teacher_allocation", "teachers"): "teachers",
}
START_STEPS = [
    "1. Fill Halls, Teachers, Courses, Classes and Elective options. Some are already filled in.",
    "   In Courses give every course its Programme, its Semester and its L-T-P (lecture, tutorial and",
    "   practical periods a week). A practical period is one class a week for each of Group A and Group B.",
    "2. Student numbers: paste your Google Form results into Student choices, or fill Combinations.",
    '   Don\'t have final lists yet? Fill "Students enrolled" in Elective options. You will get the lecture',
    "   timetable now and tutorials later.",
    "3. Upload this file in Import / Export.",
    "4. Download it again. Course plan and Teacher allocation are drafted for every class that has no",
    "   rows yet, from the Programme and Semester of the courses. This works for any programme.",
    "5. Check them, type in teacher names, upload again.",
    "6. Press Generate.",
    "You can paste into any tab, leave any tab empty, and upload as often as you like. Each upload",
    "shows a preview, makes a backup and can be undone.",
]
TAB_HELP = {
    "programmes": "The programmes (for example MBA, M.Com 2-year and M.Com 1-year).",
    "halls": "Your halls and their seats.",
    "teachers": "Everyone who teaches.",
    "courses": "Every course, with its Programme, Semester, credits and periods (L-T-P fills the three period columns).",
    "classes": "Each class, its sections and numbers, the class whose lectures it attends, its tutorial halls and its Structure.",
    "elective_options": "The electives running this term, with the final number of students for each.",
    "student_choices": "Paste the Google Form results here (use this OR Combinations).",
    "combinations": "Student codes with their numbers and track (use this OR Student choices).",
    "course_plan": "The subjects of each class: which classes sit together, who attends, how the lecture is divided, and its tutorial and practical periods. Drafted from the courses.",
    "teacher_allocation": "Who teaches each lecture group and which teachers take the tutorials.",
    "teacher_availability": "Optional: times a teacher cannot or would rather not teach.",
    "hall_availability": "Optional: times a hall is not available.",
}


def _lists(session: Session, term_id: int) -> dict[str, list[str]]:
    return {
        "courses": [
            c.code or c.name
            for c in session.scalars(
                select(Course).where(Course.is_active.is_(True)).order_by(Course.code)
            )
        ],
        "classes": [
            c.display_name
            for c in session.scalars(
                select(Cohort).where(Cohort.term_id == term_id).order_by(Cohort.id)
            )
        ],
        "teachers": [
            t.full_name for t in session.scalars(select(Teacher).order_by(Teacher.full_name))
        ],
        "halls": [h.name for h in session.scalars(select(Hall).order_by(Hall.name))],
        "tracks": ["Track 1", "Track 2", "Track 3"],
    }


def _dropdowns(ws: Worksheet, tab: str, cols: Sequence[object]) -> None:
    for i, col in enumerate(cols, start=1):
        key = getattr(col, "key", "")
        listed = list(getattr(col, "choices", ()))
        letter = get_column_letter(i)
        if (tab, key) in DROPDOWNS:
            source = LIST_COLUMN[DROPDOWNS[(tab, key)]]
            formula = f"=Lists!${source}$2:${source}$500"
        elif listed:
            formula = '"' + ",".join(o.replace(",", " ") for o in listed) + '"'
        else:
            continue
        dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=False)
        dv.add(f"{letter}2:{letter}2000")
        ws.add_data_validation(dv)


def build_setup_template(session: Session, term_id: int, notes: Sequence[str] = ()) -> bytes:
    wb = Workbook()
    start = wb.active
    assert start is not None
    start.title = "Start here"
    start["A1"] = "Saarini: term setup workbook"
    start["A1"].font = Font(bold=True, size=14, color=colour("ink"))
    row = 3
    for line in [*START_STEPS, "", *notes]:
        start.cell(row=row, column=1, value=line)
        row += 1
    row += 1
    start.cell(row=row, column=1, value="The tabs").font = Font(bold=True)
    for tab in TABS:
        row += 1
        optional = " (optional)" if tab in OPTIONAL else ""
        start.cell(row=row, column=1, value=f"{LABELS[tab]}{optional}: {TAB_HELP[tab]}")
    row += 2
    start.cell(
        row=row,
        column=1,
        value="Student numbers: use Student choices or Combinations. Use one of these.",
    )
    start.column_dimensions["A"].width = 120
    for r in start.iter_rows():
        for cell in r:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    examples: list[tuple[str, list[str], list[list[str]]]] = []
    for tab in TABS:
        ws = wb.create_sheet(LABELS[tab][:31])
        cols = columns(tab)
        data = export_rows(session, tab, term_id) if tab != "student_choices" else []
        cols, data = trim_unused(tab, cols, data)
        _header(ws, cols, mark_required=True)
        for r in data:
            ws.append([_typed(v) if isinstance(v, str) else v for v in r])
        _dropdowns(ws, tab, cols)
        spec = STRUCT_SPECS.get(tab) or SPECS.get(tab)
        sample = spec.examples if spec is not None else []
        examples.append((LABELS[tab], [c.label for c in cols], [list(e) for e in sample]))

    ex = wb.create_sheet("Examples")
    ex.cell(
        row=1, column=1, value="Made-up rows to show the shape of each tab. Not imported."
    ).font = Font(italic=True)
    r = 3
    for label, header, rows in examples:
        ex.cell(row=r, column=1, value=label).font = Font(bold=True, size=12)
        r += 1
        for i, h in enumerate(header, start=1):
            ex.cell(row=r, column=i, value=h).font = Font(bold=True)
        for sample in rows:
            r += 1
            for i, v in enumerate(sample, start=1):
                ex.cell(row=r, column=i, value=v)
        r += 2

    lists = wb.create_sheet("Lists")
    for name, letter in LIST_COLUMN.items():
        lists[f"{letter}1"] = name
    for name, values in _lists(session, term_id).items():
        for i, v in enumerate(values, start=2):
            lists[f"{LIST_COLUMN[name]}{i}"] = v
    lists.sheet_state = "hidden"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
