"""Write entries to the audit log (data changes, imports, exports, publishes, restores).

Depends on: db.models.AuditEntry. Callers pass the acting user (or None for the system).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from saarini.db.models import AuditEntry, User


def record(
    session: Session,
    actor: User | None,
    action: str,
    entity: str = "",
    entity_id: int | None = None,
    summary: str = "",
    diff: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEntry(
            user_id=actor.id if actor else None,
            username=actor.username if actor else "system",
            action=action,
            entity=entity,
            entity_id=entity_id,
            summary=summary,
            diff=diff,
        )
    )


def changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """{field: [old, new]} for fields whose value changed."""
    return {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
