"""Reports (spec 11.4) for a timetable version, and the free-hall finder.

Depends on: services.{model_cache,issues}, domain.report, api.{crud,deps}. Everything is
computed on request from the version's placements; nothing is stored.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_viewer
from saarini.db.models import User, Version
from saarini.domain import report as rep
from saarini.services.issues import placed_rows
from saarini.services.model_cache import get_model

router = APIRouter(tags=["reports"])


class WorkloadRow(BaseModel):
    teacher_id: int
    name: str
    priority: str
    periods: int
    sessions: int
    days: int
    max_week: int | None
    busiest_day: int


class HallUse(BaseModel):
    hall_id: int
    name: str
    building: int | None
    seats: int
    used: int
    available: int
    percent: float
    cells: list[list[int]]  # [day, period] pairs in use


class UtilisationOut(BaseModel):
    days: list[int]
    periods: list[int]
    period_labels: dict[int, str]
    halls: list[HallUse]
    busy: list[list[int]]  # [day, period, halls busy]
    hall_count: int
    peak: list[list[int]]  # the busiest [day, period, halls busy], top 5
    overall_percent: float


class ClassLoadRow(BaseModel):
    cohort_id: int
    name: str
    per_day: dict[int, int]
    week_max: int
    available: int


class PrefRow(BaseModel):
    teacher_id: int
    name: str
    priority: str
    senior: bool
    marked: int
    met: int
    avoided: int
    percent: float


class FreeHall(BaseModel):
    hall_id: int
    name: str
    seats: int
    building: int | None


def _ctx(session: Session, version_id: int) -> tuple[Version, Any, list[Any]]:
    v = get_or_404(session, Version, version_id, "timetable")
    return v, get_model(session, v.term_id), placed_rows(session, v.id)


@router.get("/reports/workload", response_model=list[WorkloadRow])
def workload(
    version: int = Query(), _: User = Depends(require_viewer), session: Session = DB
) -> list[WorkloadRow]:
    _v, model, placed = _ctx(session, version)
    return [WorkloadRow(**r.__dict__) for r in rep.workload(model, placed)]


@router.get("/reports/utilisation", response_model=UtilisationOut)
def utilisation(
    version: int = Query(), _: User = Depends(require_viewer), session: Session = DB
) -> UtilisationOut:
    _v, model, placed = _ctx(session, version)
    cells, busy = rep.utilisation(model, placed)
    available = len(model.days) * len(model.periods)
    halls = sorted(model.halls.values(), key=lambda h: (h.building_id or 0, h.name))
    rows = [
        HallUse(
            hall_id=h.id,
            name=h.name,
            building=h.building_id,
            seats=h.capacity,
            used=len(cells.get(h.id, {})),
            available=available,
            percent=round(100 * len(cells.get(h.id, {})) / available, 1) if available else 0,
            cells=[list(c) for c in sorted(cells.get(h.id, {}))],
        )
        for h in halls
    ]
    top = sorted(busy.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    total = sum(r.used for r in rows)
    return UtilisationOut(
        days=list(model.days),
        periods=list(model.periods),
        period_labels=model.period_labels,
        halls=rows,
        busy=[[d, p, n] for (d, p), n in sorted(busy.items())],
        hall_count=len(halls),
        peak=[[d, p, n] for (d, p), n in top],
        overall_percent=round(100 * total / (available * len(halls)), 1)
        if halls and available
        else 0,
    )


@router.get("/reports/class-load", response_model=list[ClassLoadRow])
def class_load(
    version: int = Query(), _: User = Depends(require_viewer), session: Session = DB
) -> list[ClassLoadRow]:
    _v, model, placed = _ctx(session, version)
    load = rep.class_daily_load(model, placed)
    slots = len(model.periods)
    return [
        ClassLoadRow(
            cohort_id=cid,
            name=model.cohort_names.get(cid, "A class"),
            per_day={d: n for d, n in sorted(days.items())},
            week_max=sum(days.values()),
            available=slots * len(model.days),
        )
        for cid, days in sorted(load.items(), key=lambda kv: model.cohort_names.get(kv[0], ""))
    ]


@router.get("/reports/preferences", response_model=list[PrefRow])
def preferences(
    version: int = Query(), _: User = Depends(require_viewer), session: Session = DB
) -> list[PrefRow]:
    _v, model, placed = _ctx(session, version)
    return [
        PrefRow(
            teacher_id=r.teacher_id,
            name=r.name,
            priority=r.priority,
            senior=r.priority in ("high", "highest"),
            marked=r.marked,
            met=r.met,
            avoided=r.avoided,
            percent=round(100 * r.met / r.marked, 1) if r.marked else 100.0,
        )
        for r in rep.preferences(model, placed)
    ]


@router.get("/tools/free-halls", response_model=list[FreeHall])
def free_halls(
    version: int = Query(),
    day: int = Query(ge=0, le=5),
    periods: str = Query(description="comma-separated period numbers, e.g. 3,4"),
    min_seats: int = Query(default=0, ge=0),
    features: str = Query(default=""),
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> list[FreeHall]:
    """Halls free for an extra class or event: day, periods, minimum seats, features."""
    _v, model, placed = _ctx(session, version)
    wanted = [int(p) for p in periods.split(",") if p.strip().isdigit()]
    feats = frozenset(f for f in features.split(",") if f)
    ids = rep.free_halls(model, placed, day, wanted, min_seats, feats)
    return [
        FreeHall(
            hall_id=i,
            name=model.halls[i].name,
            seats=model.halls[i].capacity,
            building=model.halls[i].building_id,
        )
        for i in ids
    ]
