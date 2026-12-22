"""Readiness for a term: pure pre-checks on the compiled model plus database-level warnings
(classes with nothing to teach, offerings without batches, combination totals that don't match
section strengths, needs-review flags), and the counts shown on Home's checklist.

Depends on: domain.prechecks, services.model_loader, db.models, messages. A class whose electives
have no student numbers at all gets one plain note (`electives-unknown:<class id>`, severity info).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Availability,
    Batch,
    Cohort,
    Component,
    Course,
    Group,
    GroupSet,
    Hall,
    Offering,
    Teacher,
    Term,
    TimeTemplate,
)
from saarini.db.models import Section as SectionRow
from saarini.db.models import Session as SessionRow
from saarini.domain.prechecks import Check, run_prechecks
from saarini.domain.structure_check import structure_checks
from saarini.domain.students import TooManyUnits, elective_guess_cohorts, evaluate
from saarini.messages import msg
from saarini.services.model_loader import load_model
from saarini.services.structure_facts import collect_facts
from saarini.services.term_compile import unit_index


def _db_checks(session: Session, term_id: int) -> list[Check]:
    out: list[Check] = []
    try:
        index = unit_index(session, term_id)
    except TooManyUnits as exc:
        return [Check("too-many-units", "error", str(exc), "/classes")]
    offerings = list(session.scalars(select(Offering).where(Offering.term_id == term_id)))
    covered = 0
    no_numbers: set[int] = set()  # classes whose electives have no student data at all
    for o in offerings:
        covered |= evaluate(index, o.audience)
        no_numbers |= elective_guess_cohorts(index, o.audience)
    term = session.get(Term, term_id)
    for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id)):
        # Semesters I and III run in the odd (July to December) term, II and IV in the even one.
        if term is not None and c.semester and (c.semester % 2 == 1) != (term.parity == "odd"):
            runs = "odd" if c.semester % 2 == 1 else "even"
            out.append(
                Check(
                    f"semester-parity:{c.id}",
                    "warning",
                    f"{c.display_name} is in semester {c.semester}, which runs in {runs} terms, "
                    f"but this is an {term.parity} term. Check the class's semester, or the term.",
                    f"/classes?class={c.id}",
                )
            )
        if not index.cohort_mask(c.id) & covered:
            out.append(
                Check(
                    f"no-offerings:{c.id}",
                    "warning",
                    f"{c.display_name} has no courses in “Who teaches what” yet.",
                    f"/offerings?class={c.id}",
                )
            )
        if c.id in no_numbers:
            out.append(
                Check(
                    f"electives-unknown:{c.id}",
                    "info",  # a note, not a problem: shown with the warnings
                    msg("electives_no_data", cls=c.display_name),
                    f"/classes?class={c.id}",
                )
            )
        if c.needs_review:
            out.append(
                Check(
                    f"review-class:{c.id}",
                    "warning",
                    f"{c.display_name} was copied from an earlier term. Check its numbers.",
                    f"/classes?class={c.id}",
                )
            )
    for o in offerings:
        n = (
            session.scalar(
                select(func.count(Batch.id))
                .join(Component, Batch.component_id == Component.id)
                .where(Component.offering_id == o.id)
            )
            or 0
        )
        # a part made automatically (for example a practical-only course) gets its groups when the
        # timetable is generated, so it is set up even though no group exists yet
        auto_parts = sum(
            1
            for cfg in session.scalars(
                select(Component.auto_group).where(Component.offering_id == o.id)
            )
            if cfg
        )
        course = session.get(Course, o.course_id)
        name = course.name if course else "A course"
        if n == 0 and auto_parts == 0:
            out.append(
                Check(
                    f"no-batches:{o.id}",
                    "warning",
                    f"{name} has no lecture, tutorial or practical set up, so nothing will be scheduled. "
                    "Open it in Who teaches what and add a part.",
                    f"/offerings?offering={o.id}",
                )
            )
        if o.needs_review:
            out.append(
                Check(
                    f"review-offering:{o.id}",
                    "warning",
                    f"{name} was copied from an earlier term. Check its teachers.",
                    f"/offerings?offering={o.id}",
                )
            )
    sets = session.scalars(
        select(GroupSet)
        .join(Cohort, GroupSet.cohort_id == Cohort.id)
        .where(Cohort.term_id == term_id, GroupSet.kind == "combinations")
    )
    for gs in sets:
        totals: dict[int, int] = {}
        for g in session.scalars(select(Group).where(Group.group_set_id == gs.id)):
            if g.section_id is not None and g.strength is not None:
                totals[g.section_id] = totals.get(g.section_id, 0) + g.strength
        for sid, total in totals.items():
            sec = session.get(SectionRow, sid)
            if sec and total != sec.strength:
                cohort = session.get(Cohort, gs.cohort_id)
                out.append(
                    Check(
                        f"combo-total:{sid}",
                        "warning",
                        f"{cohort.display_name if cohort else ''} section {sec.name}: combinations add up to {total}, not {sec.strength}.",
                        f"/classes?class={gs.cohort_id}",
                    )
                )
    out += structure_checks(collect_facts(session, term_id, index))
    return out


def readiness(session: Session, term_id: int) -> dict[str, Any]:
    checks = _db_checks(session, term_id)
    if not any(c.key == "too-many-units" for c in checks):
        checks = run_prechecks(load_model(session, term_id)) + checks
    errors = sum(1 for c in checks if c.severity == "error")
    counts = {
        "time_grid": 1
        if session.scalar(select(TimeTemplate.id).where(TimeTemplate.term_id == term_id))
        else 0,
        "halls": session.scalar(select(func.count(Hall.id)).where(Hall.is_active.is_(True))) or 0,
        "teachers": session.scalar(
            select(func.count(Teacher.id)).where(Teacher.is_active.is_(True))
        )
        or 0,
        "courses": session.scalar(select(func.count(Course.id)).where(Course.is_active.is_(True)))
        or 0,
        "classes": session.scalar(select(func.count(Cohort.id)).where(Cohort.term_id == term_id))
        or 0,
        "offerings": session.scalar(
            select(func.count(Offering.id)).where(Offering.term_id == term_id)
        )
        or 0,
        "sessions": session.scalar(
            select(func.count(SessionRow.id)).where(SessionRow.term_id == term_id)
        )
        or 0,
        "preferences": session.scalar(
            select(func.count(Availability.id)).where(Availability.owner_type == "teacher")
        )
        or 0,
    }
    return {
        "checks": [asdict(c) for c in checks],
        "errors": errors,
        "warnings": len(checks) - errors,
        "ready": errors == 0 and counts["sessions"] > 0,
        "counts": counts,
    }
