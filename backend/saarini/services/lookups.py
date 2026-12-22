"""Read lookup lists as domain objects (size classes, designation priorities).

Depends on: db.models.Lookup, domain.sizes.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Lookup
from saarini.domain.sizes import SizeClass


def size_classes(session: Session) -> list[SizeClass]:
    rows = session.scalars(
        select(Lookup).where(Lookup.kind == "size_class", Lookup.is_active.is_(True))
    )
    return [SizeClass(r.key, r.label, int(r.data.get("min_capacity", 0))) for r in rows]


def designation_priorities(session: Session) -> dict[str, str]:
    rows = session.scalars(select(Lookup).where(Lookup.kind == "designation"))
    return {r.key: str(r.data.get("priority", "normal")) for r in rows}
