"""Gather everything a printed timetable needs for one version into `ExportInput`.

Depends on: db.models, services.model_cache (compiled term), domain.{export_doc,
audience_text,terms,timegrid}. Names and labels come from the database as they are now;
publishing (Phase 7) will freeze a snapshot for old prints. The audience text is the short form
(no "taking X", no student codes): the printed cell names the course in full. A tutorial or
practical group is labelled from its students (`group_labels_of`), not from its stored name. The
codes of a tutorial group (every combination its audience lists, sorted, without repeats) go into
`SessionText.codes`; they are printed only when the export asks for them (`Options.show_codes`).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import (
    Batch,
    Building,
    Cohort,
    Component,
    Course,
    Hall,
    Offering,
    Placement,
    Programme,
    Setting,
    Teacher,
    Term,
    TimeTemplate,
    Version,
)
from saarini.domain import export_doc as doc
from saarini.domain.audience_text import audience_cohorts, audience_label, elective_keys_of
from saarini.domain.group_labels import GroupRow, member_sections, new_head, plan_numbers
from saarini.domain.names import group_parts
from saarini.domain.students import UnitIndex, evaluate
from saarini.domain.terms import MONTHS, printed_title
from saarini.domain.timegrid import boundaries, build_periods, default_period_dicts
from saarini.services.model_cache import get_compiled

KIND_TAG = {"lecture": "L", "tutorial": "T", "practical": "P", "other": "O"}
KIND_NAME = {
    "lecture": "Lecture",
    "tutorial": "Tutorial",
    "practical": "Practical",
    "other": "Other",
}
WHOLE = ("Whole class", "All")


def format_date(d: datetime, fmt: str) -> str:
    """'DD MMM YYYY' -> '01 Oct 2026'; other formats fall back to ISO."""
    if fmt == "DD MMM YYYY":
        return f"{d.day:02d} {MONTHS[d.month - 1][:3]} {d.year}"
    return d.date().isoformat()


def export_input(session: Session, version: Version) -> doc.ExportInput:
    """The printable input: the frozen snapshot of a published or archived version (so old
    prints stay correct), else the live data."""
    if version.snapshot:
        inp = doc.from_dict(version.snapshot)
        inp.is_draft = version.status == "draft"
        inp.version_label = version.name
        return inp
    return live_export_input(session, version)


def live_export_input(session: Session, version: Version) -> doc.ExportInput:
    term = session.get(Term, version.term_id)
    assert term is not None
    settings = session.get(Setting, 1)
    model, index = get_compiled(session, term.id)
    tmpl = session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term.id))
    periods = build_periods(tmpl.periods if tmpl else default_period_dicts())
    hard = {
        b.after
        for b in boundaries(periods, tmpl.short_break_max if tmpl else 10)
        if b.kind == "hard"
    }
    cols = tuple(
        doc.PeriodCol(p.index, p.label, p.start_hhmm, p.end_hhmm, p.index in hard) for p in periods
    )

    programmes = {p.id: p for p in session.scalars(select(Programme))}
    cohorts = sorted(
        session.scalars(select(Cohort).where(Cohort.term_id == term.id)),
        key=lambda c: (
            programmes[c.programme_id].sort_order if c.programme_id in programmes else 0,
            programmes[c.programme_id].code if c.programme_id in programmes else "",
            c.semester,
            c.display_name,
        ),
    )
    cohort_name = {c.id: c.display_name for c in cohorts}
    cohort_colour = {
        c.id: (programmes[c.programme_id].colour or 1) if c.programme_id in programmes else 1
        for c in cohorts
    }
    teachers = {t.id: t for t in session.scalars(select(Teacher))}
    rows = session.execute(
        select(Batch, Component, Offering, Course)
        .join(Component, Batch.component_id == Component.id)
        .join(Offering, Component.offering_id == Offering.id)
        .join(Course, Offering.course_id == Course.id)
        .where(Offering.term_id == term.id)
    ).all()
    batches = {b.id: (b, comp, off, course) for b, comp, off, course in rows}

    group_facts = group_labels_of(index, batches)
    sessions: dict[int, doc.SessionText] = {}
    for s in model.sessions.values():
        b, comp, off, course = batches[s.batch_id]
        member_sec, group_no = group_facts.get(b.id, ((), 0))
        aud = b.audience or off.audience
        whole_mask = index.mask(u for u in index.units if u.cohort_id in s.cohort_ids)
        cids = class_ids_of(s.cohort_ids, aud, set(cohort_name))
        sessions[s.id] = doc.SessionText(
            id=s.id,
            code=course.code or "",
            short=off.label_override or course.short_name or course.name,
            course=course.name,
            tag=KIND_TAG.get(comp.kind, "O"),
            batch="" if b.name in WHOLE else b.name,
            teachers=tuple(
                (teachers[t].short_name or teachers[t].display_name)
                for t in s.teacher_ids
                if t in teachers
            ),
            teachers_full=tuple(
                (teachers[t].display_name or teachers[t].full_name)
                for t in s.teacher_ids
                if t in teachers
            ),
            teacher_ids=s.teacher_ids,
            classes=tuple(cohort_name.get(c, "") for c in cids),
            class_ids=cids,
            audience=audience_label(index, aud, detail=False),
            audience_full=audience_label(index, aud, limit=None, detail=False),
            whole_class=evaluate(index, aud) == whole_mask,  # the audience, not its clash view
            headcount=s.headcount,
            duration=s.duration,
            component=KIND_NAME.get(comp.kind, comp.kind.title()),
            programme_colour=cohort_colour.get(s.cohort_ids[0], 1) if s.cohort_ids else 1,
            cabin=s.hall_optional,
            label=off.label_override or "",
            codes=doc.student_codes(_combinations(aud)) if comp.kind == "tutorial" else (),
            electives=elective_keys_of(aud) or elective_keys_of(off.audience),
            sections=member_sec,
            group_no=group_no,
        )

    buildings = sorted(session.scalars(select(Building)), key=lambda b: (b.sort_order, b.name))
    main = buildings[0].id if buildings else None
    bname = {b.id: b.name for b in buildings}
    border = {b.id: i for i, b in enumerate(buildings)}
    halls = sorted(
        session.scalars(select(Hall).where(Hall.is_active.is_(True))),
        key=lambda h: (border.get(h.building_id or 0, 999), h.sort_order, _natural(h.name)),
    )
    placements = [
        doc.Placement(p.session_id, p.day, p.start_period, p.hall_id)
        for p in session.scalars(select(Placement).where(Placement.version_id == version.id))
    ]
    used_teachers = sorted(
        {t for s in model.sessions.values() for t in s.teacher_ids if t in teachers},
        key=lambda t: (teachers[t].display_name or teachers[t].full_name).lower(),
    )
    tz = ZoneInfo(settings.timezone) if settings and settings.timezone else None
    now = datetime.now(tz)
    title_fmt = settings.title_format if settings else ""
    title = (
        printed_title(title_fmt, term.start_month, term.start_year, term.end_month, term.end_year)
        if title_fmt
        else term.name
    )
    return doc.ExportInput(
        days=tuple(term.teaching_days),
        periods=cols,
        sessions=sessions,
        placements=placements,
        halls=[
            doc.HallText(
                h.id,
                h.name,
                bname.get(h.building_id or 0, ""),
                h.building_id in (None, main),
                h.capacity,
            )
            for h in halls
        ],
        classes=[(c.id, c.display_name) for c in cohorts],
        teachers=[(t, teachers[t].display_name or teachers[t].full_name) for t in used_teachers],
        header_lines=[x for x in (settings.header_lines if settings else []) if x],
        title=title,
        signatory_lines=[x for x in (settings.signatory_lines if settings else []) if x],
        version_label=version.name,
        is_draft=version.status == "draft",
        generated_on=format_date(now, settings.date_format if settings else "DD MMM YYYY"),
    )


def group_labels_of(
    index: UnitIndex, batches: dict[int, tuple[Batch, Component, Offering, Course]]
) -> dict[int, tuple[tuple[str, ...], int]]:
    """{batch id: (sections of its students, its number over the course)} for every tutorial and
    practical group whose name reads as a group name. The sections come from the student units
    (never from the name), so a group that holds three sections prints without one even if its
    stored name still says "Section A Tut 7"; an automatic group's number is the one the sync
    gives it (`group_labels.plan_numbers`: mixed groups 1..n over the course, a section's own
    groups 1..m), so data that still has the old names prints right before any sync. A hand-named
    group keeps the number it was given, and the numbers it holds are not handed out again."""
    sections: dict[int, tuple[str, ...]] = {}
    rows: dict[int, list[GroupRow]] = defaultdict(list)
    held: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for bid, (b, comp, off, _course) in batches.items():
        if comp.kind not in ("tutorial", "practical"):
            continue
        parts = group_parts(b.name)
        if parts is None:
            continue
        head, number = parts
        sec = sections[bid] = member_sections(index, evaluate(index, b.audience or off.audience))
        if b.is_auto:
            rows[comp.id].append(GroupRow(bid, head, number, (b.sort_order, bid), sec))
        else:
            held[comp.id].append((new_head(head, sec), number))
    numbers: dict[int, int] = {}
    for comp_id, group_rows in rows.items():
        numbers.update({k: n for k, (_h, n) in plan_numbers(group_rows, held[comp_id]).items()})
    return {bid: (sec, numbers.get(bid, 0)) for bid, sec in sections.items()}


def class_ids_of(
    attending: tuple[int, ...],
    audience: dict | None,  # type: ignore[type-arg]
    known: set[int],
) -> tuple[int, ...]:
    """The classes whose page shows a session: the classes with students in it, plus every class
    the session's own audience names. A class whose students have not chosen the elective yet (or whose codes
    are not entered) still sees the elective on its page, so no offered course is left out."""
    named = set(audience_cohorts(audience))
    return tuple(sorted(set(attending) | (named & known)))


def _combinations(audience: dict | None) -> list[str]:  # type: ignore[type-arg]
    """Every elective combination string listed in an audience (empty if it lists none)."""
    return [
        str(c) for term in (audience or {}).get("any") or [] for c in term.get("combinations") or []
    ]


def _natural(name: str) -> tuple[object, ...]:
    import re

    return tuple(int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name))
