"""Which students belong to the department and which come from another college.

PURE. "DOC" is the Department of Commerce. Students of other colleges attend its lectures
but have their tutorials (and practicals) at their own colleges, so they count for lecture and hall
sizes only, never for DOC tutorial or practical groups. One definition lives here, used by the
"Student choices" import and by the student-groups tool.

`find_header_row` skips empty or title rows above a student sheet's headings (shared by the Student
choices import and the student-groups tool).

Two sheet shapes name the college: a column ("College enrolled", "College") on one sheet, or one
worksheet per college whose title is the college name (`college_sheets` joins those into one table
with a College column). Only counts are ever kept: names and roll numbers are read and dropped.
"""

from __future__ import annotations

import re

DOC_NAME = "Department of Commerce"

# Spellings that name the department (whole phrases of the lower-case words of the college).
_DOC_PHRASES = (
    "delhi school of economics",
    "faculty of commerce and business",
)
_DOC_DEPT = re.compile(r"\b(department|dept|deptt|dep) of commerce\b")
_DOC_WORDS = ("doc", "d o c", "dse", "d s e", "fcb", "f c b")
# Words that make a name another college's ("Dept. of Commerce, Hansraj College" is not DOC).
_OTHER_WORDS = ("college", "colleges", "institute", "mahavidyalaya", "mahavidyalay", "university")


def _words(college: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", college.lower().replace("&", " and ")).split())


def college_verdict(college: str) -> str:
    """ "doc" (a blank college too), "other" (a name that is clearly another college: it has a
    word such as College or Institute, or it is the department's name with another college's name
    added) or "unrecognised" (neither: counted as another college, and reported so the sheet can
    be fixed)."""
    joined = _words(college)
    if not joined:
        return "doc"
    padded = f" {joined} "
    has_doc = (
        _DOC_DEPT.search(joined) is not None
        or any(p in joined for p in _DOC_PHRASES)
        or joined in _DOC_WORDS
        or any(joined.startswith(f"{w} ") or f" {w} " in padded for w in _DOC_WORDS)
    )
    # "University of Delhi" names the department's own university: it is not another college
    stripped = joined.replace("university of delhi", " ").replace("delhi university", " ")
    other = any(w in stripped.split() for w in _OTHER_WORDS)
    if other:
        return "other"
    return "doc" if has_doc else "unrecognised"


def is_doc(college: str) -> bool:
    """True for the Department of Commerce (and for a blank college). Another college's
    name, even "College of Commerce" or "Dept. of Commerce, Hansraj College", is not DOC."""
    return college_verdict(college) == "doc"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def header_row(rows: list[list[str]], wanted: tuple[str, ...] = ("section",)) -> int | None:
    """Index of the first of the first rows (a title row may come before) that names every
    wanted header, else None. A title such as "Semester III" in one cell does not qualify."""
    for i, row in enumerate(rows[:8]):
        cells = {_norm(c) for c in row if c.strip()}
        if len(cells) >= 3 and all(any(w == c or w in c.split() for c in cells) for w in wanted):
            return i
    return None


# Words that make a cell look like a column heading of a student sheet.
_HEADING_WORDS = frozenset(
    {"section", "name", "roll", "elective", "electives", "dse", "skill", "sbc", "college"}
    | {"programme", "program", "semester", "timestamp", "email", "track", "practical"}
    | {"structure", "enrolment", "enrollment", "discipline", "preference", "pref", "choice"}
)


def find_header_row(rows: list[list[str]], scan: int = 12) -> int:
    """Index of the heading row of a student sheet: the first of the first rows that has at least
    three cells naming a recognised heading (Section, Name, Roll, Elective, College ...), so empty
    rows and title rows above it are skipped. 0 when no row qualifies (the sheet is left as it is)."""
    for i, row in enumerate(rows[:scan]):
        hits = {
            _norm(c)
            for c in row
            if c.strip() and any(w in _HEADING_WORDS for w in _norm(c).split())
        }
        if len(hits) >= 3:
            return i
    return 0


def rows_from_header(rows: list[list[str]]) -> list[list[str]]:
    """The rows from the heading row on (see `find_header_row`)."""
    return rows[find_header_row(rows) :]


def college_sheets(
    sheets: list[tuple[str, list[list[str]]]],
) -> tuple[list[str], list[list[str]]] | None:
    """One worksheet per college -> one table. `sheets` are (title, rows) pairs; each sheet has a
    title row, then a header row (S. No., Name, Exam Roll No., Section, ...). Returns the header
    (a "College enrolled" column first, then every column any sheet has, first-seen order) and every
    row with its sheet's title in that column. None unless at least two sheets have a header row
    with a Section column, so an ordinary workbook is never joined by mistake."""
    found: list[tuple[str, list[str], list[list[str]]]] = []
    for title, rows in sheets:
        at = header_row(rows)
        if at is None:
            continue
        found.append((title.strip(), rows[at], rows[at + 1 :]))
    if len(found) < 2:
        return None

    def keys(head: list[str]) -> list[tuple[str, int]]:
        seen: dict[str, int] = {}
        out: list[tuple[str, int]] = []
        for h in head:
            n = _norm(h)
            seen[n] = seen.get(n, 0) + 1
            out.append((n, seen[n]))  # a repeated header is told apart by its place
        return out

    union: list[tuple[str, int]] = []
    label: dict[tuple[str, int], str] = {}
    for _t, head, _r in found:
        for k, h in zip(keys(head), head, strict=True):
            if k not in label:
                union.append(k)
                label[k] = h
    rows_out: list[list[str]] = []
    for title, head, body in found:
        at = {k: i for i, k in enumerate(keys(head))}
        for row in body:
            if any(c.strip() for c in row):
                rows_out.append(
                    [title, *(row[at[k]] if k in at and at[k] < len(row) else "" for k in union)]
                )
    return ["College enrolled", *(label[k] for k in union)], rows_out
