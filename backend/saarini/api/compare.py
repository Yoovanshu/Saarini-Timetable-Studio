"""Compare two timetable versions of one term: what moved, was added or was removed.

Depends on: services.export_data (snapshots for published versions), domain.export_doc.
Registered before the versions router so "/versions/compare" isn't read as a version id.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_viewer
from saarini.api.errors import bad_request
from saarini.db.models import User, Version
from saarini.domain import export_doc as doc
from saarini.messages import msg
from saarini.services.export_data import export_input

router = APIRouter(tags=["versions"])


class ChangeOut(BaseModel):
    kind: str
    session_id: int
    label: str
    classes: list[str]
    teachers: list[str]
    was: str
    now: str
    was_cell: list[int] | None = None  # [day, start, hall]
    now_cell: list[int | None] | None = None


class CompareOut(BaseModel):
    a: str
    b: str
    moved: int
    added: int
    removed: int
    changes: list[ChangeOut]


def compare_versions(
    session: Session, a_id: int, b_id: int
) -> tuple[Version, Version, list[doc.Change]]:
    a = get_or_404(session, Version, a_id, "timetable")
    b = get_or_404(session, Version, b_id, "timetable")
    if a.term_id != b.term_id:
        raise bad_request(msg("compare_terms"))
    return a, b, doc.compare(export_input(session, a), export_input(session, b))


@router.get("/versions/compare", response_model=CompareOut)
def compare(
    a: int = Query(), b: int = Query(), _: User = Depends(require_viewer), session: Session = DB
) -> CompareOut:
    va, vb, changes = compare_versions(session, a, b)
    pa = {p.session_id: p for p in export_input(session, va).placements}
    pb = {p.session_id: p for p in export_input(session, vb).placements}
    out = []
    for c in changes:
        x, y = pa.get(c.session_id), pb.get(c.session_id)
        out.append(
            ChangeOut(
                kind=c.kind,
                session_id=c.session_id,
                label=c.label,
                classes=list(c.classes),
                teachers=list(c.teachers),
                was=c.was,
                now=c.now,
                was_cell=[x.day, x.start, x.hall_id or 0] if x else None,
                now_cell=[y.day, y.start, y.hall_id] if y else None,
            )
        )
    return CompareOut(
        a=va.name,
        b=vb.name,
        moved=sum(1 for c in changes if c.kind == "moved"),
        added=sum(1 for c in changes if c.kind == "added"),
        removed=sum(1 for c in changes if c.kind == "removed"),
        changes=out,
    )
