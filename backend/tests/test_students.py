"""Unit compiler, audiences, headcounts, combination codes and sessions (spec section 8)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from saarini.domain.combos import ChoiceRow, CodeError, derive, parse_code
from saarini.domain.sessions import auto_pattern, parse_pattern, plan_sessions
from saarini.domain.students import (
    CohortDef,
    GroupDef,
    GroupSetDef,
    SectionDef,
    TooManyUnits,
    compile_units,
    describe,
    evaluate,
    headcount,
    planned_headcount,
)


def mba() -> CohortDef:
    """One section of 60 with practical groups G1 (30) and G2 (30)."""
    return CohortDef(
        1,
        "MBA-BA Sem III",
        60,
        (SectionDef(10, "A", 60),),
        (
            GroupSetDef(
                100,
                "Practical groups",
                "practical",
                "whole_class",
                (GroupDef(1001, "G1", None, 30), GroupDef(1002, "G2", None, 30)),
            ),
        ),
    )


def mcom() -> CohortDef:
    """Sections A (60) and B (40); combinations; plus practical groups P1/P2 per section."""
    combos = (
        GroupDef(2001, "AF3F5", 20, 25, ("F3", "F5")),
        GroupDef(2002, "AF3I5", 20, 35, ("F3", "I5")),
        GroupDef(2003, "BF5I5", 21, 40, ("F5", "I5")),
    )
    pract = (
        GroupDef(3001, "P1", 20, 30),
        GroupDef(3002, "P2", 20, 30),
        GroupDef(3003, "P1", 21, 20),
        GroupDef(3004, "P2", 21, 20),
    )
    return CohortDef(
        2,
        "M.Com Sem III",
        100,
        (SectionDef(20, "A", 60), SectionDef(21, "B", 40)),
        (
            GroupSetDef(200, "Combinations", "combinations", "per_section", combos),
            GroupSetDef(300, "Practical", "practical", "per_section", pract),
        ),
    )


def test_units_and_simple_audiences() -> None:
    idx = compile_units([mba(), mcom()])
    assert len([u for u in idx.units if u.cohort_id == 1]) == 2
    assert len([u for u in idx.units if u.cohort_id == 2]) == 2 * 2 + 1 * 2  # combos x practical
    g1 = evaluate(idx, {"any": [{"cohort": 1, "groups": {"100": ["G1"]}}]})
    g2 = evaluate(idx, {"any": [{"cohort": 1, "groups": {"100": ["G2"]}}]})
    whole = evaluate(idx, {"any": [{"cohort": 1}]})
    assert g1 & g2 == 0  # practical groups can run in parallel
    assert g1 | g2 == whole and whole & g1  # whole class clashes with each group
    assert headcount(idx, g1).count == 30 and not headcount(idx, g1).estimated


def test_clash_rule_cases_from_spec() -> None:
    idx = compile_units([mcom()])
    sec_a = evaluate(idx, {"any": [{"cohort": 2, "sections": ["A"]}]})
    sec_b = evaluate(idx, {"any": [{"cohort": 2, "sections": ["B"]}]})
    f3 = evaluate(idx, {"any": [{"cohort": 2, "electives": ["F3"]}]})
    i5 = evaluate(idx, {"any": [{"cohort": 2, "electives": ["I5"]}]})
    f5_only_b = evaluate(idx, {"any": [{"cohort": 2, "combinations": ["BF5I5"]}]})
    assert sec_a & sec_b == 0
    assert f3 & i5  # AF3I5 takes both, so they clash
    assert f3 & f5_only_b == 0
    tut = evaluate(idx, {"any": [{"cohort": 2, "combinations": ["AF3F5", "BF5I5"]}]})
    assert tut & sec_a and tut & sec_b
    assert headcount(idx, sec_a).count == 60
    assert headcount(idx, f3).count == 60  # AF3F5 (25) + AF3I5 (35), exact combinations
    assert headcount(idx, tut).count == 65


def test_estimated_practical_inside_combinations() -> None:
    idx = compile_units([mcom()])
    p1a = evaluate(idx, {"any": [{"cohort": 2, "sections": ["A"], "groups": {"300": ["P1"]}}]})
    hc = headcount(idx, p1a)
    assert hc.count == 30  # whole group P1 of section A, exact strength
    mixed = evaluate(
        idx, {"any": [{"cohort": 2, "combinations": ["AF3F5"], "groups": {"300": ["P1"]}}]}
    )
    hc2 = headcount(idx, mixed)
    assert hc2.estimated and hc2.count == 13  # 25 x 30/60 = 12.5, rounded up


def test_local_split_parts_do_not_clash_but_clash_with_others() -> None:
    base = mba()
    split = GroupSetDef(
        900,
        "Split",
        "local_split",
        "whole_class",
        (GroupDef(9001, "Part 1", None, None), GroupDef(9002, "Part 2", None, None)),
        applies_to={"any": [{"cohort": 1, "groups": {"100": ["G1"]}}]},
    )
    c = CohortDef(base.id, base.name, base.strength, base.sections, (*base.group_sets, split))
    idx = compile_units([c])
    assert len(idx.units) == 3  # G1 split in two, G2 untouched
    p1 = evaluate(idx, {"any": [{"cohort": 1, "groups": {"900": ["Part 1"]}}]})
    p2 = evaluate(idx, {"any": [{"cohort": 1, "groups": {"900": ["Part 2"]}}]})
    g1 = evaluate(idx, {"any": [{"cohort": 1, "groups": {"100": ["G1"]}}]})
    assert p1 & p2 == 0 and p1 & g1 and p2 & g1
    assert headcount(idx, p1).count == 15


def test_a_cut_code_is_shared_out_in_whole_students() -> None:
    """61 students cut in two are 31 + 30 (as the tutorial groups count them), never 30.5 + 30.5,
    which rounded up to 31 + 31 and broke the 30-student limit."""
    code = CohortDef(
        1,
        "Demo Class",
        61,
        (SectionDef(1, "A", 61),),
        (
            GroupSetDef(
                100,
                "Codes",
                "combinations",
                "per_section",
                (GroupDef(1001, "AF3", 1, 61, ("F3",)),),
            ),
            GroupSetDef(
                900,
                "Split",
                "local_split",
                "whole_class",
                (GroupDef(9001, "Part 1", None, None), GroupDef(9002, "Part 2", None, None)),
                applies_to={"any": [{"cohort": 1, "combinations": ["AF3"]}]},
            ),
        ),
    )
    idx = compile_units([code])
    assert sorted(u.size for u in idx.units) == [30.0, 31.0]
    for n in (1, 2, 3):
        p = evaluate(idx, {"any": [{"cohort": 1, "groups": {"900": [f"Part {n}"]}}]})
        assert headcount(idx, p).count in (0, 30, 31)


def test_describe_lists_combinations() -> None:
    idx = compile_units([mcom()])
    d = describe(idx, evaluate(idx, {"any": [{"cohort": 2, "electives": ["I5"]}]}))
    assert d["combinations"] == ["AF3I5", "BF5I5"] and d["sections"] == ["A", "B"]


def test_unit_guard() -> None:
    groups = tuple(GroupDef(i, f"C{i}", 1, 1) for i in range(80))
    sets = tuple(
        GroupSetDef(
            s,
            f"S{s}",
            "other",
            "per_section",
            tuple(GroupDef(s * 100 + i, f"x{i}", 1, 1) for i in range(80)),
        )
        for s in (1, 2)
    )
    with pytest.raises(TooManyUnits):
        compile_units([CohortDef(1, "Big", 80, (SectionDef(1, "A", 80),), sets)])
    assert groups


def test_combination_codes() -> None:
    keys = ["A3", "A4", "F3", "F5", "H3", "H4", "I3", "I5", "M3", "M5"]
    assert parse_code("BF3F5I5", ["A", "B", "C"], keys).electives == ("F3", "F5", "I5")
    assert parse_code("AFM", ["A", "B"], ["F", "M"]).electives == ("F", "M")
    with pytest.raises(CodeError, match="section"):
        parse_code("ZF3", ["A", "B"], keys)
    with pytest.raises(CodeError, match="not elective keys"):
        parse_code("AQ9", ["A", "B"], keys)
    with pytest.raises(CodeError, match="more than one way"):
        parse_code("AAB", ["A", "AA"], ["AB", "B"])


def test_derive_from_choices() -> None:
    rows = [
        ChoiceRow("A", ("F5", "F3")),
        ChoiceRow("A", ("F3", "F5"), "G1"),
        ChoiceRow("B", ("I5",), "G2"),
    ]
    d = derive(rows, ["F3", "F5", "I5"])
    assert d.combinations == [("A", "AF3F5", ("F3", "F5"), 2), ("B", "BI5", ("I5",), 1)]
    assert d.practical_groups == {("A", "G1"): 1, ("B", "G2"): 1}


def test_patterns_and_sessions() -> None:
    assert [auto_pattern(n) for n in range(1, 7)] == [
        [1],
        [2],
        [2, 1],
        [2, 2],
        [2, 2, 1],
        [2, 2, 2],
    ]
    assert parse_pattern("1+1+1", 3) == [1, 1, 1]
    with pytest.raises(ValueError, match="adds up"):
        parse_pattern("2+2", 3)
    s = plan_sessions(3, "auto", [7, 8], "split")
    assert [(x.duration, x.teacher_ids) for x in s] == [(2, (7,)), (1, (8,))]
    assert plan_sessions(2, None, [7, 8], "co_teach")[0].teacher_ids == (7, 8)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.integers(1, 40), min_size=1, max_size=4),
    st.lists(st.integers(1, 30), min_size=1, max_size=4),
)
def test_units_partition_each_section(section_sizes: list[int], group_sizes: list[int]) -> None:
    """Units of a section never overlap and add up to the section strength."""
    secs = tuple(SectionDef(i + 1, f"S{i}", n) for i, n in enumerate(section_sizes))
    groups = tuple(GroupDef(100 + j, f"G{j}", None, n) for j, n in enumerate(group_sizes))
    c = CohortDef(
        1,
        "C",
        sum(section_sizes),
        secs,
        (GroupSetDef(9, "Groups", "practical", "whole_class", groups),),
    )
    idx = compile_units([c])
    for s in secs:
        sec_mask = evaluate(idx, {"any": [{"cohort": 1, "sections": [s.name]}]})
        parts = [
            evaluate(idx, {"any": [{"cohort": 1, "sections": [s.name], "groups": {"9": [g.name]}}]})
            for g in groups
        ]
        acc = 0
        for p in parts:
            assert acc & p == 0
            acc |= p
        assert acc == sec_mask
        assert abs(sum(u.size for u in idx.units_in(sec_mask)) - s.strength) < 1e-6


# ---------------------------------------------------------------- tracks and subject totals
def tracked(totals: tuple[tuple[str, int], ...] = (), with_codes: bool = True) -> CohortDef:
    """Sections A (30), B (10), S3 (4). Codes carry a track; T3 only in section S3."""
    combos = (
        GroupDef(5001, "AF3F5H3", 40, 18, ("F3", "F5", "H3"), "T1"),
        GroupDef(5002, "AF3F5", 40, 8, ("F3", "F5"), "T2"),
        GroupDef(5003, "BF3F5H3", 41, 10, ("F3", "F5", "H3"), "T1"),
        GroupDef(5004, "S3F3", 42, 4, ("F3",), "T3"),
    )
    sets = (GroupSetDef(500, "Combinations", "combinations", "per_section", combos),)
    return CohortDef(
        5,
        "Demo Sem III",
        44,
        (SectionDef(40, "A", 26), SectionDef(41, "B", 10), SectionDef(42, "S3", 4)),
        sets if with_codes else (),
        totals,
    )


def test_track_filter_picks_exactly_those_units() -> None:
    idx = compile_units([tracked()])

    def names(audience: dict) -> set[str]:
        return {
            idx.groups[g].name for u in idx.units_in(evaluate(idx, audience)) for _, g in u.groups
        }

    assert names({"any": [{"cohort": 5, "tracks": ["T1"]}]}) == {"AF3F5H3", "BF3F5H3"}
    assert names({"any": [{"cohort": 5, "tracks": ["t2", "T3"]}]}) == {"AF3F5", "S3F3"}
    assert names({"any": [{"cohort": 5, "tracks": ["T1"], "sections": ["A"]}]}) == {"AF3F5H3"}
    assert names({"any": [{"cohort": 5}]}) == {"AF3F5H3", "AF3F5", "BF3F5H3", "S3F3"}


def test_no_combinations_and_no_totals_means_an_elective_is_open_to_the_whole_class() -> None:
    # nobody has said who takes F3: any student may, so it covers the whole class (it used to be
    # an empty audience, which let it sit on top of a compulsory course unseen)
    idx = compile_units([tracked(with_codes=False)])
    whole = evaluate(idx, {"any": [{"cohort": 5}]})
    assert whole != 0
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["F3"]}]}) == whole
    # codes that do not exist stay empty: that is a typo, not an unknown choice
    assert evaluate(idx, {"any": [{"cohort": 5, "combinations": ["AF3F5"]}]}) == 0


def test_no_choices_yet_keeps_electives_apart_over_whole_sections() -> None:
    cohort = tracked(totals=(("F3", 20), ("H3", 12)), with_codes=False)
    idx = compile_units([cohort])
    whole = evaluate(idx, {"any": [{"cohort": 5}]})
    # Any elective (or track) filter covers every unit: any combination is then safe.
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["F3"]}]}) == whole
    assert evaluate(idx, {"any": [{"cohort": 5, "electives": ["F3"], "tracks": ["T1"]}]}) == whole
    only_a = evaluate(idx, {"any": [{"cohort": 5, "electives": ["F3"], "sections": ["A"]}]})
    assert only_a != whole and only_a & whole == only_a


def test_planned_headcount_with_and_without_a_section_filter() -> None:
    idx = compile_units([tracked(totals=(("F3", 20), ("H3", 12)), with_codes=False)])
    assert planned_headcount(idx, {"any": [{"cohort": 5, "electives": ["F3"]}]}) == 20
    assert planned_headcount(idx, {"any": [{"cohort": 5, "electives": ["F3", "H3"]}]}) == 32
    # Section A is 26 of 40 students: 20 * 26 / 40 = 13
    got = planned_headcount(idx, {"any": [{"cohort": 5, "electives": ["F3"], "sections": ["A"]}]})
    assert got == 13
    # No elective filter, or codes already present: no plan
    assert planned_headcount(idx, {"any": [{"cohort": 5}]}) is None
    assert (
        planned_headcount(compile_units([tracked()]), {"any": [{"cohort": 5, "electives": ["F3"]}]})
        is None
    )
    # A plan from totals adds to an ordinary term of another class
    both = compile_units([tracked(totals=(("F3", 20),), with_codes=False), mba()])
    mixed = {"any": [{"cohort": 5, "electives": ["F3"]}, {"cohort": 1}]}
    assert planned_headcount(both, mixed) == 80
