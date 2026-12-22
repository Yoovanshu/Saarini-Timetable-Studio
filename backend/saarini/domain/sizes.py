"""Hall size classes: which class a capacity falls into.

PURE. Classes are (key, label, min_capacity); a hall belongs to the class with the largest
min_capacity that its capacity reaches. Defaults: Small 0+, Medium 41+, Medium-High 76+, Max 121+.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SizeClass:
    key: str
    label: str
    min_capacity: int


def size_class_for(capacity: int, classes: list[SizeClass]) -> SizeClass | None:
    eligible = [c for c in classes if capacity >= c.min_capacity]
    return max(eligible, key=lambda c: c.min_capacity) if eligible else None


def rank_of(key: str | None, classes: list[SizeClass]) -> int:
    """1-based position in ascending order of min_capacity (0 if unknown). Used for 1-4 bars."""
    ordered = sorted(classes, key=lambda c: c.min_capacity)
    for i, c in enumerate(ordered, start=1):
        if c.key == key:
            return i
    return 0
