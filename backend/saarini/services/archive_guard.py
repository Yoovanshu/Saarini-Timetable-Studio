"""Archived terms are read-only (spec 14): one hook for every write path.

Depends on: sqlalchemy events, db.models, api.errors. Before any flush, each new, changed or
deleted row that belongs to a term (directly, or through its class, offering, group set, batch
or timetable version) is checked; a row of an archived term raises a 409 "read_only". Changing
the term itself (to unarchive it) is allowed.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from saarini.api.errors import AppError
from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    ElectiveOption,
    Group,
    GroupSet,
    Offering,
    Placement,
    Rule,
    Section,
    SolverSettings,
    SyncGroup,
    Term,
    Version,
)
from saarini.db.models import Session as SessionRow
from saarini.messages import msg

DIRECT = (Cohort, Offering, Rule, SyncGroup, SolverSettings, Version, SessionRow)
VIA = {
    Placement: ("version_id", Version),
    Section: ("cohort_id", Cohort),
    GroupSet: ("cohort_id", Cohort),
    ElectiveOption: ("cohort_id", Cohort),
    Component: ("offering_id", Offering),
}


def _term_of(session: Session, obj: Any) -> int | None:
    if isinstance(obj, DIRECT):
        return obj.term_id
    for cls, (attr, parent) in VIA.items():
        if isinstance(obj, cls):
            row = session.get(parent, getattr(obj, attr))
            return _term_of(session, row) if row is not None else None
    if isinstance(obj, Group):
        gs = session.get(GroupSet, obj.group_set_id)
        return _term_of(session, gs) if gs else None
    if isinstance(obj, Batch):
        comp = session.get(Component, obj.component_id)
        return _term_of(session, comp) if comp else None
    return None


def _check(session: Session, _ctx: Any, _instances: Any) -> None:
    if session.info.get("allow_archived_writes"):
        return
    seen: dict[int, bool] = {}
    with session.no_autoflush:
        for group in (session.new, session.dirty, session.deleted):
            for obj in group:
                if isinstance(obj, Term):
                    continue
                if group is session.dirty and not session.is_modified(obj):
                    continue
                term_id = _term_of(session, obj)
                if term_id is None:
                    continue
                if term_id not in seen:
                    term = session.get(Term, term_id)
                    seen[term_id] = bool(term and term.status == "archived")
                if seen[term_id]:
                    raise AppError(409, "read_only", msg("term_archived"))


def install() -> None:
    if not event.contains(Session, "before_flush", _check):
        event.listen(Session, "before_flush", _check)
