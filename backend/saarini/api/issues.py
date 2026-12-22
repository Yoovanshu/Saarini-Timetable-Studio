"""Clashes and warnings for a timetable version, placement options for one session,
suggested slots, and accepting (acknowledging) a warning.

Depends on: services.issues (validator and options), db.models (Version, AcknowledgedIssue),
api.{crud,deps,errors}, services.audit. The server is the single source of truth: the UI asks
here instead of re-implementing any rule (spec 10.6).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, not_found
from saarini.api.schemas import Ok
from saarini.db.models import AcknowledgedIssue, User, Version
from saarini.domain.options import RANK
from saarini.messages import msg
from saarini.services import audit
from saarini.services.issues import acknowledged, version_options, version_report

router = APIRouter(tags=["issues"])


class IssueOut(BaseModel):
    key: str
    severity: str
    type: str
    message: str
    session_ids: list[int]
    teacher_ids: list[int]
    hall_ids: list[int]
    cohort_ids: list[int]
    cells: list[list[int]]
    fixes: list[str]
    cost: int
    acknowledged: bool = False
    note: str = ""


class Summary(BaseModel):
    sessions: int
    placed: int
    unplaced: int
    clashes: int
    warnings: int
    infos: int
    acknowledged: int
    score: int


class IssuesOut(BaseModel):
    summary: Summary
    issues: list[IssueOut]


class ReasonOut(BaseModel):
    severity: str
    kind: str
    message: str
    session_ids: list[int]


class HallOptionOut(BaseModel):
    hall_id: int
    status: str
    reasons: list[ReasonOut]


class SlotOut(BaseModel):
    day: int
    start: int
    status: str
    time_status: str
    reasons: list[ReasonOut]
    halls: list[HallOptionOut]
    best_hall: int | None


class SwapOut(BaseModel):
    session_id: int
    day: int
    start: int
    hall_id: int | None


class OptionsOut(BaseModel):
    session_id: int
    slots: list[SlotOut]
    swaps: list[SwapOut]


class SuggestionOut(BaseModel):
    day: int
    start: int
    hall_id: int | None
    status: str
    reasons: list[ReasonOut]


class AckIn(BaseModel):
    note: str = Field(default="", max_length=240)


def _reason(r: object) -> ReasonOut:
    return ReasonOut(
        severity=r.severity,  # type: ignore[attr-defined]
        kind=r.kind,  # type: ignore[attr-defined]
        message=r.message,  # type: ignore[attr-defined]
        session_ids=list(r.session_ids),  # type: ignore[attr-defined]
    )


@router.get("/versions/{version_id}/issues", response_model=IssuesOut)
def issues(version_id: int, _: User = Depends(require_viewer), session: Session = DB) -> IssuesOut:
    v = get_or_404(session, Version, version_id, "timetable")
    model, report = version_report(session, v)
    acks = acknowledged(session, v.id)
    out: list[IssueOut] = []
    accepted = 0
    warnings = infos = 0
    for i in report.issues:
        ack = acks.get(i.key) if i.severity != "clash" else None
        if ack:
            accepted += 1
        elif i.severity == "warning":
            warnings += 1
        elif i.severity == "info":
            infos += 1
        out.append(
            IssueOut(
                key=i.key,
                severity=i.severity,
                type=i.type,
                message=i.message,
                session_ids=list(i.session_ids),
                teacher_ids=list(i.teacher_ids),
                hall_ids=list(i.hall_ids),
                cohort_ids=list(i.cohort_ids),
                cells=[list(c) for c in i.cells],
                fixes=list(i.fixes),
                cost=i.cost,
                acknowledged=ack is not None,
                note=ack.note if ack else "",
            )
        )
    return IssuesOut(
        summary=Summary(
            sessions=len(model.sessions),
            placed=report.placed,
            unplaced=report.unplaced,
            clashes=report.clashes,
            warnings=warnings,
            infos=infos,
            acknowledged=accepted,
            score=report.score,
        ),
        issues=out,
    )


@router.get("/versions/{version_id}/placement-options", response_model=OptionsOut)
def options(
    version_id: int,
    session_id: int = Query(alias="session"),
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> OptionsOut:
    v = get_or_404(session, Version, version_id, "timetable")
    try:
        o = version_options(session, v, session_id)
    except KeyError as exc:
        raise not_found("session") from exc
    return OptionsOut(
        session_id=o.session_id,
        slots=[
            SlotOut(
                day=s.day,
                start=s.start,
                status=s.status,
                time_status=s.time_status,
                reasons=[_reason(r) for r in s.reasons],
                halls=[
                    HallOptionOut(
                        hall_id=h.hall_id, status=h.status, reasons=[_reason(r) for r in h.reasons]
                    )
                    for h in s.halls
                ],
                best_hall=s.best_hall,
            )
            for s in o.slots
        ],
        swaps=[SwapOut(**w.__dict__) for w in o.swaps],
    )


@router.get("/versions/{version_id}/suggestions", response_model=list[SuggestionOut])
def suggestions(
    version_id: int,
    session_id: int = Query(alias="session"),
    limit: int = Query(default=6, ge=1, le=50),
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> list[SuggestionOut]:
    """The best free slots for a session: no clashes first, fewest warnings, earliest."""
    v = get_or_404(session, Version, version_id, "timetable")
    try:
        o = version_options(session, v, session_id)
    except KeyError as exc:
        raise not_found("session") from exc
    good = [s for s in o.slots if s.status != "clash"]
    out: list[SuggestionOut] = []
    for s in good:
        hall = next((h for h in s.halls if h.hall_id == s.best_hall), None)
        reasons = s.reasons + (hall.reasons if hall else [])
        out.append(
            SuggestionOut(
                day=s.day,
                start=s.start,
                hall_id=s.best_hall,
                status=s.status,
                reasons=[_reason(r) for r in reasons],
            )
        )
    out.sort(key=lambda x: (RANK[x.status], len(x.reasons), x.day, x.start))
    return out[:limit]


@router.post("/versions/{version_id}/issues/{key}/acknowledge", response_model=Ok)
def acknowledge(
    version_id: int,
    key: str,
    body: AckIn,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> Ok:
    v = get_or_404(session, Version, version_id, "timetable")
    _, report = version_report(session, v)
    issue = next((i for i in report.issues if i.key == key), None)
    if issue is None:
        raise AppError(404, "not_found", msg("ack_unknown"))
    if issue.severity == "clash":
        raise AppError(400, "invalid", msg("ack_clash"))
    existing = acknowledged(session, v.id).get(key)
    if existing:
        existing.note = body.note
    else:
        session.add(
            AcknowledgedIssue(version_id=v.id, issue_key=key, note=body.note, user_id=actor.id)
        )
    audit.record(session, actor, "acknowledge", "version", v.id, issue.message)
    return Ok()


@router.delete("/versions/{version_id}/issues/{key}/acknowledge", response_model=Ok)
def unacknowledge(
    version_id: int, key: str, actor: User = Depends(require_editor), session: Session = DB
) -> Ok:
    v = get_or_404(session, Version, version_id, "timetable")
    session.execute(
        delete(AcknowledgedIssue).where(
            AcknowledgedIssue.version_id == v.id, AcknowledgedIssue.issue_key == key
        )
    )
    audit.record(session, actor, "unacknowledge", "version", v.id, key)
    return Ok()
