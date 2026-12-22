"""Collect the facts the structure checks need from the database.

Depends on: db.models, domain.{structure_check,students}, services.{term_compile,session_sync,
tutorial_sync}. Rows and offering masks are read here; the rules themselves live in the pure
domain.structure_check.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Cohort,
    Component,
    Course,
    ElectiveOption,
    Offering,
    SolverSettings,
    Teacher,
)
from saarini.domain.structure_check import (
    ClassFact,
    CodeFact,
    ComponentFact,
    Facts,
    OfferingFact,
    OptionFact,
)
from saarini.domain.students import UnitIndex, elective_guess_cohorts, evaluate, headcount
from saarini.services import tutorial_sync
from saarini.services.session_sync import audience_count, batch_audience

RESEARCH_SECTION = "s3"


def collect_facts(session: Session, term_id: int, index: UnitIndex) -> Facts:
    cohorts = list(session.scalars(select(Cohort).where(Cohort.term_id == term_id)))
    offerings = list(session.scalars(select(Offering).where(Offering.term_id == term_id)))
    courses = {c.id: c for c in session.scalars(select(Course))}
    table = tutorial_sync.unit_table(index)
    settings = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
    facts = Facts(min_elective_size=settings.min_elective_size if settings else 20)

    # credits of every course a code attends (once per course), None if any lacks credits
    credits: dict[tuple[int, str], dict[int, float | None]] = defaultdict(dict)
    masks = {o.id: evaluate(index, o.audience) for o in offerings}
    for o in offerings:
        credit = courses[o.course_id].credits if o.course_id in courses else None
        for u in index.units_in(masks[o.id]):
            info = table.get(u.index)
            if info is not None:
                credits[(info.key[0], info.key[1])][o.course_id] = credit

    def total(cid: int, code: str) -> float | None:
        have = credits.get((cid, code), {})
        if not have or any(v is None for v in have.values()):
            return None
        return float(sum(v for v in have.values() if v is not None))

    strict_ids: set[int] = set()
    for c in cohorts:
        if c.track_rules:
            strict_ids.add(c.id)
        options = list(
            session.scalars(
                select(ElectiveOption)
                .where(ElectiveOption.cohort_id == c.id)
                .order_by(ElectiveOption.key)
            )
        )
        types = {
            o.key: (courses[o.course_id].type if o.course_id in courses else "") for o in options
        }
        defn = index.cohorts.get(c.id)
        codes: list[CodeFact] = []
        listed: dict[str, int] = defaultdict(int)
        if defn is not None:
            cset = next((gs for gs in defn.group_sets if gs.kind == "combinations"), None)
            if cset is not None:
                for g in cset.groups:
                    section = (
                        index.sections[g.section_id].name if g.section_id in index.sections else ""
                    )
                    codes.append(
                        CodeFact(
                            g.name,
                            section,
                            g.track,
                            tuple(g.electives),
                            g.strength or 0,
                            total(c.id, g.name),
                        )
                    )
                    for e in g.electives:
                        listed[e] += g.strength or 0
        facts.classes.append(
            ClassFact(
                id=c.id,
                name=c.display_name,
                track_rules=c.track_rules or None,
                codes=tuple(codes),
                skill_keys=frozenset(k for k, t in types.items() if t == "skill"),
                ge_keys=frozenset(k for k, t in types.items() if t == "open_elective"),
                options=tuple(
                    OptionFact(
                        o.key,
                        courses[o.course_id].name if o.course_id in courses else o.key,
                        o.enrolled,
                        listed.get(o.key, 0),
                    )
                    for o in options
                ),
            )
        )

    teacher_names = {t.id: t.display_name or t.full_name for t in session.scalars(select(Teacher))}
    for comp_state in tutorial_sync.inspect_term(session, term_id):
        course = courses.get(comp_state.course_id)
        facts.components.append(
            ComponentFact(
                comp_state.component_id,
                course.name if course else "A course",
                tuple(comp_state.problems),
                tuple(comp_state.waiting),
                len(comp_state.missing),
                len(comp_state.doubled),
                comp_state.offering_id,
                comp_state.plain,
                tuple(comp_state.notes),
            )
        )

    for o in offerings:
        course = courses.get(o.course_id)
        cohort_ids = {
            int(t["cohort"])
            for t in (o.audience or {}).get("any") or []
            if t.get("cohort") is not None
        }
        strict = bool(cohort_ids & strict_ids)
        count, _est = audience_count(index, o.audience)
        comps = list(session.scalars(select(Component).where(Component.offering_id == o.id)))
        lectures: list[int] = []
        for comp in comps:
            if comp.kind == "lecture":
                for b in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
                    lectures.append(evaluate(index, batch_audience(b, o)))
        overlap = False
        seen = 0
        for m in lectures:
            overlap = overlap or bool(seen & m)
            seen |= m
        missing = headcount(index, masks[o.id] & ~seen).count if lectures else 0
        outsiders = 0
        if course is not None and course.type == "research":
            out_mask = 0
            for u in index.units_in(masks[o.id]):
                info = table.get(u.index)
                track = None
                if info is not None:
                    group = next(
                        (
                            g
                            for g in index.cohorts[u.cohort_id].group_sets
                            if g.kind == "combinations"
                        ),
                        None,
                    )
                    gid = u.group_in(group.id) if group else None
                    track = index.groups[gid].track if gid is not None else None
                sec = index.sections[u.section_id].name.lower()
                if track != "T3" and sec != RESEARCH_SECTION:
                    out_mask |= 1 << u.index
            outsiders = headcount(index, out_mask).count
        by_teacher: dict[int, set[str]] = defaultdict(set)
        for comp in comps:
            if comp.kind == "tutorial" and comp.auto_group:
                for cls, ids in (comp.auto_group.get("teacher_pool") or {}).items():
                    if cls != "all":
                        for t in ids:
                            by_teacher[int(t)].add(cls)
        overlap_names = tuple(
            sorted(
                teacher_names.get(t, "A teacher") for t, cls in by_teacher.items() if len(cls) > 1
            )
        )
        facts.offerings.append(
            OfferingFact(
                id=o.id,
                course=course.name if course else "A course",
                course_type=course.type if course else "",
                strict=strict,
                headcount=count,
                lecture_overlap=overlap,
                lecture_missing=missing,
                outsiders=outsiders,
                pool_overlap=overlap_names,
                guessed=bool(elective_guess_cohorts(index, o.audience)),
            )
        )
    return facts
