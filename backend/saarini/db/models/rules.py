"""Rules and generation settings for a term: configurable rules (spec 9.2), sync groups,
solver settings (weights, allow unplaced, seed) and a record of every solver run.

Depends on: db.base. Rule scope and params are JSON so new rule types need no migration:
scope = {"kind": "everyone|department|programme|class|section|course|batch", "ids": [..]}.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked, UTCDateTime


class Rule(Tracked, Base):
    __tablename__ = "rules"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    scope: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    strength: Mapped[str] = mapped_column(
        String(16), default="high"
    )  # must|low|medium|high|very_high
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(240), default="")
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)  # set when cloned
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class SyncGroup(Tracked, Base):
    """Batches whose sessions run at the same time, matched by session number."""

    __tablename__ = "sync_groups"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    batch_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    strength: Mapped[str] = mapped_column(String(16), default="must")
    note: Mapped[str] = mapped_column(String(240), default="")
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)


DEFAULT_TEACHER_GAP = 2  # free periods a teacher may wait between two classes of a day
# A teacher's run of back-to-back periods: after this many the next costs (soft), and a run above
# the cap is not allowed (hard), and a day above the soft cap costs. Terms this copy CREATES start
# at these; an existing row has 0 (off) from migration 0006 and the model default is 0.
DEFAULT_TEACHER_BREAK_AFTER = 2
DEFAULT_TEACHER_RUN_MAX = 4
DEFAULT_TEACHER_DAY_SOFT = 5
# Share of a class a hall may seat too few for it to still be allowed (soft, a little costly). A
# term whose settings are made by this copy starts here; an existing row and the column default
# (0.0) are untouched.
DEFAULT_CAPACITY_TOLERANCE = 0.10


class SolverSettings(Tracked, Base):
    __tablename__ = "solver_settings"
    term_id: Mapped[int] = mapped_column(
        ForeignKey("terms.id", ondelete="CASCADE"), unique=True, index=True
    )
    weights: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # goal -> weight
    allow_unplaced: Mapped[bool] = mapped_column(Boolean, default=True)
    capacity_tolerance: Mapped[float] = mapped_column(Float, default=0.0)
    seed: Mapped[int] = mapped_column(Integer, default=1)
    tutorial_max: Mapped[int] = mapped_column(Integer, default=30)
    cabin_max: Mapped[int] = mapped_column(Integer, default=15)
    cabin_usual: Mapped[int] = mapped_column(Integer, default=12)
    min_elective_size: Mapped[int] = mapped_column(Integer, default=20)
    # How hard Generate tries to place tutorials (1 only as a filler ... 5 as hard as lectures)
    tutorial_priority: Mapped[int] = mapped_column(Integer, default=3)
    rank_teachers: Mapped[bool] = mapped_column(Boolean, default=True)  # seniority counts
    activity_from: Mapped[int | None] = mapped_column(Integer, nullable=True)  # period, None = off
    # Free periods a student may wait between two classes of a day; more is a warning. 0 = no limit
    max_student_gap: Mapped[int] = mapped_column(Integer, default=2)
    # The same for a teacher's classes on a day. 0 = no limit. A term whose settings are made by
    # this copy starts at DEFAULT_TEACHER_GAP (the office switched the limit on, 16 November 2026).
    max_teacher_gap: Mapped[int] = mapped_column(Integer, default=DEFAULT_TEACHER_GAP)
    # Teachers' runs of consecutive periods (lunch ends a run). All 0 = off; migration 0006.
    teacher_break_after: Mapped[int] = mapped_column(Integer, default=DEFAULT_TEACHER_BREAK_AFTER)
    teacher_run_max: Mapped[int] = mapped_column(Integer, default=DEFAULT_TEACHER_RUN_MAX)
    teacher_day_soft: Mapped[int] = mapped_column(Integer, default=DEFAULT_TEACHER_DAY_SOFT)


class SolverRun(Base):
    __tablename__ = "solver_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int | None] = mapped_column(
        ForeignKey("versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    base_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[str] = mapped_column(String(16))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    log: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
