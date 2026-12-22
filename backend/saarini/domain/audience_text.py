"""Plain-language labels for audiences, e.g. "M.Com Sem III, Sections A+B, taking F3".

PURE. Used on offering chips, cards and exports. A printed timetable asks for the short form
(`detail=False`): it names the course in full, so "taking F3" and the list of student codes
("Combos: ...") would only repeat it. `strip_detail` gives older, already frozen labels the same
short form.
"""

from __future__ import annotations

import re
from typing import Any

from saarini.domain.students import UnitIndex

# "taking F3 or F4" and "Combos: AAF, AAG +3" inside a finished label (terms are joined by " + ")
_TAKING = re.compile(r"(?:,\s*)?\btaking [^,]*?(?=,|\s\+\s|$)")
_COMBOS = re.compile(r"(?:,\s*)?\bCombos:(?:(?!\s\+\s).)*")
_TAKING_KEYS = re.compile(r"\btaking ([^,]*?)(?=,|\s\+\s|$)")


def strip_detail(label: str) -> str:
    """The label without its elective ("taking F3") and student-code ("Combos: ...") parts."""
    out = _COMBOS.sub("", _TAKING.sub("", label))
    return re.sub(r"\s+", " ", out).strip(" ,")


def elective_keys(label: str) -> tuple[str, ...]:
    """The elective keys a finished label names ("taking F3 or F4" gives F3 and F4)."""
    keys: list[str] = []
    for found in _TAKING_KEYS.findall(label):
        keys.extend(k.strip() for k in found.split(" or ") if k.strip())
    return tuple(dict.fromkeys(keys))


def term_label(
    index: UnitIndex, term: dict[str, Any], limit: int | None = 3, detail: bool = True
) -> str:
    cid = term.get("cohort")
    cohort = index.cohorts.get(int(cid)) if cid is not None else None
    if cohort is None:
        return "Unknown class"
    parts = [cohort.name]
    if term.get("sections"):
        secs = list(term["sections"])
        parts.append(("Section " if len(secs) == 1 else "Sections ") + "+".join(secs))
    for set_id, names in (term.get("groups") or {}).items():
        gs = index.sets.get(int(set_id))
        if names:
            label = "+".join(names)
            parts.append(label if gs is None or gs.kind == "local_split" else f"{label}")
    if term.get("tracks"):
        nums = [str(t).upper().removeprefix("T") for t in term["tracks"]]
        parts.append(("Track " if len(nums) == 1 else "Tracks ") + "+".join(nums))
    if detail and term.get("electives"):
        parts.append("taking " + " or ".join(term["electives"]))
    if detail and term.get("combinations"):
        combos = list(term["combinations"])
        cut = len(combos) if limit is None else limit
        shown = ", ".join(combos[:cut])
        parts.append(f"Combos: {shown}" + (f" +{len(combos) - cut}" if len(combos) > cut else ""))
    return ", ".join(parts)


def audience_label(
    index: UnitIndex, audience: dict[str, Any] | None, limit: int | None = 3, detail: bool = True
) -> str:
    """Plain label; `limit` caps listed combinations ("+N" for the rest), None lists all.
    `detail=False` leaves out the electives and the combinations (the printed timetable)."""
    terms = (audience or {}).get("any") or []
    if not terms:
        return "No students chosen"
    return " + ".join(term_label(index, t, limit, detail) for t in terms)


def elective_keys_of(audience: dict[str, Any] | None) -> tuple[str, ...]:
    """Every elective key named by the terms of an audience, in order, without repeats."""
    keys = [str(k) for t in (audience or {}).get("any") or [] for k in t.get("electives") or ()]
    return tuple(dict.fromkeys(keys))


def audience_cohorts(audience: dict[str, Any] | None) -> list[int]:
    return sorted(
        {int(t["cohort"]) for t in (audience or {}).get("any") or [] if t.get("cohort") is not None}
    )
