"""Pure time grid rules (spec 3.2 and 7.2)."""

from __future__ import annotations

import pytest

from saarini.domain.sizes import SizeClass, size_class_for
from saarini.domain.timegrid import (
    boundaries,
    build_periods,
    default_period_dicts,
    fmt_print,
    natural_pairs,
    parse_hhmm,
)


def test_parse_and_format() -> None:
    assert parse_hhmm("08:25") == 505
    assert parse_hhmm("8:25") == 505
    assert fmt_print(505) == "8:25"
    with pytest.raises(ValueError):
        parse_hhmm("25:00")


def test_default_grid_boundaries() -> None:
    periods = build_periods(default_period_dicts())
    kinds = [b.kind for b in boundaries(periods, 10)]
    # P1|P2 none, P2|P3 soft (10 min), P3|P4 none, P4|P5 hard (lunch 30), ...
    assert kinds == ["none", "soft", "none", "hard", "none", "soft", "none", "soft", "none"]
    assert natural_pairs(periods, 10) == [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]


def test_short_break_setting_changes_boundary_kind() -> None:
    periods = build_periods(default_period_dicts())
    assert [b.kind for b in boundaries(periods, 5)].count("hard") == 4


def test_size_classes() -> None:
    classes = [
        SizeClass("small", "Small", 0),
        SizeClass("medium", "Medium", 41),
        SizeClass("medium_high", "Medium-High", 76),
        SizeClass("max", "Max", 121),
    ]
    assert size_class_for(40, classes).key == "small"  # type: ignore[union-attr]
    assert size_class_for(41, classes).key == "medium"  # type: ignore[union-attr]
    assert size_class_for(120, classes).key == "medium_high"  # type: ignore[union-attr]
    assert size_class_for(500, classes).key == "max"  # type: ignore[union-attr]
