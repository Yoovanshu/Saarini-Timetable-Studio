"""Availability grids for teachers, halls, classes, sections and the whole department.

GET returns the effective grid (term-specific if set, else the default for every term).
PUT saves either the default (no term) or a term-specific grid.
Depends on: services.availability, domain.availability, api.deps, services.audit.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import bad_request, conflict, not_found
from saarini.db.models import Availability, User
from saarini.domain.availability import clean_grid, counts
from saarini.services import audit
from saarini.services.availability import OWNER_TYPES, all_grids, effective_grid, get_row

router = APIRouter(prefix="/availability", tags=["availability"])


class GridOut(BaseModel):
    owner_type: str
    owner_id: int
    term_id: int | None
    rev: int  # 0 when nothing is saved yet for this exact owner/term
    grid: dict[str, dict[str, str]]
    counts: dict[str, int]


class GridIn(BaseModel):
    rev: int = 0
    grid: dict[str, Any]


class GridSummary(BaseModel):
    owner_id: int
    grid: dict[str, dict[str, str]]


def _check(owner_type: str) -> None:
    if owner_type not in OWNER_TYPES:
        raise not_found("availability")


@router.get("/{owner_type}", response_model=list[GridSummary])
def list_grids(
    owner_type: str,
    term_id: int | None = None,
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> list[GridSummary]:
    _check(owner_type)
    return [
        GridSummary(owner_id=k, grid=v) for k, v in all_grids(session, owner_type, term_id).items()
    ]


@router.get("/{owner_type}/{owner_id}", response_model=GridOut)
def read_grid(
    owner_type: str,
    owner_id: int,
    term_id: int | None = None,
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> GridOut:
    _check(owner_type)
    row = get_row(session, owner_type, owner_id, term_id)
    grid = effective_grid(session, owner_type, owner_id, term_id)
    return GridOut(
        owner_type=owner_type,
        owner_id=owner_id,
        term_id=term_id,
        rev=row.rev if row else 0,
        grid=grid,
        counts=counts(grid),
    )


@router.put("/{owner_type}/{owner_id}", response_model=GridOut)
def save_grid(
    owner_type: str,
    owner_id: int,
    body: GridIn,
    term_id: int | None = None,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> GridOut:
    _check(owner_type)
    try:
        grid = clean_grid(body.grid)
    except (ValueError, TypeError) as exc:
        raise bad_request(str(exc)) from exc
    row = get_row(session, owner_type, owner_id, term_id)
    if row is None:
        if body.rev != 0:
            raise conflict()
        row = Availability(
            owner_type=owner_type,
            owner_id=owner_id,
            term_id=term_id,
            grid=grid,
            updated_by=actor.id,
        )
        session.add(row)
    else:
        if row.rev != body.rev:
            raise conflict()
        row.grid = grid
        row.updated_by = actor.id
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        f"availability:{owner_type}",
        owner_id,
        f"{sum(counts(grid).values())} cells set",
    )
    return GridOut(
        owner_type=owner_type,
        owner_id=owner_id,
        term_id=term_id,
        rev=row.rev,
        grid=grid,
        counts=counts(grid),
    )
