"""Keep the compiled TimetableModel per term in memory and rebuild it only when term data
changes. Validating after every drag must be fast; compiling student units is the slow part.

Depends on: db.models, services.model_loader. The fingerprint is a few aggregate queries
(row counts, revision sums, newest change) over every table the model is built from, so any
add, edit or delete anywhere invalidates the cached model.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Availability,
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    Group,
    GroupSet,
    Hall,
    Offering,
    Programme,
    Rule,
    Section,
    SolverSettings,
    SyncGroup,
    Teacher,
    Term,
    TimeTemplate,
)
from saarini.db.models import Session as SessionRow
from saarini.domain.model import TimetableModel
from saarini.domain.students import UnitIndex
from saarini.services.model_loader import load_model
from saarini.services.term_compile import unit_index

TRACKED = (
    Term,
    TimeTemplate,
    Hall,
    Teacher,
    Course,
    Availability,
    Cohort,
    Programme,
    Section,
    GroupSet,
    Group,
    ElectiveOption,
    Offering,
    Component,
    Batch,
    Rule,
    SyncGroup,
    SolverSettings,
)
MAX_TERMS = 4

_lock = threading.Lock()
_cache: OrderedDict[tuple[str, int], tuple[tuple[Any, ...], TimetableModel, UnitIndex]] = (
    OrderedDict()
)


def fingerprint(session: Session, term_id: int) -> tuple[Any, ...]:
    parts: list[Any] = [term_id]
    for model in TRACKED:
        parts.append(
            tuple(
                session.execute(
                    select(func.count(model.id), func.sum(model.rev), func.max(model.updated_at))
                ).one()
            )
        )
    parts.append(
        tuple(
            session.execute(
                select(
                    func.count(SessionRow.id),
                    func.sum(SessionRow.id),
                    func.sum(SessionRow.headcount),
                    func.sum(SessionRow.duration_periods),
                ).where(SessionRow.term_id == term_id)
            ).one()
        )
    )
    parts.append(
        tuple(
            session.execute(
                select(func.count(BatchTeacher.batch_id), func.sum(BatchTeacher.teacher_id))
            ).one()
        )
    )
    return tuple(parts)


def get_model(session: Session, term_id: int) -> TimetableModel:
    return get_compiled(session, term_id)[0]


def get_compiled(session: Session, term_id: int) -> tuple[TimetableModel, UnitIndex]:
    """The term's model and the student-unit index it was built from."""
    bind = session.get_bind()
    url = bind.engine.url if hasattr(bind, "engine") else ""
    slot = (str(url), term_id)
    key = fingerprint(session, term_id)
    with _lock:
        hit = _cache.get(slot)
        if hit and hit[0] == key:
            _cache.move_to_end(slot)
            return hit[1], hit[2]
    index = unit_index(session, term_id)
    model = load_model(session, term_id, index)
    with _lock:
        _cache[slot] = (key, model, index)
        _cache.move_to_end(slot)
        while len(_cache) > MAX_TERMS:
            _cache.popitem(last=False)
    return model, index


def clear() -> None:
    with _lock:
        _cache.clear()
