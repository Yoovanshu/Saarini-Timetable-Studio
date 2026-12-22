"""The course plan on screen: choose and add a class's subjects, for any programme and semester.

Depends on: services.course_plan_screen (one code path with the Course plan import), db.models,
api.{deps,errors,crud}, services.{backups,audit}. `GET` reads the class set a class sits with (the
class and the classes that attend lectures with it) as structured rows; `preview` and `commit`
check and save rows as the Course plan tab would, with a backup, a line under Recent imports and
Undo (`POST /api/imports/{id}/undo`). Adding and updating only. A row with `offering_id` edits that
subject's three period numbers and nothing else (checked against its `fingerprint`); the report
says what saving would remove (`removes`), and a commit that removes placed classes needs
`confirm_removals`. The backup is made only once a save is certain.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, not_found
from saarini.api.schemas import ORM
from saarini.db.models import ImportRecord, Term, User
from saarini.io.importing.engine import ImportBlocked
from saarini.messages import msg
from saarini.services import audit, backups
from saarini.services import course_plan_screen as screen

router = APIRouter(prefix="/terms/{term_id}/course-plan", tags=["course plan"])


class PlanSectionOut(BaseModel):
    name: str
    strength: int


class PlanClassOut(BaseModel):
    id: int
    name: str
    programme_id: int
    programme_code: str
    semester: int
    is_primary: bool
    sections: list[PlanSectionOut]
    has_tracks: bool


class PlanResolvedOut(ORM):
    lecture_periods: int
    tutorial_periods: int
    practical_periods: int
    practical_groups: int
    student_periods: int


class PlanRowOut(ORM):
    row_id: str
    state: str  # existing | manual | suggested
    offering_id: int | None
    course_id: int | None
    code: str
    name: str
    class_ids: list[int]
    who: str
    lecture_groups: list[str]
    lecture_periods: int | None
    block_pattern: str
    tutorial_periods: int | None
    practical_periods: int | None
    practical_groups: int | None
    notes: str
    resolved: PlanResolvedOut
    manual_reason: str
    group_problems: list[str]  # why this row's automatic tutorial or practical groups are missing
    fingerprint: str  # existing rows: send it back with an edit; "" for the other states


class PlanWhoOut(ORM):
    value: str
    label: str
    kind: str  # all | sections | section | elective | track


class PlanOut(BaseModel):
    term_id: int
    cohort_id: int
    classes_text: str
    classes: list[PlanClassOut]
    rows: list[PlanRowOut]
    who_choices: list[PlanWhoOut]
    auto_defaults: dict[str, dict[str, Any]]
    tutorial_max: int
    uses_tracks: bool


class NewCourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=32)
    type: str = Field(default="", max_length=64)
    lecture_periods: int | None = Field(default=None, ge=0, le=20)
    tutorial_periods: int | None = Field(default=None, ge=0, le=20)
    practical_periods: int | None = Field(default=None, ge=0, le=20)


class PlanRowIn(BaseModel):
    """A row to check or save. With `offering_id` it edits that existing subject: only the three
    period numbers are applied (a missing one keeps what the subject has) and `fingerprint`, as
    read, must still match. Without it the row is a new subject."""

    offering_id: int | None = None
    fingerprint: str | None = Field(default=None, max_length=64)
    course_id: int | None = None
    new_course: NewCourseIn | None = None
    class_ids: list[int] | None = None
    who: str = Field(default="All", max_length=200)
    lecture_groups: list[str] = Field(default_factory=list, max_length=20)
    lecture_periods: int | None = Field(default=None, ge=0, le=20)
    block_pattern: str = Field(default="", max_length=32)
    tutorial_periods: int | None = Field(default=None, ge=0, le=20)
    practical_periods: int | None = Field(default=None, ge=0, le=20)
    practical_groups: int | None = Field(default=None, ge=1, le=12)
    notes: str = Field(default="", max_length=2000)


class PlanIn(BaseModel):
    cohort_id: int
    rows: list[PlanRowIn] = Field(min_length=1, max_length=300)
    skip_errors: bool = False
    confirm_removals: bool = False  # a commit that removes placed classes needs this


class PlanRemovesOut(ORM):
    placed: int  # placements of the subject's classes in any timetable version
    locked: int  # of those, locked or pinned
    published: int  # of those, in the published version
    teachers: int  # teachers taken off groups that disappear


class PlanRowReportOut(ORM):
    index: int  # the row's position in the request
    status: str  # new | update | unchanged | error
    errors: dict[str, str]  # by field: course, classes, who, lecture_groups, lecture_periods, ...
    warnings: list[str]
    course_id: int | None
    offering_id: int | None
    new_course: bool
    resolved: PlanResolvedOut | None
    removes: PlanRemovesOut


class PlanPreviewOut(BaseModel):
    rows: list[PlanRowReportOut]
    summary: dict[str, int]


class PlanCommitOut(PlanPreviewOut):
    import_id: int


def _rows_in(body: PlanIn) -> list[screen.RowIn]:
    out = []
    for r in body.rows:
        nc = screen.NewCourse(**r.new_course.model_dump()) if r.new_course else None
        out.append(
            screen.RowIn(**r.model_dump(exclude={"new_course"}), new_course=nc),
        )
    return out


def _plan_out(view: screen.PlanView) -> PlanOut:
    return PlanOut(
        term_id=view.term_id,
        cohort_id=view.cohort_id,
        classes_text="; ".join(c.name for c in view.classes),
        classes=[
            PlanClassOut(
                id=c.id,
                name=c.name,
                programme_id=c.programme_id,
                programme_code=c.programme_code,
                semester=c.semester,
                is_primary=c.is_primary,
                sections=[PlanSectionOut(name=n, strength=s) for n, s in c.sections],
                has_tracks=c.has_tracks,
            )
            for c in view.classes
        ],
        rows=[PlanRowOut.model_validate(r) for r in view.rows],
        who_choices=[PlanWhoOut.model_validate(w) for w in view.who_choices],
        auto_defaults=view.auto_defaults,
        tutorial_max=view.tutorial_max,
        uses_tracks=view.uses_tracks,
    )


@router.get("", response_model=PlanOut)
def read_plan(
    term_id: int, cohort_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> PlanOut:
    get_or_404(session, Term, term_id, "term")
    if not screen.class_set(session, term_id, cohort_id):
        raise not_found("class")
    return _plan_out(screen.read_plan(session, term_id, cohort_id))


def _check(session: Session, term_id: int, body: PlanIn) -> None:
    get_or_404(session, Term, term_id, "term")
    if not screen.class_set(session, term_id, body.cohort_id):
        raise not_found("class")


@router.post("/preview", response_model=PlanPreviewOut)
def preview(
    term_id: int, body: PlanIn, _: User = Depends(require_editor), session: Session = DB
) -> PlanPreviewOut:
    _check(session, term_id, body)
    try:
        result = screen.run_plan(
            session, term_id, body.cohort_id, _rows_in(body), body.skip_errors, None, commit=False
        )
    except ImportBlocked as exc:
        raise AppError(400, "import_blocked", str(exc)) from exc
    finally:
        session.rollback()  # a preview never writes
    return PlanPreviewOut(
        rows=[PlanRowReportOut.model_validate(r) for r in result.rows], summary=result.summary
    )


@router.post("/commit", response_model=PlanCommitOut)
def commit(
    term_id: int,
    body: PlanIn,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> PlanCommitOut:
    _check(session, term_id, body)
    cfg = request.app.state.config

    def backup() -> None:  # only once the check says something will be saved
        session.commit()
        backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")

    try:
        result = screen.run_plan(
            session,
            term_id,
            body.cohort_id,
            _rows_in(body),
            body.skip_errors,
            actor.id,
            commit=True,
            confirm_removals=body.confirm_removals,
            before_write=backup,
        )
    except ImportBlocked as exc:
        session.rollback()
        raise AppError(400, "import_blocked", str(exc)) from exc
    undo = result.undo or {
        "tracked": True,
        "created": [],
        "updated": [],
        "deleted": [],
        "term_id": term_id,
    }  # nothing changed: the record is there, and undoing it changes nothing
    rec = ImportRecord(
        user_id=actor.id,
        username=actor.username,
        entity="course_plan",
        filename=msg("plan_import_name"),
        mode="upsert",
        stats=result.summary,
        undo=undo,
    )
    session.add(rec)
    session.flush()
    audit.record(
        session, actor, "import", "course_plan", rec.id, f"{rec.filename}: {result.summary}"
    )
    return PlanCommitOut(
        rows=[PlanRowReportOut.model_validate(r) for r in result.rows],
        summary=result.summary,
        import_id=rec.id,
    )
