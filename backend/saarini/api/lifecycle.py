"""Term lifecycle (spec 14): clone a term into a new one, archive or reopen it, and the
"needs review" checklist for what a clone copied.

Depends on: services.{term_clone,audit}, db.models, api.{crud,deps,errors}, api.terms (TermOut).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from saarini.api.crud import check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError
from saarini.api.schemas import Ok
from saarini.api.terms import TermCreate, TermOut, _out, _row_values
from saarini.db.models import Cohort, Offering, Rule, Setting, SyncGroup, Term, User
from saarini.messages import msg
from saarini.services import audit
from saarini.services.term_clone import CloneOptions, clone_term

router = APIRouter(tags=["lifecycle"])


class CopyChoices(BaseModel):
    structures: bool = True
    offerings: bool = True
    rules: bool = True
    timetable: bool = False


class CloneIn(BaseModel):
    term: TermCreate
    include: CopyChoices = Field(default_factory=CopyChoices)


class CloneOut(BaseModel):
    term: TermOut
    cohorts: int
    offerings: int
    rules: int
    placements: int
    notes: list[str]


class ReviewItem(BaseModel):
    kind: Literal["class", "course", "rule", "sync_group"]
    id: int
    label: str
    link: str


class ConfirmIn(BaseModel):
    items: list[dict[str, Any]] | None = None  # [{kind, id}]; None confirms everything


@router.post("/terms/{term_id}/clone", response_model=CloneOut, status_code=201)
def clone(
    term_id: int, body: CloneIn, actor: User = Depends(require_editor), session: Session = DB
) -> CloneOut:
    source = get_or_404(session, Term, term_id, "term")
    new = Term(**_row_values(body.term), cloned_from=source.id, updated_by=actor.id)
    session.add(new)
    session.flush()
    from saarini.db.models import TimeTemplate

    session.add(TimeTemplate(term_id=new.id, periods=[]))
    session.flush()
    res = clone_term(
        session,
        source,
        new,
        CloneOptions(**body.include.model_dump()),
        actor,
    )
    audit.record(
        session,
        actor,
        "create",
        "term",
        new.id,
        f"Cloned {source.name} into {new.name}",
    )
    return CloneOut(
        term=_out(new, session.get(Setting, 1)),
        cohorts=res.cohorts,
        offerings=res.offerings,
        rules=res.rules,
        placements=res.placements,
        notes=res.notes,
    )


class StatusIn(BaseModel):
    rev: int
    status: Literal["planning", "active", "archived"]


@router.post("/terms/{term_id}/status", response_model=TermOut)
def set_status(
    term_id: int, body: StatusIn, actor: User = Depends(require_editor), session: Session = DB
) -> TermOut:
    term = get_or_404(session, Term, term_id, "term")
    check_rev(term, body.rev)
    term.status = body.status
    term.updated_by = actor.id
    session.flush()
    audit.record(session, actor, "update", "term", term.id, f"{term.name} is now {body.status}")
    return _out(term, session.get(Setting, 1))


@router.get("/terms/{term_id}/review", response_model=list[ReviewItem])
def review_list(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[ReviewItem]:
    get_or_404(session, Term, term_id, "term")
    out: list[ReviewItem] = []
    for c in session.scalars(
        select(Cohort).where(Cohort.term_id == term_id, Cohort.needs_review.is_(True))
    ):
        out.append(
            ReviewItem(kind="class", id=c.id, label=c.display_name, link=f"/classes?class={c.id}")
        )
    from saarini.db.models import Course

    for o, course in session.execute(
        select(Offering, Course)
        .join(Course, Offering.course_id == Course.id)
        .where(Offering.term_id == term_id, Offering.needs_review.is_(True))
    ):
        out.append(
            ReviewItem(
                kind="course", id=o.id, label=o.label_override or course.name, link="/offerings"
            )
        )
    for r in session.scalars(
        select(Rule).where(Rule.term_id == term_id, Rule.needs_review.is_(True))
    ):
        out.append(ReviewItem(kind="rule", id=r.id, label=r.type.replace("_", " "), link="/rules"))
    for g in session.scalars(
        select(SyncGroup).where(SyncGroup.term_id == term_id, SyncGroup.needs_review.is_(True))
    ):
        out.append(ReviewItem(kind="sync_group", id=g.id, label=g.name, link="/rules"))
    return out


@router.post("/terms/{term_id}/review/confirm", response_model=Ok)
def review_confirm(
    term_id: int, body: ConfirmIn, actor: User = Depends(require_editor), session: Session = DB
) -> Ok:
    get_or_404(session, Term, term_id, "term")
    models = {"class": Cohort, "course": Offering, "rule": Rule, "sync_group": SyncGroup}
    if body.items is None:
        for model in models.values():
            session.execute(
                update(model).where(model.term_id == term_id).values(needs_review=False)  # type: ignore[attr-defined]
            )
    else:
        for item in body.items:
            model = models.get(str(item.get("kind")))
            if model is None:
                raise AppError(400, "invalid", msg("review_kind"))
            session.execute(
                update(model)
                .where(model.id == int(item["id"]), model.term_id == term_id)  # type: ignore[attr-defined]
                .values(needs_review=False)
            )
    audit.record(session, actor, "update", "term", term_id, "Confirmed items to review")
    return Ok()
