"""Excel templates and list exports for importable entities.

A template has three sheets: Instructions, the entity sheet (headers with notes and dropdowns)
and Example (synthetic rows). An export has the entity sheet filled with current data, in the
same columns, so it can be edited in Excel and imported back.
Depends on: openpyxl, io.theme, io.importing.columns.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from saarini.io.importing.columns import Column
from saarini.io.theme import colour

REQUIRED_MARK = "✱ "


def _header(ws: Worksheet, columns: Sequence[Column], mark_required: bool) -> None:
    fill = PatternFill("solid", fgColor=colour("primary-tint-strong"))
    for i, col in enumerate(columns, start=1):
        cell = ws.cell(
            row=1,
            column=i,
            value=(REQUIRED_MARK if mark_required and col.required else "") + col.label,
        )
        cell.font = Font(bold=True, color=colour("text"))
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")
        if col.help:
            cell.comment = Comment(col.help, "Saarini")
        ws.column_dimensions[get_column_letter(i)].width = max(14, min(40, len(col.label) + 6))
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 22


def _dropdowns(
    ws: Worksheet, columns: Sequence[Column], choices: dict[str, list[str]], rows: int = 2000
) -> None:
    for i, col in enumerate(columns, start=1):
        options = list(col.choices) or choices.get(col.key, [])
        if not options:
            continue
        joined = ",".join(o.replace(",", " ") for o in options)
        if len(joined) > 250:  # Excel limit for inline lists
            continue
        dv = DataValidation(
            type="list", formula1=f'"{joined}"', allow_blank=True, showErrorMessage=False
        )
        letter = get_column_letter(i)
        dv.add(f"{letter}2:{letter}{rows}")
        ws.add_data_validation(dv)


def build_template(
    label: str,
    columns: Sequence[Column],
    instructions: Sequence[str],
    examples: Sequence[Sequence[str]],
    choices: dict[str, list[str]] | None = None,
) -> bytes:
    choices = choices or {}
    wb = Workbook()
    info = wb.active
    assert info is not None
    info.title = "Instructions"
    info["A1"] = f"{label}: import template"
    info["A1"].font = Font(bold=True, size=14, color=colour("ink"))
    r = 3
    for line in [
        *instructions,
        f"Fill in the '{label}' sheet, one row per item. Columns marked ✱ are required.",
        "Keep the header row. Extra columns are ignored; you can match columns while importing.",
        "The Example sheet shows made-up rows. It is not imported.",
    ]:
        info.cell(row=r, column=1, value=f"• {line}")
        r += 1
    r += 1
    for c, title in enumerate(("Column", "Required", "What to enter"), start=1):
        cell = info.cell(row=r, column=c, value=title)
        cell.font = Font(bold=True)
    for col in columns:
        r += 1
        info.cell(row=r, column=1, value=col.label)
        info.cell(row=r, column=2, value="Yes" if col.required else "")
        hint = col.help or (f"One of: {', '.join(col.choices)}" if col.choices else "")
        info.cell(row=r, column=3, value=hint)
    info.column_dimensions["A"].width = 26
    info.column_dimensions["B"].width = 10
    info.column_dimensions["C"].width = 80

    sheet = wb.create_sheet(label[:31])
    _header(sheet, columns, mark_required=True)
    _dropdowns(sheet, columns, choices)
    example = wb.create_sheet("Example")
    _header(example, columns, mark_required=True)
    for row in examples:
        example.append(list(row))
    wb.active = 1
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_export(label: str, columns: Sequence[Column], rows: Sequence[Sequence[str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = label[:31]
    _header(ws, columns, mark_required=False)
    for row in rows:
        ws.append([_typed(v) for v in row])
    ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _typed(v: str) -> object:
    """Write whole numbers as numbers so Excel sums and sorts them."""
    if v and v.isdigit() and len(v) < 10 and not v.startswith("0"):
        return int(v)
    return v
