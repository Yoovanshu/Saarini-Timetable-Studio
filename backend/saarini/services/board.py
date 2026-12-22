"""What the timetable workspace needs to draw a term: every session with its labels, colour,
classes and limits, the classes themselves, and the "lenses" of a class (sections, groups,
combinations) with the sessions each set of students attends.

Depends on: db.models, services.model_cache, domain.{audience_text,students}. Colours are
indexes into the categorical palette (1-12): `colour` is the programme's;
`course_colour` is the offering's override, else the course's, else one picked from its id.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    Course,
    GroupSet,
    Offering,
    Programme,
    Section,
)
from saarini.domain.audience_text import audience_label
from saarini.services.model_cache import get_compiled

KIND_TAG = {"lecture": "L", "tutorial": "T", "practical": "P", "other": "O"}
WHOLE = ("Whole class", "All")


def board(session: Session, term_id: int) -> dict[str, Any]:
    model, index = get_compiled(session, term_id)
    cohorts = list(session.scalars(select(Cohort).where(Cohort.term_id == term_id)))
    programmes = {p.id: p for p in session.scalars(select(Programme))}
    cohort_prog = {c.id: c.programme_id for c in cohorts}
    rows = session.execute(
        select(Batch, Component, Offering, Course)
        .join(Component, Batch.component_id == Component.id)
        .join(Offering, Component.offering_id == Offering.id)
        .join(Course, Offering.course_id == Course.id)
        .where(Offering.term_id == term_id)
    ).all()
    batches = {b.id: (b, comp, off, course) for b, comp, off, course in rows}
    labels: dict[int, str] = {}
    out_sessions: list[dict[str, Any]] = []
    for s in model.sessions.values():
        b, _comp, off, course = batches[s.batch_id]
        if off.id not in labels:
            labels[off.id] = audience_label(index, off.audience)
        prog_ids = sorted({cohort_prog[c] for c in s.cohort_ids if c in cohort_prog})
        prog = programmes.get(prog_ids[0]) if prog_ids else None
        prog_colour = (prog.colour if prog else None) or 1
        course_colour = off.colour_override or course.colour or (course.id % 12) + 1
        out_sessions.append(
            {
                "id": s.id,
                "batch_id": s.batch_id,
                "offering_id": s.offering_id,
                "index": s.index,
                "duration": s.duration,
                "kind": s.kind,
                "tag": KIND_TAG.get(s.kind, "O"),
                "batch": "" if b.name in WHOLE else b.name,
                "course_code": course.code or "",
                "course_short": course.short_name or course.name,
                "course_name": course.name,
                "label": s.label,
                "teacher_ids": list(s.teacher_ids),
                "headcount": s.headcount,
                "estimated": s.estimated,
                "cohort_ids": list(s.cohort_ids),
                "programme_ids": prog_ids,
                "colour": prog_colour,
                "course_colour": course_colour,
                "audience_label": audience_label(index, b.audience)
                if b.audience
                else labels[off.id],
                "needs_hall": s.needs_hall,
                "hall_optional": s.hall_optional,
                "auto_group": s.auto_group,
                "required_features": sorted(s.required_features),
                "pin": (
                    {"day": s.pin.day, "start": s.pin.start, "hall_id": s.pin.hall_id}
                    if s.pin
                    else None
                ),
                "hall_lock": s.hall_lock,
                "valid_slots": model.valid_start_count(s),
            }
        )
    return {
        "term_id": term_id,
        "sessions": out_sessions,
        "cohorts": [
            {
                "id": c.id,
                "name": c.display_name,
                "programme_id": c.programme_id,
                "colour": (programmes[c.programme_id].colour or 1)
                if c.programme_id in programmes
                else 1,
                "strength": c.strength,
            }
            for c in sorted(cohorts, key=lambda c: (c.programme_id, c.semester, c.display_name))
        ],
    }


def lenses(session: Session, cohort_id: int) -> list[dict[str, Any]]:
    """Each set of students in a class and the sessions they attend."""
    cohort = session.get(Cohort, cohort_id)
    if cohort is None:
        raise LookupError("cohort")
    model, index = get_compiled(session, cohort.term_id)
    units = [u for u in index.units if u.cohort_id == cohort_id]
    sections = {
        s.id: s for s in session.scalars(select(Section).where(Section.cohort_id == cohort_id))
    }
    sets = list(
        session.scalars(
            select(GroupSet)
            .where(GroupSet.cohort_id == cohort_id, GroupSet.is_hidden.is_(False))
            .order_by(GroupSet.id)
        )
    )

    def sessions_for(mask: int) -> list[int]:
        mask = model.expand(mask)  # electives nobody has numbers for sit on stand-in units
        return sorted(s.id for s in model.sessions.values() if s.mask & mask)

    out: list[dict[str, Any]] = [
        {
            "key": "all",
            "label": "Whole class",
            "kind": "class",
            "sessions": sessions_for(index.mask(units)),
        }
    ]
    visible = [s for s in sorted(sections.values(), key=lambda s: s.sort_order) if not s.is_hidden]
    if len(visible) > 1:
        for sec in visible:
            mask = index.mask(u for u in units if u.section_id == sec.id)
            out.append(
                {
                    "key": f"section:{sec.id}",
                    "label": f"Section {sec.name}",
                    "kind": "section",
                    "sessions": sessions_for(mask),
                }
            )
    cdef = index.cohorts.get(cohort_id)
    cset = next((g for g in (cdef.group_sets if cdef else ()) if g.kind == "combinations"), None)
    if cset is not None:
        for track in sorted({g.track for g in cset.groups if g.track}):
            mask = index.mask(
                u
                for u in units
                if (gid := u.group_in(cset.id)) is not None and index.groups[gid].track == track
            )
            out.append(
                {
                    "key": f"track:{track}",
                    "label": f"Track {track[1:]}",
                    "kind": "track",
                    "sessions": sessions_for(mask),
                }
            )
    for gs in sets:
        if gs.kind == "local_split":
            continue
        gdef = index.sets.get(gs.id)
        if gdef is None:
            continue
        for g in gdef.groups:
            mask = index.mask(u for u in units if u.group_in(gs.id) == g.id)
            if not mask:
                continue
            sec = sections.get(g.section_id) if g.section_id else None
            prefix = f"{sec.name} " if sec and not sec.is_hidden and len(visible) > 1 else ""
            label = (
                f"Combination {prefix}{g.name}"
                if gs.kind == "combinations"
                else f"{prefix}{g.name}"
            )
            out.append(
                {
                    "key": f"group:{g.id}",
                    "label": label,
                    "kind": gs.kind,
                    "set": gs.name,
                    "sessions": sessions_for(mask),
                }
            )
    return out
