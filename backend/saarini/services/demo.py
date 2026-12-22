"""Demo data: load a synthetic department into a term (marked as demo) and remove it again in
one click (spec 11.3 step 6 and 17.3).

Depends on: services.synth, io.workbook, db.models. Every record the demo import creates gets
is_demo = True; removal deletes exactly those records (and what hangs off them).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Availability,
    Base,
    Building,
    Cohort,
    Course,
    Hall,
    Offering,
    Programme,
    Teacher,
)
from saarini.io.workbook import import_workbook
from saarini.services.session_sync import sync_term
from saarini.services.synth import workbook_bytes
from saarini.services.term_compile import unit_index

DEMO_TABLES = {"programmes", "halls", "buildings", "teachers", "courses", "cohorts", "offerings"}


def _model(table: str) -> Any:
    for mapper in Base.registry.mappers:
        if mapper.class_.__tablename__ == table:
            return mapper.class_
    return None


def _created(undo: dict[str, Any]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for _, part in undo.get("parts", []):
        if part.get("tracked"):
            out += [(t, i) for t, i in part.get("created", [])]
        else:
            table = part.get("table")
            out += [(table, i) for i in part.get("created", []) if table]
            out += [(r["table"], r["id"]) for r in part.get("refs_created", [])]
    return out


def load_demo(session: Session, term_id: int, scale: str, actor_id: int | None) -> dict[str, Any]:
    results, undo = import_workbook(
        session, workbook_bytes(scale), "demo.xlsx", term_id, actor_id, skip_errors=True
    )
    marked = 0
    for table, row_id in _created(undo):
        if table not in DEMO_TABLES:
            continue
        model = _model(table)
        row = session.get(model, row_id) if model else None
        if row is not None and hasattr(row, "is_demo"):
            row.is_demo = True
            marked += 1
    session.flush()
    return {"sheets": [r.__dict__ for r in results], "marked": marked}


def has_demo(session: Session) -> bool:
    return any(
        session.scalar(select(m.id).where(m.is_demo.is_(True)).limit(1))
        for m in (Teacher, Hall, Course, Cohort)
    )


def remove_demo(session: Session, term_id: int | None) -> int:
    removed = 0
    for model in (Offering, Cohort):
        rows = list(session.scalars(select(model).where(model.is_demo.is_(True))))
        for r in rows:
            session.delete(r)
        removed += len(rows)
        session.flush()
    teacher_ids = list(session.scalars(select(Teacher.id).where(Teacher.is_demo.is_(True))))
    hall_ids = list(session.scalars(select(Hall.id).where(Hall.is_demo.is_(True))))
    session.execute(
        delete(Availability).where(
            Availability.owner_type == "teacher", Availability.owner_id.in_(teacher_ids or [-1])
        )
    )
    session.execute(
        delete(Availability).where(
            Availability.owner_type == "hall", Availability.owner_id.in_(hall_ids or [-1])
        )
    )
    for model in (Course, Teacher, Hall, Building, Programme):
        rows = list(session.scalars(select(model).where(model.is_demo.is_(True))))
        for r in rows:
            session.delete(r)
        removed += len(rows)
        session.flush()
    if term_id:
        sync_term(session, unit_index(session, term_id), term_id)
    return removed
