"""Reading a subject cell of a student sheet (a Google Form answer) as the keys of the electives a
class offers. One definition, used by the Student choices import and by the student-groups tool.

PURE (uses rapidfuzz only). Depends on: nothing of ours. The rules, in this order:

1. The older exact reading first: the cell is a key, a course code, a full name or a short name
   (any case), or a list of them; names are found longest first and never split on commas. A cell
   that reads this way is never looked at again, so sheets that worked before read the same.
2. Otherwise the cell is normalised (trim, case, `&` = `and`, all dashes alike, spaces collapsed,
   a trailing tag in brackets such as "(GE)" or "(Select one)" dropped) and read as one subject:
   a. a leading code ("DSEF002 – Name", "DSEF002 Name", "DSEF002", "dsef 2"): the code is compared
      without the zeros that follow its letters (`DSEF002`, `DSEF02` and `dsef 2` are one code) and
      decides; when a name is given too and it names another course, the code wins and a note says
      so;
   b. the normalised full name or short name;
   c. a near spelling (rapidfuzz token_sort_ratio), accepted only when the best score is at least
      NEAR_MIN and at least NEAR_GAP ahead of the next course, and when the numbers and roman
      numerals in both texts are the same ("Strategy III" is never read as "Strategy II"); every
      near reading is returned as a note so the person can check it;
   d. otherwise the subject is not recognised: up to two "did you mean" names are returned.
3. A cell with several subjects is cut at `;`, `|` or a new line (each piece read as above), and at
   commas only when every piece is then recognised (course names contain commas).

Only the electives offered to the class are ever used, so a subject of another class is never
matched. An answer that is a sentence ("want to continue with my previous ...") is told apart from
a mistyped subject (`FREE_TEXT` against `SUBJECT`); both stay unmatched.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from rapidfuzz import fuzz

NEAR_MIN = 92.0  # the best near spelling must score at least this (token_sort_ratio, 0..100)
NEAR_GAP = 5.0  # ... and be this far ahead of the next-best different course
HINT_MIN = 60.0  # a name is only suggested ("did you mean") at or above this score
MAX_HINTS = 2

SUBJECT = "subject_not_recognised"
FREE_TEXT = "free_text"
BLANK_SECTION = "blank_section"
SECTION_NOT_IN_CLASS = "section_not_in_class"
# the reasons a student-sheet row cannot be used, in the order they are counted (anything else: "")
CAUSES = (BLANK_SECTION, SECTION_NOT_IN_CLASS, SUBJECT, FREE_TEXT)
NEAR_SPELLING = "near_spelling"  # not a problem: a subject read from a near spelling

_DASHES = re.compile("[‐-―−]")
_TAG = re.compile(r"\s*[(\[][^()\[\]]*[)\]]\s*$")
_ROMAN = re.compile(r"[ivx]+")
# words that show an answer is a sentence and not a subject name
_SENTENCE_WORDS = frozenset(
    {"want", "wants", "wish", "continue", "continuing", "previous", "previously", "same"}
    | {"my", "me", "i", "we", "would", "like", "prefer", "already", "please", "kindly"}
    | {"sir", "madam", "opted", "will"}
)
_LEADING_CODE = re.compile(
    r"^([A-Za-z]{2,8}\s?\d{1,4}[A-Za-z]?)[\s\-\u2010-\u2015\u2212:.,)]+(.+)$"
)
_FREE_TEXT_LONG = 10  # a text of this many words that matches nothing is a sentence too


@dataclass(frozen=True)
class Offered:
    """One elective of a class: its key, the course's code, full name and short name."""

    key: str
    code: str = ""
    name: str = ""
    short_name: str = ""


@dataclass(frozen=True)
class Problem:
    """A piece of a cell that no offered elective matches."""

    text: str
    cause: str  # SUBJECT | FREE_TEXT
    suggestions: tuple[str, ...] = ()  # up to two course names ("did you mean")


@dataclass
class CellMatch:
    keys: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # near spellings used, code against name
    problems: list[Problem] = field(default_factory=list)


def normalise_text(text: str) -> str:
    """Lower case, one kind of dash, `&` as `and`, no trailing bracket tag, words only."""
    t = unicodedata.normalize("NFKC", text or "").lower().replace("&", " and ")
    t = _DASHES.sub("-", t)
    while True:
        cut = _TAG.sub("", t)
        if cut == t or not cut.strip():
            break
        t = cut
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def normalise_code(code: str) -> str:
    """Upper case letters and digits only, and the zeros right after the leading letters dropped:
    DSEF002, DSEF02 and `dsef 2` are all DSEF2."""
    squashed = re.sub(r"[^A-Za-z0-9]+", "", unicodedata.normalize("NFKC", code or "")).upper()
    m = re.fullmatch(r"([A-Z]+)0*(\d+)", squashed)
    return f"{m.group(1)}{m.group(2)}" if m else squashed


def _old_norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _old_names(offered: list[Offered]) -> dict[str, str]:
    out: dict[str, str] = {}
    for o in offered:
        out[_old_norm(o.key)] = o.key
    for o in offered:
        for name in (o.code, o.name, o.short_name):
            if name:
                out.setdefault(_old_norm(name), o.key)
    return out


def _old_keys_in(text: str, names: dict[str, str]) -> tuple[list[str], list[str]]:
    """Electives named in one cell the exact way: the whole cell, else the known names longest
    first. Returns (keys, words left over)."""
    whole = names.get(_old_norm(text))
    if whole:
        return [whole], []
    rest = _old_norm(text)
    found: list[tuple[int, str]] = []
    for name in sorted(names, key=len, reverse=True):
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])")
        while (m := pattern.search(rest)) is not None:
            found.append((m.start(), names[name]))
            rest = rest[: m.start()] + "\0" * (m.end() - m.start()) + rest[m.end() :]
    left = re.sub(r"\0|[;,/&|\n]|\band\b", " ", rest).split()
    return [k for _, k in sorted(found)], left


class _Index:
    def __init__(self, offered: list[Offered]) -> None:
        self.shown: dict[str, str] = {}  # key -> the name to print
        self.by_code: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        self.texts: dict[str, list[str]] = {}  # key -> normalised full and short names
        for o in offered:
            self.shown.setdefault(o.key, o.name or o.short_name or o.code or o.key)
            if o.code:
                self.by_code.setdefault(normalise_code(o.code), o.key)
            for name in (o.name, o.short_name):
                n = normalise_text(name)
                if n:
                    self.by_name.setdefault(n, o.key)
                    texts = self.texts.setdefault(o.key, [])
                    if n not in texts:
                        texts.append(n)
            self.by_name.setdefault(normalise_text(o.key), o.key)


def _numerals(text: str) -> set[str]:
    return {w for w in text.split() if any(c.isdigit() for c in w) or _ROMAN.fullmatch(w)}


def _scores(n: str, idx: _Index) -> list[tuple[float, str]]:
    """Every offered course with its best score for the normalised text, best first."""
    out = []
    for key, texts in idx.texts.items():
        best = max(
            (fuzz.token_sort_ratio(n, t) for t in texts if _numerals(t) == _numerals(n)),
            default=0.0,
        )
        out.append((float(best), key))
    return sorted(out, key=lambda x: -x[0])


def _hints(scores: list[tuple[float, str]], idx: _Index) -> tuple[str, ...]:
    return tuple(idx.shown[k] for s, k in scores[:MAX_HINTS] if s >= HINT_MIN)


def _code_prefix(core: str, idx: _Index) -> tuple[str, str] | None:
    """(key, the text after the code) when the cell starts with an offered course code."""
    words = list(re.finditer(r"[A-Za-z0-9]+", core))
    for n in range(1, min(4, len(words)) + 1):
        joined = "".join(w.group(0) for w in words[:n])
        key = idx.by_code.get(normalise_code(joined))
        if key is not None:
            rest = core[words[n - 1].end() :]
            return key, re.sub(r"^[\s\-‐-―−:.,)]+", "", rest).strip()
    return None


def _by_name(text: str, idx: _Index) -> tuple[str | None, str, list[tuple[float, str]]]:
    """(key, "" or a note, scores): exact normalised name, then a near spelling."""
    n = normalise_text(text)
    if not n:
        return None, "", []
    key = idx.by_name.get(n)
    if key is not None:
        return key, "", []
    scores = _scores(n, idx)
    if scores and scores[0][0] >= NEAR_MIN:
        second = scores[1][0] if len(scores) > 1 else 0.0
        if scores[0][0] - second >= NEAR_GAP:
            key = scores[0][1]
            return key, f"“{text.strip()}” was read as “{idx.shown[key]}”.", scores
    return None, "", scores


def _piece(text: str, idx: _Index) -> tuple[str | None, str, Problem | None]:
    """One subject: (key, note, problem). Exactly one of key and problem is set."""
    core = text.strip()
    note = ""
    coded = _code_prefix(core, idx)
    if coded is not None:
        key, rest = coded
        if rest:
            named, _n, _s = _by_name(rest, idx)
            if named is not None and named != key:
                note = (
                    f"“{core}”: the code and the name name different courses; read by the code "
                    f"as “{idx.shown[key]}” (the name is “{rest}”, which is “{idx.shown[named]}”)."
                )
        return key, note, None
    key, note, scores = _by_name(core, idx)
    if key is not None:
        return key, note, None
    # a code that is not offered with a name after it ("DSEX009 – Name"): read the name
    lead = _LEADING_CODE.match(core)
    if lead is not None and lead.group(2).strip():
        key, note, tail_scores = _by_name(lead.group(2), idx)
        if key is not None:
            return key, note, None
        scores = tail_scores or scores
    n = normalise_text(core)
    best = scores[0][0] if scores else 0.0
    words_n = n.split()
    sentence = (
        len(words_n) >= _FREE_TEXT_LONG
        or (len(words_n) >= 4 and any(w in _SENTENCE_WORDS for w in words_n))
        or (len(words_n) >= 5 and best < 75 and any(w in _SENTENCE_WORDS for w in words_n))
    )
    return None, "", Problem(core, FREE_TEXT if sentence else SUBJECT, _hints(scores, idx))


def _several(parts: list[str], idx: _Index, *, strict: bool) -> CellMatch | None:
    results = [_piece(p, idx) for p in parts]
    if strict and any(r[0] is None for r in results):
        return None
    out = CellMatch()
    for k, n, prob in results:
        if k is not None:
            if k not in out.keys:
                out.keys.append(k)
            if n:
                out.notes.append(n)
        elif prob is not None:
            out.problems.append(prob)
    return out


def match_cell(text: str, offered: list[Offered]) -> CellMatch:
    """The offered electives one cell of a student sheet names (see the module docstring)."""
    cell = (text or "").strip()
    if not cell:
        return CellMatch()
    names = _old_names(offered)
    got, left = _old_keys_in(cell, names)
    if got and not left:
        return CellMatch(list(dict.fromkeys(got)))
    idx = _Index(offered)
    # several subjects in one cell: ";", "|" or a new line cut it
    parts = [p.strip() for p in re.split(r"[;|\n]+", cell) if p.strip()]
    if len(parts) >= 2:
        return _several(parts, idx, strict=False) or CellMatch()
    key, note, problem = _piece(cell, idx)
    if key is not None:
        return CellMatch([key], [note] if note else [])
    # a comma cuts it only when every piece then reads (course names contain commas)
    parts = [p.strip() for p in cell.split(",") if p.strip()]
    if len(parts) >= 2:
        got_all = _several(parts, idx, strict=True)
        if got_all is not None:
            return got_all
    # nothing better: what the exact reading found stays, the rest is the problem
    assert problem is not None
    if got:
        return CellMatch(
            list(dict.fromkeys(got)),
            [],
            [Problem(" ".join(left), problem.cause, problem.suggestions)],
        )
    return CellMatch(
        [], [], [Problem(" ".join(left) or problem.text, problem.cause, problem.suggestions)]
    )
