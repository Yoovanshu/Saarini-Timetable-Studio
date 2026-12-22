"""Person and course names: normalising, initials, display names and fuzzy duplicate scores, and
the one printed style of tutorial and practical group names.

PURE (uses rapidfuzz, a plain string library). Used on create and import to warn about likely
duplicates, e.g. "Dr. A. K. Sharma" vs "Dr Arun Kumar Sharma". `group_parts` reads the names the
automatic grouping stores ("Tut 2", "Section A Tut 1", "Group A", "Section A G2", "Part 3") so a
printout can say "Tutorial Group 2" or "Practical Group 1" whatever the stored name is. Which
section a group prints with, and its number over the course, come from the group's students
(`domain.group_labels`), not from this head.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

# A stored group name: an optional lecture-group head ("Section A"), then one of the words the
# automatic grouping uses and a number ("Tut 2", "G1", "Group 3", "Part 4"), or "Group A"/"Group B"
# (the two practical halves); a typed "Tutorial 2" or "Practical 1" reads the same. The word must
# not be glued to the head ("Apart 3" is not "Part 3").
_GROUP_NUMBER = re.compile(
    r"^(?P<head>.*?)[\s,]*(?<![A-Za-z0-9])"
    r"(?:(?:(?:Tutorial|Practical)\s+)?(?:Tut|Group|G|Part|Batch)|Tutorial|Practical)\s*(?P<n>\d+)$",
    re.IGNORECASE,
)
_GROUP_LETTER = re.compile(
    r"^(?P<head>.*?)[\s,]*(?<![A-Za-z0-9])(?:(?:Tutorial|Practical)\s+)?Group\s+(?P<n>[A-Za-z])$",
    re.IGNORECASE,
)

TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "shri", "smt", "sh", "km"}


def group_parts(batch: str) -> tuple[str, int] | None:
    """('Section A', 2) for "Section A Tut 2", "Section A G2" or "Section A Group B"; ('', 1) for
    "Group A"; None when the name is not one of these (a name the office typed: leave it as it is).
    The letters A, B, C count as 1, 2, 3, so a practical half prints as "Practical Group 1"."""
    name = " ".join(batch.split())
    m = _GROUP_NUMBER.match(name)
    if m:
        return m.group("head").strip(), int(m.group("n"))
    m = _GROUP_LETTER.match(name)
    if m:
        return m.group("head").strip(), ord(m.group("n").upper()) - ord("A") + 1
    return None


def tokens(name: str) -> list[str]:
    """Lower-case word tokens without titles or punctuation: 'Dr. A.K. Sharma' -> [a, k, sharma]."""
    raw = re.split(r"[\s.,]+", name.lower().replace("-", " "))
    out: list[str] = []
    for t in raw:
        t = re.sub(r"[^a-z0-9]", "", t)
        if not t or t in TITLES:
            continue
        # "ak" written as initials ("A.K." becomes "a","k" already; "AK" stays one token)
        out.append(t)
    return out


def initials(full_name: str, max_letters: int = 4) -> str:
    """'Dr Arun Kumar Sharma' -> 'AKS'. Numbers stay whole: 'Demo 017' -> 'D017'."""
    letters = "".join(t[0] for t in tokens(full_name) if not t.isdigit())[:max_letters].upper()
    return letters + "".join(t for t in tokens(full_name) if t.isdigit())


def display_name(title: str, full_name: str) -> str:
    full = " ".join(full_name.split())
    t = title.strip()
    return (
        f"{t} {full}".strip() if t and not full.lower().startswith(t.lower().rstrip(".")) else full
    )


def short_teacher_name(title: str, full_name: str) -> str:
    """A compact label for grid cards: 'Dr AKS'."""
    ini = initials(full_name)
    t = title.strip().rstrip(".")
    return f"{t} {ini}".strip() if t else ini


def _initials_compatible(a: list[str], b: list[str]) -> bool:
    """Same surname, and every given-name token of one matches the other by full word or initial."""
    if not a or not b or a[-1] != b[-1]:
        return False
    ga, gb = a[:-1], b[:-1]
    if not ga or not gb:
        return True
    short, long_ = (ga, gb) if len(ga) <= len(gb) else (gb, ga)
    i = 0
    for t in short:
        while i < len(long_) and not (
            long_[i] == t or (long_[i][0] == t[0] and min(len(t), len(long_[i])) == 1)
        ):
            i += 1
        if i == len(long_):
            return False
        i += 1
    return True


def person_similarity(a: str, b: str) -> float:
    """0-100. 95 when surnames match and initials are compatible; otherwise a token ratio."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 100.0
    if _initials_compatible(ta, tb):
        return 95.0
    return float(fuzz.token_sort_ratio(" ".join(ta), " ".join(tb)))


def text_similarity(a: str, b: str) -> float:
    """0-100 for course or hall names."""
    ta, tb = " ".join(tokens(a)), " ".join(tokens(b))
    if not ta or not tb:
        return 0.0
    return float(fuzz.token_set_ratio(ta, tb))


@dataclass(frozen=True)
class Match:
    id: int
    label: str
    score: float


def find_similar(
    name: str, candidates: list[tuple[int, str]], person: bool = True, threshold: float = 85
) -> list[Match]:
    score = person_similarity if person else text_similarity
    out = [Match(i, label, score(name, label)) for i, label in candidates]
    return sorted((m for m in out if m.score >= threshold), key=lambda m: -m.score)[:5]
