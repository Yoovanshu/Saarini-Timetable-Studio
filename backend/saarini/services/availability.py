"""Read and write availability rows (teacher, hall, cohort, section, department grids).

Depends on: db.models.Availability, domain.availability.
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saarini.db.models import Availability

OWNER_TYPES = ("teacher", "hall", "cohort", "section", "department")


def get_row(
    session: Session, owner_type: str, owner_id: int, term_id: int | None
) -> Availability | None:
    q = select(Availability).where(
        Availability.owner_type == owner_type, Availability.owner_id == owner_id
    )
    q = (
        q.where(Availability.term_id.is_(None))
        if term_id is None
        else q.where(Availability.term_id == term_id)
    )
    return session.scalar(q)


def effective_grid(session: Session, owner_type: str, owner_id: int, term_id: int | None) -> dict:
    """The term's own grid if there is one, otherwise the default grid for every term."""
    if term_id is not None:
        row = get_row(session, owner_type, owner_id, term_id)
        if row is not None:
            return row.grid
    row = get_row(session, owner_type, owner_id, None)
    return row.grid if row else {}


def all_grids(session: Session, owner_type: str, term_id: int | None) -> dict[int, dict]:
    """owner_id -> effective grid, for every owner of this type that has one."""
    rows = session.scalars(select(Availability).where(Availability.owner_type == owner_type))
    defaults: dict[int, dict] = {}
    specific: dict[int, dict] = {}
    for r in rows:
        if r.term_id is None:
            defaults[r.owner_id] = r.grid
        elif r.term_id == term_id:
            specific[r.owner_id] = r.grid
    return {**defaults, **specific}


def delete_availability(session: Session, owner_type: str, owner_id: int) -> None:
    session.execute(
        delete(Availability).where(
            Availability.owner_type == owner_type, Availability.owner_id == owner_id
        )
    )
