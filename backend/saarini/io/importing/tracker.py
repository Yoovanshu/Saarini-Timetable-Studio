"""Record what an import created, changed or removed so it can be undone.

Depends on: sqlalchemy. Undo restores changed fields, deletes created rows (newest first) and
puts removed rows back (children of a removed row must be removed, and so recorded, first).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from saarini.db.models import Base


def _json(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    return v


@dataclass
class Tracker:
    created: list[tuple[str, int]] = field(default_factory=list)
    updated: list[tuple[str, int, dict[str, Any]]] = field(default_factory=list)
    deleted: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def add(self, session: Session, row: Any) -> Any:
        session.add(row)
        session.flush()
        self.created.append((row.__tablename__, row.id))
        return row

    def change(self, row: Any, values: dict[str, Any]) -> bool:
        before = {k: getattr(row, k) for k in values if getattr(row, k) != values[k]}
        if not before:
            return False
        self.updated.append((row.__tablename__, row.id, {k: _json(v) for k, v in before.items()}))
        for k, v in values.items():
            setattr(row, k, v)
        return True

    def delete(self, session: Session, row: Any) -> None:
        """Remove a row, keeping a copy so Undo can put it back."""
        snap = {
            c.key: _json(getattr(row, c.key))
            for c in row.__table__.columns
            if c.key not in ("created_at", "updated_at")
        }
        self.deleted.append((row.__tablename__, snap))
        session.delete(row)
        session.flush()

    def dump(self) -> dict[str, Any]:
        return {
            "tracked": True,
            "created": self.created,
            "updated": self.updated,
            "deleted": self.deleted,
        }


def _model(table: str) -> Any:
    for mapper in Base.registry.mappers:
        if mapper.class_.__tablename__ == table:
            return mapper.class_
    raise LookupError(table)


def undo_tracked(session: Session, data: dict[str, Any]) -> None:
    for table, row_id, before in reversed(data.get("updated", [])):
        row = session.get(_model(table), row_id)
        if row is not None:
            for k, v in before.items():
                setattr(row, k, v)
    session.flush()
    for table, row_id in reversed(data.get("created", [])):
        row = session.get(_model(table), row_id)
        if row is not None:
            session.delete(row)
            session.flush()
    for table, snap in reversed(data.get("deleted", [])):  # parents were removed last
        model = _model(table)
        if session.get(model, snap["id"]) is None:
            session.add(model(**snap))
            session.flush()
