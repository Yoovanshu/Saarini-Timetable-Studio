"""Which section a tutorial or practical group belongs to, and the one numbering of its name.

PURE. The office's rule: M.Com tutorial groups stay mixed across sections. So a group whose students
come from SEVERAL sections prints with no section ("Tutorial Group 3"), numbered 1..n over the whole
course of its class (no number twice in one course), and a group whose students all sit in ONE
section prints "Section A, Tutorial Group 2" (numbered per section). The decision is made from the
group's actual students (`member_sections`), never from the head of its stored name: an old name such
as "Section A Tut 3" can belong to a group that holds three sections. In a class where only one
section has students there is no section to tell apart, so none is printed.

Two callers use this module and so always agree: `services/tutorial_sync.renumber_auto_groups` writes
the stored names (`Tut 1..n`, `Section A Tut 1..m`), and the printed names (`domain/export_doc`
`group_text`, the student-groups workbook) are translated from the members with `plan_numbers`, so a
timetable of data that still has the old names prints right before any sync.

Depends on: domain.students (the unit index; nothing else).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from saarini.domain.students import UnitIndex

# "Section A", "Sections A+B" inside a head such as "M.Com Sem III Section A"
_SECTION_WORDS = re.compile(
    r"(?<![A-Za-z0-9])Sections?\s+[^\s+&]+(?:\s*[+&]\s*[^\s+&]+)*", re.IGNORECASE
)


def member_sections(index: UnitIndex, mask: int) -> tuple[str, ...]:
    """One entry for every class-and-section the students of `mask` come from, sorted: ("A",) for a
    group inside one section, ("A", "B", "S3") for a mixed one, ("A", "A") for a group of section A
    of two classes (that is mixed too). Only the department's own students count (students of other
    colleges never sit in its tutorial or practical groups); if there are none, every unit does.
    The entry is "" for a class in which only one section has students: its groups are all in that
    section, so no section is printed for them (until a second section gets students). Empty when
    the mask holds no unit."""
    units = index.units_in(mask)
    own = [u for u in units if u.doc_size > 0] or units
    populated = {
        cid: sum(1 for s in c.sections if s.strength - s.outside > 0)
        for cid, c in index.cohorts.items()
    }
    places = {
        (u.cohort_id, index.sections[u.section_id].name if populated[u.cohort_id] > 1 else "")
        for u in own
    }
    return tuple(sorted(name for _cid, name in places))


def section_head(sections: Sequence[str]) -> str:
    """'Section A' when the students all sit in one section, '' when they come from several (or
    nothing is known)."""
    if len(sections) != 1:
        return ""
    name = sections[0].strip()
    if not name:
        return ""
    return name if name.lower().startswith("section") else f"Section {name}"


def split_head(head: str) -> tuple[str, str]:
    """(the head without its section words, the section words): 'M.Com Sem III Section A' gives
    ('M.Com Sem III', 'Section A'); 'Group 2' gives ('Group 2', '')."""
    head = " ".join(head.replace(",", " ").split())
    m = _SECTION_WORDS.search(head)
    if m is None:
        return head, ""
    return " ".join(f"{head[: m.start()]} {head[m.end() :]}".split()), m.group(0)


def new_head(head: str, sections: Sequence[str]) -> str:
    """The head a group should have: its own head without section words, then 'Section X' when its
    students are all in one section. With no students known (`sections` empty) the head is kept."""
    if not sections:
        return " ".join(head.replace(",", " ").split())
    rest, _old = split_head(head)
    return f"{rest} {section_head(sections)}".strip()


@dataclass(frozen=True)
class GroupRow:
    """An automatic group of one course (one component) as its stored name and its students say."""

    key: int  # the batch id
    head: str  # the stored head, class and section words together ("M.Com Sem III Section A")
    number: int  # the number in the stored name (a practical "Group A" is 1)
    order: tuple[int, int]  # (sort order, id): breaks ties between equal numbers
    sections: tuple[str, ...] = ()  # `member_sections`; empty = unknown, the head is kept


def plan_heads(rows: Sequence[GroupRow]) -> dict[str, list[int]]:
    """For each head the groups should have, their keys in the order that numbers them 1, 2, 3...
    (by old head, old number, then order). Groups of one section stay together under that section;
    every mixed group lands under the class's head alone, so their numbers run over the whole
    course."""
    by_head: dict[str, list[GroupRow]] = defaultdict(list)
    for r in rows:
        by_head[new_head(r.head, r.sections)].append(r)
    return {
        head: [r.key for r in sorted(rs, key=lambda r: (r.head, r.number, r.order, r.key))]
        for head, rs in by_head.items()
    }


def plan_numbers(
    rows: Sequence[GroupRow], fixed: Iterable[tuple[str, int]] = ()
) -> dict[int, tuple[str, int]]:
    """{key: (head, number)} for the automatic groups of one course. `fixed` lists the (head,
    number) pairs hand-named groups already hold: those numbers are skipped, never reused."""
    taken = set(fixed)
    out: dict[int, tuple[str, int]] = {}
    for head, keys in plan_heads(rows).items():
        k = 0
        for key in keys:
            while True:
                k += 1
                if (head, k) not in taken:
                    break
            out[key] = (head, k)
    return out
