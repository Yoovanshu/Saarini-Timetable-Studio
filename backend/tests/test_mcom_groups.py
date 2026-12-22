"""M.Com pure logic: track names and rules, and (later phases) the grouping engine."""

from __future__ import annotations

import pytest

from saarini.domain.combos import (
    CodeError,
    format_track_rules,
    infer_track,
    normalise_track,
    parse_track_rules,
)

RULES_TEXT = "credits=22; T1=3; T2=2+6; T3=1+10@S3"


def test_normalise_track() -> None:
    assert [normalise_track(x) for x in ("Track 1", "T1", "1", " track2 ", "t 3")] == [
        "T1",
        "T1",
        "T1",
        "T2",
        "T3",
    ]
    assert normalise_track("") is None and normalise_track(None) is None
    with pytest.raises(CodeError):
        normalise_track("Track X")


def test_parse_and_format_track_rules_round_trip() -> None:
    rules = parse_track_rules(RULES_TEXT)
    assert rules == {
        "credits": 22,
        "tracks": {
            "T1": {"electives": 3, "extra_credits": 0},
            "T2": {"electives": 2, "extra_credits": 6},
            "T3": {"electives": 1, "extra_credits": 10, "section": "S3"},
        },
    }
    assert format_track_rules(rules) == RULES_TEXT
    plain = parse_track_rules("credits=22; all=2")
    assert plain == {"credits": 22, "electives": 2, "extra_credits": 0}
    assert format_track_rules(plain) == "credits=22; all=2"
    assert parse_track_rules("  ") is None and format_track_rules(None) == ""
    for bad in ("T1", "T1=x", "credits=lots", "all=2; T1=3", "Q=1"):
        with pytest.raises(CodeError):
            parse_track_rules(bad)


def test_infer_track_by_section_then_by_count() -> None:
    rules = parse_track_rules(RULES_TEXT)
    assert infer_track(rules, "S3", 1) == "T3"  # the section rule wins
    assert infer_track(rules, "A", 3) == "T1"
    assert infer_track(rules, "B", 2) == "T2"
    with pytest.raises(CodeError):  # one elective in an ordinary section fits no open track
        infer_track(rules, "A", 1)
    ambiguous = parse_track_rules("credits=22; T1=2; T2=2+6")
    with pytest.raises(CodeError, match="Track 1 or Track 2"):
        infer_track(ambiguous, "A", 2)
    assert infer_track(None, "A", 2) is None
    assert infer_track(parse_track_rules("credits=22; all=2"), "A", 2) is None


# ---------------------------------------------------------------- the grouping engine (pure)
from itertools import combinations  # noqa: E402

from saarini.domain.tutorial_groups import (  # noqa: E402
    Member,
    choose_teacher,
    pack,
    parts_needed,
    reconcile,
    split_by_free_slots,
    split_parts,
    split_sections,
)
from tests.test_validator import make_model, sess  # noqa: E402


def member(
    code: str,
    size: int,
    section: str = "A",
    electives: tuple[str, ...] = (),
    cid: int = 1,
    bit: int = 0,
) -> Member:
    return Member((cid, code, ""), section, frozenset(electives), size, 1 << bit)


def sample() -> list[Member]:
    return [
        member("AF3F5H3", 18, "A", ("F3", "F5", "H3"), bit=0),
        member("AF3F5I3", 12, "A", ("F3", "F5", "I3"), bit=1),
        member("AF3H3", 9, "A", ("F3", "H3"), bit=2),
        member("BF3F5H3", 20, "B", ("F3", "F5", "H3"), bit=3),
        member("BF3I3", 7, "B", ("F3", "I3"), bit=4),
        member("S3F3", 4, "S3", ("F3",), bit=5),
    ]


OWN = frozenset({"F3"})


def test_pack_covers_everyone_once_within_the_limit_and_is_deterministic() -> None:
    ms = sample()
    groups = pack(ms, 30, OWN)
    flat = [m.key for g in groups for m in g]
    assert sorted(flat) == sorted(m.key for m in ms) and len(set(flat)) == len(flat)
    assert all(sum(m.size for m in g) <= 30 for g in groups)
    assert [[m.key for m in g] for g in pack(list(reversed(ms)), 30, OWN)] == [
        [m.key for m in g] for g in groups
    ]
    # the worked example: AF3F5H3 (18) takes AF3F5I3 (12), which shares its section and F5
    mine = next(g for g in groups if any(m.code == "AF3F5H3" for m in g))
    assert {m.code for m in mine} == {"AF3F5H3", "AF3F5I3"}


def test_pack_leaves_an_oversize_code_alone() -> None:
    groups = pack([member("AF3", 45), member("BF3", 5, "B", bit=1)], 30, OWN)
    assert [m.code for m in groups[0]] == ["AF3"] and len(groups) == 2
    assert parts_needed(45, 30) == 2 and parts_needed(30, 30) == 1 and parts_needed(61, 30) == 3


def test_reconcile_with_no_change_returns_the_same_groups() -> None:
    ms = sample()
    plans = reconcile(ms, 30, [], OWN)
    existing = [(100 + i, [m.key for m in p.members]) for i, p in enumerate(plans)]
    again = reconcile(ms, 30, existing, OWN)
    assert [(p.batch_id, [m.key for m in p.members]) for p in again] == [
        (bid, sorted(keys, key=lambda k: (-next(m.size for m in ms if m.key == k), k)))
        for bid, keys in existing
    ]


def test_reconcile_drops_removed_codes_evicts_for_growth_and_homes_new_ones() -> None:
    ms = sample()
    plans = reconcile(ms, 30, [], OWN)
    existing = [(100 + i, [m.key for m in p.members]) for i, p in enumerate(plans)]
    # a code is removed
    fewer = [m for m in ms if m.code != "AF3H3"]
    after = reconcile(fewer, 30, existing, OWN)
    assert "AF3H3" not in {m.code for p in after for m in p.members}
    assert {p.batch_id for p in after if p.batch_id} <= {b for b, _ in existing}
    # a code grows past the limit: the smallest code leaves its group
    grown = [
        m if m.code != "AF3F5I3" else member("AF3F5I3", 25, "A", ("F3", "F5", "I3"), bit=1)
        for m in ms
    ]
    after = reconcile(grown, 30, existing, OWN)
    assert all(p.size <= 30 for p in after)
    assert sorted(m.key for p in after for m in p.members) == sorted(m.key for m in grown)
    # a new code joins a group it fits well, or starts a new one
    new = member("AF3F5", 3, "A", ("F3", "F5"), bit=6)
    after = reconcile([*ms, new], 30, existing, OWN)
    assert new.key in {m.key for p in after for m in p.members}
    assert all(p.size <= 30 for p in after)


def test_split_parts_balances_and_never_exceeds_the_parts() -> None:
    ms = [
        member(f"AF3{i}", s, "A", (f"X{i}",), bit=i) for i, s in enumerate([14, 13, 12, 11, 10, 9])
    ]
    groups = split_parts(ms, 2, OWN)
    sizes = sorted(sum(m.size for m in g) for g in groups)
    assert len(groups) == 2 and sizes[1] - sizes[0] <= max(m.size for m in ms)
    assert sorted(m.key for g in groups for m in g) == sorted(m.key for m in ms)
    assert len(split_parts([member("AF3", 5)], 3, OWN)) == 1  # fewer members than parts


def test_choose_teacher_rules() -> None:
    assert choose_teacher([1, 2, 3], (), {1: 5, 2: 2, 3: 4}) == 2  # least loaded
    assert choose_teacher([1, 2, 3], [2], {1: 5, 2: 2, 3: 4}) == 3  # avoids the lecture teacher
    assert choose_teacher([1, 2], [1, 2], {1: 5, 2: 2}) == 2  # everyone teaches them: fall back
    assert choose_teacher([1, 2], (), {1: 5, 2: 6}, {2: 6}, 1) == 1  # at a Must limit: never
    assert choose_teacher([1], (), {1: 6}, {1: 6}, 1) is None
    assert choose_teacher([], (), {}) is None


def test_split_by_free_slots_groups_by_free_time_and_flags_stuck_codes() -> None:
    from saarini.domain.validator import Placed

    # three codes (bits 0, 1, 2); a tutorial that needs them all at once
    tut = sess(1, 0b111, (), headcount=30)
    other_a = sess(2, 0b001, (), headcount=10)  # blocks code 0 on Monday periods 1..3
    wall = [sess(10 + p, 0b100, (), headcount=10) for p in range(1, 11)]  # code 2 busy all day Mon
    m = make_model(
        [tut, other_a, *wall],
        days=(0,),
        periods=tuple(range(1, 11)),
        boundary_after={},
        unit_count=3,
    )
    placed = [Placed(2, 0, 1), *[Placed(10 + p, 0, p) for p in range(1, 11)]]
    members = [
        member("C0", 10, bit=0),
        member("C1", 10, bit=1),
        member("C2", 10, bit=2),
    ]
    groups, lost = split_by_free_slots(m, placed, 1, members)
    assert [x.code for x in lost] == ["C2"]  # busy the whole single day: stuck
    placed_codes = [x.code for _slot, ms in groups for x in ms]
    assert sorted(placed_codes + [x.code for x in lost]) == ["C0", "C1", "C2"]
    assert len(placed_codes) == len(set(placed_codes))
    free = {slot for slot, _ms in groups}
    assert (0, 1) not in free or all(x.code != "C0" for s, ms in groups if s == (0, 1) for x in ms)
    # everyone free: one group
    m2 = make_model([tut], days=(0,), periods=(1, 2, 3), boundary_after={}, unit_count=3)
    groups, lost = split_by_free_slots(m2, [], 1, members)
    assert len(groups) == 1 and not lost and len(groups[0][1]) == 3


def test_split_sections_fills_the_lightest_group_with_the_largest_section() -> None:
    assert split_sections({"A": 100, "B": 90, "C": 80, "S3": 5}, 2) == [["A", "S3"], ["B", "C"]]
    assert split_sections({"A": 10}, 3) == [["A"]]
    pairs = list(combinations(split_sections({"A": 5, "B": 5, "C": 5, "D": 5}, 2), 2))
    assert not set(pairs[0][0]) & set(pairs[0][1])
