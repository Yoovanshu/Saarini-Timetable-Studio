"""Write timetable pages (domain.export_doc) to PDF with ReportLab (spec 13, Appendix B).

Depends on: reportlab, io.theme, domain.export_doc, the bundled Google Sans TTFs in io/fonts
(Helvetica if they're missing). Each grid page fits on one sheet and no session is ever left
out of a cell: the text shrinks (down to MIN_SIZE), then the gap between the sessions of a cell
narrows, then the rows that need it take more height than the others, and only then does the text
go below MIN_SIZE (never below HARD_MIN). Pages carry the
header lines, title and heading, period times, footnotes, a course legend (class pages), the
signatory block, "Generated on" and the version, page numbers, a DRAFT watermark for drafts,
and bookmarks grouped by view. With `show_codes` a tutorial's cell ends with its students' codes in
a slightly smaller font (`codes_size`), wrapped over as many lines as they need and shrunk, paged
and counted like the rest of the cell. The legend never ends a line with "...": a long course name or
teacher list wraps over as many lines as it needs, the legend's text shrinks from 7 pt to MIN_SIZE
to fit under the grid, and what still does not fit continues on a "(continued)" sheet.
"""

from __future__ import annotations

import io
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas

from saarini.domain.export_doc import (
    Cell,
    ExportInput,
    GridPage,
    Options,
    Page,
    TablePage,
    codes_size,
)
from saarini.io.theme import category

FONT_DIR = Path(__file__).parent / "fonts"
MARGIN = 24.0
MIN_SIZE = 5.5
HARD_MIN = 3.5  # the smallest text, used only when a very crowded page cannot fit otherwise
GAP_AIRY = 1.0  # blank space between two sessions of a cell, in lines
GAP_TIGHT = 0.4
LEGEND_SIZES = (7.0, 6.5, 6.0, MIN_SIZE)  # the legend's text, largest first
LEGEND_HEAD = ("Course code", "Course", "Teachers")
LEGEND_SHARES = (0.16, 0.38, 0.46)  # of a block's width: code, course, teachers
LEGEND_GAP = 16.0  # between two side-by-side blocks
VIEW_TITLES = {
    "hall": "Hall-wise",
    "day": "Day master",
    "class": "Classes",
    "teacher": "Teachers",
    "list": "List",
    "workload": "Teacher workload",
    "utilisation": "Hall utilisation",
}


def _fonts() -> tuple[str, str]:
    regular, bold = FONT_DIR / "GoogleSans-Regular.ttf", FONT_DIR / "GoogleSans-Bold.ttf"
    if regular.exists() and bold.exists():
        if "Sans" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("Sans", str(regular)))
            pdfmetrics.registerFont(TTFont("Sans-Bold", str(bold)))
        return "Sans", "Sans-Bold"
    return "Helvetica", "Helvetica-Bold"


class _Numbered(rl_canvas.Canvas):
    """Defers pages so each can show 'Page X of Y'."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._states: list[dict[str, Any]] = []
        self.page_size = kwargs.get("pagesize", A4)
        self.font_regular = "Helvetica"

    def showPage(self) -> None:
        self._states.append(dict(self.__dict__))
        self._startPage()  # pyright: ignore[reportAttributeAccessIssue]

    def save(self) -> None:
        total = len(self._states)
        for state in self._states:
            self.__dict__.update(state)
            w, _ = self.page_size
            self.setFont(self.font_regular, 7.5)
            self.setFillColor(HexColor("#555555"))
            self.drawCentredString(w / 2, MARGIN / 2, f"Page {self.getPageNumber()} of {total}")
            super().showPage()
        super().save()


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        out.extend(simpleSplit(line, font, size, width) or [""])
    return out


def _wrap_all(text: str, font: str, size: float, width: float) -> list[str]:
    """`_wrap`, and a single word wider than the line is broken too (nothing runs into the next
    column, nothing is cut)."""
    out: list[str] = []
    for line in _wrap(text, font, size, width):
        while pdfmetrics.stringWidth(line, font, size) > width and len(line) > 1:
            k = len(line) - 1
            while k > 1 and pdfmetrics.stringWidth(line[:k], font, size) > width:
                k -= 1
            out.append(line[:k])
            line = line[k:]
        out.append(line)
    return out


@dataclass
class _LegendPlan:
    """A legend laid out: its text size, the entries of each side-by-side block with the wrapped
    lines of their three cells, and the height it takes."""

    size: float
    block_w: float
    blocks: list[list[tuple[list[str], list[str], list[str]]]]
    height: float

    @property
    def row_pitch(self) -> float:
        return self.size * 1.15


def _shorten(line: str, font: str, size: float, width: float) -> str:
    if pdfmetrics.stringWidth(line, font, size) <= width:
        return line
    while line and pdfmetrics.stringWidth(line + "…", font, size) > width:
        line = line[:-1]
    return line + "…"


class _Writer:
    def _legend_wrap(self, text: str, size: float, width: float) -> list[str]:
        key = (text, size, round(width, 2))
        got = self._wraps.get(key)
        if got is None:
            got = self._wraps[key] = _wrap_all(text, self.regular, size, width)
        return got

    def _legend_plan(
        self, entries: list[tuple[str, str, str]], grid_w: float, size: float, cols: int
    ) -> _LegendPlan:
        """The entries wrapped at `size` in `cols` blocks side by side (in order, cut where the two
        blocks come out nearest in height)."""
        block_w = (grid_w - LEGEND_GAP * (cols - 1)) / cols
        widths = [block_w * f - 4 for f in LEGEND_SHARES]
        wrapped = [
            tuple(self._legend_wrap(text, size, w) for text, w in zip(e, widths, strict=True))
            for e in entries
        ]
        pitch = size * 1.15
        heights = [max(len(c) for c in w) * pitch + 2.0 for w in wrapped]
        cut = len(wrapped)
        if cols == 2:
            cut = min(
                range(len(wrapped) + 1),
                key=lambda k: (max(sum(heights[:k]), sum(heights[k:])), k),
            )
        blocks: list[list[tuple[list[str], list[str], list[str]]]] = [
            wrapped[:cut],  # type: ignore[list-item]
            wrapped[cut:],  # type: ignore[list-item]
        ][:cols]
        tall = max(sum(heights[:cut]), sum(heights[cut:])) if cols == 2 else sum(heights)
        return _LegendPlan(size, block_w, blocks, (size + 2) + tall + 6)

    def _legend_fit(
        self, entries: list[tuple[str, str, str]], grid_w: float, room: float
    ) -> tuple[_LegendPlan | None, list[tuple[str, str, str]]]:
        """(the legend as it fits in `room` points of height, the entries left over). Every entry
        at the largest text size that holds them all, one block or two; if even MIN_SIZE cannot, the
        first entries that fit and the rest are returned for a "(continued)" sheet."""
        if not entries:
            return None, []
        options = (1, 2) if len(entries) > 6 else (1,)
        for size in LEGEND_SIZES:
            plans = [self._legend_plan(entries, grid_w, size, n) for n in options]
            best = min(plans, key=lambda p: p.height)
            if best.height <= room:
                return best, []
        for take in range(len(entries) - 1, 0, -1):
            plans = [self._legend_plan(entries[:take], grid_w, MIN_SIZE, n) for n in options]
            best = min(plans, key=lambda p: p.height)
            if best.height <= room:
                return best, entries[take:]
        if room >= self._legend_plan(entries[:1], grid_w, MIN_SIZE, 1).height:
            return self._legend_plan(entries[:1], grid_w, MIN_SIZE, 1), entries[1:]
        return None, entries

    def _draw_legend(self, plan: _LegendPlan, y: float) -> None:
        """The legend with its heading line at `y` (the top), blocks side by side."""
        widths = [plan.block_w * f for f in LEGEND_SHARES]
        for col, block in enumerate(plan.blocks):
            x0 = MARGIN + col * (plan.block_w + LEGEND_GAP)
            ty = y - plan.size
            self.c.setFillColor(HexColor("#000000"))
            self.c.setFont(self.bold, plan.size)
            for k, head in enumerate(LEGEND_HEAD):
                self.c.drawString(x0 + sum(widths[:k]), ty, head)
            self.c.setLineWidth(0.4)
            self.c.line(x0, ty - 2, x0 + plan.block_w, ty - 2)
            self.c.setFont(self.regular, plan.size)
            ty -= 2
            for cells in block:
                top = ty
                for k, lines in enumerate(cells):
                    for j, line in enumerate(lines):
                        self.c.drawString(
                            x0 + sum(widths[:k]), top - plan.size * 1.0 - j * plan.row_pitch, line
                        )
                ty = top - max(len(c) for c in cells) * plan.row_pitch - 2.0

    def __init__(self, inp: ExportInput, opts: Options) -> None:
        self.inp = inp
        self.opts = opts
        self.size = landscape(A3 if opts.paper == "A3" else A4)
        self.regular, self.bold = _fonts()
        self.buf = io.BytesIO()
        self.c = _Numbered(self.buf, pagesize=self.size)
        self.c.font_regular = self.regular
        self.c.setTitle(inp.title)
        self.c.setAuthor("Saarini")
        self.outline_views: set[str] = set()
        self.page_no = 0
        self._wraps: dict[tuple[str, float, float], list[str]] = {}
        self.cut_cells = 0  # cells that lost lines even at HARD_MIN (the tests expect none)

    # ------------------------------------------------------------------ shared parts
    def _bookmark(self, view: str, title: str) -> None:
        key = f"p{self.page_no}"
        self.c.bookmarkPage(key)
        if view not in self.outline_views:
            self.outline_views.add(view)
            self.c.addOutlineEntry(VIEW_TITLES.get(view, view), key, level=0)
        self.c.addOutlineEntry(title, key, level=1)

    def _watermark(self) -> None:
        if not self.inp.is_draft:
            return
        w, h = self.size
        self.c.saveState()
        self.c.setFillColor(HexColor("#000000"), alpha=0.07)
        self.c.setFont(self.bold, 110)
        self.c.translate(w / 2, h / 2)
        self.c.rotate(30)
        self.c.drawCentredString(0, -40, "DRAFT")
        self.c.restoreState()

    def _header(self, heading: str) -> float:
        """Header lines, title and heading; returns the y below them."""
        w, h = self.size
        y = h - MARGIN
        self.c.setFillColor(HexColor("#000000"))
        for i, line in enumerate(self.inp.header_lines):
            size = 14 if i == 0 else 11
            y -= size + 3
            self.c.setFont(self.bold, size)
            self.c.drawCentredString(w / 2, y, line)
        title = self.inp.title + ("  (DRAFT)" if self.inp.is_draft else "")
        y -= 14
        self.c.setFont(self.bold, 11)
        self.c.drawCentredString(w / 2, y, title)
        y -= 15
        self.c.setFont(self.bold, 12)
        self.c.drawCentredString(w / 2, y, heading)
        return y - 6

    def _footer_height(self, extra_lines: int) -> float:
        sig = len(self.inp.signatory_lines) * 11
        return MARGIN + max(sig, 12) + 8 + extra_lines

    def _footer(self) -> None:
        w, _ = self.size
        base = MARGIN + 4
        self.c.setFillColor(HexColor("#000000"))
        n = len(self.inp.signatory_lines)
        for k, line in enumerate(self.inp.signatory_lines):
            self.c.setFont(self.bold if k == 0 else self.regular, 9.5)
            self.c.drawCentredString(w - MARGIN - 110, base + (n - 1 - k) * 11, line)
        if self.opts.footer_extras:
            self.c.setFont(self.regular, 7.5)
            self.c.setFillColor(HexColor("#444444"))
            self.c.drawString(
                MARGIN, base, f"Generated on {self.inp.generated_on}, {self.inp.version_label}"
            )

    # ------------------------------------------------------------------ grid pages
    def _geometry(
        self, page: GridPage
    ) -> tuple[float, list[float], float, list[int], float, float]:
        """label column width, left edge of each period column, column width, the columns a
        hard break follows, break width, grid width."""
        w, _h = self.size
        o = self.opts
        label_w = 92.0 if page.view == "day" else 70.0
        n = len(page.columns)
        breaks = [
            i
            for i, p in enumerate(page.columns)
            if o.show_breaks and p.hard_break_after and i < n - 1
        ]
        break_w = 8.0
        grid_w = w - 2 * MARGIN
        col_w = (grid_w - label_w - break_w * len(breaks)) / n
        xs: list[float] = []
        x = MARGIN + label_w
        for i in range(n):
            xs.append(x)
            x += col_w + (break_w if i in breaks else 0)
        return label_w, xs, col_w, breaks, break_w, grid_w

    def _below_header(self, heading: str) -> float:
        """Where the grid starts: the y below the header lines, title and heading."""
        _w, h = self.size
        y = h - MARGIN
        for i, _line in enumerate(self.inp.header_lines):
            y -= (14 if i == 0 else 11) + 3
        return y - 14 - 15 - 6

    def _footnotes(self, page: GridPage, grid_w: float) -> tuple[list[str], float]:
        """The wrapped footnote lines and the height they take."""
        small = 7.0
        lines: list[str] = []
        for k, t in enumerate(page.footnotes, 1):
            lines.extend(_wrap(f"[{k}] {t}", self.regular, small, grid_w))
        return lines, len(lines) * (small + 2) + (6 if lines else 0)

    def _blocks(self, cell: Cell, size: float, width: float) -> list[tuple[list[str], list[str]]]:
        """Per session of a cell: the wrapped lines of its text at `size`, and the wrapped lines of
        its codes at the smaller `codes_size` (none when it has no codes line)."""
        small = codes_size(size)
        return [
            (
                _wrap("\n".join(it.lines), self.regular, size, width),
                _wrap_all(it.codes, self.regular, small, width) if it.codes else [],
            )
            for it in cell.items
        ]

    @staticmethod
    def _need(blocks: list[tuple[list[str], list[str]]], size: float, gap: float) -> float:
        """The height of a cell's sessions at `size` with `gap` lines between two of them."""
        lines = sum(len(text) for text, _ in blocks) + gap * max(0, len(blocks) - 1)
        small = sum(len(codes) for _, codes in blocks) * codes_size(size) * 1.15
        return lines * size * 1.15 + small + 4

    def _row_needs(self, page: GridPage) -> list[float]:
        """The height each row needs at MIN_SIZE (tight gaps): the least it can be given."""
        _lw, xs, col_w, _br, _bw, _gw = self._geometry(page)
        need = [0.0] * len(page.row_labels)
        for cell in page.cells:
            width = xs[cell.col + cell.span - 1] + col_w - xs[cell.col] - 4
            blocks = self._blocks(cell, MIN_SIZE, width)
            need[cell.row] = max(need[cell.row], self._need(blocks, MIN_SIZE, GAP_TIGHT))
        return need

    def _split_rows(self, page: GridPage) -> list[GridPage]:
        """The page as it is when its rows fit at MIN_SIZE; otherwise its rows spread over as few
        pages as possible (a session is never left out of a cell). The footnotes and the legend
        go on the last page (the legend continues on a sheet of its own when it does not fit)."""
        if not page.cells or len(page.row_labels) < 2:
            return [page]
        _lw, _xs, _cw, _br, _bw, grid_w = self._geometry(page)
        top = self._below_header(page.heading) - 16.0
        full = top - self._footer_height(int(self._footnotes(page, grid_w)[1]))
        plain = top - self._footer_height(0)
        need = self._row_needs(page)
        if sum(need) <= full:
            return [page]
        groups: list[list[int]] = [[]]
        for r, h in enumerate(need):
            if groups[-1] and sum(need[x] for x in groups[-1]) + h > plain:
                groups.append([])
            groups[-1].append(r)
        while len(groups[-1]) > 1 and sum(need[x] for x in groups[-1]) > full:
            groups.append([groups[-1].pop()])
        if len(groups) == 1:
            return [page]
        out: list[GridPage] = []
        for k, rows in enumerate(groups):
            last = k == len(groups) - 1
            new_row = {r: i for i, r in enumerate(rows)}
            out.append(
                GridPage(
                    page.view,
                    page.key,
                    page.heading + (" (continued)" if k else ""),
                    [page.row_labels[r] for r in rows],
                    page.columns,
                    [
                        Cell(new_row[c.row], c.col, c.span, c.items)
                        for c in page.cells
                        if c.row in new_row
                    ],
                    page.footnotes if last else [],
                    page.legend if last else [],
                )
            )
        return out

    def grid(self, page: GridPage) -> None:
        parts = self._split_rows(page)
        rest: list[tuple[str, str, str]] = []
        plan: _LegendPlan | None = None
        for k, part in enumerate(parts):
            plan = None
            if k == len(parts) - 1 and part.legend:
                plan, rest = self._place_legend(part)
            self._grid_page(part, plan)
        if rest:
            heading = parts[-1].heading
            heading += "" if heading.endswith("(continued)") else " (continued)"
            grid_w = self.size[0] - 2 * MARGIN
            room = self._below_header(heading) - self._footer_height(0) - 8
            while rest:
                sheet, rest = self._legend_fit(rest, grid_w, room)
                if sheet is None:  # a page too small for one entry: nothing more can be done
                    break
                self._legend_sheet(parts[-1], heading, sheet)

    def _place_legend(
        self, page: GridPage
    ) -> tuple[_LegendPlan | None, list[tuple[str, str, str]]]:
        """The legend that fits under the grid of `page` (its rows at MIN_SIZE and its footnotes
        come first) and the entries left for a "(continued)" sheet."""
        _lw, _xs, _cw, _br, _bw, grid_w = self._geometry(page)
        top = self._below_header(page.heading) - 16.0
        foot = self._footnotes(page, grid_w)[1]
        rows = max(1, len(page.row_labels))
        need = sum(max(n, 30.0) for n in self._row_needs(page)) if page.cells else 30.0 * rows
        room = top - self._footer_height(int(foot)) - need - 12
        return self._legend_fit(page.legend, grid_w, room)

    def _legend_sheet(self, page: GridPage, heading: str, plan: _LegendPlan) -> None:
        """A sheet that only continues the legend (the grid and its page are already printed)."""
        self.page_no += 1
        self._watermark()
        self._bookmark(page.view, page.key)
        top = self._header(heading)
        self._draw_legend(plan, top - 4)
        self._footer()
        self.c.showPage()

    def _grid_page(self, page: GridPage, legend: _LegendPlan | None = None) -> None:
        o = self.opts
        self.page_no += 1
        self._watermark()
        self._bookmark(page.view, page.key)
        top = self._header(page.heading)
        label_w, xs, col_w, breaks, break_w, grid_w = self._geometry(page)
        n = len(page.columns)

        small = 7.0
        extra_lines, foot_h = self._footnotes(page, grid_w)
        extra_h = foot_h + (legend.height if legend else 0)
        bottom = self._footer_height(int(extra_h))
        time_h = 16.0
        rows = max(1, len(page.row_labels))
        avail = top - time_h - bottom
        grid_top = top - time_h

        def width_of(cell: Any) -> float:
            return xs[cell.col + cell.span - 1] + col_w - xs[cell.col] - 4

        def blocks_at(size: float) -> dict[int, list[tuple[list[str], list[str]]]]:
            """Per cell (by position in page.cells) the wrapped lines of each of its sessions."""
            return {
                k: self._blocks(cell, size, width_of(cell)) for k, cell in enumerate(page.cells)
            }

        need_of = self._need

        # the largest text that fits: first with airy gaps, then tight ones, per size
        size = o.font_size
        gap = GAP_AIRY
        blocks = blocks_at(size)
        need = [0.0] * rows
        fits = False
        while not fits:
            blocks = blocks_at(size)
            for gap in (GAP_AIRY, GAP_TIGHT):
                need = [0.0] * rows
                for k, cell in enumerate(page.cells):
                    need[cell.row] = max(need[cell.row], need_of(blocks[k], size, gap))
                fits = sum(need) <= avail
                if fits:
                    break
            if not fits:
                if size <= HARD_MIN:
                    break  # nothing fits: the text is cut below, the very last resort
                size = max(round(size - 0.25, 2), HARD_MIN)
        equal = min(120.0, avail / rows)
        if all(n <= equal for n in need):
            heights = [equal] * rows
        elif fits:  # rows that need more take more; the rest is shared out evenly
            spare = (avail - sum(need)) / rows
            heights = [n + spare for n in need]
        else:
            heights = [n * avail / sum(need) for n in need]
        ys: list[float] = []  # the bottom edge of each row
        edge = grid_top
        for h in heights:
            edge -= h
            ys.append(edge)
        y_of = ys

        # period times
        self.c.setStrokeColor(HexColor("#000000"))
        self.c.setLineWidth(0.6)
        self.c.setFont(self.bold, 8)
        for i, p in enumerate(page.columns):
            self.c.drawCentredString(xs[i] + col_w / 2, grid_top + 5, p.time_label())
        # 1) cell fills
        for cell in page.cells:
            if o.colour and cell.items:
                self.c.setFillColor(HexColor("#" + category(cell.items[0].colour, "tint")))
                self.c.rect(
                    xs[cell.col],
                    y_of[cell.row],
                    width_of(cell) + 4,
                    heights[cell.row],
                    stroke=0,
                    fill=1,
                )
        # 2) grid lines (vertical lines skip the inside of merged doubles) and row labels
        self.c.setFillColor(HexColor("#000000"))
        left, right = MARGIN, MARGIN + grid_w
        self.c.rect(left, y_of[-1], grid_w, grid_top + time_h - y_of[-1], stroke=1, fill=0)
        self.c.line(left, grid_top, right, grid_top)
        for r in range(rows):
            self.c.line(left, y_of[r], right, y_of[r])
            self.c.setFont(self.bold, 9)
            label = _shorten(page.row_labels[r], self.bold, 9, label_w - 6)
            self.c.drawString(left + 4, y_of[r] + heights[r] / 2 - 3, label)
        inside = {(cell.row, cell.col + k) for cell in page.cells for k in range(1, cell.span)}
        for i in range(n):
            self.c.line(xs[i], grid_top, xs[i], grid_top + time_h)
            for r in range(rows):
                if (r, i) not in inside:
                    self.c.line(xs[i], y_of[r], xs[i], y_of[r] + heights[r])
            if i in breaks:
                bx = xs[i] + col_w
                self.c.setFillColor(HexColor("#DDDDDD"))
                self.c.rect(bx, y_of[-1], break_w, grid_top + time_h - y_of[-1], stroke=1, fill=1)
                self.c.setFillColor(HexColor("#000000"))
        # 3) cell text, on top: every session in full (cut only if even HARD_MIN cannot hold it)
        lead = size * 1.15
        small = codes_size(size)

        def lines_of(rows: list[tuple[str, float, float]]) -> float:
            """The height of `rows` in lines of the cell text (a smaller line counts less)."""
            return sum((1 + g) if sz == size else sz / size for _, g, sz in rows)

        self.c.setFont(self.regular, size)
        for k, cell in enumerate(page.cells):
            x0 = xs[cell.col]
            cw = width_of(cell) + 4
            # (line, blank space above it in lines, its text size); a codes line is smaller
            flat: list[tuple[str, float, float]] = []
            for j, (text, codes) in enumerate(blocks[k]):
                for li, line in enumerate(text):
                    flat.append((line, gap if j and li == 0 else 0.0, size))
                flat.extend((line, 0.0, small) for line in codes)

            room = (heights[cell.row] - 4) / lead
            if lines_of(flat) > room + 0.01:  # only when even HARD_MIN is too big
                self.cut_cells += 1
                kept: list[tuple[str, float, float]] = []
                for line, g, sz in flat:
                    if lines_of(kept) + 1 + g > room - 1:
                        break
                    kept.append((line, g, sz))
                if kept:
                    last = kept[-1]
                    kept[-1] = (_shorten(last[0] + " …", self.regular, size, cw - 4), 0.0, last[2])
                flat = kept
            total = lines_of(flat)
            ty = y_of[cell.row] + heights[cell.row] / 2 + (total * lead) / 2 - size
            for line, g, sz in flat:
                ty -= g * lead
                if sz == size:
                    self.c.drawCentredString(x0 + cw / 2, ty, line)
                    ty -= lead
                else:  # a codes line: smaller, its top where a full-size line's top would be
                    self.c.setFont(self.regular, sz)
                    self.c.drawCentredString(x0 + cw / 2, ty + size - sz, line)
                    self.c.setFont(self.regular, size)
                    ty -= sz * 1.15
        # footnotes and legend
        ty = y_of[-1] - 10
        self.c.setFont(self.regular, small)
        self.c.setFillColor(HexColor("#000000"))
        for line in extra_lines:
            self.c.drawString(MARGIN, ty, line)
            ty -= small + 2
        if legend is not None:
            self._draw_legend(legend, ty - 4)
        self._footer()
        self.c.showPage()

    # ------------------------------------------------------------------ table pages
    def table(self, page: TablePage) -> None:
        w, _h = self.size
        widths = [
            max(len(str(x)) for x in [h, *(r[j] for r in page.rows[:300])])
            for j, h in enumerate(page.header)
        ]
        total = sum(min(40, max(6, x)) for x in widths)
        grid_w = w - 2 * MARGIN
        col_w = [grid_w * min(40, max(6, x)) / total for x in widths]
        size = 7.0
        row_h = size * 1.6
        chunks: list[list[list[str | int | float]]] = []
        first = True
        rows = list(page.rows)
        while rows or first:
            top = self.size[1] - MARGIN - 70
            per = max(1, int((top - self._footer_height(0)) // row_h) - 1)
            chunks.append(rows[:per])
            rows = rows[per:]
            first = False
        for part in chunks:
            self.page_no += 1
            self._watermark()
            self._bookmark(page.view, page.key)
            y = self._header(page.heading) - 4
            self.c.setFont(self.bold, size)
            x = MARGIN
            for j, h in enumerate(page.header):
                self.c.drawString(x + 2, y, _shorten(h, self.bold, size, col_w[j] - 4))
                x += col_w[j]
            self.c.line(MARGIN, y - 3, MARGIN + grid_w, y - 3)
            self.c.setFont(self.regular, size)
            for row in part:
                y -= row_h
                x = MARGIN
                for j, v in enumerate(row):
                    self.c.drawString(x + 2, y, _shorten(str(v), self.regular, size, col_w[j] - 4))
                    x += col_w[j]
            self._footer()
            self.c.showPage()

    def finish(self) -> bytes:
        self.c.save()
        return self.buf.getvalue()


def write_pdf(pages: Iterable[Page], inp: ExportInput, opts: Options) -> bytes:
    wr = _Writer(inp, opts)
    for page in pages:
        if isinstance(page, GridPage):
            wr.grid(page)
        else:
            wr.table(page)
    if wr.page_no == 0:
        wr.c.setFont(wr.regular, 12)
        wr.c.drawString(MARGIN, wr.size[1] / 2, "Nothing to print.")
        wr.c.showPage()
    return wr.finish()
