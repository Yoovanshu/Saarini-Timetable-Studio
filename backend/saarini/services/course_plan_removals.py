"""What saving a subject on the course plan screen would take away.

Depends on: db.models (Component, Batch, BatchTeacher, Session, Placement, Version). Before a
dry run writes (inside a savepoint that is rolled back) `snapshot` records the sessions,
placements and group teachers of some subjects; after it, `measure` says which of them are gone.
That is the true count, because it comes from what the save really did (a lowered number of
periods, a group that disappeared, a component switched off), not from a guess. A placement is
"locked" when it is locked or its group has pinned slots; "published" when its timetable version
is the published one. Placements go in every version of the term, drafts included.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Batch, BatchTeacher, Component, Placement, Version
from saarini.db.models import Session as SessionRow


@dataclass
class Removes:
    placed: int = 0
    locked: int = 0
    published: int = 0
    teachers: int = 0


@dataclass
class _Snap:
    # SQLite hands a deleted row's id to the next row made, so a row is the same one only when its
    # id and what it belongs to match: (id, batch, index) for a session, (id, born) for a batch
    sessions: dict[tuple[int, int, int], int] = field(default_factory=dict)  # -> offering id
    placements: dict[tuple[int, int, int], list[tuple[bool, bool]]] = field(default_factory=dict)
    batches: dict[tuple[int, object], tuple[int, int]] = field(
        default_factory=dict
    )  # -> (offering, teachers)


def snapshot(session: Session, offering_ids: set[int]) -> _Snap:
    snap = _Snap()
    if not offering_ids:
        return snap
    pinned: dict[int, bool] = {}
    offering_of: dict[int, int] = {}
    born: dict[int, object] = {}
    teachers: dict[int, int] = {}
    for b, comp in session.execute(
        select(Batch, Component)
        .join(Component, Batch.component_id == Component.id)
        .where(Component.offering_id.in_(offering_ids))
    ).all():
        pinned[b.id] = bool(b.pins)
        offering_of[b.id] = comp.offering_id
        born[b.id] = b.created_at
    for (bid,) in session.execute(
        select(BatchTeacher.batch_id).where(BatchTeacher.batch_id.in_(list(offering_of)))
    ).all():
        teachers[bid] = teachers.get(bid, 0) + 1
    for bid, off in offering_of.items():
        snap.batches[(bid, born[bid])] = (off, teachers.get(bid, 0))
    keys: dict[int, tuple[int, int, int]] = {}
    for sid, bid, index in session.execute(
        select(SessionRow.id, SessionRow.batch_id, SessionRow.index).where(
            SessionRow.batch_id.in_(list(offering_of))
        )
    ).all():
        keys[sid] = (sid, bid, index)
        snap.sessions[keys[sid]] = offering_of[bid]
    published = set(session.scalars(select(Version.id).where(Version.status == "published")))
    for sid, version_id, locked in session.execute(
        select(Placement.session_id, Placement.version_id, Placement.is_locked).where(
            Placement.session_id.in_(list(keys))
        )
    ).all():
        snap.placements.setdefault(keys[sid], []).append(
            (bool(locked) or pinned[keys[sid][1]], version_id in published)
        )
    return snap


def measure(session: Session, snap: _Snap) -> dict[int, Removes]:
    """Per offering id: what has gone since `snapshot` (call after the dry run's writes)."""
    out: dict[int, Removes] = {}
    if not snap.sessions and not snap.batches:
        return out
    alive_sessions = {
        (sid, bid, index)
        for sid, bid, index in session.execute(
            select(SessionRow.id, SessionRow.batch_id, SessionRow.index).where(
                SessionRow.id.in_([k[0] for k in snap.sessions])
            )
        ).all()
    }
    alive_batches = {
        (bid, born)
        for bid, born in session.execute(
            select(Batch.id, Batch.created_at).where(Batch.id.in_([k[0] for k in snap.batches]))
        ).all()
    }
    for key, off in snap.sessions.items():
        if key in alive_sessions:
            continue
        r = out.setdefault(off, Removes())
        for locked, published in snap.placements.get(key, []):
            r.placed += 1
            r.locked += 1 if locked else 0
            r.published += 1 if published else 0
    for key, (off, teachers) in snap.batches.items():
        if key not in alive_batches and teachers:
            out.setdefault(off, Removes()).teachers += teachers
    return out
