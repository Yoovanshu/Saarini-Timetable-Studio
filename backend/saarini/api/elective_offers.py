"""Offer electives: tick which electives a class runs, type their students, check the tracks.

Depends on: services.elective_offers (all the work), services.backups, api.{deps,crud,errors}.
`GET` reads the screen's state and writes nothing. `POST` adds, updates and removes only the
courses it names, all or nothing, with a "pre-electives" backup made once the checks have passed
and before anything is written. A refused save (400 or 409, in plain words) leaves the database
exactly as it was.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.db.models import Cohort, User
from saarini.services import backups
from saarini.services import elective_offers as offers

router = APIRouter(prefix="/cohorts/{cohort_id}/elective-offers", tags=["elective offers"])


class GroupOptionOut(BaseModel):
    groups: list[str]  # the sections of each lecture group, like ["A+B", "C"]
    label: str  # the same as one line: "A+B | C"
    sizes: list[int]  # the estimated students of each group
    fits: bool  # every estimate is within what the biggest hall seats (with the tolerance)
    suggested: bool  # what the draft makes for the typed number


class SectionOut(BaseModel):
    name: str
    students: int


class CandidateOut(BaseModel):
    course_id: int
    code: str | None
    name: str
    kind: Literal["elective", "skill", "open_elective", "generic", "other"]
    group: str  # the specialisation word for a DSE code, else ""
    lecture: int | None
    tutorial: int | None
    practical: int | None
    offered: bool
    key: str | None
    enrolled: int | None
    has_subject: bool
    placed: bool  # the subject has classes placed in some timetable version
    no_classes: bool  # no periods by default: it can never be offered
    has_lecture: bool  # False: nothing to share out (a practical-only or tutorial-only course)
    group_options: list[GroupOptionOut]  # every way to group the sections; [] without a number
    lecture_groups: (
        list[str] | None
    )  # the subject's groups now, like ["A+B", "C"]; None: no subject


class TrackOut(BaseModel):
    track: str
    electives: int
    extra_credits: int
    students: int | None


class CheckOut(BaseModel):
    seats_expected: int | None
    seats_offered: int
    skill_expected: int | None
    skill_offered: int
    lines: list[str]


class ElectiveOffersOut(BaseModel):
    cohort_id: int
    label: str
    strength: int
    semester: int
    term_parity: Literal["odd", "even"]
    candidates: list[CandidateOut]
    tracks: list[TrackOut]
    per_student: int | None
    check: CheckOut
    sections: list[SectionOut]  # the class's sections with students, to work out group sizes
    largest_hall: int | None
    group_limit: int | None  # the most students one lecture may have (hall plus tolerance)


class OfferIn(BaseModel):
    course_id: int
    offered: bool
    enrolled: int | None = Field(default=None, ge=0, le=5000)  # left out: keep the number
    # the sections of each lecture group, like ["A+B", "C"]: every section exactly once ([] or one
    # group with every section = one lecture); left out: the draft chooses for a new subject
    lecture_groups: list[str] | None = Field(default=None, max_length=50)


class ElectiveOffersIn(BaseModel):
    offers: list[OfferIn] = Field(default_factory=list, max_length=500)
    track_students: dict[str, int | None] = Field(default_factory=dict)


def _out(state: offers.OfferState) -> ElectiveOffersOut:
    return ElectiveOffersOut(
        cohort_id=state.cohort_id,
        label=state.label,
        strength=state.strength,
        semester=state.semester,
        term_parity="odd" if state.term_parity == "odd" else "even",
        candidates=[
            CandidateOut(
                **{**vars(c), "group_options": [GroupOptionOut(**vars(g)) for g in c.group_options]}
            )  # type: ignore[arg-type]
            for c in state.candidates
        ],
        tracks=[TrackOut(**vars(t)) for t in state.tracks],
        per_student=state.per_student,
        check=CheckOut(**vars(state.check)),
        sections=[SectionOut(**vars(x)) for x in state.sections],
        largest_hall=state.largest_hall,
        group_limit=state.group_limit,
    )


@router.get("", response_model=ElectiveOffersOut)
def read(
    cohort_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> ElectiveOffersOut:
    cohort = get_or_404(session, Cohort, cohort_id, "class")
    return _out(offers.read_offers(session, cohort))


@router.post("", response_model=ElectiveOffersOut)
def save(
    cohort_id: int,
    body: ElectiveOffersIn,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> ElectiveOffersOut:
    cohort = get_or_404(session, Cohort, cohort_id, "class")
    cfg = request.app.state.config

    def backup() -> None:  # only once everything is checked and a write is certain
        session.commit()
        backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-electives")

    items = [
        offers.Offer(
            o.course_id,
            o.offered,
            o.enrolled,
            enrolled_given="enrolled" in o.model_fields_set,
            lecture_groups=o.lecture_groups,
        )
        for o in body.offers
    ]
    try:
        notes = offers.apply_offers(
            session, cohort, items, body.track_students, actor, before_write=backup
        )
    except Exception:
        session.rollback()
        raise
    out = _out(offers.read_offers(session, cohort))
    if notes:  # what could not be done, in plain words, instead of "The numbers add up."
        out.check.lines = [x for x in out.check.lines if x != "The numbers add up."] + notes
    return out
