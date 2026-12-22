"""Build the pure TimetableModel for a term from the database.

Depends on: db.models, domain.{model,students,timegrid,availability}, services.
{term_compile,availability}. Unavailable cells come from availability grids: the department,
each class and section (applied to their student units), teachers and halls. Rules, sync
groups and generation settings are compiled in too (domain.rule_compile).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    Course,
    Hall,
    Offering,
    Programme,
    Rule,
    SolverSettings,
    SyncGroup,
    Teacher,
    Term,
    TimeTemplate,
)
from saarini.db.models import Session as SessionRow
from saarini.db.models.rules import (
    DEFAULT_CAPACITY_TOLERANCE,
    DEFAULT_TEACHER_BREAK_AFTER,
    DEFAULT_TEACHER_DAY_SOFT,
    DEFAULT_TEACHER_GAP,
    DEFAULT_TEACHER_RUN_MAX,
)
from saarini.domain.model import (
    COURSE_SHARE,
    DEFAULT_WEIGHTS,
    TUTORIAL_SHARE,
    UNPLACED_PER_PERIOD,
    Cell,
    CohortInfo,
    HallInfo,
    Pin,
    SessionInfo,
    SyncInfo,
    TeacherInfo,
    TimetableModel,
)
from saarini.domain.rule_compile import UnitRef, compile_rules
from saarini.domain.rules import describe
from saarini.domain.rules import weight as rule_weight
from saarini.domain.students import UnitIndex, evaluate, evaluate_clash
from saarini.domain.timegrid import boundaries, build_periods, default_period_dicts
from saarini.services.availability import all_grids, effective_grid
from saarini.services.term_compile import unit_index

KIND_TAG = {"lecture": "L", "tutorial": "T", "practical": "P", "other": "O"}


def _cells(grid: dict, state: str) -> frozenset[Cell]:
    return frozenset(
        (int(d), int(p)) for d, row in grid.items() for p, s in row.items() if s == state
    )


def load_model(session: Session, term_id: int, index: UnitIndex | None = None) -> TimetableModel:
    term = session.get(Term, term_id)
    if term is None:
        raise LookupError("term")
    index = index or unit_index(session, term_id)
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term_id))
    periods = build_periods(tmpl.periods if tmpl else default_period_dicts())
    short_max = tmpl.short_break_max if tmpl else 10
    bounds = {b.after: b.kind for b in boundaries(periods, short_max)}
    settings = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
    day_tuple = tuple(term.teaching_days)
    period_tuple = tuple(p.index for p in periods)
    every_cell = frozenset((d, p) for d in day_tuple for p in period_tuple)
    # Halls kept free for student activities from this period on (off unless the Rules say so)
    late = (
        frozenset(c for c in every_cell if c[1] >= settings.activity_from)
        if settings and settings.activity_from
        else frozenset()
    )

    cohort_rows = list(session.scalars(select(Cohort).where(Cohort.term_id == term_id)))
    # Halls listed as tutorial halls of a class that attends lectures with another (the 1-year
    # class) are for automatic tutorials only: no lecture and no MBA class goes there.
    secondary = {c.id for c in cohort_rows if c.lectures_with is not None}
    reserved_halls = {h for c in cohort_rows if c.id in secondary for h in (c.tutorial_halls or [])}

    hall_grids = all_grids(session, "hall", term_id)
    halls = {
        h.id: HallInfo(
            h.id,
            h.name,
            h.capacity,
            frozenset(h.features or []),
            h.building_id,
            _cells(hall_grids.get(h.id, {}), "unavailable"),
            late if h.keep_free else frozenset(),
            h.id in reserved_halls or h.reserved_for_tutorials,
            h.reserved_for_tutorials,
        )
        for h in session.scalars(select(Hall).where(Hall.is_active.is_(True)))
    }
    t_grids = all_grids(session, "teacher", term_id)
    teachers = {}
    for t in session.scalars(select(Teacher)):
        g = t_grids.get(t.id, {})
        unavailable = _cells(g, "unavailable")
        avoid = _cells(g, "avoid")
        preferred = _cells(g, "preferred")
        # Important teacher: what is only a wish for others is a hard rule for them
        hard = frozenset()
        if t.important:
            wishes = avoid | ((every_cell - preferred) if preferred else frozenset())
            hard = frozenset(wishes - unavailable)
        teachers[t.id] = TeacherInfo(
            t.id,
            t.display_name or t.full_name,
            t.short_name,
            t.priority,
            unavailable | hard,
            avoid,
            preferred,
            t.max_periods_week,
            t.max_periods_week_strength == "must",
            t.max_periods_day,
            t.max_periods_day_strength == "must",
            t.max_consecutive,
            t.max_consecutive_strength == "must",
            t.max_days_week,
            t.max_days_week_strength == "must",
            t.important,
            hard,
            t.can_use_reserved_halls,
        )

    cohort_grids = all_grids(session, "cohort", term_id)
    section_grids = all_grids(session, "section", term_id)
    unit_unavail: dict[int, frozenset[Cell]] = {}
    for u in index.units:
        cells = _cells(cohort_grids.get(u.cohort_id, {}), "unavailable") | _cells(
            section_grids.get(u.section_id, {}), "unavailable"
        )
        if cells:
            unit_unavail[u.index] = cells
    dept = set(_cells(effective_grid(session, "department", 0, term_id), "unavailable"))

    # rules, settings and sync groups
    cohort_programme = {c.id: c.programme_id for c in cohort_rows}
    rule_rows = list(
        session.scalars(select(Rule).where(Rule.term_id == term_id, Rule.is_enabled.is_(True)))
    )
    compiled = compile_rules(
        (
            {
                "id": r.id,
                "type": r.type,
                "scope": r.scope,
                "params": r.params,
                "strength": r.strength,
            }
            for r in rule_rows
        ),
        (UnitRef(u.index, u.cohort_id, u.section_id) for u in index.units),
        cohort_programme,
        day_tuple,
        period_tuple,
    )
    dept |= compiled.dept_forbid
    for u, cells in compiled.unit_forbid.items():
        unit_unavail[u] = frozenset(unit_unavail.get(u, frozenset()) | cells)
    # a stand-in unit (an undecided elective's copy of a real unit) is held to the unit's rules
    unit_avoid = {u: dict(v) for u, v in compiled.unit_avoid.items()}
    for e in index.echoes:
        if e.unit in unit_unavail:
            unit_unavail[e.index] = unit_unavail[e.unit]
        if e.unit in unit_avoid:
            unit_avoid[e.index] = unit_avoid[e.unit]
    tutorial_max = settings.tutorial_max if settings else 30
    cabin_max = settings.cabin_max if settings else 15
    cabin_usual = settings.cabin_usual if settings else 12
    cohort_by_id = {c.id: c for c in cohort_rows}
    weights = dict(DEFAULT_WEIGHTS)
    if settings:
        weights.update(
            {k: int(v) for k, v in (settings.weights or {}).items() if k in DEFAULT_WEIGHTS}
        )

    # M.Com course order: only programmes that opt in (rank_courses) are scheduled by it
    ranked = {p.id for p in session.scalars(select(Programme)) if p.rank_courses}
    tutorial_share = TUTORIAL_SHARE.get(
        settings.tutorial_priority if settings else 3, TUTORIAL_SHARE[3]
    )

    # The main building is preferred, twice as strongly, for the 2-year students' tutorials:
    # the reserved halls above are where the later-admitted 1-year students go.
    reserved_buildings = {
        b for h in reserved_halls if h in halls and (b := halls[h].building_id) is not None
    }
    main_buildings = (
        {
            b
            for h in halls.values()
            if (b := h.building_id) is not None and b not in reserved_buildings
        }
        if reserved_buildings
        else set()
    )

    sessions: dict[int, SessionInfo] = {}
    rows = session.execute(
        select(SessionRow, Batch, Component, Offering)
        .join(Batch, SessionRow.batch_id == Batch.id)
        .join(Component, Batch.component_id == Component.id)
        .join(Offering, Component.offering_id == Offering.id)
        .where(SessionRow.term_id == term_id)
        .order_by(SessionRow.id)
    ).all()
    courses = {c.id: c for c in session.scalars(select(Course))}
    masks: dict[int, tuple[int, int]] = {}  # batch -> (its students, the same as the model clashes)
    for srow, batch, comp, off in rows:
        if batch.id not in masks:
            aud = batch.audience or off.audience
            masks[batch.id] = (evaluate(index, aud), evaluate_clash(index, aud))
        who, mask = masks[batch.id]
        course = courses.get(off.course_id)
        code = (course.code or course.short_name or course.name) if course else "?"
        tag = KIND_TAG.get(comp.kind, "O")
        label = f"{code} {tag}" + ("" if batch.name in ("Whole class", "All") else f" {batch.name}")
        pins = batch.pins or []
        pin = None
        if srow.index < len(pins) and pins[srow.index]:
            p = pins[srow.index]
            pin = Pin(int(p["day"]), int(p["start_period"]), p.get("hall_id"))
        cohort_ids = tuple(sorted({u.cohort_id for u in index.units_in(who)}))
        unplaced = UNPLACED_PER_PERIOD
        if ranked and cohort_ids and all(cohort_programme.get(c) in ranked for c in cohort_ids):
            share = tutorial_share if comp.kind == "tutorial" else _course_share(course)
            unplaced = UNPLACED_PER_PERIOD * share // 100
        features = frozenset(
            (batch.required_features or [])
            + (comp.required_features or [])
            + ((course.required_features or []) if course else [])
        )
        # Automatic groups: a size limit, Pragya-style tutorial halls, and the cabin option.
        # Only components with auto_group get any of this, so other data is unaffected.
        ag = comp.auto_group or None
        cap = None
        if ag and ag.get("mode", "max_size") == "max_size":
            cap = ag.get("max_size") or tutorial_max
        own_halls = tuple(batch.preferred_halls or comp.preferred_halls or ())
        if ag and comp.kind == "tutorial" and not own_halls:
            # Preferred tutorial halls only when every class in the group has some: a group of
            # 1-year and 2-year students may use any hall.
            per_class = [
                tuple(cohort_by_id[c].tutorial_halls) if c in cohort_by_id else ()
                for c in cohort_ids
            ]
            if per_class and all(per_class):
                own_halls = tuple(dict.fromkeys(h for halls_of in per_class for h in halls_of))
        hall_optional = bool(
            ag
            and ag.get("cabin", comp.kind == "tutorial")
            and comp.needs_hall
            and srow.headcount <= cabin_max
            and batch.hall_lock is None
            and not (pin and pin.hall_id)
            and not features
            and all(
                cohort_by_id[c].tutorial_cabin_allowed if c in cohort_by_id else False
                for c in cohort_ids
            )
        )
        rule_halls, hall_w = compiled.course_halls.get(off.course_id, ((), 0))
        buildings: set[int] = set()
        if (
            main_buildings
            and ag
            and comp.kind == "tutorial"
            and not own_halls
            and any(c not in secondary for c in cohort_ids)
        ):
            # 2-year students get the main building first; the later-admitted 1-year students
            # take the reserved halls (see `reserved_halls` above)
            buildings.update(main_buildings)
            hall_w = max(hall_w, 2 * weights["preferred_halls"])
        for cid in cohort_ids:
            if not rule_halls and cid in compiled.cohort_halls:
                rule_halls, hall_w = compiled.cohort_halls[cid]
            if cid in compiled.cohort_buildings:
                bs, bw = compiled.cohort_buildings[cid]
                buildings.update(bs)
                hall_w = max(hall_w, bw)
        sessions[srow.id] = SessionInfo(
            id=srow.id,
            batch_id=batch.id,
            offering_id=off.id,
            course_id=off.course_id,
            kind=comp.kind,
            index=srow.index,
            duration=srow.duration_periods,
            teacher_ids=tuple(srow.teacher_ids or ()),
            mask=mask,
            headcount=srow.headcount,
            estimated=srow.headcount_estimated,
            cohort_ids=cohort_ids,
            label=label,
            required_features=features,
            needs_hall=comp.needs_hall,
            preferred_halls=own_halls or rule_halls,
            hall_lock=batch.hall_lock,
            pin=pin,
            component_id=comp.id,
            chain=comp.chain_batches,
            preferred_buildings=tuple(sorted(buildings)),
            hall_pref_weight=0 if own_halls else hall_w,
            auto_group=bool(ag),
            hall_optional=hall_optional,
            max_group_size=cap,
            chain_group=batch.chain_group or "",
            unplaced_per_period=unplaced,
            # a hall kept for extra tutorials (set on the hall) takes only these
            extra_tutorial=bool(
                ag
                and comp.kind == "tutorial"
                and cohort_ids
                and all(c in secondary for c in cohort_ids)
            ),
        )
    cohorts = {}
    for c in cohort_rows:
        w = c.time_window or {}
        max_day, day_must = compiled.max_day.get(c.id, (c.max_periods_day, False))
        max_run, run_must = compiled.max_consecutive.get(c.id, (c.max_consecutive, False))
        cohorts[c.id] = CohortInfo(
            id=c.id,
            name=c.display_name,
            earliest=_int_or_none(w.get("earliest_period")),
            latest=_int_or_none(w.get("latest_period")),
            window_must=w.get("strength") == "must",
            max_day=max_day,
            max_consecutive=max_run,
            home_halls=tuple(c.home_halls or ()),
            max_day_must=day_must,
            max_consecutive_must=run_must,
            one_hall_weight=compiled.one_hall.get(c.id, 0),
            balance_min=compiled.balance.get(c.id, (0, 0))[0],
            balance_weight=compiled.balance.get(c.id, (0, 0))[1],
        )
    sync: list[SyncInfo] = []
    by_batch: dict[int, list[SessionInfo]] = {}
    for s in sessions.values():
        by_batch.setdefault(s.batch_id, []).append(s)
    for g in session.scalars(select(SyncGroup).where(SyncGroup.term_id == term_id)):
        lists = [sorted(by_batch.get(int(b), []), key=lambda x: x.index) for b in g.batch_ids]
        lists = [x for x in lists if x]
        if len(lists) < 2:
            continue
        n = min(len(x) for x in lists)
        tuples = tuple(tuple(x[i].id for x in lists) for i in range(n))
        must = g.strength == "must"
        sync.append(SyncInfo(g.id, g.name, tuples, must, 0 if must else rule_weight(g.strength)))
    labels = {p.index: p.label for p in periods}
    names = {
        "programme": {pr.id: pr.code or pr.name for pr in session.scalars(select(Programme))},
        "class": {c.id: c.display_name for c in cohort_rows},
        "section": {sec_id: sec.name for sec_id, sec in index.sections.items()},
    }
    rule_labels = {
        r.id: describe(
            {"type": r.type, "scope": r.scope, "params": r.params, "strength": r.strength},
            names,
            labels,
        )
        for r in rule_rows
    }
    return TimetableModel(
        term_id=term_id,
        days=day_tuple,
        periods=period_tuple,
        period_labels=labels,
        boundary_after=bounds,
        allow_soft_doubles=tmpl.allow_soft_boundary_doubles if tmpl else True,
        halls=halls,
        teachers=teachers,
        sessions=sessions,
        unit_count=len(index.units) + len(index.echoes),
        unit_sizes=(
            *(u.size for u in index.units),
            *(index.units[e.unit].size for e in index.echoes),
        ),
        unit_cohort=(*(u.cohort_id for u in index.units), *(e.cohort_id for e in index.echoes)),
        unit_doc_sizes=(
            (
                *(u.doc_size for u in index.units),
                *(index.units[e.unit].doc_size for e in index.echoes),
            )
            if any(u.outside for u in index.units)
            else ()
        ),
        unit_unavailable=unit_unavail,
        department_unavailable=frozenset(dept),
        cohort_names={c.id: c.name for c in index.cohorts.values()},
        capacity_tolerance=(
            settings.capacity_tolerance if settings else DEFAULT_CAPACITY_TOLERANCE
        ),
        cohorts=cohorts,
        weights=weights,
        unit_avoid=unit_avoid,
        rule_labels=rule_labels,
        sync_groups=tuple(sync),
        allow_unplaced=settings.allow_unplaced if settings else True,
        rank_teachers=settings.rank_teachers if settings else True,
        max_student_gap=settings.max_student_gap if settings else 2,
        max_teacher_gap=settings.max_teacher_gap if settings else DEFAULT_TEACHER_GAP,
        teacher_break_after=(
            settings.teacher_break_after if settings else DEFAULT_TEACHER_BREAK_AFTER
        ),
        teacher_run_max=settings.teacher_run_max if settings else DEFAULT_TEACHER_RUN_MAX,
        teacher_day_soft=settings.teacher_day_soft if settings else DEFAULT_TEACHER_DAY_SOFT,
        cabin_usual=cabin_usual,
        echo_start=len(index.units) if index.echoes else -1,
        echo_real=tuple(e.unit for e in index.echoes),
        echo_bits=dict(index.echo_all),
    )


def _course_share(course: Course | None) -> int:
    """Core and research courses first, then electives, then skill courses (percent)."""
    kind = course.type if course else ""
    if kind in ("core", "research"):
        return COURSE_SHARE["core"]
    if kind == "skill":
        return COURSE_SHARE["skill"]
    return COURSE_SHARE["elective"]


def _int_or_none(v: object) -> int | None:
    try:
        return int(v) if v not in (None, "") else None  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
