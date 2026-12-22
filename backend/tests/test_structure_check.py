"""The structure checks (pure) and their silence on terms that do not use tracks."""

from __future__ import annotations

from fastapi.testclient import TestClient

from saarini.domain.structure_check import (
    ClassFact,
    CodeFact,
    ComponentFact,
    Facts,
    OfferingFact,
    OptionFact,
    structure_checks,
)

RULES = {
    "credits": 22,
    "tracks": {
        "T1": {"electives": 3, "extra_credits": 0},
        "T2": {"electives": 2, "extra_credits": 6},
        "T3": {"electives": 1, "extra_credits": 10, "section": "S3"},
    },
}
NEW_PREFIXES = (
    "combo-composition",
    "code-credits",
    "lecture-coverage",
    "research-only",
    "auto-group",
    "auto-stale",
    "small-elective",
    "enrolled-mismatch",
    "pool-overlap",
    "planning",
    "clique",
)


def keys(facts: Facts) -> dict[str, str]:
    return {c.key: c.message for c in structure_checks(facts)}


def code(
    name: str,
    track: str | None,
    electives: tuple[str, ...],
    credits: float = 12,
    n: int = 10,
    section: str = "A",
) -> CodeFact:
    return CodeFact(name, section, track, electives, n, credits)


def test_composition_and_credits_fire_on_a_seeded_mistake_and_stay_quiet_on_a_good_class() -> None:
    good = ClassFact(
        1,
        "Demo Class",
        RULES,
        (
            code("AF3F4H3", "T1", ("F3", "F4", "H3"), credits=22),
            code("AF3F5", "T2", ("F3", "F5"), credits=16),  # 16 + 6 off the timetable
            code("S3F3", None, ("F3",), credits=12, section="S3"),  # inferred T3: 12 + 10
        ),
    )
    assert keys(Facts([good])) == {}
    bad = ClassFact(
        1,
        "Demo Class",
        RULES,
        (
            code("AF3", "T1", ("F3",), credits=14),
            code("AF3F4", "T1", ("F3", "F4"), credits=18),
            code("AF3F5", "T2", ("F3", "F5"), credits=16),
        ),
    )
    got = keys(Facts([bad]))
    assert set(got) == {"combo-composition:1", "code-credits:1"}
    assert "2 codes of Demo Class" in got["combo-composition:1"]
    assert "AF3 in Track 1 should have 3 electives" in got["combo-composition:1"]
    assert "preferences" in got["combo-composition:1"]
    assert "don't add up to 22 credits, for example AF3 has 14" in got["code-credits:1"]


def test_skill_is_not_counted_and_two_generic_electives_warn() -> None:
    c = ClassFact(
        1,
        "Demo Class",
        RULES,
        (
            code("AF3F4H3SB", "T1", ("F3", "F4", "H3", "SB"), credits=24),
            code("AF3GEGE2", "T2", ("GE1", "GE2"), credits=16),
        ),
        skill_keys=frozenset({"SB"}),
        ge_keys=frozenset({"GE1", "GE2"}),
    )
    got = keys(Facts([c]))
    assert "combo-composition:1" in got and "generic elective" in got["combo-composition:1"]
    assert "code-credits:1" in got  # 24 is not 22
    # classes without track rules see none of this
    plain = ClassFact(2, "Old Class", None, (code("AF3", None, ("F3",), credits=3),))
    assert keys(Facts([plain])) == {}


def test_planning_and_enrolled_mismatch() -> None:
    waiting = ClassFact(
        1, "Demo Class", RULES, (), options=(OptionFact("F3", "Demo Course F3", 100, 0),)
    )
    got = keys(Facts([waiting]))
    assert list(got) == ["planning:1"] and "Tutorials will wait" in got["planning:1"]
    listed = ClassFact(
        1,
        "Demo Class",
        RULES,
        (code("AF3", "T1", ("F3",)),),
        options=(
            OptionFact("F3", "Demo Course F3", 100, 96),
            OptionFact("F4", "Demo Course F4", None, 5),
        ),
    )
    got = keys(Facts([listed]))
    assert (
        got["enrolled-mismatch:1:F3"]
        == ("Demo Course F3: the subject total says 100, the student list says 96.")
        and "enrolled-mismatch:1:F4" not in got
    )


def test_offering_checks() -> None:
    o = OfferingFact(
        7, "Demo Course", "elective", True, 14, lecture_overlap=True, pool_overlap=("Dr Demo 001",)
    )
    got = keys(Facts(offerings=[o], min_elective_size=20))
    assert set(got) == {"lecture-coverage:7", "small-elective:7", "pool-overlap:7"}
    assert got["small-elective:7"] == "Demo Course has 14 students, below the usual 20."
    missing = OfferingFact(8, "Demo Course", "core", True, 50, lecture_missing=14)
    assert keys(Facts(offerings=[missing]))["lecture-coverage:8"].endswith(
        "14 students are in no lecture group."
    )
    research = OfferingFact(9, "Demo Research", "research", True, 30, outsiders=5)
    assert "research-only:9" in keys(Facts(offerings=[research]))
    quiet = OfferingFact(10, "Old Course", "elective", False, 3, lecture_overlap=True)
    assert keys(Facts(offerings=[quiet])) == {}  # not a tracked class: no new noise


def test_component_checks_error_for_problems_and_warn_for_stale_groups() -> None:
    comps = [
        ComponentFact(
            1, "Demo Course", problems=("Add the student numbers for Demo Class.",), offering_id=3
        ),
        ComponentFact(2, "Demo Course", missing=9, offering_id=3),
        ComponentFact(3, "Demo Course", waiting=("Demo Class",), missing=4, offering_id=3),
        ComponentFact(4, "Demo Course", doubled=2, offering_id=3),
    ]
    got = {c.key: c for c in structure_checks(Facts(components=comps))}
    assert got["auto-group:1"].severity == "error"
    assert got["auto-stale:2"].message.startswith("9 codes have no tutorial group for Demo Course.")
    assert "auto-stale:3" not in got  # waiting for numbers: not stale
    assert "in two groups" in got["auto-stale:4"].message


def test_demo_and_plain_terms_get_no_new_checks(admin: TestClient) -> None:
    from tests.test_versions import demo_term

    term = demo_term(admin)
    checks = admin.get(f"/api/terms/{term}/precheck").json()["checks"]
    assert not [c["key"] for c in checks if c["key"].startswith(NEW_PREFIXES)]
