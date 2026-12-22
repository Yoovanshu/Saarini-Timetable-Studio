"""The printable timetable as plain data (spec 13, Appendix B): pages of a grid (rows x period
columns) with cell items, plus table pages (list, workload, utilisation). The Excel and PDF
writers both draw these pages, so the two formats always agree.

PURE: dataclasses and string work only. The service layer fills `ExportInput` from the
database; `build_pages` turns it into pages for the chosen views and options.

Default cell text, one item per line, in the style of the department's own timetables:
{class} (not in class views), then the title, {teacher} (optional, "Dr Name" by default or the
short initials with `teacher_style="initials"`), {hall} (not in hall views). The title is the same
on every page and in both file formats: "{code}: {course}" followed, in brackets, by what tells
the groups apart: the lecture group or section, the elective (class pages only), and one plain
group name, "Tutorial Group 2" or "Practical Group 1" (`group_parts` in domain.names reads the
stored batch names). A group whose students sit in one section is "Section A, Tutorial Group 2"; a
group of several sections prints no section (`SessionText.sections`, `domain.group_labels`). A cell
never lists "Combos: ..." or "taking X": the course is named in full and the students of each group
belong in a separate student-group sheet. Long audience lists of the other sessions are cut with
"+N" and the full list goes into a footnote on the same page.

Only when asked (`Options.show_codes`, off by default, the export dialog's "Show the students' codes
in tutorial cells"), a tutorial cell gets one more line after the hall, like the department's own
sheet: the combination codes of the group's students in brackets, "(AI3M3 AI5M3 ...)", the whole
list and never cut (`codes_line`). It is kept apart from `CellItem.lines` (as `CellItem.codes`) so
the writers can print it in a slightly smaller font (`codes_size`); lectures, practicals and groups
without codes get no such line (a tutorial in a faculty cabin is still a tutorial and gets it). The list view gets a "Student codes" column instead.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from saarini.domain.audience_text import elective_keys, strip_detail
from saarini.domain.group_labels import section_head, split_head
from saarini.domain.names import group_parts

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
VIEWS = ("hall", "day", "class", "teacher", "list", "workload", "utilisation")
CABIN = "Cabin"
CABIN_PAGE = "Faculty cabins"
CODES_HEADER = "Student codes"  # the list view's extra column, with show_codes


@dataclass(frozen=True)
class PeriodCol:
    index: int
    label: str
    start: str  # "08:25"
    end: str
    hard_break_after: bool = False

    def time_label(self) -> str:
        """Appendix B: '8:25-9:20' (no leading zero)."""
        return f"{_strip0(self.start)}-{_strip0(self.end)}"


@dataclass(frozen=True)
class SessionText:
    id: int
    code: str
    short: str
    course: str
    tag: str  # L, T, P, O
    batch: str  # "" for the whole class
    teachers: tuple[str, ...]  # short names
    teachers_full: tuple[str, ...]
    teacher_ids: tuple[int, ...]
    classes: tuple[str, ...]  # class names
    class_ids: tuple[int, ...]
    audience: str  # short label ("... Combos: A, B, C +12")
    audience_full: str
    whole_class: bool  # the audience is exactly its classes (no audience line needed)
    headcount: int
    duration: int
    component: str
    programme_colour: int = 1
    cabin: bool = False  # may sit in a faculty cabin; old snapshots load without it
    label: str = ""  # the offering's own label override; old snapshots load without it
    codes: tuple[str, ...] = ()  # student codes of a tutorial group; printed only with show_codes
    electives: tuple[str, ...] = ()  # elective keys the audience names; old snapshots lack it
    # tutorial and practical groups: one entry (the section's name) for every class-and-section
    # the group's students come from, and the group's number worked out over its whole course
    # (0 = use the number in the stored name). Both empty in snapshots frozen before they existed.
    sections: tuple[str, ...] = ()
    group_no: int = 0


@dataclass(frozen=True)
class HallText:
    id: int
    name: str
    building: str
    main_building: bool
    capacity: int


@dataclass(frozen=True)
class Placement:
    session_id: int
    day: int
    start: int
    hall_id: int | None


@dataclass
class ExportInput:
    days: tuple[int, ...]
    periods: tuple[PeriodCol, ...]
    sessions: dict[int, SessionText]
    placements: list[Placement]
    halls: list[HallText]  # in print order
    classes: list[tuple[int, str]]  # (id, name) in print order
    teachers: list[tuple[int, str]]  # (id, full name) in print order
    header_lines: list[str]
    title: str  # "TIME TABLE - JULY, 2026 TO DECEMBER 2026"
    signatory_lines: list[str]
    version_label: str
    is_draft: bool
    generated_on: str


@dataclass
class Options:
    views: tuple[str, ...] = ("hall",)
    hall_ids: tuple[int, ...] | None = None  # None = all
    class_ids: tuple[int, ...] | None = None
    teacher_ids: tuple[int, ...] | None = None
    merge_doubles: bool = True
    include_teachers: bool = True
    show_breaks: bool = False
    colour: bool = True
    paper: str = "A4"  # A4 | A3
    font_size: float = 8.0
    footer_extras: bool = True  # generated-on and version label
    audience_limit: int = 60  # characters before "+N" and a footnote
    teacher_style: str = "name"  # "name" = title + name ("Dr Demo"), "initials" = short names
    show_codes: bool = False  # a tutorial cell gets a last line with its students' codes


@dataclass
class CellItem:
    session_id: int
    lines: list[str]
    colour: int = 1
    footnote: int | None = None  # number of the footnote with the full audience
    codes: str = ""  # "(AI3M3 AI5M3)": the last line of a tutorial cell, when asked for (smaller)


@dataclass
class Cell:
    row: int
    col: int  # 0-based index into GridPage.columns
    span: int  # columns covered (1 unless a merged double)
    items: list[CellItem]


@dataclass
class GridPage:
    view: str
    key: str  # unique sheet/page key, e.g. "Hall 1"
    heading: str  # entity name line (hall name and building, class, teacher, day)
    row_labels: list[str]
    columns: list[PeriodCol]
    cells: list[Cell]
    footnotes: list[str] = field(default_factory=list)
    legend: list[tuple[str, str, str]] = field(default_factory=list)  # code, course, teachers


@dataclass
class TablePage:
    view: str
    key: str
    heading: str
    header: list[str]
    rows: list[list[str | int | float]]


Page = GridPage | TablePage


def _strip0(hhmm: str) -> str:
    h, _, m = hhmm.partition(":")
    return f"{int(h)}:{m}" if h.isdigit() else hhmm


def _join(items: tuple[str, ...]) -> str:
    return ", ".join(i for i in items if i)


_SKILL_SUFFIX = re.compile(r"(?:SB\d+)+$")


def _natural(text: str) -> tuple[object, ...]:
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", text) if p)


def student_codes(combinations: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Official student codes from combination strings: the skill-course suffix ("SB2") is not
    part of the code; duplicates go; the rest is sorted naturally ("AF3F5M3" before "AF10...")."""
    clean = {_SKILL_SUFFIX.sub("", c.strip()) for c in combinations if c and c.strip()}
    return tuple(sorted((c for c in clean if c), key=_natural))


CODES_MIN = 5.5  # the smallest text a codes line shrinks to (the PDF's MIN_SIZE)


def codes_size(size: float) -> float:
    """The text size of a codes line: a point smaller than the cell text, never below CODES_MIN
    (text that small already keeps its own size)."""
    return size if size <= CODES_MIN else max(CODES_MIN, round(size - 1.0, 2))


def codes_text(s: SessionText) -> str:
    """The student codes of a tutorial group, space separated ("" for a lecture, a practical or a
    group without codes; a tutorial in a faculty cabin gets them too). The same text in every
    view and every file."""
    if s.tag != "T":
        return ""
    return " ".join(student_codes(s.codes))


def codes_line(s: SessionText, opts: Options) -> str:
    """The last line of a tutorial cell when `opts.show_codes` is on: "(AI3M3 AI5M3 AM3M5)"."""
    text = codes_text(s) if opts.show_codes else ""
    return f"({text})" if text else ""


def teacher_names(s: SessionText, opts: Options) -> tuple[str, ...]:
    """The teachers as the chosen style prints them (falls back to the other list if empty)."""
    if opts.teacher_style == "initials":
        return s.teachers or s.teachers_full
    return s.teachers_full or s.teachers


def elective_names(s: SessionText) -> tuple[str, ...]:
    """The elective keys of a session (older snapshots only have them inside the audience text)."""
    return s.electives or elective_keys(s.audience_full or s.audience)


def group_text(s: SessionText) -> tuple[str, str] | None:
    """('Section A', 'Tutorial Group 2') for a tutorial or practical group, else None. The class
    name is dropped from the first part (the class is named elsewhere in the cell).

    When the group's students are known (`sections`) the first part comes from them: 'Section A'
    when they all sit in one section, nothing when they come from several (mixed groups carry no
    section: office rule for M.Com), whatever the head of the stored name says, and the number is
    the one worked out over the course (`group_no`). Without them (a hand-made input, an old
    snapshot) the stored name and the audience text decide, as they always did."""
    if s.tag not in ("T", "P") or not s.batch:
        return None
    parts = group_parts(s.batch)
    if parts is None:
        return None
    head, number = parts
    # longest class name first, whole words only ("M.Com Sem III" before "M.Com Sem I")
    for name in sorted({n for n in s.classes if n}, key=len, reverse=True):
        head = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", " ", head)
    head = " ".join(head.replace(",", " ").split())
    if s.sections:
        rest, _old = split_head(head)
        own = section_head(s.sections)
        head = f"{own}, {rest}" if own and rest else (own or rest)
        number = s.group_no or number
    elif "section" not in head.lower():
        # a group offered to one section ("Group A" of Section B) keeps its section, so Section A
        # and Section B are never told apart by the class name alone
        sections = _audience_sections(s)
        if sections:
            head = f"{sections}, {head}" if head else sections
    return head, f"{'Tutorial' if s.tag == 'T' else 'Practical'} Group {number}"


_SECTIONS = re.compile(r"\bSections?\s+([A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*)")


def _audience_sections(s: SessionText) -> str:
    """'Section B' or 'Sections A+B' when the audience names the same sections everywhere, else ''."""
    found = {m.group(0) for m in _SECTIONS.finditer(strip_detail(s.audience_full or s.audience))}
    return found.pop() if len(found) == 1 else ""


def qualifiers(s: SessionText, electives: bool = False) -> list[str]:
    """What follows the course name, in brackets: lecture group or section, elective, group."""
    got = group_text(s)
    out: list[str] = []
    if got is not None:
        if got[0]:
            out.append(got[0])
    elif s.batch:
        # a name the office typed: as it is ("Practical" is added to a bare practical name)
        out.append(
            f"Practical {s.batch}" if s.tag == "P" and "ractical" not in s.batch else s.batch
        )
    if electives:
        keys = elective_names(s)
        if keys:
            out.append(("Elective " if len(keys) == 1 else "Electives ") + " or ".join(keys))
    if got is not None:
        out.append(got[1])
    return out


def _title(s: SessionText, electives: bool = False) -> str:
    """The course line of a cell (see the module docstring)."""
    name = s.label or s.course or s.short
    title = f"{s.code}: {name}" if s.code else name
    extra = qualifiers(s, electives)
    return f"{title} ({', '.join(extra)})" if extra else title


def _audience(s: SessionText) -> tuple[str, str]:
    """(short, full) audience text without the elective and student-code parts."""
    return strip_detail(s.audience), strip_detail(s.audience_full)


def cell_lines(
    s: SessionText, view: str, hall: str | None, opts: Options
) -> tuple[list[str], str | None]:
    """The default cell text; returns (lines, full audience if it had to be cut)."""
    lines: list[str] = []
    note: str | None = None
    if view != "class":
        who = _join(s.classes)
        short, full = _audience(s)
        # a tutorial or practical group is named in the title, so only its class is named here
        if (
            not s.whole_class
            and short
            and group_text(s) is None
            and short.replace(" + ", ", ") != who  # just the classes: written one way everywhere
        ):
            who = short
        if len(who) > opts.audience_limit:
            cut = who[: opts.audience_limit].rsplit(",", 1)[0]
            rest = who[len(cut) :].count(",") + 1
            note = full or who
            who = f"{cut} +{rest}"
        elif full != short and short and not s.whole_class and who == short:
            note = full
        lines.append(who)
    lines.append(_title(s, electives=view == "class"))
    if opts.include_teachers:
        lines.append(_join(teacher_names(s, opts)) or "TBA")
    if view != "hall" and hall:
        lines.append(hall)
    elif view != "hall" and s.cabin:
        lines.append(CABIN)
    return [x for x in lines if x], note


def _grid(
    inp: ExportInput,
    opts: Options,
    view: str,
    key: str,
    heading: str,
    row_labels: list[str],
    entries: list[tuple[int, Placement]],  # (row index, placement)
) -> GridPage:
    columns = list(inp.periods)
    col_of = {p.index: i for i, p in enumerate(columns)}
    halls = {h.id: h for h in inp.halls}
    page = GridPage(view, key, heading, row_labels, columns, [])
    # which items occupy each (row, column); a double occupies both of its columns
    occ: dict[tuple[int, int], list[tuple[CellItem, int, int]]] = defaultdict(list)
    notes: dict[str, int] = {}
    for row, pl in entries:
        s = inp.sessions.get(pl.session_id)
        if s is None or pl.start not in col_of:
            continue
        hall = halls[pl.hall_id].name if pl.hall_id in halls else None
        lines, note = cell_lines(s, view, hall, opts)
        num = None
        if note:
            if note not in notes:
                notes[note] = len(notes) + 1
                page.footnotes.append(note)
            num = notes[note]
            lines[0] = f"{lines[0]} [{num}]"
        item = CellItem(s.id, lines, s.programme_colour, num, codes_line(s, opts))
        start = col_of[pl.start]
        span = min(s.duration, len(columns) - start)
        for k in range(span):
            occ[(row, start + k)].append((item, start, span))
    done: set[tuple[int, int]] = set()
    for row, col in sorted(occ):
        if (row, col) in done:
            continue
        here = occ[(row, col)]
        ids = sorted(it.session_id for it, _, _ in here)
        span = 1
        first = here[0]
        if opts.merge_doubles and all(st == col and sp == first[2] for _, st, sp in here):
            span = first[2]
            # merge only if the following columns hold exactly the same items
            for k in range(1, span):
                if sorted(it.session_id for it, _, _ in occ.get((row, col + k), [])) != ids:
                    span = 1
                    break
        for k in range(span):
            done.add((row, col + k))
        page.cells.append(Cell(row, col, span, [it for it, _, _ in here]))
    page.cells.sort(key=lambda c: (c.row, c.col))
    return page


def _legend(inp: ExportInput, ids: set[int], opts: Options) -> list[tuple[str, str, str]]:
    seen: dict[str, tuple[str, str, set[str]]] = {}
    for sid in ids:
        s = inp.sessions[sid]
        key = s.code or s.course
        seen.setdefault(key, (s.code, s.course, set()))[2].update(teacher_names(s, opts))
    return [
        (code, name, ", ".join(sorted(t)) or "TBA")
        for code, name, t in sorted(seen.values(), key=lambda x: (x[0], x[1]))
    ]


def hall_heading(h: HallText) -> str:
    """The hall's name, and its building when it is not the main one and has another name (a hall
    that is itself a whole building is not printed twice)."""
    same = " ".join(h.building.lower().split()) == " ".join(h.name.lower().split())
    return h.name if h.main_building or not h.building or same else f"{h.name}, {h.building}"


def _in_cabin(inp: ExportInput, p: Placement) -> bool:
    s = inp.sessions.get(p.session_id)
    return s is not None and s.cabin and p.hall_id is None


def build_pages(inp: ExportInput, opts: Options) -> list[Page]:
    pages: list[Page] = []
    day_labels = [DAY_NAMES[d] for d in inp.days]
    day_row = {d: i for i, d in enumerate(inp.days)}
    placed = [p for p in inp.placements if p.day in day_row and p.session_id in inp.sessions]
    for view in opts.views:
        if view == "hall":
            for h in inp.halls:
                if opts.hall_ids is not None and h.id not in opts.hall_ids:
                    continue
                heading = hall_heading(h)
                entries = [(day_row[p.day], p) for p in placed if p.hall_id == h.id]
                pages.append(_grid(inp, opts, "hall", h.name, heading, day_labels, entries))
            cabin_entries = [(day_row[p.day], p) for p in placed if _in_cabin(inp, p)]
            if cabin_entries and opts.hall_ids is None:
                pages.append(
                    _grid(inp, opts, "hall", CABIN_PAGE, CABIN_PAGE, day_labels, cabin_entries)
                )
        elif view == "day":
            for d in inp.days:
                halls = [h for h in inp.halls if opts.hall_ids is None or h.id in opts.hall_ids]
                row_of = {h.id: i for i, h in enumerate(halls)}
                entries = [
                    (row_of[p.hall_id], p) for p in placed if p.day == d and p.hall_id in row_of
                ]
                labels = [h.name for h in halls]
                if opts.hall_ids is None and any(_in_cabin(inp, p) for p in placed):
                    entries += [(len(halls), p) for p in placed if p.day == d and _in_cabin(inp, p)]
                    labels.append(CABIN_PAGE)
                pages.append(_grid(inp, opts, "day", DAY_NAMES[d], DAY_NAMES[d], labels, entries))
        elif view == "class":
            for cid, name in inp.classes:
                if opts.class_ids is not None and cid not in opts.class_ids:
                    continue
                entries = [
                    (day_row[p.day], p)
                    for p in placed
                    if cid in inp.sessions[p.session_id].class_ids
                ]
                page = _grid(inp, opts, "class", name, name, day_labels, entries)
                page.legend = _legend(inp, {p.session_id for _, p in entries}, opts)
                pages.append(page)
        elif view == "teacher":
            for tid, name in inp.teachers:
                if opts.teacher_ids is not None and tid not in opts.teacher_ids:
                    continue
                entries = [
                    (day_row[p.day], p)
                    for p in placed
                    if tid in inp.sessions[p.session_id].teacher_ids
                ]
                if entries or opts.teacher_ids is not None:
                    pages.append(_grid(inp, opts, "teacher", name, name, day_labels, entries))
        elif view == "list":
            pages.append(_list_page(inp, placed, opts))
        elif view == "workload":
            pages.append(_workload_page(inp, placed))
        elif view == "utilisation":
            pages.append(_utilisation_page(inp, placed))
    return pages


def group_name(s: SessionText) -> str:
    """The group of a session in words ("Section A, Tutorial Group 2"), "" for the whole class."""
    return ", ".join(qualifiers(s))


def _list_page(inp: ExportInput, placed: list[Placement], opts: Options) -> TablePage:
    cols = {p.index: p for p in inp.periods}
    halls = {h.id: h for h in inp.halls}
    rows: list[list[str | int | float]] = []
    for p in sorted(placed, key=lambda x: (x.day, x.start, x.hall_id or 0)):
        s = inp.sessions[p.session_id]
        last = cols.get(p.start + s.duration - 1, cols.get(p.start))
        h = halls.get(p.hall_id) if p.hall_id is not None else None
        row: list[str | int | float] = [
            DAY_NAMES[p.day],
            cols[p.start].start if p.start in cols else "",
            last.end if last else "",
            h.name if h else (CABIN if s.cabin else ""),
            h.building if h else "",
            s.code,
            s.course,
            s.component,
            group_name(s) or "Whole class",
            _join(s.classes) if group_text(s) else _audience(s)[1],
            ", ".join(s.teachers_full) or "TBA",
            s.headcount,
        ]
        if opts.show_codes:
            row.append(codes_text(s))
        rows.append(row)
    header = [
        "Day", "Start", "End", "Hall", "Building", "Course code", "Course",
        "Component", "Batch", "Audience", "Teachers", "Headcount",
    ]  # fmt: skip
    if opts.show_codes:
        header.append(CODES_HEADER)
    return TablePage("list", "List", "All sessions", header, rows)


def _workload_page(inp: ExportInput, placed: list[Placement]) -> TablePage:
    periods: dict[int, int] = defaultdict(int)
    sessions: dict[int, int] = defaultdict(int)
    days: dict[int, set[int]] = defaultdict(set)
    courses: dict[int, set[str]] = defaultdict(set)
    for p in placed:
        s = inp.sessions[p.session_id]
        for t in s.teacher_ids:
            periods[t] += s.duration
            sessions[t] += 1
            days[t].add(p.day)
            courses[t].add(s.code or s.course)
    rows: list[list[str | int | float]] = [
        [name, periods[tid], sessions[tid], len(days[tid]), ", ".join(sorted(courses[tid]))]
        for tid, name in inp.teachers
        if periods[tid]
    ]
    return TablePage(
        "workload",
        "Teacher workload",
        "Teacher workload",
        ["Teacher", "Periods a week", "Sessions", "Days", "Courses"],
        rows,
    )


def _utilisation_page(inp: ExportInput, placed: list[Placement]) -> TablePage:
    used: dict[int, int] = defaultdict(int)
    for p in placed:
        if p.hall_id is not None:
            used[p.hall_id] += inp.sessions[p.session_id].duration
    available = len(inp.days) * len(inp.periods)
    rows: list[list[str | int | float]] = [
        [
            h.name,
            h.building,
            h.capacity,
            used[h.id],
            available,
            round(100 * used[h.id] / available, 1) if available else 0,
        ]
        for h in inp.halls
    ]
    return TablePage(
        "utilisation",
        "Hall utilisation",
        "Hall utilisation",
        ["Hall", "Building", "Seats", "Periods used", "Periods available", "Use %"],
        rows,
    )


# ------------------------------------------------------------------ snapshot (publishing)
def to_dict(inp: ExportInput) -> dict[str, object]:
    """JSON-friendly copy of the printable input, frozen when a version is published."""
    from dataclasses import asdict

    return asdict(inp)


def from_dict(d: dict[str, object]) -> ExportInput:
    def tup(x: object) -> tuple:  # type: ignore[type-arg]
        return tuple(x)  # type: ignore[call-overload]

    sessions = {}
    for k, v in d["sessions"].items():  # type: ignore[attr-defined]
        v = dict(v)
        for key in ("teachers", "teachers_full", "teacher_ids", "classes", "class_ids"):
            v[key] = tup(v[key])
        v["codes"] = tup(v.get("codes") or ())  # snapshots frozen before codes existed
        v["electives"] = tup(v.get("electives") or ())  # ... or before electives were kept
        v["sections"] = tup(v.get("sections") or ())  # ... or before the groups' sections were
        sessions[int(k)] = SessionText(**v)
    return ExportInput(
        days=tup(d["days"]),
        periods=tuple(PeriodCol(**p) for p in d["periods"]),  # type: ignore[attr-defined]
        sessions=sessions,
        placements=[Placement(**p) for p in d["placements"]],  # type: ignore[attr-defined]
        halls=[HallText(**h) for h in d["halls"]],  # type: ignore[attr-defined]
        classes=[tuple(c) for c in d["classes"]],  # type: ignore[attr-defined,misc]
        teachers=[tuple(t) for t in d["teachers"]],  # type: ignore[attr-defined,misc]
        header_lines=list(d["header_lines"]),  # type: ignore[call-overload]
        title=str(d["title"]),
        signatory_lines=list(d["signatory_lines"]),  # type: ignore[call-overload]
        version_label=str(d["version_label"]),
        is_draft=bool(d["is_draft"]),
        generated_on=str(d["generated_on"]),
    )


# ------------------------------------------------------------------ comparing versions
@dataclass
class Change:
    kind: str  # moved | added | removed
    session_id: int
    label: str  # "DC 1: Demo Course 1 (Tutorial Group 1)"
    classes: tuple[str, ...]
    teachers: tuple[str, ...]
    was: str  # "Monday P3, Hall 1" or ""
    now: str


def _where(inp: ExportInput, p: Placement) -> str:
    halls = {h.id: h.name for h in inp.halls}
    cols = {c.index: c for c in inp.periods}
    s = inp.sessions[p.session_id]
    first = cols[p.start].label if p.start in cols else f"P{p.start}"
    last = cols.get(p.start + s.duration - 1)
    span = first if s.duration == 1 or last is None else f"{first}-{last.label}"
    hall = halls.get(p.hall_id) if p.hall_id is not None else None
    return f"{DAY_NAMES[p.day]} {span}" + (f", {hall}" if hall else "")


def compare(a: ExportInput, b: ExportInput) -> list[Change]:
    """What moved, was added or was removed going from version a to version b."""
    pa = {p.session_id: p for p in a.placements}
    pb = {p.session_id: p for p in b.placements}
    out: list[Change] = []
    for sid in sorted(set(pa) | set(pb)):
        inp = b if sid in pb else a
        s = inp.sessions.get(sid)
        if s is None:
            continue
        label = _title(s)
        was = _where(a, pa[sid]) if sid in pa and sid in a.sessions else ""
        now = _where(b, pb[sid]) if sid in pb and sid in b.sessions else ""
        if sid in pa and sid in pb:
            x, y = pa[sid], pb[sid]
            if (x.day, x.start, x.hall_id) == (y.day, y.start, y.hall_id):
                continue
            kind = "moved"
        else:
            kind = "added" if sid in pb else "removed"
        out.append(Change(kind, sid, label, s.classes, s.teachers_full, was, now))
    return out


def notice_pages(changes: list[Change], a_name: str, b_name: str) -> list[TablePage]:
    """The revision notice: the same changes grouped by teacher and by class."""
    head = ["Course", "Change", "Was", "Now"]

    def row(c: Change) -> list[str | int | float]:
        return [c.label, c.kind.capitalize(), c.was or "-", c.now or "-"]

    by_teacher: dict[str, list[Change]] = defaultdict(list)
    by_class: dict[str, list[Change]] = defaultdict(list)
    for c in changes:
        for t in c.teachers or ("To be decided",):
            by_teacher[t].append(c)
        for k in c.classes or ("-",):
            by_class[k].append(c)
    title = f"Changes from {a_name} to {b_name}"
    pages: list[TablePage] = []
    for key, name, groups in (
        ("Teacher", "By teacher", by_teacher),
        ("Class", "By class", by_class),
    ):
        rows: list[list[str | int | float]] = []
        for who in sorted(groups):
            for c in groups[who]:
                rows.append([who, *row(c)])
        pages.append(TablePage("notice", name, f"{title} ({name.lower()})", [key, *head], rows))
    return pages
