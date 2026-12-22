"""Run the validator and placement options for one timetable version.

Depends on: db.models (Version, Placement, AcknowledgedIssue), services.model_cache, domain.
{validator,options}. Translates placement rows into domain `Placed` values and marks issues the
admin has accepted.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import AcknowledgedIssue, Placement, Version
from saarini.domain.model import TimetableModel
from saarini.domain.options import Options, placement_options
from saarini.domain.validator import Placed, Report, validate
from saarini.services.model_cache import get_model


def placed_rows(session: Session, version_id: int) -> list[Placed]:
    return [
        Placed(p.session_id, p.day, p.start_period, p.hall_id, p.is_locked)
        for p in session.scalars(select(Placement).where(Placement.version_id == version_id))
    ]


def acknowledged(session: Session, version_id: int) -> dict[str, AcknowledgedIssue]:
    return {
        a.issue_key: a
        for a in session.scalars(
            select(AcknowledgedIssue).where(AcknowledgedIssue.version_id == version_id)
        )
    }


def version_report(session: Session, version: Version) -> tuple[TimetableModel, Report]:
    model = get_model(session, version.term_id)
    return model, validate(model, placed_rows(session, version.id))


def version_options(session: Session, version: Version, session_id: int) -> Options:
    model = get_model(session, version.term_id)
    return placement_options(model, placed_rows(session, version.id), session_id)
