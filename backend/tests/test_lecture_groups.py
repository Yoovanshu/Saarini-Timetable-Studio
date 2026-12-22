"""An elective's lecture groups follow the hall seats and can be any mix of sections.
The pure choice of groups (domain.course_plan) and the screen that shows and saves them
(Offer electives). Every name and number here is made up."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Hall,
    Offering,
    SolverSettings,
    SyncGroup,
)
from saarini.domain.course_plan import (
    DraftClass,
    DraftCourse,
    DraftInputs,
    DraftOption,
    _choice,
    _elective_groups,
    best_split,
    draft_rows,
    fit_cap,
    group_choices,
    grouping_fits,
    hall_limit,
    set_partitions,
    suggested_split,
)
from tests.test_course_plan_safety import db, place_all
from tests.test_elective_offers import (
    by_code,
    get,
    lecture_groups,
    only_offering,
    post,
    sectioned,
)
from tests.test_term_setup import make_course

SETTINGS_NOTE = (
    "Demo Course DSEF05: its lecture groups were not changed because it has settings you made "
    "(teachers, halls or periods). Adjust them under Who teaches what."
)
ABC = (("A", 148), ("B", 135), ("C", 145))


def groups_of(students: int, sections: tuple[tuple[str, int], ...], hall: int, tol: float) -> str:
    cls = DraftClass(1, "DX Sem I", 1, 1, sections)
    return _elective_groups(DraftOption(1, "F1", 1, students), cls, hall, tol)


# ---------------------------------------------------------------------------- the pure choice
def test_the_limit_is_the_biggest_hall_plus_the_tolerance() -> None:
    assert hall_limit(180, 0.0) == 180
    assert hall_limit(180, 0.1) == pytest.approx(200)
    assert hall_limit(180, 1.0) == 180  # a nonsense tolerance changes nothing


def test_every_way_to_group_the_sections_is_listed_once() -> None:
    assert [len(list(set_partitions(list(range(n))))) for n in range(5)] == [1, 1, 2, 5, 15]
    parts = {tuple(tuple(g) for g in sorted(p)) for p in set_partitions([0, 1, 2])}
    assert parts == {
        ((0,), (1,), (2,)),
        ((0, 1), (2,)),
        ((0, 2), (1,)),
        ((0,), (1, 2)),
        ((0, 1, 2),),
    }


def test_289_students_in_three_sections_never_exceed_the_hall() -> None:
    # at tolerance 0 no two sections fit together (about 190 > 180): one lecture each
    assert groups_of(289, ABC, 180, 0.0) == "A; B; C"
    # at 10 % the limit is 200: two groups fit, the lightest big group is A | B+C (about 189)
    assert groups_of(289, ABC, 180, 0.1) == "A; B+C"


def test_two_sections_are_shared_out_by_the_hall() -> None:
    assert groups_of(219, (("A", 120), ("B", 100)), 180, 0.0) == "A; B"


def test_the_best_grouping_need_not_be_next_door() -> None:
    # A and C together (about 110) beat A+B or B+C (about 160 and 150), which do not fit
    sections = (("A", 60), ("B", 100), ("C", 50))
    assert groups_of(210, sections, 115, 0.0) == "A+C; B"
    # sections of very different sizes: the smallest largest group wins among two-group splits
    assert groups_of(210, (("A", 100), ("B", 20), ("C", 90)), 130, 0.0) == "A; B+C"


def test_ties_keep_the_natural_order_of_the_sections() -> None:
    assert groups_of(150, (("A", 50), ("B", 50), ("C", 50)), 100, 0.0) == "A; B+C"


def test_one_group_per_section_when_no_grouping_fits() -> None:
    choice = best_split(200, [("A", 100), ("B", 100)], 60)
    assert choice.groups == (("A",), ("B",)) and choice.fits is False
    assert choice.sizes == (100, 100)


def test_one_group_when_it_fits_or_the_numbers_are_missing() -> None:
    assert groups_of(150, ABC, 180, 0.0) == ""
    assert groups_of(0, ABC, 180, 0.0) == ""
    assert groups_of(289, (("A", 100),), 180, 0.0) == ""
    assert groups_of(289, (("A", 100), ("B", 0)), 180, 0.0) == ""  # an empty section does not count
    one = suggested_split(150, [("A", 100), ("B", 100)], 180)
    assert one.groups == (("A", "B"),) and one.fits and one.sizes == (150,)


def test_the_options_come_best_first_with_the_fitting_ones_ahead() -> None:
    options = group_choices(289, list(ABC), 200)
    assert len(options) == 5
    assert options[0].label == "A | B+C" and options[0].fits
    assert [o.fits for o in options] == [True, True, True, True, False]  # all three together: 289
    assert options[-1].label == "A+B+C" and options[-1].sizes == (289,)
    assert options[3].label == "A | B | C"  # the third-best that fits has the most groups
    for o in options:
        assert sum(o.sizes) in (288, 289, 290)  # estimates add up to the students (rounding)


def test_more_than_eight_sections_are_shared_out_the_old_way() -> None:
    sections = tuple((f"S{i}", 50) for i in range(1, 10))
    choice = best_split(450, sections, 180)
    assert len(choice.groups) == 3 and sorted(s for g in choice.groups for s in g) == sorted(
        n for n, _s in sections
    )
    with pytest.raises(ValueError):
        group_choices(450, list(sections), 180)


def test_the_draft_uses_the_tolerance_it_is_given() -> None:
    cls = DraftClass(1, "DX Sem I", 1, 1, ABC)
    inputs = DraftInputs(
        classes=[cls],
        options=[DraftOption(1, "F1", 1, 289)],
        largest_hall=180,
        capacity_tolerance=0.1,
    )
    assert inputs.capacity_tolerance == 0.1
    assert DraftInputs().capacity_tolerance == 0.0


# ---------------------------------------------------------------------------- the screen
def three(c: TestClient, sizes: tuple[int, ...] = (148, 135, 145)) -> dict[str, Any]:
    """`sectioned`, but with three sections of the given sizes and a biggest hall of 180."""
    s = sectioned(c)
    with db(c) as ses:
        from saarini.db.models import Cohort, Section

        cohort = ses.get(Cohort, s["cohort"])
        assert cohort is not None
        rows = list(ses.scalars(select(Section).where(Section.cohort_id == cohort.id)))
        for row, n in zip(rows, sizes, strict=False):
            row.strength = n
        ses.add(
            Section(
                cohort_id=cohort.id,
                name="C",
                strength=sizes[2],
                sort_order=2,
            )
        )
    return s


def option_for(state: dict[str, Any], code: str) -> list[dict[str, Any]]:
    return by_code(state)[code]["group_options"]


def test_the_screen_lists_the_groupings_with_the_suggested_one_flagged(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    assert option_for(get(admin, s), "DSEF05") == []  # not offered: nothing to choose
    post(admin, s, [{"course_id": f5, "offered": True}])
    assert option_for(get(admin, s), "DSEF05") == []  # no number yet
    state = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 289}]).json()
    options = option_for(state, "DSEF05")
    assert len(options) == 5
    assert options[0] == {
        "groups": ["A", "B+C"],
        "label": "A | B+C",
        "sizes": [100, 189],
        "fits": True,
        "suggested": True,
    }
    assert [o["suggested"] for o in options].count(True) == 1
    assert options[-1]["label"] == "A+B+C" and options[-1]["fits"] is False
    assert state["sections"] == [
        {"name": "A", "students": 148},
        {"name": "B", "students": 135},
        {"name": "C", "students": 145},
    ]
    assert state["largest_hall"] == 180 and state["group_limit"] == 200
    # the subject was made with the suggestion, and the screen says so
    assert by_code(state)["DSEF05"]["lecture_groups"] == ["A", "B+C"]
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A", "B+C"]


def test_a_class_with_one_section_has_no_options(admin: TestClient) -> None:
    from tests.test_elective_offers import demo

    s = demo(admin)
    state = post(admin, s, [{"course_id": s["ids"]["F3"], "offered": True, "enrolled": 50}]).json()
    row = by_code(state)["DSEF03"]
    assert row["group_options"] == [] and row["lecture_groups"] is None


def test_an_explicit_split_makes_a_new_subject_with_exactly_those_groups(
    admin: TestClient,
) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    r = post(
        admin,
        s,
        [{"course_id": f5, "offered": True, "enrolled": 289, "lecture_groups": ["A+C", "B"]}],
    )
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A+C", "B"]
    assert by_code(r.json())["DSEF05"]["lecture_groups"] == ["A+C", "B"]
    with db(admin) as ses:
        comp = ses.scalars(select(Component).where(Component.kind == "lecture")).one()
        assert len(list(ses.scalars(select(Batch).where(Batch.component_id == comp.id)))) == 2
    # the hall is respected by the grouping A+C (about 198) only with the tolerance: no advice
    assert not [x for x in r.json()["check"]["lines"] if "Split it further" in x]


def test_each_section_in_all_three_lectures_apart(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    r = post(
        admin,
        s,
        [{"course_id": f5, "offered": True, "enrolled": 289, "lecture_groups": ["A", "B", "C"]}],
    )
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A", "B", "C"]


def test_one_group_with_every_section_means_one_lecture(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    r = post(
        admin,
        s,
        [{"course_id": f5, "offered": True, "enrolled": 150, "lecture_groups": ["C+A+B"]}],
    )
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05")[1] == []
    assert by_code(r.json())["DSEF05"]["lecture_groups"] == ["A+B+C"]
    r = post(admin, s, [{"course_id": s["ids"]["I1"], "offered": True, "lecture_groups": []}])
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    ("groups", "text"),
    [
        (["A", "B"], "Each section must be in exactly one lecture group."),  # C left out
        (["A+B", "B+C"], "Each section must be in exactly one lecture group."),  # B twice
        (["A", "A", "B", "C"], "Each section must be in exactly one lecture group."),
        (["A+B", "Z"], "Z is not a section of this class."),
        ([], None),  # one group: fine
    ],
)
def test_an_invalid_split_is_a_400_and_writes_nothing(
    admin: TestClient, groups: list[str], text: str | None
) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    r = post(
        admin, s, [{"course_id": f5, "offered": True, "enrolled": 289, "lecture_groups": groups}]
    )
    if text is None:
        assert r.status_code == 200, r.text
        return
    assert r.status_code == 400, r.text
    assert text in r.json()["message"]
    with db(admin) as ses:
        assert ses.scalars(select(Offering)).first() is None


def test_an_explicit_split_rebuilds_a_safe_existing_subject(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 289}])
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A", "B+C"]
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A+B", "C"]}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A+B", "C"]
    assert by_code(r.json())["DSEF05"]["lecture_groups"] == ["A+B", "C"]
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]
    # the same split again: the subject is not touched
    only_offering(admin, mark=True)
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["B+A", "C"]}])
    assert r.status_code == 200 and lecture_groups(admin, s, "DSEF05")[1] == ["A+B", "C"]
    with db(admin) as ses:
        assert ses.scalars(select(Offering)).one().notes == "kept"
    # a note is a setting the office made: the subject is then left alone
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A+B+C"]}])
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A+B", "C"]
    assert r.json()["check"]["lines"][-1] == SETTINGS_NOTE
    with db(admin) as ses:
        ses.scalars(select(Offering)).one().notes = ""
    # back to a single lecture
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A+B+C"]}])
    assert r.status_code == 200 and lecture_groups(admin, s, "DSEF05")[1] == []


def test_an_explicit_split_leaves_a_subject_with_a_teacher_alone_and_says_so(
    admin: TestClient,
) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 289}])
    first, groups = lecture_groups(admin, s, "DSEF05")
    teacher = admin.post("/api/teachers", json={"full_name": "Demo Teacher 002"}).json()["id"]
    with db(admin) as ses:
        batch = ses.scalars(
            select(Batch)
            .join(Component, Batch.component_id == Component.id)
            .where(Component.offering_id == first, Component.kind == "lecture")
        ).first()
        assert batch is not None
        ses.add(BatchTeacher(batch_id=batch.id, teacher_id=teacher, position=0))
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A+B", "C"]}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05") == (first, groups)
    assert r.json()["check"]["lines"][-1] == (
        "Demo Course DSEF05: its lecture groups were not changed because it already has "
        "teachers or placed classes. Adjust them under Who teaches what."
    )


def test_an_explicit_split_leaves_a_placed_subject_alone(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 289}])
    first, groups = lecture_groups(admin, s, "DSEF05")
    place_all(admin, s["term"], first)
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A", "B", "C"]}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF05") == (first, groups)
    assert any("lecture groups were not changed" in x for x in r.json()["check"]["lines"])


def test_advice_when_a_chosen_group_is_bigger_than_the_biggest_hall(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    with db(admin) as ses:  # no tolerance: A+B is about 191 students in a 180 hall
        ses.add(SolverSettings(term_id=s["term"], capacity_tolerance=0.0))
    r = post(
        admin,
        s,
        [{"course_id": f5, "offered": True, "enrolled": 289, "lecture_groups": ["A+B", "C"]}],
    )
    assert r.status_code == 200, r.text  # advice only: it is saved
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A+B", "C"]
    lines = r.json()["check"]["lines"]
    assert (
        "Demo Course DSEF05: the group A+B has about 191 students, more than the biggest hall "
        "seats (180). Split it further."
    ) in lines
    assert not [x for x in lines if "group C" in x]
    assert "The numbers add up." not in lines
    # a split that fits has no such line
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A", "B", "C"]}])
    assert not [x for x in r.json()["check"]["lines"] if "Split it further" in x]


def test_the_suggestion_follows_the_terms_tolerance(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    with db(admin) as ses:
        ses.add(SolverSettings(term_id=s["term"], capacity_tolerance=0.0))
    state = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 289}]).json()
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A", "B", "C"]
    suggested = [o for o in option_for(state, "DSEF05") if o["suggested"]]
    assert [o["label"] for o in suggested] == ["A | B | C"] and state["group_limit"] == 180


# ---------------------------------------------------------------------------- one rule for "fits"
def test_a_group_fits_when_its_estimate_is_within_the_floor_of_the_limit() -> None:
    # three equal sections of 60, 150 students, limit 111: each pair is 100, so A | B+C
    assert best_split(150, [("A", 60), ("B", 60), ("C", 60)], 111).label == "A | B+C"
    # five sections of 52, 251 students, hall 100, tolerance 0: a pair is 100.4 > 100
    five = [(n, 52) for n in "ABCDE"]
    choice = best_split(251, five, hall_limit(100, 0.0))
    assert choice.label == "A | B | C | D | E" and choice.fits
    assert not any(o.fits and len(o.groups) < 5 for o in group_choices(251, five, 100))
    # 111.05 students in a group, hall 100, tolerance 0.1 (limit 111.11, cap 111): does not fit
    sizes = [("A", 2221), ("B", 17779)]
    assert fit_cap(hall_limit(100, 0.1)) == 111
    assert _choice(sizes, [[0]], [111.05], hall_limit(100, 0.1)).fits is False
    assert _choice(sizes, [[0]], [111.0], hall_limit(100, 0.1)).fits is True
    assert grouping_fits(1000, sizes, [["A"]], hall_limit(100, 0.1)) is False  # 111.05
    assert grouping_fits(1000, [("A", 2220), ("B", 17780)], [["A"]], hall_limit(100, 0.1))  # 111


def test_nothing_fits_gives_one_lecture_per_section() -> None:
    choice = best_split(160, [("A", 100), ("B", 30), ("C", 30)], 50)
    assert choice.label == "A | B | C" and choice.fits is False


def test_a_course_with_no_lecture_periods_gets_no_lecture_groups() -> None:
    cls = DraftClass(1, "DX Sem I", 1, 1, ABC)
    inputs = DraftInputs(
        classes=[cls],
        courses=[
            DraftCourse(1, "E1", "With lecture", "elective", ((1, 1),), 3),
            DraftCourse(2, "E2", "Practical only", "elective", ((1, 1),), 0),
            DraftCourse(3, "E3", "Not known", "elective", ((1, 1),)),
        ],
        options=[
            DraftOption(1, "K1", 1, 289),
            DraftOption(1, "K2", 2, 289),
            DraftOption(1, "K3", 3, 289),
        ],
        largest_hall=180,
        capacity_tolerance=0.1,
    )
    by = {r[1]: r[3] for r in draft_rows(inputs)}
    assert by == {"E1": "A; B+C", "E2": "", "E3": "A; B+C"}


# ---------------------------------------------------------------------------- the screen again
def with_course(c: TestClient, s: dict[str, Any], code: str, ltp: str) -> int:
    with db(c) as ses:
        pid = ses.get(Cohort, s["cohort"]).programme_id  # type: ignore[union-attr]
    cid = make_course(c, code, "elective", [{"programme_id": pid, "semester": 3}], ltp)
    s["ids"][code] = cid
    return cid


def note_for(code: str) -> str:
    return (
        f"Demo Course {code}: its lecture groups were not changed because it has settings you "
        "made (teachers, halls or periods). Adjust them under Who teaches what."
    )


def _off(o: Offering) -> None:
    o.label_override = "My label"


def _colour(o: Offering) -> None:
    o.colour_override = 3


def _review(o: Offering) -> None:
    o.needs_review = True


def _pool(ses: Any, off: Offering) -> None:
    comp = ses.scalars(
        select(Component).where(Component.offering_id == off.id, Component.kind == "tutorial")
    ).one()
    comp.auto_group = {**comp.auto_group, "teacher_pool": {"all": [1]}}


def _limit_group(ses: Any, off: Offering) -> None:
    comp = ses.scalars(
        select(Component).where(Component.offering_id == off.id, Component.kind == "practical")
    ).one()
    comp.auto_group = {**comp.auto_group, "max_size": 12}


def _batch(change: Any) -> Any:
    def go(ses: Any, off: Offering) -> None:
        batch = ses.scalars(
            select(Batch)
            .join(Component, Batch.component_id == Component.id)
            .where(Component.offering_id == off.id, Component.kind == "lecture")
        ).first()
        change(ses, batch)

    return go


def _hall(ses: Any, b: Batch) -> None:
    b.hall_lock = ses.scalars(select(Hall.id)).first()


def _periods(ses: Any, b: Batch) -> None:
    b.periods_per_week = 2


def _sync(ses: Any, b: Batch) -> None:
    ses.add(SyncGroup(term_id=1, name="Same time", batch_ids=[b.id]))


def _comp_feature(ses: Any, off: Offering) -> None:
    comp = ses.scalars(select(Component).where(Component.offering_id == off.id)).first()
    comp.required_features = ["projector"]


SETTINGS = {
    "label": lambda ses, off: _off(off),
    "colour": lambda ses, off: _colour(off),
    "review": lambda ses, off: _review(off),
    "teacher pool": _pool,
    "group limit": _limit_group,
    "hall lock": _batch(_hall),
    "headcount": _batch(lambda ses, b: setattr(b, "headcount_override", 40)),
    "hall wish": _batch(lambda ses, b: setattr(b, "preferred_halls", [1])),
    "feature": _batch(lambda ses, b: setattr(b, "required_features", ["projector"])),
    "mode": _batch(lambda ses, b: setattr(b, "teaching_mode", "split")),
    "periods": _batch(_periods),
    "pattern": _batch(lambda ses, b: setattr(b, "block_pattern", "2+1")),
    "sync": _batch(_sync),
    "component feature": _comp_feature,
}


@pytest.mark.parametrize("what", sorted(SETTINGS))
def test_a_subject_with_settings_the_owner_made_is_never_rebuilt(
    admin: TestClient, what: str
) -> None:
    s = three(admin)
    with_course(admin, s, "DSEF07", "3-1-2")
    f7 = s["ids"]["DSEF07"]
    post(admin, s, [{"course_id": f7, "offered": True, "enrolled": 289}])
    first, groups = lecture_groups(admin, s, "DSEF07")
    assert groups == ["A", "B+C"]
    with db(admin) as ses:
        off = ses.get(Offering, first)
        assert off is not None
        SETTINGS[what](ses, off)
    r = post(admin, s, [{"course_id": f7, "offered": True, "lecture_groups": ["A+B", "C"]}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF07") == (first, groups)  # same subject, same groups
    assert r.json()["check"]["lines"][-1] == note_for("DSEF07")
    # a number that breaks the groups gets the same note, and the subject stays
    r = post(admin, s, [{"course_id": f7, "offered": True, "enrolled": 600}])
    assert lecture_groups(admin, s, "DSEF07") == (first, groups)
    assert r.json()["check"]["lines"][-1] == note_for("DSEF07")


def test_a_plain_subject_with_tutorials_and_practicals_is_rebuilt(admin: TestClient) -> None:
    s = three(admin)
    with_course(admin, s, "DSEF07", "3-1-2")
    f7 = s["ids"]["DSEF07"]
    post(admin, s, [{"course_id": f7, "offered": True, "enrolled": 289}])
    r = post(admin, s, [{"course_id": f7, "offered": True, "lecture_groups": ["A+B", "C"]}])
    assert r.status_code == 200, r.text
    assert lecture_groups(admin, s, "DSEF07")[1] == ["A+B", "C"]
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]
    with db(admin) as ses:
        kinds = sorted(ses.scalars(select(Component.kind)))
    assert kinds == ["lecture", "practical", "tutorial"]


def test_a_number_that_still_fits_keeps_the_chosen_grouping(admin: TestClient) -> None:
    s = three(admin)
    f5 = s["ids"]["F5"]
    post(
        admin,
        s,
        [{"course_id": f5, "offered": True, "enrolled": 289, "lecture_groups": ["A+C", "B"]}],
    )
    first, groups = lecture_groups(admin, s, "DSEF05")
    assert groups == ["A+C", "B"]
    only_offering(admin, mark=False)
    r = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 280}])  # A+C: 191.7
    assert lecture_groups(admin, s, "DSEF05") == (first, ["A+C", "B"])
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]
    assert by_code(r.json())["DSEF05"]["lecture_groups"] == ["A+C", "B"]
    # a number that breaks the grouping redraws it (A+C would be 273 of a 200 limit)
    r = post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 400}])
    assert lecture_groups(admin, s, "DSEF05")[1] == ["A", "B", "C"]
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]


def test_a_course_with_no_lecture_has_no_options_and_is_never_regrouped(
    admin: TestClient,
) -> None:
    s = three(admin)
    with_course(admin, s, "DSEP02", "0-0-2")
    p2 = s["ids"]["DSEP02"]
    r = post(admin, s, [{"course_id": p2, "offered": True, "enrolled": 289}])
    assert r.status_code == 200, r.text
    row = by_code(r.json())["DSEP02"]
    assert row["has_lecture"] is False and row["group_options"] == []
    assert row["lecture_groups"] is None
    assert by_code(get(admin, s))["DSEF05"]["has_lecture"] is True
    before = only_offering(admin, mark=True)
    # a chosen grouping and a bigger number are both ignored: no lecture, no note
    r = post(
        admin,
        s,
        [{"course_id": p2, "offered": True, "enrolled": 900, "lecture_groups": ["A", "B", "C"]}],
    )
    assert r.status_code == 200, r.text
    assert (
        only_offering(admin, mark=False) == before
        and by_code(r.json())["DSEP02"]["enrolled"] == 900
    )
    assert not [x for x in r.json()["check"]["lines"] if "not changed" in x]
    with db(admin) as ses:
        assert ses.scalars(select(Offering)).one().notes == "kept"


def test_a_chosen_grouping_on_a_subject_made_by_hand_says_so(admin: TestClient) -> None:
    s = three(admin)
    with_course(admin, s, "DSEF07", "3-1-0")
    f7 = s["ids"]["DSEF07"]
    post(admin, s, [{"course_id": f7, "offered": True, "enrolled": 289}])
    first, _groups = lecture_groups(admin, s, "DSEF07")
    with db(admin) as ses:  # hand-made tutorial groups: the plan can not write it again
        comp = ses.scalars(
            select(Component).where(Component.offering_id == first, Component.kind == "tutorial")
        ).one()
        comp.auto_group = None
    r = post(admin, s, [{"course_id": f7, "offered": True, "lecture_groups": ["A+B", "C"]}])
    assert r.status_code == 200, r.text
    assert r.json()["check"]["lines"][-1] == (
        "Demo Course DSEF07: its lecture groups were not changed because it was set up by hand. "
        "Adjust them under Who teaches what."
    )
    assert only_offering(admin, mark=False) == first
    assert by_code(r.json())["DSEF07"]["lecture_groups"] is None


def test_a_chosen_grouping_on_a_subject_shared_with_another_class_says_so(
    admin: TestClient,
) -> None:
    s = sectioned(admin)
    with db(admin) as ses:
        pid = ses.get(Cohort, s["cohort"]).programme_id  # type: ignore[union-attr]
    second = admin.post(
        f"/api/terms/{s['term']}/cohorts", json={"programme_id": pid, "semester": 5, "strength": 30}
    ).json()
    r = admin.patch(
        f"/api/cohorts/{second['id']}", json={"rev": second["rev"], "lectures_with": s["cohort"]}
    )
    assert r.status_code == 200, r.text
    f5 = s["ids"]["F5"]
    post(admin, s, [{"course_id": f5, "offered": True, "enrolled": 219}])
    first, _groups = lecture_groups(admin, s, "DSEF05")
    with db(admin) as ses:  # the subject also seats the class that attends its lectures
        off = ses.get(Offering, first)
        assert off is not None
        term = dict(off.audience["any"][0])
        off.audience = {"any": [term, {**term, "cohort": second["id"]}]}
    r = post(admin, s, [{"course_id": f5, "offered": True, "lecture_groups": ["A+B"]}])
    assert r.status_code == 200, r.text
    assert only_offering(admin, mark=False) == first
    line = r.json()["check"]["lines"][-1]
    assert line == (
        "Demo Course DSEF05: its lecture groups were not changed because it is shared with "
        "another class. Adjust them under Who teaches what."
    ), line
