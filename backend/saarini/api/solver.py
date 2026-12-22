"""Generate timetables: start a job, follow its progress (polling or Server-Sent Events),
stop it and keep the best result, and explain unplaced sessions.

Depends on: services.solver_jobs, services.issues, domain.explain, api.{crud,deps,errors}.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, not_found
from saarini.db.models import Setting, SolverRun, Term, User, Version
from saarini.domain.explain import explain
from saarini.messages import msg
from saarini.services import backups, solver_jobs, tutorial_sync
from saarini.services.issues import placed_rows
from saarini.services.model_cache import get_model

router = APIRouter(tags=["solver"])
Mode = Literal["fresh", "keep_locked", "improve", "repair", "place_selected"]


class JobIn(BaseModel):
    version_id: int
    mode: Mode = "keep_locked"
    budget: Literal["quick", "standard", "thorough"] = "quick"
    budget_seconds: float | None = Field(default=None, ge=3, le=3600)
    target: Literal["new", "current"] = "new"
    allow_unplaced: bool | None = None
    variation: bool = False
    session_ids: list[int] = Field(default_factory=list)
    regroup: bool = True  # rebuild the automatic tutorial groups first (where that is allowed)


class ProgressOut(BaseModel):
    stage: str
    elapsed: float
    objective: float
    bound: float
    placed: int
    unplaced: int
    solutions: int


class JobOut(BaseModel):
    id: int
    term_id: int
    status: str
    mode: str
    target: str
    budget: float
    elapsed: float
    progress: ProgressOut | None
    history: list[int]
    summary: dict[str, Any]
    error: str
    version_id: int | None
    base_version_id: int
    sessions: int


class ExplainOut(BaseModel):
    session_id: int
    sentence: str
    slots: int
    free_slots: int
    blockers: dict[str, int]
    actions: list[str]


def _from_run(run: SolverRun) -> JobOut:
    stats = run.stats or {}
    return JobOut(
        id=run.id,
        term_id=run.term_id,
        status=run.status,
        mode=run.mode,
        target=str((run.params or {}).get("target", "new")),
        budget=float((run.params or {}).get("budget", 0)),
        elapsed=float(stats.get("seconds", 0)),
        progress=None,
        history=[],
        summary={k: v for k, v in stats.items() if k not in ("solver", "objective", "bound")},
        error=run.log or "",
        version_id=run.version_id,
        base_version_id=run.base_version_id or 0,
        sessions=int(stats.get("sessions", 0)),
    )


@router.post("/solver/jobs", response_model=JobOut, status_code=201)
def start_job(
    body: JobIn, request: Request, actor: User = Depends(require_editor), session: Session = DB
) -> Any:
    v = get_or_404(session, Version, body.version_id, "timetable")
    if body.target == "current" and v.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))
    budget = body.budget_seconds or solver_jobs.BUDGETS[body.budget]
    cfg = request.app.state.config
    session.commit()  # make sure the backup includes everything saved so far
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-generate")
    row = session.get(Setting, 1)
    backups.prune(cfg.backups_dir, row.backups_keep if row else 30)
    # Groups are made before the model is read. Improve, repair and a Fix on chosen sessions must
    # not change groups, so they skip this.
    report: dict[str, Any] | None = None
    regroups = body.mode in ("fresh", "keep_locked") or (
        body.mode == "place_selected" and not body.session_ids  # "place what is missing"
    )
    if body.regroup and regroups:
        report = tutorial_sync.sync_term(session, v.term_id).as_dict()
        session.commit()  # the job records itself in its own write transaction
    try:
        job = solver_jobs.start(
            request.app.state.db,
            session,
            actor,
            v,
            body.mode,
            budget,
            body.target,
            body.allow_unplaced,
            body.variation,
            body.session_ids,
            report,
        )
    except RuntimeError as exc:
        raise AppError(409, "busy", str(exc)) from exc
    return job.out()


@router.get("/solver/jobs/{job_id}", response_model=JobOut)
def read_job(job_id: int, _: User = Depends(require_viewer), session: Session = DB) -> Any:
    job = solver_jobs.get(job_id)
    if job:
        return job.out()
    run = session.get(SolverRun, job_id)
    if run is None:
        raise not_found("generation run")
    return _from_run(run)


@router.post("/solver/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, _: User = Depends(require_editor)) -> Any:
    job = solver_jobs.get(job_id)
    if job is None:
        raise not_found("generation run")
    solver_jobs.cancel(job)
    return job.out()


@router.get("/solver/jobs/{job_id}/events")
async def job_events(
    job_id: int, request: Request, _: User = Depends(require_viewer)
) -> StreamingResponse:
    job = solver_jobs.get(job_id)
    if job is None:
        raise not_found("generation run")

    async def stream() -> AsyncIterator[str]:
        sent = -1
        while True:
            if await request.is_disconnected():
                return
            if len(job.events) != sent or job.finished:
                sent = len(job.events)
                yield f"data: {json.dumps(job.out())}\n\n"
            if job.finished:
                return
            await asyncio.sleep(0.4)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/terms/{term_id}/solver/latest", response_model=JobOut | None)
def latest_job(term_id: int, _: User = Depends(require_viewer), session: Session = DB) -> Any:
    get_or_404(session, Term, term_id, "term")
    job = solver_jobs.active_for_term(term_id)
    if job:
        return job.out()
    run = session.scalar(
        select(SolverRun).where(SolverRun.term_id == term_id).order_by(SolverRun.id.desc()).limit(1)
    )
    if run is None:
        return None
    live = solver_jobs.get(run.id)
    return live.out() if live else _from_run(run)


@router.get("/versions/{version_id}/explain", response_model=ExplainOut)
def explain_session(
    version_id: int,
    session_id: int = Query(alias="session"),
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> Any:
    v = get_or_404(session, Version, version_id, "timetable")
    model = get_model(session, v.term_id)
    if session_id not in model.sessions:
        raise not_found("session")
    e = explain(model, placed_rows(session, v.id), session_id)
    return ExplainOut(
        session_id=e.session_id,
        sentence=e.sentence,
        slots=e.slots,
        free_slots=e.free_slots,
        blockers=e.blockers,
        actions=e.actions,
    )
