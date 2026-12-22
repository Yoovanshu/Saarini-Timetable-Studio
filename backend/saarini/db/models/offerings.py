"""What runs this term: offerings (a course for an audience), their components (lecture,
tutorial, practical, other), batches (one teacher team and weekly periods for a sub-audience),
batch teachers, and generated sessions.

Depends on: db.base. Sessions are regenerated from batches, keyed by (batch_id, index) so their
ids (and later their placements) survive edits.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked


class Offering(Tracked, Base):
    __tablename__ = "offerings"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), index=True
    )
    audience: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    label_override: Mapped[str] = mapped_column(String(120), default="")
    colour_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Component(Tracked, Base):
    __tablename__ = "components"
    offering_id: Mapped[int] = mapped_column(
        ForeignKey("offerings.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # lecture | tutorial | practical | other
    label: Mapped[str] = mapped_column(String(60), default="")
    chain_batches: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_hall: Mapped[bool] = mapped_column(Boolean, default=True)
    required_features: Mapped[list[Any]] = mapped_column(JSON, default=list)
    preferred_halls: Mapped[list[Any]] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    auto_group: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Batch(Tracked, Base):
    __tablename__ = "batches"
    component_id: Mapped[int] = mapped_column(
        ForeignKey("components.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))
    audience: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    headcount_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    periods_per_week: Mapped[int] = mapped_column(Integer)
    block_pattern: Mapped[str] = mapped_column(String(32), default="auto")
    teaching_mode: Mapped[str] = mapped_column(String(16), default="co_teach")
    preferred_halls: Mapped[list[Any]] = mapped_column(JSON, default=list)
    hall_lock: Mapped[int | None] = mapped_column(
        ForeignKey("halls.id", ondelete="SET NULL"), nullable=True
    )
    required_features: Mapped[list[Any]] = mapped_column(JSON, default=list)
    pins: Mapped[list[Any]] = mapped_column(JSON, default=list)
    sync_group_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_auto: Mapped[bool] = mapped_column(Boolean, default=False)
    chain_group: Mapped[str] = mapped_column(String(60), default="")


class BatchTeacher(Base):
    __tablename__ = "batch_teachers"
    __table_args__ = (UniqueConstraint("batch_id", "teacher_id", name="uq_batch_teachers"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)


class Session(Base):
    """One schedulable meeting generated from a batch's block pattern."""

    __tablename__ = "sessions"
    __table_args__ = (UniqueConstraint("batch_id", "index", name="uq_sessions_batch_index"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)
    index: Mapped[int] = mapped_column(Integer)
    duration_periods: Mapped[int] = mapped_column(Integer)
    teacher_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    teacher_override: Mapped[bool] = mapped_column(Boolean, default=False)
    headcount: Mapped[int] = mapped_column(Integer, default=0)
    headcount_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
