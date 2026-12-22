"""Global tables: settings, users, login sessions, audit log and editable lookup lists.

Depends on: db.base.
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

from saarini.db.base import Base, Tracked, UTCDateTime, utcnow

DEFAULT_HEADER_LINES = ["UNIVERSITY OF DELHI", "FACULTY OF COMMERCE & BUSINESS"]
DEFAULT_SIGNATORY_LINES = ["Name", "Designation"]
DEFAULT_TITLE_FORMAT = "TIME TABLE - {START_MONTH}, {START_YEAR} TO {END_MONTH} {END_YEAR}"


class Setting(Tracked, Base):
    """The single settings row (id = 1)."""

    __tablename__ = "settings"
    app_name: Mapped[str] = mapped_column(String(80), default="Saarini")
    header_lines: Mapped[list[Any]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_HEADER_LINES)
    )
    department_name: Mapped[str] = mapped_column(String(200), default="")
    logo_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    signatory_lines: Mapped[list[Any]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_SIGNATORY_LINES)
    )
    title_format: Mapped[str] = mapped_column(String(200), default=DEFAULT_TITLE_FORMAT)
    time_format: Mapped[str] = mapped_column(String(4), default="24h")
    date_format: Mapped[str] = mapped_column(String(20), default="DD MMM YYYY")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    density: Mapped[str] = mapped_column(String(16), default="comfortable")
    idle_timeout_hours: Mapped[int] = mapped_column(Integer, default=8)
    backups_keep: Mapped[int] = mapped_column(Integer, default=30)
    network_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    setup_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    whats_new_seen: Mapped[str] = mapped_column(String(20), default="")
    extra: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class User(Tracked, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))  # admin | editor | viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(300), default="")


class AuditEntry(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(32))
    entity: Mapped[str] = mapped_column(String(48), default="")
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    diff: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Lookup(Tracked, Base):
    """Editable lists: size_class, designation, course_type, component_type, hall_feature, title.

    `data` holds kind-specific values, e.g. size_class {"min_capacity": 41},
    designation {"priority": "high", "weekly_load": null}.
    """

    __tablename__ = "lookups"
    __table_args__ = (UniqueConstraint("kind", "key", name="uq_lookups_kind_key"),)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ImportRecord(Base):
    """One committed import, with what is needed to undo it."""

    __tablename__ = "imports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    entity: Mapped[str] = mapped_column(String(48))
    filename: Mapped[str] = mapped_column(String(255), default="")
    mode: Mapped[str] = mapped_column(String(16), default="upsert")
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    undo: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    undone_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
