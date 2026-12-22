"""Load a term's classes from the database as domain objects and compile student units.

Depends on: db.models (Cohort, Section, GroupSet, Group, Programme, ElectiveOption), domain.
students. A class carries its subject totals (options with a number) and every elective key it
offers, so an elective with no student data at all can be treated as open to the whole class.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Cohort, ElectiveOption, Group, GroupSet, Programme
from saarini.db.models import Section as SectionRow
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    UnitIndex,
    compile_units,
)

ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]


def roman(n: int) -> str:
    return ROMAN[n] if 0 < n < len(ROMAN) else str(n)


def cohort_name(programme_code: str, semester: int) -> str:
    return f"{programme_code} Sem {roman(semester)}"


def cohort_defs(session: Session, term_id: int) -> list[CohortDef]:
    cohorts = list(
        session.scalars(select(Cohort).where(Cohort.term_id == term_id).order_by(Cohort.id))
    )
    if not cohorts:
        return []
    ids = [c.id for c in cohorts]
    sections = list(
        session.scalars(
            select(SectionRow)
            .where(SectionRow.cohort_id.in_(ids))
            .order_by(SectionRow.sort_order, SectionRow.id)
        )
    )
    sets = list(
        session.scalars(
            select(GroupSet)
            .where(GroupSet.cohort_id.in_(ids))
            .order_by(GroupSet.sort_order, GroupSet.id)
        )
    )
    groups = list(
        session.scalars(
            select(Group)
            .where(Group.group_set_id.in_([s.id for s in sets] or [-1]))
            .order_by(Group.sort_order, Group.id)
        )
    )
    options = list(
        session.scalars(
            select(ElectiveOption)
            .where(ElectiveOption.cohort_id.in_(ids))
            .order_by(ElectiveOption.id)
        )
    )
    out = []
    for c in cohorts:
        totals = tuple(
            (o.key, o.enrolled or 0)
            for o in options
            if o.cohort_id == c.id and o.enrolled is not None
        )
        keys = tuple(o.key for o in options if o.cohort_id == c.id)  # with or without a total
        gsets = []
        listed: dict[int, int] = {}  # section id -> students of other colleges, from its codes
        for gs in sets:
            if gs.cohort_id != c.id:
                continue
            gdefs = tuple(
                GroupDef(
                    g.id,
                    g.name,
                    g.section_id,
                    g.strength,
                    tuple(g.electives or ()),
                    g.track,
                    g.outside_strength or 0,
                )
                for g in groups
                if g.group_set_id == gs.id
            )
            if gs.kind == "combinations":
                for g in gdefs:
                    if g.section_id is not None:
                        listed[g.section_id] = listed.get(g.section_id, 0) + g.outside
            gsets.append(GroupSetDef(gs.id, gs.name, gs.kind, gs.scope, gdefs, gs.applies_to))
        # a section that has combination codes: its codes are the only source of its number of
        # other colleges' students (even when they sum to 0, so a stale section number never
        # wins); a section with no codes uses its own number
        secs = tuple(
            SectionDef(
                s.id,
                s.name,
                s.strength,
                listed.get(s.id, s.outside_strength or 0),
            )
            for s in sections
            if s.cohort_id == c.id
        )
        out.append(CohortDef(c.id, c.display_name, c.strength, secs, tuple(gsets), totals, keys))
    return out


def unit_index(session: Session, term_id: int) -> UnitIndex:
    return compile_units(cohort_defs(session, term_id))


def programme_codes(session: Session) -> dict[int, str]:
    return {p.id: p.code for p in session.scalars(select(Programme))}
