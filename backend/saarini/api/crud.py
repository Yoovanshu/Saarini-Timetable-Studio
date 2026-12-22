"""Small helpers shared by the CRUD routers: fetch-or-404, revision checks, applying updates.

Depends on: sqlalchemy, api.errors, services.audit.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from saarini.api.errors import conflict, not_found
from saarini.services.audit import changes


def get_or_404[T](session: Session, model: type[T], row_id: int, thing: str) -> T:
    row = session.get(model, row_id)
    if row is None:
        raise not_found(thing)
    return row


def check_rev(row: Any, rev: int) -> None:
    if row.rev != rev:
        raise conflict()


def apply_changes(row: Any, data: dict[str, Any], user_id: int | None) -> dict[str, Any]:
    """Set fields from `data` (skipping 'rev'), return {field: [old, new]} for what changed."""
    before = {k: getattr(row, k) for k in data if k != "rev"}
    after = {k: v for k, v in data.items() if k != "rev"}
    diff = changes(before, after)
    for k, v in after.items():
        setattr(row, k, v)
    if diff:
        row.updated_by = user_id
    return diff
