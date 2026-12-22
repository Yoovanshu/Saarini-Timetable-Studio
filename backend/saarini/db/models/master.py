"""Master data shared by all terms: buildings, halls, teachers, courses, programmes,
and availability grids.

Depends on: db.base. `colour` columns hold an index (1-12) into the categorical palette
tokens, never a raw colour. `is_demo` marks synthetic demo records (removable in one click).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from saarini.db.base import Base, Tracked


class Building(Tracked, Base):
    __tablename__ = "buildings"
    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[str] = mapped_column(String(32), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Hall(Tracked, Base):
    __tablename__ = "halls"
    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[str] = mapped_column(String(32), default="")
    building_id: Mapped[int | None] = mapped_column(
        ForeignKey("buildings.id", ondelete="SET NULL"), nullable=True, index=True
    )
    capacity: Mapped[int] = mapped_column(Integer)
    size_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    features: Mapped[list[Any]] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    colour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Student activities: lectures avoid this hall once the term's activity time starts
    keep_free: Mapped[bool] = mapped_column(Boolean, default=False)
    # Kept for extra tutorials of the 1-year class (for example Pragya Bhawan): no lecture,
    # practical or other class is placed here, and only teachers with
    # `Teacher.can_use_reserved_halls` may teach in it.
    reserved_for_tutorials: Mapped[bool] = mapped_column(Boolean, default=False)


class Teacher(Tracked, Base):
    __tablename__ = "teachers"
    title: Mapped[str] = mapped_column(String(32), default="")
    full_name: Mapped[str] = mapped_column(String(160))
    display_name: Mapped[str] = mapped_column(String(160), default="")
    short_name: Mapped[str] = mapped_column(String(32), default="")
    designation: Mapped[str] = mapped_column(String(64), default="")
    affiliation: Mapped[str] = mapped_column(String(16), default="department")
    email: Mapped[str] = mapped_column(String(160), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    priority: Mapped[str] = mapped_column(
        String(16), default="normal"
    )  # top|highest|high|normal|low
    # Important: the timing wishes in this teacher's availability grid become hard rules
    important: Mapped[bool] = mapped_column(Boolean, default=False)
    # May teach in a hall kept for extra tutorials (`Hall.reserved_for_tutorials`); off for all
    can_use_reserved_halls: Mapped[bool] = mapped_column(Boolean, default=False)
    max_periods_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_periods_week_strength: Mapped[str] = mapped_column(String(16), default="high")
    max_periods_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_periods_day_strength: Mapped[str] = mapped_column(String(16), default="high")
    max_consecutive: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_consecutive_strength: Mapped[str] = mapped_column(String(16), default="high")
    max_days_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_days_week_strength: Mapped[str] = mapped_column(String(16), default="high")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Programme(Tracked, Base):
    __tablename__ = "programmes"
    name: Mapped[str] = mapped_column(String(160))
    code: Mapped[str] = mapped_column(String(32), unique=True)
    level: Mapped[str] = mapped_column(String(16), default="pg")
    duration_semesters: Mapped[int] = mapped_column(Integer, default=4)
    colour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_time_window: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Opt in: when something has to give, core courses are kept before electives, skill courses
    # and tutorials (M.Com). Off for every other programme, which is scheduled as before.
    rank_courses: Mapped[bool] = mapped_column(Boolean, default=False)


class Course(Tracked, Base):
    __tablename__ = "courses"
    code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    short_name: Mapped[str] = mapped_column(String(60), default="")
    type: Mapped[str] = mapped_column(String(64), default="")
    credits: Mapped[float | None] = mapped_column(nullable=True)
    default_lecture_periods: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_tutorial_periods: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_practical_periods: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_block_pattern: Mapped[str] = mapped_column(String(32), default="auto")
    required_features: Mapped[list[Any]] = mapped_column(JSON, default=list)
    colour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    programme_hints: Mapped[list[Any]] = mapped_column(JSON, default=list)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Availability(Tracked, Base):
    """A day x period grid of states for a teacher, hall, cohort, section or the department.

    `grid` stores only non-neutral cells: {"0": {"1": "unavailable", "2": "avoid"}} where the
    outer key is the day index (0 = Monday) and the inner key the period index (1-based).
    term_id None means "default for every term".
    """

    __tablename__ = "availability"
    __table_args__ = (
        UniqueConstraint("owner_type", "owner_id", "term_id", name="uq_availability_owner"),
    )
    owner_type: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[int] = mapped_column(Integer, default=0)
    term_id: Mapped[int | None] = mapped_column(
        ForeignKey("terms.id", ondelete="CASCADE"), nullable=True
    )
    grid: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
