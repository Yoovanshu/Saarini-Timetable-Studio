"""Term-scoped tables (Phase 1 part): terms and their time templates.

Depends on: db.base. Classes, offerings and timetables are added in later phases.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked


class Term(Tracked, Base):
    __tablename__ = "terms"
    name: Mapped[str] = mapped_column(String(120))
    parity: Mapped[str] = mapped_column(String(8))  # odd | even
    start_month: Mapped[int] = mapped_column(Integer)
    start_year: Mapped[int] = mapped_column(Integer)
    end_month: Mapped[int] = mapped_column(Integer)
    end_year: Mapped[int] = mapped_column(Integer)
    teaching_days: Mapped[list[Any]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4])
    status: Mapped[str] = mapped_column(String(16), default="planning")
    cloned_from: Mapped[int | None] = mapped_column(
        ForeignKey("terms.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str] = mapped_column(Text, default="")


class TimeTemplate(Tracked, Base):
    """Periods of a term's day: [{"index": 1, "label": "P1", "start": "08:25", "end": "09:20"}]."""

    __tablename__ = "time_templates"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), unique=True)
    periods: Mapped[list[Any]] = mapped_column(JSON, default=list)
    short_break_max: Mapped[int] = mapped_column(Integer, default=10)
    allow_soft_boundary_doubles: Mapped[bool] = mapped_column(Boolean, default=True)
