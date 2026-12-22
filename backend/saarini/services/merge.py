"""Merge duplicate records (teachers, courses): re-point every reference to the kept record,
then delete the duplicates.

Depends on: sqlalchemy, db.models. Each phase registers the references it adds (for example
offerings and batches in Phase 3) with @references("teacher"), so merging stays complete.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Availability,
    BatchTeacher,
    Component,
    Course,
    ElectiveOption,
    Offering,
    Teacher,
)
from saarini.db.models import Session as SessionRow

Repoint = Callable[[Session, int, list[int]], None]
_HOOKS: dict[str, list[Repoint]] = {"teacher": [], "course": []}
_MODELS = {"teacher": Teacher, "course": Course}


def references(entity: str) -> Callable[[Repoint], Repoint]:
    def deco(fn: Repoint) -> Repoint:
        _HOOKS[entity].append(fn)
        return fn

    return deco


@references("teacher")
def _teacher_availability(session: Session, keep: int, drop: list[int]) -> None:
    kept_terms = set(
        session.scalars(
            select(Availability.term_id).where(
                Availability.owner_type == "teacher", Availability.owner_id == keep
            )
        )
    )
    for row in session.scalars(
        select(Availability).where(
            Availability.owner_type == "teacher", Availability.owner_id.in_(drop)
        )
    ):
        if row.term_id in kept_terms:
            session.delete(row)
        else:
            row.owner_id = keep
            kept_terms.add(row.term_id)


@references("teacher")
def _teacher_batches(session: Session, keep: int, drop: list[int]) -> None:
    for bt in list(session.scalars(select(BatchTeacher).where(BatchTeacher.teacher_id.in_(drop)))):
        already = session.scalar(
            select(BatchTeacher.id).where(
                BatchTeacher.batch_id == bt.batch_id, BatchTeacher.teacher_id == keep
            )
        )
        if already:
            session.delete(bt)
        else:
            bt.teacher_id = keep
    for s in session.scalars(select(SessionRow)):
        ids = list(s.teacher_ids or [])
        if any(i in drop for i in ids):
            s.teacher_ids = list(dict.fromkeys(keep if i in drop else i for i in ids))


@references("teacher")
def _tutorial_lists(session: Session, keep: int, drop: list[int]) -> None:
    """Automatic groups keep teacher lists per class inside the component's settings."""
    for comp in session.scalars(select(Component)):
        ag = comp.auto_group
        if not ag or not ag.get("teacher_pool"):
            continue
        pool = {
            k: list(dict.fromkeys(keep if i in drop else i for i in v))
            for k, v in ag["teacher_pool"].items()
        }
        if pool != ag["teacher_pool"]:
            comp.auto_group = {**ag, "teacher_pool": pool}


@references("course")
def _course_offerings(session: Session, keep: int, drop: list[int]) -> None:
    for off in session.scalars(select(Offering).where(Offering.course_id.in_(drop))):
        off.course_id = keep
    for opt in session.scalars(select(ElectiveOption).where(ElectiveOption.course_id.in_(drop))):
        opt.course_id = keep


def merge(session: Session, entity: str, keep_id: int, drop_ids: list[int]) -> int:
    """Merge `drop_ids` into `keep_id`. Returns how many records were merged away."""
    model = _MODELS[entity]
    drop = [i for i in dict.fromkeys(drop_ids) if i != keep_id]
    if session.get(model, keep_id) is None:
        raise LookupError(entity)
    found = list(session.scalars(select(model.id).where(model.id.in_(drop))))
    if len(found) != len(drop):
        raise LookupError(entity)
    for hook in _HOOKS[entity]:
        hook(session, keep_id, drop)
    session.flush()
    session.execute(delete(model).where(model.id.in_(drop)))
    return len(drop)
