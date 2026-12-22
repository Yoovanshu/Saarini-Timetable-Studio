"""Run generation jobs (spec 10.1): compile the term, solve in a spawned child process,
stream progress, allow "Stop and keep best", then validate and save into a timetable version
and record the run.

Depends on: db (Database, models), services.{model_cache,issues,audit}, solver.{build,worker},
domain.{validator,explain,report}. Jobs live in memory; each finished run is also a SolverRun
row, so results survive a restart. One running job per term.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import queue as queue_mod
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.db.engine import Database
from saarini.db.models import Placement, SolverRun, SolverSettings, User, Version
from saarini.db.models import Session as SessionRow
from saarini.domain.explain import explain
from saarini.domain.model import TimetableModel
from saarini.domain.options import Occupancy
from saarini.domain.report import preferences_met
from saarini.domain.validator import Placed, validate
from saarini.messages import msg
from saarini.services import audit
from saarini.services.issues import placed_rows
from saarini.services.model_cache import get_model
from saarini.solver.build import SolveRequest
from saarini.solver.worker import run_job

log = logging.getLogger(__name__)
# The search stops a little before the named time, so the whole job (compile, search, validate,
# save) is done within it.
BUDGETS = {"quick": 40.0, "standard": 114.0, "thorough": 585.0}
MAX_EVENTS = 600


@dataclass
class Job:
    id: int
    term_id: int
    base_version_id: int
    target: str
    mode: str
    budget: float
    actor_id: int
    model: TimetableModel
    current: dict[int, Placed]
    status: str = "running"  # running | saving | done | stopped | failed
    started: float = field(default_factory=time.monotonic)
    events: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    version_id: int | None = None
    groups_report: dict[str, Any] | None = None  # what the automatic grouping did before this run
    stop: Any = None
    process: Any = None

    @property
    def finished(self) -> bool:
        return self.status in ("done", "stopped", "failed")

    def out(self) -> dict[str, Any]:
        last = self.events[-1] if self.events else None
        return {
            "id": self.id,
            "term_id": self.term_id,
            "status": self.status,
            "mode": self.mode,
            "target": self.target,
            "budget": self.budget,
            "elapsed": round(time.monotonic() - self.started, 1),
            "progress": last,
            "history": [round(e["objective"]) for e in self.events][-60:],
            "summary": self.summary,
            "error": self.error,
            "version_id": self.version_id,
            "base_version_id": self.base_version_id,
            "sessions": len(self.model.sessions),
        }


_jobs: dict[int, Job] = {}
_lock = threading.Lock()


def get(job_id: int) -> Job | None:
    return _jobs.get(job_id)


def active_for_term(term_id: int) -> Job | None:
    with _lock:
        for j in _jobs.values():
            if j.term_id == term_id and not j.finished:
                return j
    return None


def start(
    db: Database,
    session: Session,
    actor: User,
    version: Version,
    mode: str,
    budget: float,
    target: str,
    allow_unplaced: bool | None,
    variation: bool,
    session_ids: list[int] | None,
    groups_report: dict[str, Any] | None = None,
) -> Job:
    if active_for_term(version.term_id):
        raise RuntimeError(msg("solver_busy"))
    model = get_model(session, version.term_id)
    current = {p.session_id: p for p in placed_rows(session, version.id)}
    settings = session.scalar(
        select(SolverSettings).where(SolverSettings.term_id == version.term_id)
    )
    seed = (settings.seed if settings else 1) or 1
    if variation:
        seed = random.randint(2, 1_000_000)
    movable: set[int] | None = None
    if mode == "place_selected":
        movable = set(session_ids or []) | {s for s in model.sessions if s not in current}
    elif mode == "repair" and session_ids:
        movable = set(session_ids) | {s for s in model.sessions if s not in current}
    if mode == "fresh":
        current_for_req = {sid: p for sid, p in current.items() if p.locked}
    else:
        current_for_req = current
    req = SolveRequest(
        mode=mode,
        current=current_for_req,
        movable=movable,
        time_limit=budget,
        seed=seed,
        workers=min(8, os.cpu_count() or 2),
        allow_unplaced=model.allow_unplaced if allow_unplaced is None else allow_unplaced,
    )
    # record the run at once (its own transaction), so the id exists for the monitor thread
    with db.session() as s:
        run = SolverRun(
            term_id=version.term_id,
            base_version_id=version.id,
            mode=mode,
            params={
                "budget": budget,
                "target": target,
                "seed": seed,
                "variation": variation,
                "allow_unplaced": req.allow_unplaced,
                "selected": sorted(session_ids or []),
            },
            status="running",
            started_at=datetime.now(UTC),
            created_by=actor.id,
        )
        s.add(run)
        s.flush()
        run_id = run.id
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    stop = ctx.Event()
    job = Job(
        id=run_id,
        term_id=version.term_id,
        base_version_id=version.id,
        target=target,
        mode=mode,
        budget=budget,
        actor_id=actor.id,
        model=model,
        current=current,
        groups_report=groups_report,
        stop=stop,
    )
    proc = ctx.Process(target=run_job, args=(model, req, q, stop), daemon=True)
    proc.start()
    job.process = proc
    with _lock:
        _jobs[run_id] = job
    threading.Thread(target=_monitor, args=(db, job, q), daemon=True).start()
    return job


def cancel(job: Job) -> None:
    if job.stop is not None and not job.finished:
        job.stop.set()


def _monitor(db: Database, job: Job, q: Any) -> None:
    result: dict[str, Any] | None = None
    deadline = time.monotonic() + job.budget + 120
    while True:
        try:
            kind, data = q.get(timeout=0.5)
        except queue_mod.Empty:
            if not job.process.is_alive():
                try:  # the last message may arrive just after the process exits
                    kind, data = q.get(timeout=1.0)
                except queue_mod.Empty:
                    job.error = msg("solver_crashed")
                    break
            elif time.monotonic() > deadline:
                job.stop.set()
                continue
            else:
                continue
        if kind == "progress":
            job.events.append(data)
            if len(job.events) > MAX_EVENTS:
                del job.events[: len(job.events) - MAX_EVENTS]
        elif kind == "done":
            result = data
            break
        elif kind == "error":
            log.error("Solver failed: %s", data)
            job.error = msg("solver_failed")
            break
    job.process.join(timeout=5)
    if result is None or (
        not result["placements"] and result["status"] in ("unknown", "infeasible", "invalid")
    ):
        job.status = "failed"
        if result is not None and not job.error:
            job.error = msg("solver_no_solution")
        _finish_run(db, job, {})
        return
    job.status = "saving"
    try:
        _save(db, job, result)
        job.status = "stopped" if result["status"] == "stopped" else "done"
    except Exception:
        log.exception("Saving the generated timetable failed")
        job.status = "failed"
        job.error = msg("solver_save_failed")
        _finish_run(db, job, {})


def _finish_run(db: Database, job: Job, stats: dict[str, Any]) -> None:
    with db.session() as s:
        run = s.get(SolverRun, job.id)
        if run:
            run.status = job.status
            run.finished_at = datetime.now(UTC)
            run.stats = stats
            run.version_id = job.version_id
            run.log = job.error


def _save(db: Database, job: Job, result: dict[str, Any]) -> None:
    model = job.model
    placed = [Placed(*row) for row in result["placements"]]
    with db.session() as s:
        live = set(s.scalars(select(SessionRow.id).where(SessionRow.term_id == job.term_id)))
        placed = [p for p in placed if p.session_id in live]
        base = s.get(Version, job.base_version_id)
        if job.target == "current" and base is not None and base.status == "draft":
            target = base
            existing = {
                p.session_id: p
                for p in s.scalars(select(Placement).where(Placement.version_id == target.id))
            }
            keep = {p.session_id for p in placed}
            for sid, row in existing.items():
                if sid not in keep:
                    s.delete(row)
            for p in placed:
                row = existing.get(p.session_id)
                if row is None:
                    s.add(_row(target.id, p, job))
                elif (row.day, row.start_period, row.hall_id) != (p.day, p.start, p.hall_id):
                    row.day, row.start_period, row.hall_id = p.day, p.start, p.hall_id
                    row.source = "solver"
                    row.updated_by = job.actor_id
        else:
            n = (
                s.scalar(select(func.count(Version.id)).where(Version.term_id == job.term_id)) or 0
            ) + 1
            names = set(s.scalars(select(Version.name).where(Version.term_id == job.term_id)))
            name = msg("generated_name", n=n)
            while name in names:
                n += 1
                name = msg("generated_name", n=n)
            target = Version(
                term_id=job.term_id,
                name=name,
                based_on=base.id if base else None,
                created_by=job.actor_id,
                solver_run_id=job.id,
            )
            s.add(target)
            s.flush()
            for p in placed:
                s.add(_row(target.id, p, job))
        s.flush()
        job.version_id = target.id
        report = validate(model, placed)
        occ = Occupancy(model, placed)
        unplaced = sorted(set(model.sessions) - {p.session_id for p in placed})
        explanations = {str(sid): explain(model, occ, sid).sentence for sid in unplaced[:200]}
        summary = {
            "status": result["status"],
            "sessions": len(model.sessions),
            "placed": len(placed),
            "unplaced": len(unplaced),
            "clashes": sum(
                1 for i in report.issues if i.severity == "clash" and i.type != "unplaced"
            ),
            "warnings": report.warnings,
            "score": report.score,
            "preferences_met": preferences_met(model, placed),
            "seconds": round(result["elapsed"], 1),
            "solutions": result["solutions"],
            "explanations": explanations,
            "moved": sum(
                1
                for p in placed
                if (c := job.current.get(p.session_id)) is not None
                and (c.day, c.start, c.hall_id) != (p.day, p.start, p.hall_id)
            ),
        }
        if job.groups_report is not None:
            summary["tutorial_groups"] = job.groups_report
        job.summary = summary
        run = s.get(SolverRun, job.id)
        if run:
            run.status = "stopped" if result["status"] == "stopped" else "done"
            run.finished_at = datetime.now(UTC)
            run.version_id = target.id
            run.stats = {
                **summary,
                "solver": result["stats"],
                "objective": result["objective"],
                "bound": result["bound"],
            }
        actor = s.get(User, job.actor_id)
        audit.record(
            s,
            actor,
            "generate",
            "version",
            target.id,
            msg("generated_audit", placed=len(placed), total=len(model.sessions), name=target.name),
        )


def _row(version_id: int, p: Placed, job: Job) -> Placement:
    before = job.current.get(p.session_id)
    same = before is not None and (before.day, before.start, before.hall_id) == (
        p.day,
        p.start,
        p.hall_id,
    )
    return Placement(
        version_id=version_id,
        session_id=p.session_id,
        day=p.day,
        start_period=p.start,
        hall_id=p.hall_id,
        is_locked=p.locked,
        source="clone" if same else "solver",
        updated_by=job.actor_id,
    )
