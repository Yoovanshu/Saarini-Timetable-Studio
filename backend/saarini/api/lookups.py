"""Editable lists (size classes, designations, course types, component types, hall features,
titles). Read, and replaced as a whole list.

Depends on: db.models.Lookup, services.defaults.LOOKUP_KINDS, api.deps, services.audit.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_admin, require_viewer
from saarini.api.errors import bad_request, not_found
from saarini.api.schemas import ORM
from saarini.db.models import Lookup, User
from saarini.services import audit
from saarini.services.defaults import LOOKUP_KINDS

router = APIRouter(prefix="/lookups", tags=["lookups"])


class LookupItem(ORM):
    id: int | None = None
    key: str = Field(default="", max_length=64)
    label: str = Field(min_length=1, max_length=120)
    sort_order: int = 0
    data: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class LookupList(BaseModel):
    items: list[LookupItem]


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:64] or "item"


def _check_kind(kind: str) -> None:
    if kind not in LOOKUP_KINDS:
        raise not_found("list")


@router.get("/{kind}", response_model=list[LookupItem])
def read_lookup(
    kind: str, _: User = Depends(require_viewer), session: Session = DB
) -> list[Lookup]:
    _check_kind(kind)
    return list(
        session.scalars(select(Lookup).where(Lookup.kind == kind).order_by(Lookup.sort_order))
    )


@router.put("/{kind}", response_model=list[LookupItem])
def replace_lookup(
    kind: str, body: LookupList, actor: User = Depends(require_admin), session: Session = DB
) -> list[Lookup]:
    _check_kind(kind)
    rows = list(session.scalars(select(Lookup).where(Lookup.kind == kind)))
    by_id = {r.id: r for r in rows}
    by_key = {r.key: r for r in rows}
    plan: list[tuple[LookupItem, str, Lookup | None]] = []
    seen_keys: set[str] = set()
    for item in body.items:
        key = item.key or _slug(item.label)
        if key in seen_keys:
            raise bad_request(f"'{item.label}' appears twice. Each item needs its own name.")
        seen_keys.add(key)
        if kind == "size_class" and not isinstance(item.data.get("min_capacity"), int):
            raise bad_request(f"Give '{item.label}' a starting number of seats.")
        match = (by_id.get(item.id) if item.id else None) or by_key.get(key)
        plan.append((item, key, match))
    kept = {id(m) for _, _, m in plan if m is not None}
    for r in rows:
        if id(r) not in kept:
            session.delete(r)
    session.flush()
    for order, (item, key, row) in enumerate(plan):
        if row is None:
            row = Lookup(kind=kind)
            session.add(row)
        row.key, row.label, row.sort_order = key, item.label.strip(), order
        row.data, row.is_active = item.data, item.is_active
        row.updated_by = actor.id
    session.flush()
    audit.record(session, actor, "update", f"lookup:{kind}", None, f"{len(body.items)} items")
    return list(
        session.scalars(select(Lookup).where(Lookup.kind == kind).order_by(Lookup.sort_order))
    )
