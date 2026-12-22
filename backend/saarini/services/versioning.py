"""Publishing versions (spec 14): exactly one published version per term. Publishing freezes
a snapshot of every name and label (so old prints stay correct) and archives the previously
published version.

Depends on: db.models (Version), services.export_data, domain.export_doc. Revert is
"duplicate any version into a new draft" (api.versions), so history is never rewritten.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.errors import AppError
from saarini.db.models import User, Version
from saarini.domain import export_doc as doc
from saarini.messages import msg
from saarini.services import audit
from saarini.services.export_data import live_export_input


def publish(session: Session, version: Version, actor: User) -> Version | None:
    """Publish a draft; returns the version that was archived, if any."""
    if version.status != "draft":
        raise AppError(409, "read_only", msg("publish_not_draft"))
    old = session.scalar(
        select(Version).where(Version.term_id == version.term_id, Version.status == "published")
    )
    version.status = "published"
    version.published_at = datetime.now(UTC)
    version.published_by = actor.id
    session.flush()
    version.snapshot = doc.to_dict(live_export_input(session, version))
    if old is not None:
        old.status = "archived"
    session.flush()
    audit.record(session, actor, "publish", "version", version.id, f"Published {version.name}")
    return old
