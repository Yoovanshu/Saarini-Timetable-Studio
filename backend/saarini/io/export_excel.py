"""Write timetable pages (domain.export_doc) to an Excel workbook (spec 13, Appendix B).

Depends on: openpyxl, io.theme, domain.export_doc. One sheet per page. Grid sheets: merged
header lines, title and heading rows inside the border, a row of period times ("8:25-9:20"),
day (or hall) rows, merged cells for doubles (or repeated cells), wrapped text, borders, frozen
panes, landscape print setup that fits each page on one sheet of paper, repeated header rows,
footnotes, a course legend (class sheets), and the signatory block on the right. A sheet name is
at most 31 characters and never cuts a word or a semester number ("MBA (Business Analytics) Sem
III" is "MBA BA Sem III"); two that would be alike get a number in brackets.
"""

from __future__ import annotations

import io
import re
import textwrap

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from saarini.domain.export_doc import (
    CODES_HEADER,
    Cell,
    CellItem,
    ExportInput,
    GridPage,
    Options,
    Page,
    TablePage,
    codes_size,
)
from saarini.io.theme import category, colour

THIN = Side(style="thin", color="000000")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="center", horizontal="center")
FONT = "Calibri"  # safe everywhere Excel or LibreOffice runs
COL_WIDTH = 17  # a period column, in Excel width units (characters of the 11 pt default font)
MAX_ROW = 409.0  # points: the tallest row Excel allows
MIN_ROW = 42.0
PAD = 4.0  # points of space above and below the text of a cell
CODES_WIDTH = 45  # the list view's "Student codes" column, which wraps


def _line_height(font_size: float) -> float:
    return max(11.0, font_size * 1.5)


def _chars_per_line(width_units: float, font_size: float) -> int:
    """How many characters of the font fit on a line of a cell `width_units` wide (a little
    fewer than the average, because a line breaks at a word)."""
    return max(4, int(width_units * 11.0 / font_size * 0.9))


def _item_lines(item: CellItem, width: float, size: float) -> int:
    """The lines a session takes once wrapped in a cell `width` wide: each of its lines wraps on
    its own, and so does the codes line (in its smaller text, which holds a few more characters;
    it is counted like a line of the cell text, so the row is never too short)."""
    chars = _chars_per_line(width, size)
    n = sum(max(1, len(textwrap.wrap(line, chars) or [""])) for line in item.lines)
    if item.codes:
        small = _chars_per_line(width, codes_size(size))
        n += max(1, len(textwrap.wrap(item.codes, small) or [""]))
    return n


def _chunks(items: list[CellItem], width: float, size: float, room: int) -> list[list[CellItem]]:
    """Cut a cell's sessions into groups that each fit `room` lines (a blank line between two
    sessions); a session is never cut itself."""
    out: list[list[CellItem]] = [[]]
    used = 0
    for it in items:
        n = _item_lines(it, width, size)
        extra = 1 if out[-1] else 0
        if out[-1] and used + extra + n > room:
            out.append([])
            used, extra = 0, 0
        out[-1].append(it)
        used += extra + n
    return out


def _spread(page: GridPage, opts: Options) -> GridPage:
    """The page with every row tall enough for its text. A row whose crowded cell would be taller
    than Excel allows (409 points) continues on extra rows labelled "(continued)" directly below
    it, so that no session is ever hidden (the PDF does the same across pages)."""
    room = int((MAX_ROW - PAD) // _line_height(opts.font_size))
    chunked: dict[int, list[tuple[Cell, list[list[CellItem]]]]] = {}
    for cell in page.cells:
        width = COL_WIDTH * cell.span
        chunked.setdefault(cell.row, []).append(
            (cell, _chunks(cell.items, width, opts.font_size, room))
        )
    labels: list[str] = []
    cells: list[Cell] = []
    base = 0
    for r, label in enumerate(page.row_labels):
        parts = max((len(ch) for _c, ch in chunked.get(r, [])), default=1)
        for j in range(parts):
            labels.append(label if j == 0 else f"{label} (continued)")
        for cell, ch in chunked.get(r, []):
            for j, items in enumerate(ch):
                cells.append(Cell(base + j, cell.col, cell.span, items))
        base += parts
    return GridPage(
        page.view, page.key, page.heading, labels, page.columns, cells, page.footnotes, page.legend
    )


def _cell_text(items: list[CellItem], opts: Options) -> str | CellRichText:
    """What a grid cell holds: its sessions, one blank line between two. A session with a codes line
    ends with it in a smaller font, so the cell is rich text then; every other cell is plain."""
    if not any(it.codes for it in items):
        return "\n\n".join("\n".join(it.lines) for it in items)
    base = InlineFont(rFont=FONT, sz=opts.font_size)
    small = InlineFont(rFont=FONT, sz=codes_size(opts.font_size))
    runs: list[TextBlock | str] = []
    for n, it in enumerate(items):
        head = ("\n\n" if n else "") + "\n".join(it.lines)
        runs.append(TextBlock(base, head + ("\n" if it.codes else "")))
        if it.codes:
            runs.append(TextBlock(small, it.codes))
    return CellRichText(runs)


def _row_height(cells: list[Cell], opts: Options) -> float:
    """The points a row needs for the tallest of its cells (never above Excel's limit)."""
    lines = 0
    for cell in cells:
        width = COL_WIDTH * cell.span
        n = sum(_item_lines(it, width, opts.font_size) for it in cell.items)
        n += max(0, len(cell.items) - 1)
        lines = max(lines, n)
    return min(MAX_ROW, max(MIN_ROW, lines * _line_height(opts.font_size) + PAD))


SHEET_MAX = 31  # Excel's longest sheet name
_SMALL_WORDS = {"and", "of", "the", "for", "in", "&"}
_TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "shri", "smt", "sh", "km"}


def _acronym(words: str) -> str:
    """'Business Analytics' -> 'BA', 'Human Resource Management' -> 'HRM', '1 Year' -> '1Y'; one
    word stays as it is."""
    parts = [t for t in re.split(r"[\s/&-]+", words) if t and t.lower() not in _SMALL_WORDS]
    if len(parts) < 2:
        return " ".join(parts)
    return "".join(t if t.isdigit() else t[0].upper() for t in parts)


def _fit_name(name: str, limit: int = SHEET_MAX) -> str:
    """The name as it is when it fits; else the shortest change that makes it fit: the words in
    brackets become their initials ("MBA (Business Analytics) Sem III" -> "MBA BA Sem III"), then
    small words go, then the words are cut to their initial from the left (a title and the last
    words, the semester, stay whole), then words go from the end. A word is never cut in half and
    the last word (the semester number of a class) is never touched."""
    name = " ".join(name.split())
    if len(name) <= limit:
        return name
    name = " ".join(re.sub(r"\(([^)]*)\)", lambda m: _acronym(m.group(1)), name).split())
    if len(name) <= limit:
        return name
    tokens = name.split()
    k = 2 if len(tokens) > 2 and tokens[-2].lower().startswith(("sem", "term", "year")) else 1
    tail = tokens[-k:]
    head = [t for t in tokens[:-k] if t.lower() not in _SMALL_WORDS] or tokens[:1]

    def joined() -> str:
        return " ".join([*head, *tail])

    for i, word in enumerate(head):
        if len(joined()) <= limit:
            break
        letters = re.sub(r"[^A-Za-z0-9]", "", word)
        if word.lower().rstrip(".") not in _TITLES and len(letters) > 1:
            head[i] = f"{letters[0].upper()}."
    while len(joined()) > limit and len(head) > 1:
        head.pop()
    return joined()[:limit].rstrip()


def _sheet_name(key: str, used: set[str]) -> str:
    """A sheet name Excel accepts (at most 31 characters, no [ ] : * ? / \\), short without
    cutting a word or a semester number, and different from every earlier one (a number in
    brackets tells two that would be alike apart)."""
    base = re.sub(r"[\[\]:*?/\\]", "-", key).strip().strip("'") or "Sheet"
    name, n = _fit_name(base), 2
    while name.lower() in used:
        suffix = f" ({n})"
        name = _fit_name(base, SHEET_MAX - len(suffix)) + suffix
        n += 1
    used.add(name.lower())
    return name


def _grid(ws: Worksheet, page: GridPage, inp: ExportInput, opts: Options) -> None:
    page = _spread(page, opts)
    # columns: A = day/hall labels; then one per period (plus thin break columns if asked)
    col_of: dict[int, int] = {}
    breaks: list[int] = []
    c = 2
    for i, p in enumerate(page.columns):
        col_of[i] = c
        c += 1
        if opts.show_breaks and p.hard_break_after and i < len(page.columns) - 1:
            breaks.append(c)
            c += 1
    last_col = c - 1
    size = opts.font_size + 2
    r = 1

    def full_row(text: str, bold: bool = True, big: bool = False) -> None:
        nonlocal r
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last_col)
        cell = ws.cell(row=r, column=1, value=text)
        cell.font = Font(name=FONT, bold=bold, size=size + (4 if big else 2))
        cell.alignment = Alignment(horizontal="center", vertical="center")
        r += 1

    for i, line in enumerate(inp.header_lines):
        full_row(line, big=i == 0)
    full_row(inp.title + (" (DRAFT)" if inp.is_draft else ""))
    full_row(page.heading)
    head_end = r
    ws.cell(row=r, column=1, value="")
    for i, p in enumerate(page.columns):
        cell = ws.cell(row=r, column=col_of[i], value=p.time_label())
        cell.font = Font(name=FONT, bold=True, size=size)
        cell.alignment = WRAP
    ws.row_dimensions[r].height = 18
    time_row = r
    r += 1
    first_data = r
    for idx, label in enumerate(page.row_labels):
        cell = ws.cell(row=r + idx, column=1, value=label)
        cell.font = Font(name=FONT, bold=True, size=size)
        cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
    for cell_def in page.cells:
        row = first_data + cell_def.row
        col = col_of[cell_def.col]
        text = _cell_text(cell_def.items, opts)
        if cell_def.span > 1:
            end = col_of[cell_def.col + cell_def.span - 1]
            ws.merge_cells(start_row=row, start_column=col, end_row=row, end_column=end)
        cell = ws.cell(row=row, column=col, value=text)
        cell.font = Font(name=FONT, size=opts.font_size)
        cell.alignment = WRAP
        if opts.colour and cell_def.items:
            cell.fill = PatternFill("solid", fgColor=category(cell_def.items[0].colour, "tint"))
    last_row = first_data + len(page.row_labels) - 1
    for rr in range(head_end - (len(inp.header_lines) + 2), last_row + 1):
        for cc in range(1, last_col + 1):
            ws.cell(row=rr, column=cc).border = BOX
    for b in breaks:
        for rr in range(time_row, last_row + 1):
            ws.cell(row=rr, column=b).fill = PatternFill("solid", fgColor=colour("n-200"))
        ws.column_dimensions[get_column_letter(b)].width = 2
    for idx in range(len(page.row_labels)):
        ws.row_dimensions[first_data + idx].height = _row_height(
            [c for c in page.cells if c.row == idx], opts
        )
    ws.column_dimensions["A"].width = 14 if page.view != "day" else 18
    for i in range(len(page.columns)):
        ws.column_dimensions[get_column_letter(col_of[i])].width = COL_WIDTH

    r = last_row + 2
    for n, note in enumerate(page.footnotes, 1):
        ws.cell(row=r, column=1, value=f"[{n}] {note}").font = Font(name=FONT, size=opts.font_size)
        r += 1
    if page.legend:
        r += 1
        for j, h in enumerate(("Course code", "Course", "Teachers")):
            cell = ws.cell(row=r, column=1 + j * 2 if j else 1, value=h)
            cell.font = Font(name=FONT, bold=True, size=opts.font_size)
        r += 1
        for code, course, teachers in page.legend:
            ws.cell(row=r, column=1, value=code).font = Font(name=FONT, size=opts.font_size)
            ws.cell(row=r, column=3, value=course).font = Font(name=FONT, size=opts.font_size)
            ws.cell(row=r, column=5, value=teachers).font = Font(name=FONT, size=opts.font_size)
            r += 1
    r += 1
    if opts.footer_extras:
        ws.cell(
            row=r, column=1, value=f"Generated on {inp.generated_on}, {inp.version_label}"
        ).font = Font(name=FONT, size=opts.font_size, italic=True)
    sig_col = max(2, last_col - 2)
    for k, line in enumerate(inp.signatory_lines):
        ws.merge_cells(start_row=r + k, start_column=sig_col, end_row=r + k, end_column=last_col)
        cell = ws.cell(row=r + k, column=sig_col, value=line)
        cell.font = Font(name=FONT, size=size, bold=k == 0)
        cell.alignment = Alignment(horizontal="center")

    ws.freeze_panes = f"B{first_data}"
    ws.print_title_rows = f"1:{time_row}"
    _print_setup(ws, opts, one_page=page.view in ("hall", "class", "teacher"))
    if inp.is_draft and ws.oddHeader is not None:
        ws.oddHeader.center.text = "DRAFT"  # type: ignore[union-attr]


def _table(ws: Worksheet, page: TablePage, inp: ExportInput, opts: Options) -> None:
    ws.cell(row=1, column=1, value=page.heading).font = Font(name=FONT, bold=True, size=13)
    ws.cell(row=2, column=1, value=f"{inp.title} · {inp.version_label}").font = Font(
        name=FONT, size=10
    )
    fill = PatternFill("solid", fgColor=colour("primary-tint-strong"))
    for j, h in enumerate(page.header, 1):
        cell = ws.cell(row=4, column=j, value=h)
        cell.font = Font(name=FONT, bold=True)
        cell.fill = fill
        cell.border = BOX
    # the students' codes are long: that column wraps over as many lines as it needs (never cut)
    wrapped = page.header.index(CODES_HEADER) + 1 if CODES_HEADER in page.header else 0
    for i, row in enumerate(page.rows, 5):
        for j, v in enumerate(row, 1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.border = BOX
            if j == wrapped:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        if wrapped and row[wrapped - 1]:
            lines = len(textwrap.wrap(str(row[wrapped - 1]), _chars_per_line(CODES_WIDTH, 11)))
            ws.row_dimensions[i].height = max(15.0, lines * 15.0 + 2)
    for j, h in enumerate(page.header, 1):
        width = max([len(h)] + [len(str(row[j - 1])) for row in page.rows[:500]])
        ws.column_dimensions[get_column_letter(j)].width = (
            CODES_WIDTH if j == wrapped else min(60, max(10, width + 2))
        )
    ws.freeze_panes = "A5"
    if page.rows:
        ws.auto_filter.ref = f"A4:{get_column_letter(len(page.header))}{4 + len(page.rows)}"
    ws.print_title_rows = "4:4"
    _print_setup(ws, opts, one_page=False)


def _print_setup(ws: Worksheet, opts: Options, one_page: bool) -> None:
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3 if opts.paper == "A3" else ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if one_page else 0
    if ws.sheet_properties.pageSetUpPr is not None:
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.print_options.horizontalCentered = True


def write_workbook(pages: list[Page], inp: ExportInput, opts: Options) -> bytes:
    wb = Workbook()
    default = wb.active
    used: set[str] = set()
    for page in pages:
        ws = wb.create_sheet(_sheet_name(page.key, used))
        if isinstance(page, GridPage):
            _grid(ws, page, inp, opts)
        else:
            _table(ws, page, inp, opts)
    if default is not None and len(wb.sheetnames) > 1:
        wb.remove(default)
    wb.properties.title = inp.title
    wb.properties.creator = "Saarini"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
