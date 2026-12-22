"""Set up this term: the odd or even term brings its classes and subjects.

Depends on: services.term_setup (all the work), services.backups, api.{deps,crud}.
`preview` answers what would be made and writes nothing. `commit` makes a backup (only when a class
is to be made), then adds the classes, their elective options and their subjects in one save. It
only adds: a class the term already has is reported and left alone.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor
from saarini.api.errors import AppError
from saarini.db.models import Term, User
from saarini.io.importing.engine import ImportBlocked
from saarini.services import backups
from saarini.services import term_setup as setup

router = APIRouter(prefix="/terms/{term_id}/standard-setup", tags=["standard setup"])


class SetupSectionOut(BaseModel):
    name: str
    strength: int


class ClassPlanOut(BaseModel):
    programme_id: int
    programme_name: str
    semester: int
    label: str
    exists: bool
    created: bool
    cohort_id: int | None  # the class's id once it exists (none for a class a preview would make)
    strength: int
    sections: list[SetupSectionOut]
    core_subjects: int
    elective_options: int
    subjects: int


class SkippedOut(BaseModel):
    programme_name: str
    reason: str


class StandardRulesOut(BaseModel):
    programme_name: str
    added: int  # how many of the standard rules this run made for the programme
    summary: str  # plain words, e.g. "Standard MBA rules: 3 added"


class StandardSetupOut(BaseModel):
    parity: Literal["odd", "even"]
    semesters: list[int]
    classes: list[ClassPlanOut]
    skipped: list[SkippedOut]
    created: int
    rules: list[StandardRulesOut] = []  # the standard rules of an MBA programme (opt-in)
    rules_added: int = 0


def _out(r: setup.SetupResult) -> StandardSetupOut:
    return StandardSetupOut(
        parity="odd" if r.parity == "odd" else "even",
        semesters=r.semesters,
        classes=[
            ClassPlanOut(
                programme_id=c.programme_id,
                programme_name=c.programme_name,
                semester=c.semester,
                label=c.label,
                exists=c.exists,
                created=c.created,
                cohort_id=c.cohort_id,
                strength=c.strength,
                sections=[SetupSectionOut(name=n, strength=s) for n, s in c.sections],
                core_subjects=c.core_subjects,
                elective_options=c.elective_options,
                subjects=c.subjects,
            )
            for c in r.classes
        ],
        skipped=[SkippedOut(programme_name=p, reason=t) for p, t in r.skipped],
        created=r.created,
        rules=[StandardRulesOut(programme_name=p, added=n, summary=t) for p, n, t in r.rules],
        rules_added=r.rules_added,
    )


@router.post("/preview", response_model=StandardSetupOut)
def preview(
    term_id: int, actor: User = Depends(require_editor), session: Session = DB
) -> StandardSetupOut:
    get_or_404(session, Term, term_id, "term")
    try:
        result = setup.set_up_term(session, term_id, actor)
        out = _out(result)
    except ImportBlocked as exc:
        raise AppError(400, "import_blocked", str(exc)) from exc
    finally:
        session.rollback()  # a preview never writes
    # what a preview made was rolled back: those classes do not exist, so they have no id
    for c in out.classes:
        if c.created:
            c.created, c.cohort_id = False, None
    out.created = 0
    return out  # (rules_added stays: it is what a commit would add)


@router.post("/commit", response_model=StandardSetupOut)
def commit(
    term_id: int,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> StandardSetupOut:
    get_or_404(session, Term, term_id, "term")
    cfg = request.app.state.config

    def backup() -> None:  # only once a class is certain to be made
        session.commit()
        backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-setup")

    try:
        result = setup.set_up_term(session, term_id, actor, before_write=backup)
    except ImportBlocked as exc:
        session.rollback()
        raise AppError(400, "import_blocked", str(exc)) from exc
    return _out(result)
