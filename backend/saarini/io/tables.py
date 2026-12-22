"""Read spreadsheets into plain tables of strings: .xlsx, .xls, .ods (python-calamine) and .csv.

Depends on: python-calamine, csv (stdlib). Numbers that are whole come back as "60", not "60.0";
dates come back as ISO text. Very large sheets are cut at MAX_ROWS. A workbook sheet whose used
area reaches past MAX_SHEET_ROWS x MAX_SHEET_COLS (one stray cell far away is enough) is refused
before it is read, because reading it would build millions of cells.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, time

from python_calamine import CalamineWorkbook

from saarini.messages import msg

MAX_ROWS = 20_000
MAX_COLS = 60
MAX_SHEET_ROWS = 20_000  # a workbook sheet larger than this is refused, not cut
MAX_SHEET_COLS = 80


class SheetTooLarge(ValueError):
    """A plain message for the person who chose the file."""


@dataclass
class Sheet:
    name: str
    rows: list[list[str]]


def cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _trim(rows: list[list[str]]) -> list[list[str]]:
    rows = [r[:MAX_COLS] for r in rows[:MAX_ROWS]]
    while rows and not any(c.strip() for c in rows[-1]):
        rows.pop()
    width = max((len(r) for r in rows), default=0)
    while width and not any(len(r) >= width and r[width - 1].strip() for r in rows):
        width -= 1
    return [(r + [""] * width)[:width] for r in rows]


def read_csv(data: bytes) -> list[Sheet]:
    text = data.decode("latin-1")  # never fails; replaced below by a better guess
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = csv.excel_tab if text.count("\t") > text.count(",") else csv.excel
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    return [Sheet("Sheet1", _trim(rows))]


def read_workbook(data: bytes) -> list[Sheet]:
    wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
    sheets = []
    for name in wb.sheet_names:
        sheet = wb.get_sheet_by_name(name)
        end = sheet.end  # (last row, last column), counted from 0; None for an empty sheet
        rows, cols = (end[0] + 1, end[1] + 1) if end else (0, 0)
        if rows > MAX_SHEET_ROWS or cols > MAX_SHEET_COLS:
            raise SheetTooLarge(
                msg(
                    "sheet_too_large",
                    rows=rows,
                    cols=cols,
                    max_rows=MAX_SHEET_ROWS,
                    max_cols=MAX_SHEET_COLS,
                )
            )
        raw = sheet.to_python(skip_empty_area=False)
        sheets.append(Sheet(name, _trim([[cell_text(c) for c in row] for row in raw])))
    return sheets


def read_any(filename: str, data: bytes) -> list[Sheet]:
    """Raises ValueError with a plain message when the file can't be read."""
    lower = filename.lower()
    try:
        if lower.endswith((".csv", ".tsv", ".txt")):
            return read_csv(data)
        if lower.endswith((".xlsx", ".xlsm", ".xls", ".ods")):
            return read_workbook(data)
    except SheetTooLarge:
        raise
    except Exception as exc:  # calamine raises many kinds; report one plain message
        raise ValueError(
            "This file could not be read. Save it again from Excel and retry."
        ) from exc
    raise ValueError("Choose an Excel (.xlsx, .xls), OpenDocument (.ods) or CSV file.")
