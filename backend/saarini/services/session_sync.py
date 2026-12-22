"""Keep generated sessions in step with batches (spec 7.2 "sessions").

Depends on: db.models (Offering, Component, Batch, BatchTeacher, Session), domain.sessions,
domain.students. Sessions are matched by (batch_id, index): existing ones keep their id (and
later their placements); extra ones are deleted; missing ones are created.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saarini.db.models import Batch, BatchTeacher, Component, Offering
from saarini.db.models import Session as SessionRow
from saarini.domain.sessions import plan_sessions
from saarini.domain.students import UnitIndex, evaluate, headcount, planned_headcount


def audience_count(
    index: UnitIndex, audience: dict[str, Any], override: int | None = None, doc: bool = False
) -> tuple[int, bool]:
    """(students, estimated): the override, else the plan from subject totals when final student
    lists are not in yet, else the headcount of the units.

    `doc=True` is for a tutorial or practical: students of other colleges attend lectures only,
    so they are left out (a class with none recorded counts exactly as before)."""
    if override is not None:
        return override, False
    planned = planned_headcount(index, audience, doc)
    if planned is not None:
        return planned, True
    hc = headcount(index, evaluate(index, audience), doc)
    return hc.count, hc.estimated


DOC_ONLY_KINDS = ("tutorial", "practical")


def batch_audience(batch: Batch, offering: Offering) -> dict[str, Any]:
    return batch.audience or offering.audience or {}


def batch_teacher_ids(session: Session, batch_id: int) -> list[int]:
    rows = session.scalars(
        select(BatchTeacher)
        .where(BatchTeacher.batch_id == batch_id)
        .order_by(BatchTeacher.position)
    )
    return [r.teacher_id for r in rows]


def sync_batch(
    session: Session, index: UnitIndex, offering: Offering, batch: Batch
) -> list[SessionRow]:
    teachers = batch_teacher_ids(session, batch.id)
    plans = plan_sessions(
        batch.periods_per_week, batch.block_pattern, teachers, batch.teaching_mode
    )
    comp = session.get(Component, batch.component_id)
    count, estimated = audience_count(
        index,
        batch_audience(batch, offering),
        batch.headcount_override,
        doc=comp is not None and comp.kind in DOC_ONLY_KINDS,
    )
    existing = {
        s.index: s
        for s in session.scalars(select(SessionRow).where(SessionRow.batch_id == batch.id))
    }
    out = []
    for plan in plans:
        row = existing.pop(plan.index, None)
        if row is None:
            row = SessionRow(term_id=offering.term_id, batch_id=batch.id, index=plan.index)
            session.add(row)
        row.duration_periods = plan.duration
        if not row.teacher_override:
            row.teacher_ids = list(plan.teacher_ids)
        row.headcount = count
        row.headcount_estimated = estimated
        out.append(row)
    for row in existing.values():
        session.delete(row)
    session.flush()
    return out


def sync_offering(session: Session, index: UnitIndex, offering: Offering) -> None:
    comps = session.scalars(select(Component).where(Component.offering_id == offering.id))
    for comp in comps:
        for batch in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
            sync_batch(session, index, offering, batch)


def sync_term(session: Session, index: UnitIndex, term_id: int) -> None:
    """Refresh every session of a term (after class structure changes, headcounts move)."""
    for off in session.scalars(select(Offering).where(Offering.term_id == term_id)):
        sync_offering(session, index, off)


def delete_offering_sessions(session: Session, offering_id: int) -> None:
    comp_ids = select(Component.id).where(Component.offering_id == offering_id)
    batch_ids = select(Batch.id).where(Batch.component_id.in_(comp_ids))
    session.execute(delete(SessionRow).where(SessionRow.batch_id.in_(batch_ids)))
