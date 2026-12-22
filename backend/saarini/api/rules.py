"""Rules (spec 9.2), sync groups and solver settings for a term.

Depends on: db.models (Rule, SyncGroup, SolverSettings, ...), domain.{rules,model},
api.{crud,deps,errors}, services.audit. Every rule is checked against its type's allowed
scopes and parameters, and returned with a plain sentence.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev, get_or_404
from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import bad_request
from saarini.api.schemas import Ok
from saarini.db.models import (
    Batch,
    Building,
    Cohort,
    Course,
    Hall,
    Programme,
    Rule,
    Section,
    SolverSettings,
    SyncGroup,
    Term,
    TimeTemplate,
    User,
)
from saarini.db.models.rules import DEFAULT_CAPACITY_TOLERANCE
from saarini.domain import rules as rule_domain
from saarini.domain.model import DEFAULT_WEIGHTS
from saarini.domain.timegrid import build_periods, default_period_dicts
from saarini.messages import msg
from saarini.services import audit

router = APIRouter(tags=["rules"])
Strength = Literal["must", "low", "medium", "high", "very_high"]
ScopeKind = Literal["everyone", "department", "programme", "class", "section", "course", "batch"]


class Scope(BaseModel):
    kind: ScopeKind = "everyone"
    ids: list[int] = Field(default_factory=list)


class RuleIn(BaseModel):
    type: str
    scope: Scope = Field(default_factory=Scope)
    params: dict[str, Any] = Field(default_factory=dict)
    strength: Strength | None = None  # None: the rule type's default (spec 9.2)
    is_enabled: bool = True
    note: str = Field(default="", max_length=240)


class RuleUpdate(RuleIn):
    rev: int


class RuleOut(BaseModel):
    id: int
    rev: int
    type: str
    scope: dict[str, Any]
    params: dict[str, Any]
    strength: str
    is_enabled: bool
    note: str
    sentence: str


class RuleTypeOut(BaseModel):
    key: str
    scopes: list[str]
    params: list[str]
    default_strength: str


class SyncIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    batch_ids: list[int] = Field(min_length=2)
    strength: Strength = "must"
    note: str = Field(default="", max_length=240)


class SyncUpdate(SyncIn):
    rev: int


class SyncOut(BaseModel):
    id: int
    rev: int
    name: str
    batch_ids: list[int]
    strength: str
    note: str


class SolverSettingsOut(BaseModel):
    rev: int
    weights: dict[str, int]
    defaults: dict[str, int]
    allow_unplaced: bool
    capacity_tolerance: float
    seed: int
    tutorial_max: int = 30
    cabin_max: int = 15
    cabin_usual: int = 12
    min_elective_size: int = 20
    tutorial_priority: int = 3
    rank_teachers: bool = True
    activity_from: int = 0  # period the halls kept for activities are free from; 0 = off
    max_student_gap: int = 2  # longest wait between two classes of a day; 0 = no limit
    max_teacher_gap: int = 0  # the same for a teacher; 0 = no limit
    teacher_break_after: int = 0  # a teacher's run of periods above this costs; 0 = off
    teacher_run_max: int = 0  # no run of periods in a row above this (hard); 0 = off
    teacher_day_soft: int = 0  # soft cap of teaching periods a day; 0 = off


class SolverSettingsIn(BaseModel):
    rev: int
    weights: dict[str, int] = Field(default_factory=dict)
    allow_unplaced: bool = True
    capacity_tolerance: float | None = Field(default=None, ge=0, le=0.5)  # None = unchanged
    seed: int = Field(default=1, ge=0, le=1_000_000)
    # None means "leave unchanged": the Rules page sends the whole object, and defaults here
    # would silently reset values set elsewhere.
    tutorial_max: int | None = Field(default=None, ge=1, le=500)
    cabin_max: int | None = Field(default=None, ge=0, le=100)
    cabin_usual: int | None = Field(default=None, ge=0, le=100)
    min_elective_size: int | None = Field(default=None, ge=0, le=500)
    tutorial_priority: int | None = Field(default=None, ge=1, le=5)
    rank_teachers: bool | None = None
    activity_from: int | None = Field(default=None, ge=0, le=20)  # 0 = off
    max_student_gap: int | None = Field(default=None, ge=0, le=10)  # 0 = no limit
    max_teacher_gap: int | None = Field(default=None, ge=0, le=10)  # 0 = no limit
    teacher_break_after: int | None = Field(default=None, ge=0, le=16)  # 0 = off
    teacher_run_max: int | None = Field(default=None, ge=0, le=16)  # 0 = off
    teacher_day_soft: int | None = Field(default=None, ge=0, le=16)  # 0 = off


def _names(session: Session, term_id: int) -> dict[str, dict[int, str]]:
    return {
        "programme": {p.id: p.code or p.name for p in session.scalars(select(Programme))},
        "class": {
            c.id: c.display_name
            for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
        },
        "section": {
            s.id: f"{c.display_name} Section {s.name}"
            for s, c in session.execute(
                select(Section, Cohort)
                .join(Cohort, Section.cohort_id == Cohort.id)
                .where(Cohort.term_id == term_id)
            )
        },
        "course": {c.id: c.code or c.name for c in session.scalars(select(Course))},
        "building": {b.id: b.name for b in session.scalars(select(Building))},
        "hall": {h.id: h.name for h in session.scalars(select(Hall))},
        "batch": {b.id: b.name for b in session.scalars(select(Batch))},
    }


def _labels(session: Session, term_id: int) -> dict[int, str]:
    t = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    return {p.index: p.label for p in build_periods(t.periods if t else default_period_dicts())}


def _out(rule: Rule, names: dict[str, dict[int, str]], labels: dict[int, str]) -> RuleOut:
    return RuleOut(
        id=rule.id,
        rev=rule.rev,
        type=rule.type,
        scope=rule.scope,
        params=rule.params,
        strength=rule.strength,
        is_enabled=rule.is_enabled,
        note=rule.note,
        sentence=rule_domain.describe(
            {
                "type": rule.type,
                "scope": rule.scope,
                "params": rule.params,
                "strength": rule.strength,
            },
            names,
            labels,
        ),
    )


def _check(body: RuleIn, labels: dict[int, str]) -> dict[str, Any]:
    t = rule_domain.RULE_TYPES.get(body.type)
    if t is None:
        raise bad_request(msg("rule_type"), {"type": msg("rule_type")})
    if body.scope.kind not in t.scopes:
        raise bad_request(msg("rule_scope"), {"scope": msg("rule_scope")})
    if body.scope.kind != "everyone" and not body.scope.ids:
        raise bad_request(msg("rule_scope_empty"), {"scope": msg("rule_scope_empty")})
    p = {k: v for k, v in body.params.items() if k in t.params}
    periods = set(labels)
    if body.type == "time_window":
        e, last = p.get("earliest"), p.get("latest")
        if e is None and last is None:
            raise bad_request(msg("rule_window"), {"params": msg("rule_window")})
        if (e is not None and e not in periods) or (last is not None and last not in periods):
            raise bad_request(msg("rule_window"), {"params": msg("rule_window")})
        if e is not None and last is not None and e > last:
            raise bad_request(msg("rule_window"), {"params": msg("rule_window")})
    if body.type in ("free_period", "avoid_periods"):
        ps = p.get("periods") or []
        if not ps or any(x not in periods for x in ps):
            raise bad_request(msg("rule_periods"), {"params": msg("rule_periods")})
    if body.type in ("max_periods_day", "max_consecutive"):
        n = p.get("n")
        if not isinstance(n, int) or not 1 <= n <= len(periods):
            raise bad_request(msg("rule_number"), {"params": msg("rule_number")})
    if body.type == "home_building" and not p.get("building_id"):
        raise bad_request(msg("rule_building"), {"params": msg("rule_building")})
    if body.type == "preferred_halls" and not p.get("hall_ids"):
        raise bad_request(msg("rule_halls"), {"params": msg("rule_halls")})
    if body.type in rule_domain.SOFT_ONLY and body.strength == "must":
        raise bad_request(msg("rule_soft_only"), {"strength": msg("rule_soft_only")})
    if body.type == "balance_days":
        n = p.get("min", 4)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 8:
            raise bad_request(msg("rule_balance"), {"params": msg("rule_balance")})
        p["min"] = n
    if "days" in p and p["days"] is not None:
        p["days"] = sorted({int(d) for d in p["days"] if 0 <= int(d) <= 5})
    if body.strength is None:
        body.strength = t.default_strength  # type: ignore[assignment]
    return p


@router.get("/rule-types", response_model=list[RuleTypeOut])
def rule_types(_: User = Depends(require_viewer)) -> list[RuleTypeOut]:
    return [
        RuleTypeOut(
            key=t.key,
            scopes=list(t.scopes),
            params=list(t.params),
            default_strength=t.default_strength,
        )
        for t in rule_domain.RULE_TYPES.values()
    ]


@router.get("/terms/{term_id}/rules", response_model=list[RuleOut])
def list_rules(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[RuleOut]:
    get_or_404(session, Term, term_id, "term")
    names, labels = _names(session, term_id), _labels(session, term_id)
    rows = session.scalars(
        select(Rule).where(Rule.term_id == term_id).order_by(Rule.sort_order, Rule.id)
    )
    return [_out(r, names, labels) for r in rows]


@router.post("/terms/{term_id}/rules", response_model=RuleOut, status_code=201)
def create_rule(
    term_id: int, body: RuleIn, actor: User = Depends(require_editor), session: Session = DB
) -> RuleOut:
    get_or_404(session, Term, term_id, "term")
    labels = _labels(session, term_id)
    params = _check(body, labels)
    rule = Rule(
        term_id=term_id,
        type=body.type,
        scope=body.scope.model_dump(),
        params=params,
        strength=body.strength,
        is_enabled=body.is_enabled,
        note=body.note,
        updated_by=actor.id,
    )
    session.add(rule)
    session.flush()
    out = _out(rule, _names(session, term_id), labels)
    audit.record(session, actor, "create", "rule", rule.id, out.sentence)
    return out


@router.patch("/rules/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: int, body: RuleUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> RuleOut:
    rule = get_or_404(session, Rule, rule_id, "rule")
    check_rev(rule, body.rev)
    labels = _labels(session, rule.term_id)
    params = _check(body, labels)
    diff = apply_changes(
        rule,
        {
            "type": body.type,
            "scope": body.scope.model_dump(),
            "params": params,
            "strength": body.strength,
            "is_enabled": body.is_enabled,
            "note": body.note,
            "needs_review": False,  # saving a rule re-confirms it
        },
        actor.id,
    )
    session.flush()
    out = _out(rule, _names(session, rule.term_id), labels)
    if diff:
        audit.record(session, actor, "update", "rule", rule.id, out.sentence, diff)
    return out


@router.delete("/rules/{rule_id}", response_model=Ok)
def delete_rule(rule_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    rule = get_or_404(session, Rule, rule_id, "rule")
    audit.record(session, actor, "delete", "rule", rule.id, rule.type)
    session.delete(rule)
    return Ok()


# ------------------------------------------------------------------ sync groups
@router.get("/terms/{term_id}/sync-groups", response_model=list[SyncOut])
def list_sync(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> list[SyncGroup]:
    get_or_404(session, Term, term_id, "term")
    return list(
        session.scalars(
            select(SyncGroup).where(SyncGroup.term_id == term_id).order_by(SyncGroup.id)
        )
    )


def _check_batches(session: Session, term_id: int, ids: list[int]) -> list[int]:
    from saarini.db.models import Component, Offering

    ids = sorted(set(ids))
    found = set(
        session.scalars(
            select(Batch.id)
            .join(Component, Batch.component_id == Component.id)
            .join(Offering, Component.offering_id == Offering.id)
            .where(Batch.id.in_(ids), Offering.term_id == term_id)
        )
    )
    if len(found) != len(ids) or len(ids) < 2:
        raise bad_request(msg("sync_batches"), {"batch_ids": msg("sync_batches")})
    return ids


@router.post("/terms/{term_id}/sync-groups", response_model=SyncOut, status_code=201)
def create_sync(
    term_id: int, body: SyncIn, actor: User = Depends(require_editor), session: Session = DB
) -> SyncGroup:
    get_or_404(session, Term, term_id, "term")
    g = SyncGroup(
        term_id=term_id,
        name=body.name.strip(),
        batch_ids=_check_batches(session, term_id, body.batch_ids),
        strength=body.strength,
        note=body.note,
        updated_by=actor.id,
    )
    session.add(g)
    session.flush()
    audit.record(session, actor, "create", "sync_group", g.id, g.name)
    return g


@router.patch("/sync-groups/{group_id}", response_model=SyncOut)
def update_sync(
    group_id: int, body: SyncUpdate, actor: User = Depends(require_editor), session: Session = DB
) -> SyncGroup:
    g = get_or_404(session, SyncGroup, group_id, "sync group")
    check_rev(g, body.rev)
    diff = apply_changes(
        g,
        {
            "name": body.name.strip(),
            "batch_ids": _check_batches(session, g.term_id, body.batch_ids),
            "strength": body.strength,
            "note": body.note,
            "needs_review": False,
        },
        actor.id,
    )
    session.flush()
    if diff:
        audit.record(session, actor, "update", "sync_group", g.id, g.name, diff)
    return g


@router.delete("/sync-groups/{group_id}", response_model=Ok)
def delete_sync(group_id: int, actor: User = Depends(require_editor), session: Session = DB) -> Ok:
    g = get_or_404(session, SyncGroup, group_id, "sync group")
    audit.record(session, actor, "delete", "sync_group", g.id, g.name)
    session.delete(g)
    return Ok()


# ------------------------------------------------------------------ solver settings
def get_settings(session: Session, term_id: int) -> SolverSettings:
    s = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
    if s is None:
        s = SolverSettings(
            term_id=term_id,
            weights={},
            allow_unplaced=True,
            capacity_tolerance=DEFAULT_CAPACITY_TOLERANCE,
            seed=1,
        )
        session.add(s)
        session.flush()
    return s


def _settings_out(s: SolverSettings) -> SolverSettingsOut:
    return SolverSettingsOut(
        rev=s.rev,
        weights={
            **DEFAULT_WEIGHTS,
            **{k: int(v) for k, v in (s.weights or {}).items() if k in DEFAULT_WEIGHTS},
        },
        defaults=dict(DEFAULT_WEIGHTS),
        allow_unplaced=s.allow_unplaced,
        capacity_tolerance=s.capacity_tolerance,
        seed=s.seed,
        tutorial_max=s.tutorial_max,
        cabin_max=s.cabin_max,
        cabin_usual=s.cabin_usual,
        min_elective_size=s.min_elective_size,
        tutorial_priority=s.tutorial_priority,
        rank_teachers=s.rank_teachers,
        activity_from=s.activity_from or 0,
        max_student_gap=s.max_student_gap,
        max_teacher_gap=s.max_teacher_gap,
        teacher_break_after=s.teacher_break_after,
        teacher_run_max=s.teacher_run_max,
        teacher_day_soft=s.teacher_day_soft,
    )


@router.get("/terms/{term_id}/solver-settings", response_model=SolverSettingsOut)
def read_settings(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> SolverSettingsOut:
    get_or_404(session, Term, term_id, "term")
    return _settings_out(get_settings(session, term_id))


@router.put("/terms/{term_id}/solver-settings", response_model=SolverSettingsOut)
def write_settings(
    term_id: int,
    body: SolverSettingsIn,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> SolverSettingsOut:
    get_or_404(session, Term, term_id, "term")
    s = get_settings(session, term_id)
    check_rev(s, body.rev)
    weights = {
        k: max(0, min(1000, int(v))) for k, v in body.weights.items() if k in DEFAULT_WEIGHTS
    }
    changes: dict[str, Any] = {
        "weights": weights,
        "allow_unplaced": body.allow_unplaced,
        "seed": body.seed,
    }
    if body.capacity_tolerance is not None:
        changes["capacity_tolerance"] = body.capacity_tolerance
    if body.teacher_run_max == 1:  # a cap of 1 would leave every double class unplaced
        raise bad_request(
            msg("teacher_run_max_low"), {"teacher_run_max": msg("teacher_run_max_low")}
        )
    for name in (
        "tutorial_max",
        "cabin_max",
        "cabin_usual",
        "min_elective_size",
        "tutorial_priority",
        "rank_teachers",
        "max_student_gap",
        "max_teacher_gap",
        "teacher_break_after",
        "teacher_run_max",
        "teacher_day_soft",
    ):
        value = getattr(body, name)
        if value is not None:
            changes[name] = value
    if body.activity_from is not None:
        changes["activity_from"] = body.activity_from or None
    diff = apply_changes(s, changes, actor.id)
    session.flush()
    if diff:
        audit.record(session, actor, "update", "solver_settings", s.id, "Generation settings", diff)
    return _settings_out(s)
