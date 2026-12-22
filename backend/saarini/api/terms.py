"""Terms (semesters) and each term's time grid.

Depends on: db.models (Term, TimeTemplate, Setting), domain.timegrid, domain.terms, api.crud,
api.deps, services.audit. A new term gets the time grid of the most recent term (or the
default 10-period grid). The half-year is the master choice: the parity follows from the start
month (July to December odd, January to June even), so the two can never disagree.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import bad_request
from saarini.api.schemas import ORM
from saarini.db.models import Setting, Term, TimeTemplate, User
from saarini.domain import terms as term_rules
from saarini.domain.timegrid import boundaries, build_periods, default_period_dicts, natural_pairs
from saarini.messages import msg
from saarini.services import audit

router = APIRouter(prefix="/terms", tags=["terms"])
Parity = Literal["odd", "even"]
Status = Literal["planning", "active", "archived"]


class TermOut(ORM):
    id: int
    rev: int
    name: str
    parity: str
    start_month: int
    start_year: int
    end_month: int
    end_year: int
    teaching_days: list[int]
    status: str
    cloned_from: int | None
    notes: str
    printed_title: str = ""


def _agreed_parity(parity: str | None, start_month: int) -> str:
    """The half-year is the master choice: the parity follows from the start month.

    Without a parity, derive it; with one, it must agree (400 with a plain message if not).
    """
    derived = term_rules.parity_for_start(start_month)
    if parity is not None and parity != derived:
        raise bad_request(msg("term_parity_mismatch"), {"parity": msg("term_parity_mismatch")})
    return derived


class TermCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parity: Parity | None = (
        None  # left out: worked out from start_month (July-Dec odd, Jan-Jun even)
    )
    start_month: int = Field(ge=1, le=12)
    start_year: int = Field(ge=2000, le=2200)
    end_month: int = Field(ge=1, le=12)
    end_year: int = Field(ge=2000, le=2200)
    teaching_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    notes: str = ""

    @field_validator("teaching_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        days = sorted(set(v))
        if not days or any(d < 0 or d > 5 for d in days):
            raise ValueError(msg("teaching_days_empty"))
        return days


class TermUpdate(BaseModel):
    rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parity: Parity | None = None
    start_month: int | None = Field(default=None, ge=1, le=12)
    start_year: int | None = Field(default=None, ge=2000, le=2200)
    end_month: int | None = Field(default=None, ge=1, le=12)
    end_year: int | None = Field(default=None, ge=2000, le=2200)
    teaching_days: list[int] | None = None
    status: Status | None = None
    notes: str | None = None

    @field_validator("teaching_days")
    @classmethod
    def _days(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return v
        return TermCreate._days(v)  # type: ignore[operator]


def _row_values(body: TermCreate) -> dict[str, Any]:
    """The new term's column values, with the parity worked out and checked."""
    values = body.model_dump()
    values["parity"] = _agreed_parity(body.parity, body.start_month)
    return values


class Suggestion(BaseModel):
    name: str
    parity: str
    start_month: int
    start_year: int
    end_month: int
    end_year: int


class PeriodIn(BaseModel):
    label: str = Field(default="", max_length=16)
    start: str = Field(pattern=r"^\d{1,2}:\d{2}$")
    end: str = Field(pattern=r"^\d{1,2}:\d{2}$")


class TimeTemplateOut(BaseModel):
    rev: int
    periods: list[dict[str, Any]]
    short_break_max: int
    allow_soft_boundary_doubles: bool
    boundaries: list[dict[str, Any]]
    pairs: list[list[int]]


class TimeTemplateIn(BaseModel):
    rev: int
    periods: list[PeriodIn] = Field(min_length=1, max_length=16)
    short_break_max: int = Field(default=10, ge=0, le=60)
    allow_soft_boundary_doubles: bool = True


def _out(term: Term, settings: Setting | None) -> TermOut:
    out = TermOut.model_validate(term)
    fmt = settings.title_format if settings else ""
    if fmt:
        out.printed_title = term_rules.printed_title(
            fmt, term.start_month, term.start_year, term.end_month, term.end_year
        )
    return out


def _template_out(t: TimeTemplate) -> TimeTemplateOut:
    periods = build_periods(t.periods)
    return TimeTemplateOut(
        rev=t.rev,
        periods=[
            {"index": p.index, "label": p.label, "start": p.start_hhmm, "end": p.end_hhmm}
            for p in periods
        ],
        short_break_max=t.short_break_max,
        allow_soft_boundary_doubles=t.allow_soft_boundary_doubles,
        boundaries=[
            {"after": b.after, "minutes": b.minutes, "kind": b.kind}
            for b in boundaries(periods, t.short_break_max)
        ],
        pairs=[list(p) for p in natural_pairs(periods, t.short_break_max)],
    )


@router.get("", response_model=list[TermOut])
def list_terms(_: User = Depends(require_viewer), session: Session = DB) -> list[TermOut]:
    settings = session.get(Setting, 1)
    rows = session.scalars(select(Term).order_by(Term.start_year.desc(), Term.start_month.desc()))
    return [_out(t, settings) for t in rows]


@router.get("/suggest", response_model=Suggestion)
def suggest(
    today: date | None = None, _: User = Depends(require_viewer), session: Session = DB
) -> Suggestion:
    """The semester that is current, or the next one if that term already exists."""
    taken = {(t.start_year, t.start_month) for t in session.scalars(select(Term))}
    s = term_rules.suggest_term(today or date.today())
    for _attempt in range(8):
        if (s.start_year, s.start_month) not in taken:
            break
        s = term_rules.following_term(s)
    return Suggestion(**s.__dict__)


@router.post("", response_model=TermOut, status_code=201)
def create_term(
    body: TermCreate, actor: User = Depends(require_editor), session: Session = DB
) -> TermOut:
    latest = session.scalar(select(Term).order_by(Term.id.desc()).limit(1))
    term = Term(**_row_values(body), updated_by=actor.id)
    session.add(term)
    session.flush()
    periods, short_max, allow = default_period_dicts(), 10, True
    if latest:
        prev = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == latest.id))
        if prev:
            periods, short_max, allow = (
                list(prev.periods),
                prev.short_break_max,
                prev.allow_soft_boundary_doubles,
            )
    session.add(
        TimeTemplate(
            term_id=term.id,
            periods=periods,
            short_break_max=short_max,
            allow_soft_boundary_doubles=allow,
        )
    )
    session.flush()
    audit.record(session, actor, "create", "term", term.id, term.name)
    return _out(term, session.get(Setting, 1))


@router.get("/{term_id}", response_model=TermOut)
def read_term(term_id: int, _: User = Depends(require_viewer), session: Session = DB) -> TermOut:
    return _out(get_or_404(session, Term, term_id, "term"), session.get(Setting, 1))


@router.patch("/{term_id}", response_model=TermOut)
def update_term(
    term_id: int, body: TermUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> TermOut:
    term = get_or_404(session, Term, term_id, "term")
    check_rev(term, body.rev)
    changes = body.model_dump(exclude_unset=True)
    if "start_month" in changes or "parity" in changes:
        start = changes.get("start_month") or term.start_month
        changes["parity"] = _agreed_parity(changes.get("parity"), start)
    diff = apply_changes(term, changes, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "term", term.id, term.name, diff)
    return _out(term, session.get(Setting, 1))


def _template(session: Session, term_id: int) -> TimeTemplate:
    get_or_404(session, Term, term_id, "term")
    t = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    if t is None:
        t = TimeTemplate(term_id=term_id, periods=default_period_dicts())
        session.add(t)
        session.flush()
    return t


@router.get("/{term_id}/time-template", response_model=TimeTemplateOut)
def read_time_template(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> TimeTemplateOut:
    return _template_out(_template(session, term_id))


@router.put("/{term_id}/time-template", response_model=TimeTemplateOut)
def update_time_template(
    term_id: int, body: TimeTemplateIn, actor: User = Depends(require_editor), session: Session = DB
) -> TimeTemplateOut:
    t = _template(session, term_id)
    check_rev(t, body.rev)
    raw = [
        {"index": i, "label": p.label.strip() or f"P{i}", "start": p.start, "end": p.end}
        for i, p in enumerate(body.periods, start=1)
    ]
    try:
        periods = build_periods(raw)
    except ValueError as exc:
        raise bad_request(msg("time_grid_invalid", detail=str(exc))) from exc
    stored = [
        {"index": p.index, "label": p.label, "start": p.start_hhmm, "end": p.end_hhmm}
        for p in periods
    ]
    diff = apply_changes(
        t,
        {
            "periods": stored,
            "short_break_max": body.short_break_max,
            "allow_soft_boundary_doubles": body.allow_soft_boundary_doubles,
        },
        actor.id,
    )
    session.flush()
    if diff:
        audit.record(session, actor, "update", "time_template", t.id, f"term {term_id}")
    return _template_out(t)
