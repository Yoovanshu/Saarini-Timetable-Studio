"""Duplicate detection and name helpers (spec 11.5)."""

from saarini.domain.names import (
    display_name,
    find_similar,
    initials,
    person_similarity,
    short_teacher_name,
    text_similarity,
)


def test_initials_and_display() -> None:
    assert initials("Dr Arun Kumar Sharma") == "AKS"
    assert short_teacher_name("Dr", "Demo 017") == "Dr D017"
    assert display_name("Dr", "Arun  Kumar Sharma") == "Dr Arun Kumar Sharma"
    assert display_name("Dr", "Dr Arun Sharma") == "Dr Arun Sharma"
    assert short_teacher_name("Prof.", "Demo Teacher Seventeen") == "Prof DTS"


def test_initials_match_full_names() -> None:
    assert person_similarity("Dr. A. K. Sharma", "Dr Arun Kumar Sharma") >= 90
    assert person_similarity("A.K. Sharma", "Arun Kumar Sharma") >= 90
    assert person_similarity("Arun Sharma", "Arun Kumar Sharma") >= 90
    assert person_similarity("B. K. Sharma", "Arun Kumar Sharma") < 85
    assert person_similarity("Arun Kumar Verma", "Arun Kumar Sharma") < 90


def test_find_similar_ranks() -> None:
    cands = [(1, "Dr Demo Teacher 017"), (2, "Dr Arun Kumar Sharma"), (3, "Ms Other Person")]
    hits = find_similar("Dr. A. K. Sharma", cands)
    assert [h.id for h in hits] == [2]


def test_course_text_similarity() -> None:
    assert text_similarity("Demo Course 3.4", "demo course 3.4") == 100
    assert text_similarity("Financial Analytics", "Analytics, Financial") >= 90
