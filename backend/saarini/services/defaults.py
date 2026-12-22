"""Default rows created on a fresh database: settings and the editable lookup lists.

Depends on: db.models. Values are generic first-run defaults (spec 7.1), never real data.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Lookup, Setting

DEFAULT_LOOKUPS: dict[str, list[tuple[str, str, dict[str, object]]]] = {
    "size_class": [
        ("small", "Small", {"min_capacity": 0}),
        ("medium", "Medium", {"min_capacity": 41}),
        ("medium_high", "Medium-High", {"min_capacity": 76}),
        ("max", "Max", {"min_capacity": 121}),
    ],
    "designation": [
        # Five levels, highest first (Level 1 is "top", Level 5 is "low"); see model.priority_cost
        ("senior_professor", "Senior Professor", {"priority": "top", "weekly_load": None}),
        ("professor", "Professor", {"priority": "highest", "weekly_load": None}),
        ("associate_professor", "Associate Professor", {"priority": "high", "weekly_load": None}),
        ("assistant_professor", "Assistant Professor", {"priority": "normal", "weekly_load": None}),
        ("guest_faculty", "Guest Faculty (ad hoc)", {"priority": "low", "weekly_load": None}),
        ("tutor", "Tutor / Research Scholar", {"priority": "low", "weekly_load": None}),
    ],
    "course_type": [
        ("core", "Core", {}),
        ("elective", "Elective", {}),
        ("skill", "Skill", {}),
        ("open_elective", "Open elective", {}),
        ("research", "Research", {}),
        ("other", "Other", {}),
    ],
    "component_type": [
        ("lecture", "Lecture", {"short": "L"}),
        ("tutorial", "Tutorial", {"short": "T"}),
        ("practical", "Practical", {"short": "P"}),
        ("other", "Other", {"short": "O"}),
    ],
    "hall_feature": [
        ("projector", "Projector", {}),
        ("computers", "Computer lab", {}),
        ("smart_board", "Smart board", {}),
        ("audio", "Microphone and speakers", {}),
        ("step_free", "Step-free access", {}),
    ],
    "title": [
        ("prof", "Prof.", {}),
        ("dr", "Dr", {}),
        ("mr", "Mr", {}),
        ("ms", "Ms", {}),
        ("mrs", "Mrs", {}),
    ],
}
LOOKUP_KINDS = tuple(DEFAULT_LOOKUPS)


def seed_defaults(session: Session) -> None:
    """Create the settings row and default lookups if they are missing. Safe to run often."""
    if session.get(Setting, 1) is None:
        session.add(Setting(id=1))
    for kind, items in DEFAULT_LOOKUPS.items():
        exists = session.scalar(select(Lookup.id).where(Lookup.kind == kind).limit(1))
        if exists:
            continue
        for order, (key, label, data) in enumerate(items):
            session.add(Lookup(kind=kind, key=key, label=label, sort_order=order, data=data))
