"""Timetable versions and where each session sits in them.

Depends on: db.base, db.models.offerings (sessions). A term has many versions (drafts, one
published); a placement puts one session in one version at (day, start period, hall). Deleting a
session or hall removes or clears the placement through the foreign keys.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked, UTCDateTime


class Version(Tracked, Base):
    __tablename__ = "versions"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | published | archived
    based_on: Mapped[int | None] = mapped_column(
        ForeignKey("versions.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    published_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    solver_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Placement(Tracked, Base):
    __tablename__ = "placements"
    __table_args__ = (
        UniqueConstraint("version_id", "session_id", name="uq_placements_version_session"),
    )
    version_id: Mapped[int] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), index=True
    )
    day: Mapped[int] = mapped_column(Integer)
    start_period: Mapped[int] = mapped_column(Integer)
    hall_id: Mapped[int | None] = mapped_column(
        ForeignKey("halls.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(12), default="manual")  # solver|manual|import|clone
    note: Mapped[str] = mapped_column(String(240), default="")


class AcknowledgedIssue(Base):
    """A warning the admin chose to accept for one version."""

    __tablename__ = "acknowledged_issues"
    __table_args__ = (UniqueConstraint("version_id", "issue_key", name="uq_ack_version_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), index=True
    )
    issue_key: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(String(240), default="")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
