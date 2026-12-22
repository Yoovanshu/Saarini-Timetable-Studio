"""Fit the automatic tutorial groups to a finished timetable ("Fit tutorial groups to this timetable").

The logic is `domain/regroup.py` (students are exchanged between the automatic tutorial groups of a
course so each student's tutorial sits closer to their other classes; no session, teacher or hall
moves). This module saves its answer: each changed group gets a new audience, its sessions are
refreshed in place (so every placement stays), and the result is checked. Anything unexpected (a
placement lost, a new clash) rolls the whole change back.

Draft versions only, and never while another version of the term is published: groups belong to the
term, so a published timetable would show different students in its groups afterwards. Other draft
versions are only warned about. A later "rebuild" of the groups starts again from scratch; a normal
sync keeps the groups as they are.

Depends on: db.models, domain.{regroup,validator}, services.{tutorial_sync,session_sync,issues,
model_cache}, messages.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.errors import AppError
from saarini.db.models import Batch, Component, Offering, User, Version
from saarini.domain.regroup import regroup
from saarini.domain.validator import validate
from saarini.messages import msg
from saarini.services.session_sync import sync_batch
from saarini.services.tutorial_sync import audience_of, members_in, rename_groups


@dataclass
class RegroupReport:
    groups_changed: int = 0
    students_moved: int = 0
    cost_before: float = 0.0
    cost_after: float = 0.0
    other_drafts: int = 0  # other draft timetables of the term: their groups changed too


def regroup_version(session: Session, version: Version, actor: User) -> RegroupReport:
    from saarini.services.issues import placed_rows
    from saarini.services.model_cache import get_compiled

    if version.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))
    others = list(
        session.scalars(
            select(Version).where(Version.term_id == version.term_id, Version.id != version.id)
        )
    )
    if any(v.status == "published" for v in others):
        raise AppError(409, "regroup_published", msg("regroup_published"))
    report = RegroupReport(other_drafts=sum(1 for v in others if v.status == "draft"))

    model, index = get_compiled(session, version.term_id)
    placed = placed_rows(session, version.id)
    clashes_before = validate(model, placed).clashes
    # Groups of a plain class (cut by hidden section parts, not made of student codes) are left
    # alone, like Group A and Group B: their placements are not offered to the exchange.
    plain = {
        sess.batch_id
        for sess in model.sessions.values()
        if sess.kind == "tutorial" and sess.auto_group and not members_in(index, sess.mask)[0]
    }
    result = regroup(
        model,
        [
            p
            for p in placed
            if p.session_id not in model.sessions
            or model.sessions[p.session_id].batch_id not in plain
        ],
    )
    report.cost_before, report.cost_after = result.cost_before, result.cost_after
    if not result.moved:
        return report

    changed = sorted({bid for _u, src, dst in result.moved for bid in (src, dst)})
    for bid in changed:
        batch = session.get(Batch, bid)
        comp = session.get(Component, batch.component_id) if batch else None
        off = session.get(Offering, comp.offering_id) if comp else None
        if batch is None or comp is None or off is None:
            raise AppError(409, "regroup_failed", msg("regroup_failed"))
        mask = sum(1 << u for u in result.groups[bid])
        members, table = members_in(index, mask)
        if not members:
            raise AppError(409, "regroup_failed", msg("regroup_failed"))
        batch.audience = audience_of(table, members)
        batch.updated_by = actor.id
        session.flush()
        sync_batch(session, index, off, batch)

    # check the saved result; raising rolls back everything done above
    after = placed_rows(session, version.id)
    model_after, _index = get_compiled(session, version.term_id)
    if len(after) != len(placed) or validate(model_after, after).clashes > clashes_before:
        raise AppError(409, "regroup_failed", msg("regroup_failed"))
    # a group that now holds one section (or several) is named for it; names only, nothing moves
    comps = {b.component_id for b in session.scalars(select(Batch).where(Batch.id.in_(changed)))}
    rename_groups(session, version.term_id, comps)
    report.groups_changed = len(changed)
    report.students_moved = round(result.students_moved)
    return report
