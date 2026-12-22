"""The timetable workspace's view of a term (sessions with labels and colours, classes) and a
class's lenses. Depends on: services.board, api.{crud,deps}."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_viewer
from saarini.db.models import Cohort, Term, User
from saarini.services import board as board_service

router = APIRouter(tags=["board"])


class PinOut(BaseModel):
    day: int
    start: int
    hall_id: int | None


class BoardSession(BaseModel):
    id: int
    batch_id: int
    offering_id: int
    index: int
    duration: int
    kind: str
    tag: str
    batch: str
    course_code: str
    course_short: str
    course_name: str
    label: str
    teacher_ids: list[int]
    headcount: int
    estimated: bool
    cohort_ids: list[int]
    programme_ids: list[int]
    colour: int
    course_colour: int
    audience_label: str
    needs_hall: bool
    hall_optional: bool = False
    auto_group: bool = False
    required_features: list[str]
    pin: PinOut | None
    hall_lock: int | None
    valid_slots: int


class BoardCohort(BaseModel):
    id: int
    name: str
    programme_id: int
    colour: int
    strength: int


class BoardOut(BaseModel):
    term_id: int
    sessions: list[BoardSession]
    cohorts: list[BoardCohort]


class LensOut(BaseModel):
    key: str
    label: str
    kind: str
    set: str = ""
    sessions: list[int]


@router.get("/terms/{term_id}/board", response_model=BoardOut)
def get_board(term_id: int, _: User = Depends(require_viewer), session: Session = DB) -> Any:
    get_or_404(session, Term, term_id, "term")
    return board_service.board(session, term_id)


@router.get("/cohorts/{cohort_id}/lenses", response_model=list[LensOut])
def get_lenses(cohort_id: int, _: User = Depends(require_viewer), session: Session = DB) -> Any:
    get_or_404(session, Cohort, cohort_id, "class")
    return board_service.lenses(session, cohort_id)
