"""Students of other colleges: the two rules every place that writes the numbers shares.

1. A section that has combination codes takes its number of other colleges' students from them
   (the sum over its codes), so the screens, the imports and the engine (`term_compile`) agree.
2. The number can never be larger than the strength it belongs to: a number that is typed and too
   big is refused by the caller with a plain message; a stored number that a lowered strength
   leaves too big is brought down to the strength (`fit_outside`).

Depends on: db models. Never stores names or roll numbers: counts only.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Group, GroupSet


def fit_outside(stored: int | None, strength: int | None) -> int:
    """The stored number of other colleges' students, brought down to a lowered strength."""
    if strength is None:
        return stored or 0
    return max(0, min(stored or 0, strength))


def codes_outside_by_section(session: Session, cohort_id: int) -> dict[int, int]:
    """Section id -> the sum of the other-college numbers of its combination codes. A section
    with no code is not in the result (its own number stands)."""
    gs = session.scalar(
        select(GroupSet).where(GroupSet.cohort_id == cohort_id, GroupSet.kind == "combinations")
    )
    out: dict[int, int] = {}
    if gs is None:
        return out
    for g in session.scalars(select(Group).where(Group.group_set_id == gs.id)):
        if g.section_id is not None:
            out[g.section_id] = out.get(g.section_id, 0) + (g.outside_strength or 0)
    return out
