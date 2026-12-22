"""Clone a term into a new one (spec 14): class structures, offerings, rules and preferences,
and optionally the source's published (or newest) timetable as a starting draft.

Depends on: db.models, services.{session_sync,term_compile}. Copied classes and offerings are
flagged "needs review" (strengths and teaching assignments change year to year); rules and
sync groups are flagged for re-confirmation. Audience expressions refer to class and group-set
ids, so they are rewritten for the copies. A copied timetable keeps placements whose session
(matched by batch order and session number) still exists in the new term.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Availability,
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    ElectiveOption,
    Group,
    GroupSet,
    Offering,
    Placement,
    Rule,
    Section,
    SolverSettings,
    Term,
    TimeTemplate,
    User,
    Version,
)
from saarini.db.models import Session as SessionRow
from saarini.services.session_sync import sync_term
from saarini.services.term_compile import unit_index


@dataclass
class CloneOptions:
    structures: bool = True
    offerings: bool = True
    rules: bool = True
    timetable: bool = False


@dataclass
class CloneResult:
    term_id: int
    cohorts: int = 0
    offerings: int = 0
    rules: int = 0
    placements: int = 0
    notes: list[str] = field(default_factory=list)


def _remap_term(
    term: dict[str, Any], cohort_map: dict[int, int], set_map: dict[int, int]
) -> dict[str, Any] | None:
    cid = term.get("cohort")
    if cid is None or int(cid) not in cohort_map:
        return None
    out = dict(term)
    out["cohort"] = cohort_map[int(cid)]
    if term.get("groups"):
        out["groups"] = {
            str(set_map[int(k)]): v for k, v in term["groups"].items() if int(k) in set_map
        }
    return out


def _remap_auto(ag: dict[str, Any] | None, cohort_map: dict[int, int]) -> dict[str, Any] | None:
    """Copy an automatic-group setting; teacher lists per class follow the copied classes."""
    if not ag:
        return None
    out = copy.deepcopy(ag)
    pool = ag.get("teacher_pool") or {}
    out["teacher_pool"] = {
        (str(cohort_map[int(k)]) if k.isdigit() and int(k) in cohort_map else k): list(v)
        for k, v in pool.items()
        if not k.isdigit() or int(k) in cohort_map
    }
    return out


def remap_audience(
    audience: dict[str, Any] | None, cohort_map: dict[int, int], set_map: dict[int, int]
) -> dict[str, Any] | None:
    if not audience:
        return audience
    terms = [_remap_term(t, cohort_map, set_map) for t in audience.get("any") or []]
    kept = [t for t in terms if t is not None]
    return {"any": kept} if kept else None


def clone_term(
    session: Session,
    source: Term,
    new: Term,
    options: CloneOptions,
    actor: User | None,
) -> CloneResult:
    res = CloneResult(new.id)
    actor_id = actor.id if actor else None
    cohort_map: dict[int, int] = {}
    set_map: dict[int, int] = {}
    section_map: dict[int, int] = {}

    # the time grid and teaching days are always the source's
    src_tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == source.id))
    new_tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == new.id))
    if src_tmpl and new_tmpl:
        new_tmpl.periods = list(src_tmpl.periods)
        new_tmpl.short_break_max = src_tmpl.short_break_max
        new_tmpl.allow_soft_boundary_doubles = src_tmpl.allow_soft_boundary_doubles
    new.teaching_days = list(source.teaching_days)

    if options.structures or options.offerings:
        res.cohorts = _clone_structures(
            session, source, new, cohort_map, set_map, section_map, actor_id
        )
    if options.offerings:
        res.offerings = _clone_offerings(session, source, new, cohort_map, set_map, actor_id, res)
    if options.rules:
        res.rules = _clone_rules(session, source, new, actor_id)
    session.flush()
    if options.offerings:
        sync_term(session, unit_index(session, new.id), new.id)
        session.flush()
    if options.timetable and options.offerings:
        res.placements = _clone_timetable(session, source, new, actor_id, res)
    return res


def _clone_structures(
    session: Session,
    source: Term,
    new: Term,
    cohort_map: dict[int, int],
    set_map: dict[int, int],
    section_map: dict[int, int],
    actor_id: int | None,
) -> int:
    for c in session.scalars(select(Cohort).where(Cohort.term_id == source.id).order_by(Cohort.id)):
        nc = Cohort(
            term_id=new.id,
            programme_id=c.programme_id,
            semester=c.semester,
            display_name=c.display_name,
            strength=c.strength,
            home_halls=list(c.home_halls or []),
            time_window=dict(c.time_window) if c.time_window else None,
            max_periods_day=c.max_periods_day,
            max_consecutive=c.max_consecutive,
            needs_review=True,
            notes=c.notes,
            is_demo=c.is_demo,
            tutorial_halls=list(c.tutorial_halls or []),
            tutorial_cabin_allowed=c.tutorial_cabin_allowed,
            track_rules=copy.deepcopy(c.track_rules) if c.track_rules else None,
            updated_by=actor_id,
        )
        session.add(nc)
        session.flush()
        cohort_map[c.id] = nc.id
        for s in session.scalars(select(Section).where(Section.cohort_id == c.id)):
            ns = Section(
                cohort_id=nc.id,
                name=s.name,
                strength=s.strength,
                outside_strength=s.outside_strength,
                sort_order=s.sort_order,
                is_hidden=s.is_hidden,
                updated_by=actor_id,
            )
            session.add(ns)
            session.flush()
            section_map[s.id] = ns.id
        for gs in session.scalars(select(GroupSet).where(GroupSet.cohort_id == c.id)):
            ngs = GroupSet(
                cohort_id=nc.id,
                name=gs.name,
                kind=gs.kind,
                scope=gs.scope,
                is_hidden=gs.is_hidden,
                applies_to=gs.applies_to,
                sort_order=gs.sort_order,
                updated_by=actor_id,
            )
            session.add(ngs)
            session.flush()
            set_map[gs.id] = ngs.id
            for g in session.scalars(select(Group).where(Group.group_set_id == gs.id)):
                session.add(
                    Group(
                        group_set_id=ngs.id,
                        section_id=section_map.get(g.section_id) if g.section_id else None,
                        name=g.name,
                        strength=g.strength,
                        outside_strength=g.outside_strength,
                        electives=list(g.electives or []),
                        track=g.track,
                        sort_order=g.sort_order,
                        updated_by=actor_id,
                    )
                )
        for eo in session.scalars(select(ElectiveOption).where(ElectiveOption.cohort_id == c.id)):
            session.add(
                ElectiveOption(
                    cohort_id=nc.id,
                    key=eo.key,
                    course_id=eo.course_id,
                    label=eo.label,
                    enrolled=eo.enrolled,
                    updated_by=actor_id,
                )
            )
        # this class's and its sections' term-specific availability
        for owner_type, old_id, new_id in [("cohort", c.id, nc.id)] + [
            ("section", o, n) for o, n in section_map.items() if _owns(session, o, c.id)
        ]:
            row = session.scalar(
                select(Availability).where(
                    Availability.owner_type == owner_type,
                    Availability.owner_id == old_id,
                    Availability.term_id == source.id,
                )
            )
            if row:
                session.add(
                    Availability(
                        owner_type=owner_type,
                        owner_id=new_id,
                        term_id=new.id,
                        grid=dict(row.grid),
                        updated_by=actor_id,
                    )
                )
    _relink(session, new, cohort_map, set_map)
    for c in session.scalars(select(Cohort).where(Cohort.term_id == source.id)):
        if c.lectures_with in cohort_map:
            nc = session.get(Cohort, cohort_map[c.id])
            if nc is not None:
                nc.lectures_with = cohort_map[c.lectures_with]  # type: ignore[index]
    return len(cohort_map)


def _relink(
    session: Session, new: Term, cohort_map: dict[int, int], set_map: dict[int, int]
) -> None:
    """Hidden splits name their class and group sets by id: point the copies at the copies.
    (Until now a cloned split silently lost its students.)"""
    for gs in session.scalars(
        select(GroupSet)
        .join(Cohort, GroupSet.cohort_id == Cohort.id)
        .where(Cohort.term_id == new.id, GroupSet.kind == "local_split")
    ):
        gs.applies_to = remap_audience(gs.applies_to, cohort_map, set_map)
    session.flush()


def _owns(session: Session, section_id: int, cohort_id: int) -> bool:
    s = session.get(Section, section_id)
    return bool(s and s.cohort_id == cohort_id)


def _clone_offerings(
    session: Session,
    source: Term,
    new: Term,
    cohort_map: dict[int, int],
    set_map: dict[int, int],
    actor_id: int | None,
    res: CloneResult,
) -> int:
    n = 0
    for off in session.scalars(
        select(Offering).where(Offering.term_id == source.id).order_by(Offering.id)
    ):
        audience = remap_audience(off.audience, cohort_map, set_map)
        if audience is None:
            res.notes.append(f"Skipped a course whose class wasn't copied (offering {off.id}).")
            continue
        no = Offering(
            term_id=new.id,
            course_id=off.course_id,
            audience=audience,
            label_override=off.label_override,
            colour_override=off.colour_override,
            needs_review=True,
            notes=off.notes,
            is_demo=off.is_demo,
            updated_by=actor_id,
        )
        session.add(no)
        session.flush()
        n += 1
        for comp in session.scalars(select(Component).where(Component.offering_id == off.id)):
            nc = Component(
                offering_id=no.id,
                kind=comp.kind,
                label=comp.label,
                chain_batches=comp.chain_batches,
                needs_hall=comp.needs_hall,
                required_features=list(comp.required_features or []),
                preferred_halls=list(comp.preferred_halls or []),
                sort_order=comp.sort_order,
                auto_group=_remap_auto(comp.auto_group, cohort_map),
                updated_by=actor_id,
            )
            session.add(nc)
            session.flush()
            for b in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
                nb = Batch(
                    component_id=nc.id,
                    name=b.name,
                    audience=remap_audience(b.audience, cohort_map, set_map)
                    if b.audience
                    else None,
                    headcount_override=b.headcount_override,
                    periods_per_week=b.periods_per_week,
                    block_pattern=b.block_pattern,
                    teaching_mode=b.teaching_mode,
                    preferred_halls=list(b.preferred_halls or []),
                    hall_lock=b.hall_lock,
                    required_features=list(b.required_features or []),
                    pins=[],  # fixed times are a year's decision; they are not carried over
                    sort_order=b.sort_order,
                    is_auto=b.is_auto,
                    chain_group=b.chain_group,
                    updated_by=actor_id,
                )
                session.add(nb)
                session.flush()
                for bt in session.scalars(
                    select(BatchTeacher).where(BatchTeacher.batch_id == b.id)
                ):
                    session.add(
                        BatchTeacher(batch_id=nb.id, teacher_id=bt.teacher_id, position=bt.position)
                    )
    return n


def _clone_rules(session: Session, source: Term, new: Term, actor_id: int | None) -> int:
    n = 0
    cohort_ids = {
        c.display_name: c.id
        for c in session.scalars(select(Cohort).where(Cohort.term_id == new.id))
    }
    old_names = {
        c.id: c.display_name
        for c in session.scalars(select(Cohort).where(Cohort.term_id == source.id))
    }
    for r in session.scalars(select(Rule).where(Rule.term_id == source.id).order_by(Rule.id)):
        scope = dict(r.scope or {})
        if scope.get("kind") == "class":
            ids = [
                cohort_ids[old_names[i]]
                for i in scope.get("ids", [])
                if old_names.get(i) in cohort_ids
            ]
            if not ids:
                continue
            scope["ids"] = ids
        elif scope.get("kind") == "section":
            continue  # sections are re-created with new ids; ask the admin to re-add these
        session.add(
            Rule(
                term_id=new.id,
                type=r.type,
                scope=scope,
                params=dict(r.params or {}),
                strength=r.strength,
                is_enabled=r.is_enabled,
                note=r.note,
                needs_review=True,
                sort_order=r.sort_order,
                updated_by=actor_id,
            )
        )
        n += 1
    ss = session.scalar(select(SolverSettings).where(SolverSettings.term_id == source.id))
    if ss:
        session.add(
            SolverSettings(
                term_id=new.id,
                weights=dict(ss.weights or {}),
                allow_unplaced=ss.allow_unplaced,
                capacity_tolerance=ss.capacity_tolerance,
                seed=ss.seed,
                tutorial_max=ss.tutorial_max,
                cabin_max=ss.cabin_max,
                cabin_usual=ss.cabin_usual,
                min_elective_size=ss.min_elective_size,
                tutorial_priority=ss.tutorial_priority,
                rank_teachers=ss.rank_teachers,
                activity_from=ss.activity_from,
                max_student_gap=ss.max_student_gap,
                max_teacher_gap=ss.max_teacher_gap,
                teacher_break_after=ss.teacher_break_after,
                teacher_run_max=ss.teacher_run_max,
                teacher_day_soft=ss.teacher_day_soft,
                updated_by=actor_id,
            )
        )
    for tid in ("teacher", "hall", "department"):
        for row in session.scalars(
            select(Availability).where(
                Availability.owner_type == tid, Availability.term_id == source.id
            )
        ):
            session.add(
                Availability(
                    owner_type=tid,
                    owner_id=row.owner_id,
                    term_id=new.id,
                    grid=dict(row.grid),
                    updated_by=actor_id,
                )
            )
    return n


def _clone_timetable(
    session: Session, source: Term, new: Term, actor_id: int | None, res: CloneResult
) -> int:
    """Copy the source's published (else newest) timetable as starting hints in a new draft."""
    versions = list(
        session.scalars(select(Version).where(Version.term_id == source.id).order_by(Version.id))
    )
    if not versions:
        res.notes.append("The source term had no timetable to copy.")
        return 0
    src = next((v for v in reversed(versions) if v.status == "published"), versions[-1])

    def key_map(term_id: int) -> dict[tuple[int, int, int], int]:
        """(offering order, batch order, session index) -> session id, in a stable order."""
        out: dict[tuple[int, int, int], int] = {}
        rows = session.execute(
            select(SessionRow.id, Batch.id, SessionRow.index, Offering.id, Component.id)
            .join(Batch, SessionRow.batch_id == Batch.id)
            .join(Component, Batch.component_id == Component.id)
            .join(Offering, Component.offering_id == Offering.id)
            .where(SessionRow.term_id == term_id)
            .order_by(Offering.id, Component.sort_order, Component.id, Batch.sort_order, Batch.id)
        ).all()
        offs: dict[int, int] = {}
        bats: dict[int, int] = {}
        for sid, bid, idx, oid, _cid in rows:
            o = offs.setdefault(oid, len(offs))
            b = bats.setdefault(bid, len(bats))
            out[(o, b, idx)] = sid
        return out

    old = key_map(source.id)
    newm = key_map(new.id)
    by_old_id = {sid: k for k, sid in old.items()}
    draft = Version(
        term_id=new.id,
        name=f"Copied from {source.name}",
        status="draft",
        based_on=None,
        created_by=actor_id,
        notes=f"Starting hints from {src.name} of {source.name}.",
    )
    session.add(draft)
    session.flush()
    n = 0
    for p in session.scalars(select(Placement).where(Placement.version_id == src.id)):
        k = by_old_id.get(p.session_id)
        target = newm.get(k) if k else None
        if target is None:
            continue
        session.add(
            Placement(
                version_id=draft.id,
                session_id=target,
                day=p.day,
                start_period=p.start_period,
                hall_id=p.hall_id,
                is_locked=False,
                source="clone",
                updated_by=actor_id,
            )
        )
        n += 1
    return n
