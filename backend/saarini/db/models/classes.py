"""Term-scoped student structure: classes (cohorts), sections, group sets, groups, elective
options. UI says "Class"; code says Cohort (class is a Python keyword).

Depends on: db.base. A single-section class has one hidden section.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked


class Cohort(Tracked, Base):
    __tablename__ = "cohorts"
    term_id: Mapped[int] = mapped_column(ForeignKey("terms.id", ondelete="CASCADE"), index=True)
    programme_id: Mapped[int] = mapped_column(
        ForeignKey("programmes.id", ondelete="RESTRICT"), index=True
    )
    semester: Mapped[int] = mapped_column(Integer)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    strength: Mapped[int] = mapped_column(Integer, default=0)
    home_halls: Mapped[list[Any]] = mapped_column(JSON, default=list)
    time_window: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    max_periods_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_consecutive: Mapped[int | None] = mapped_column(Integer, nullable=True)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    tutorial_halls: Mapped[list[Any]] = mapped_column(JSON, default=list)
    tutorial_cabin_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    track_rules: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Plain integer, no foreign key: a stale id must never block a delete.
    lectures_with: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Section(Tracked, Base):
    __tablename__ = "sections"
    __table_args__ = (UniqueConstraint("cohort_id", "name", name="uq_sections_cohort_name"),)
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    strength: Mapped[int] = mapped_column(Integer, default=0)
    # Of `strength`, the students of other colleges: they attend lectures only and are not put in
    # tutorial or practical groups. 0 (the default) means every student is the department's own.
    outside_strength: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class GroupSet(Tracked, Base):
    __tablename__ = "group_sets"
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24))
    scope: Mapped[str] = mapped_column(String(16), default="per_section")
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    applies_to: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Group(Tracked, Base):
    __tablename__ = "groups"
    group_set_id: Mapped[int] = mapped_column(
        ForeignKey("group_sets.id", ondelete="CASCADE"), index=True
    )
    section_id: Mapped[int | None] = mapped_column(
        ForeignKey("sections.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    strength: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outside_strength: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    electives: Mapped[list[Any]] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    track: Mapped[str | None] = mapped_column(String(8), nullable=True)


class ElectiveOption(Tracked, Base):
    __tablename__ = "elective_options"
    __table_args__ = (UniqueConstraint("cohort_id", "key", name="uq_elective_options_cohort_key"),)
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(16))
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), index=True
    )
    label: Mapped[str] = mapped_column(String(120), default="")
    enrolled: Mapped[int | None] = mapped_column(Integer, nullable=True)
