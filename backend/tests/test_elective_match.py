"""Reading a subject cell of a student sheet: code with an extra zero, name only, near spellings,
free text. PURE tests of `domain/elective_match.py`, the one matcher used by the Student choices
import and by the student-groups tool. Synthetic subjects only.
"""

from __future__ import annotations

from saarini.domain.elective_match import (
    FREE_TEXT,
    SUBJECT,
    Offered,
    match_cell,
    normalise_code,
    normalise_text,
)

OFFERED = [
    Offered("F2", "DSEF02", "Demo Finance Course"),
    Offered("R1", "DSER01", "Demo Retail Formats"),
    Offered("U1", "DSEU01", "Demo Union Budgets"),
    Offered("B1", "DSEB01", "Demo Consumer Behavior"),
    Offered("G1", "DSEG01", "Demo Banking and Law", "Banking Law"),
    Offered("T1", "DSET01", "Demo Taxation (GE)"),
    Offered("S1", "SBC01", "Demo Skill Course"),
    Offered("ST1", "DSEN01", "Demo Strategy I"),
    Offered("ST2", "DSEN02", "Demo Strategy II"),
    Offered("A1", "DSEA01", "Demo Analytics Alpha"),
    Offered("A2", "DSEA02", "Demo Analytics Alphas"),
]


def keys(text: str, offered: list[Offered] = OFFERED) -> list[str]:
    got = match_cell(text, offered)
    assert not got.problems, got.problems
    return got.keys


# ---------------------------------------------------------------- normalising
def test_codes_with_extra_zeros_spaces_and_case_become_one_code() -> None:
    assert normalise_code("DSEF002") == normalise_code("DSEF02") == normalise_code("dsef 2")
    assert normalise_code("DSEF02") != normalise_code("DSEF20")
    assert normalise_code("DSEF010") == normalise_code("DSEF10")
    assert normalise_code("DC F3") == "DCF3"  # letters that follow a space are part of the code


def test_text_is_normalised_for_case_dashes_ampersand_spaces_and_a_trailing_tag() -> None:
    assert normalise_text("  Banking  &  Law (Select one) ") == normalise_text("banking and law")
    assert normalise_text("Skill-Based Course- (Select one)") == normalise_text(
        "skill based course"
    )
    assert normalise_text("Taxation – GE (GE)") == normalise_text("taxation - ge")
    assert normalise_text("Demo A—B") == normalise_text("demo a-b")


# ---------------------------------------------------------------- code first
def test_a_code_with_an_extra_zero_and_the_name_reads_as_the_app_code() -> None:
    assert keys("DSEF002 – Demo Finance Course") == ["F2"]
    assert keys("DSEF002 - Demo Finance Course") == ["F2"]
    assert keys("DSEF002—Demo Finance Course") == ["F2"]
    assert keys("DSEF002 Demo Finance Course") == ["F2"]
    assert keys("DSEF002") == ["F2"]
    assert keys("dsef 2") == ["F2"]
    assert keys("DSEF02") == ["F2"]
    got = match_cell("DSEF002 – Demo Finance Course", OFFERED)
    assert got.notes == []  # nothing to check by hand


def test_when_the_code_and_the_name_disagree_the_code_wins_and_a_note_says_so() -> None:
    got = match_cell("DSEF002 – Demo Retail Formats", OFFERED)
    assert got.keys == ["F2"] and not got.problems
    assert len(got.notes) == 1
    assert "DSEF002" in got.notes[0] and "Demo Retail Formats" in got.notes[0]
    assert "Demo Finance Course" in got.notes[0]


def test_a_code_that_is_not_offered_falls_back_to_the_name() -> None:
    assert keys("DSEX009 – Demo Retail Formats") == ["R1"]


# ---------------------------------------------------------------- names
def test_a_name_in_another_case_or_with_a_tag_or_an_ampersand() -> None:
    assert keys("demo finance course") == ["F2"]
    assert keys("DEMO FINANCE COURSE (GE)") == ["F2"]
    assert keys("Demo Banking & Law") == ["G1"]
    assert keys("Demo Skill Course (Select one)") == ["S1"]
    assert keys("Banking Law") == ["G1"]  # the short name
    assert keys("Demo Taxation") == ["T1"]  # the app's own name carries a tag too


def test_a_near_spelling_is_used_and_listed() -> None:
    got = match_cell("Demo Retail Format", OFFERED)
    assert got.keys == ["R1"] and not got.problems
    assert len(got.notes) == 1
    assert "Demo Retail Format" in got.notes[0] and "Demo Retail Formats" in got.notes[0]
    assert match_cell("Demo Union Budget", OFFERED).keys == ["U1"]
    assert match_cell("Demo Consumer Behaviour", OFFERED).keys == ["B1"]
    assert match_cell("Demo Consumer Behaviour", OFFERED).notes


def test_an_exact_name_has_no_note() -> None:
    assert match_cell("Demo Retail Formats", OFFERED).notes == []


def test_an_ambiguous_near_spelling_stays_unmatched_with_suggestions() -> None:
    got = match_cell("Demo Analytic Alpha", OFFERED)
    assert got.keys == []
    assert [p.cause for p in got.problems] == [SUBJECT]
    hints = got.problems[0].suggestions
    assert 1 <= len(hints) <= 2
    assert set(hints) <= {"Demo Analytics Alpha", "Demo Analytics Alphas"}


def test_a_low_score_stays_unmatched_with_at_most_two_suggestions() -> None:
    got = match_cell("Demo Finance Courses Advanced Plus", OFFERED)
    assert got.keys == []
    assert [p.cause for p in got.problems] == [SUBJECT]
    assert len(got.problems[0].suggestions) <= 2


def test_numbers_and_roman_numerals_must_agree_in_a_near_match() -> None:
    assert keys("Demo Strategy I") == ["ST1"]
    assert keys("Demo Strategy II") == ["ST2"]
    got = match_cell("Demo Strategy III", OFFERED)  # near to II but another course
    assert got.keys == [] and [p.cause for p in got.problems] == [SUBJECT]


def test_only_the_electives_offered_to_the_class_are_used() -> None:
    mine = [o for o in OFFERED if o.key != "R1"]
    for text in ("Demo Retail Formats", "DSER01", "Demo Retail Format"):
        got = match_cell(text, mine)
        assert got.keys == [], text
        assert got.problems, text


# ---------------------------------------------------------------- several in one cell, free text
def test_one_cell_with_several_subjects() -> None:
    got = match_cell("DSEF002 – Demo Finance Course; Demo Retail Format", OFFERED)
    assert sorted(got.keys) == ["F2", "R1"] and not got.problems and len(got.notes) == 1
    got = match_cell("Demo Finance Course, Demo Union Budgets", OFFERED)
    assert sorted(got.keys) == ["F2", "U1"] and not got.problems
    got = match_cell("Demo Finance Course; Demo Nonsense Subject", OFFERED)
    assert got.keys == ["F2"] and [p.text for p in got.problems] == ["Demo Nonsense Subject"]


def test_a_name_with_a_comma_still_reads_as_one_subject() -> None:
    offered = [Offered("BK", "DC BK", "Demo Banking, Markets and Law"), *OFFERED]
    assert keys("Demo Banking, Markets and Law", offered) == ["BK"]
    assert keys("Demo Finance Course, Demo Banking, Markets and Law", offered) == ["F2", "BK"]


def test_free_text_stays_unmatched_and_is_told_apart() -> None:
    got = match_cell("want to continue with my previous subject", OFFERED)
    assert got.keys == [] and [p.cause for p in got.problems] == [FREE_TEXT]
    got = match_cell("I will let you know the subject later, sir", OFFERED)
    assert got.keys == [] and [p.cause for p in got.problems] == [FREE_TEXT]
    got = match_cell("Demo Nonsense Subject", OFFERED)
    assert [p.cause for p in got.problems] == [SUBJECT]


def test_a_blank_cell_gives_nothing() -> None:
    got = match_cell("   ", OFFERED)
    assert got.keys == [] and got.notes == [] and got.problems == []


def test_the_older_exact_reading_is_unchanged() -> None:
    """Sheets that read before still read the same: keys, codes, full names, comma lists."""
    offered = [
        Offered("F3", "DC F3", "Demo Course F3"),
        Offered("F4", "DC F4", "Demo Course F4"),
        Offered("H3", "DC H3", "Demo Course H3"),
    ]
    assert keys("F3", offered) == ["F3"]
    assert keys("DC F4", offered) == ["F4"]
    assert keys("Demo Course H3", offered) == ["H3"]
    assert keys("f3, f4 h3", offered) == ["F3", "F4", "H3"]
    got = match_cell("Demo Course F3, Demo Nonsense", offered)
    assert got.keys == ["F3"] and got.problems and "demo nonsense" in got.problems[0].text
