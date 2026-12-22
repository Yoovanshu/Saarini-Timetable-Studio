"""Audit log: newest first, filterable by action or entity, paged by id.

Depends on: db.models.AuditEntry, api.deps.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_admin
from saarini.api.schemas import ORM
from saarini.db.models import AuditEntry, User

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditOut(ORM):
    id: int
    at: datetime
    username: str
    action: str
    entity: str
    entity_id: int | None
    summary: str
    diff: dict[str, Any] | None


@router.get("", response_model=list[AuditOut])
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = None,
    action: str | None = None,
    entity: str | None = None,
    _: User = Depends(require_admin),
    session: Session = DB,
) -> list[AuditEntry]:
    q = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit)
    if before_id:
        q = q.where(AuditEntry.id < before_id)
    if action:
        q = q.where(AuditEntry.action == action)
    if entity:
        q = q.where(AuditEntry.entity == entity)
    return list(session.scalars(q))
