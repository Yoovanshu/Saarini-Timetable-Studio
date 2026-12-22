"""First run: is setup needed, and mark setup complete. There are no accounts to create.

Depends on: services.audit, api.deps.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_admin
from saarini.api.schemas import Ok
from saarini.db.models import Setting, User
from saarini.services import audit

router = APIRouter(prefix="/setup", tags=["setup"])


class SetupStatus(BaseModel):
    setup_completed: bool
    app_name: str


@router.get("/status", response_model=SetupStatus)
def status(session: Session = DB) -> SetupStatus:
    settings = session.get(Setting, 1)
    return SetupStatus(
        setup_completed=bool(settings and settings.setup_completed),
        app_name=settings.app_name if settings else "Saarini",
    )


@router.post("/complete", response_model=Ok)
def complete(user: User = Depends(require_admin), session: Session = DB) -> Ok:
    settings = session.get(Setting, 1)
    if settings and not settings.setup_completed:
        settings.setup_completed = True
        audit.record(session, user, "setup_complete", "settings", 1)
    return Ok()
