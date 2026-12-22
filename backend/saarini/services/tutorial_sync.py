"""Build and keep the automatic tutorial and practical groups of a term.

Depends on: db.models, domain.{students,tutorial_groups,group_labels,model,validator},
services.{term_compile,session_sync,model_cache}, messages. A component with `auto_group` has its batches made here:
each group is an ordinary Batch (`is_auto=True`) whose audience names the student codes in it, so
the validator, drag and drop, class views, exports and cloning need no special cases.

`sync_term` is safe to run again and again: it only assigns an attribute whose value differs, so
a second run with the same data changes nothing (revisions and the model cache stay put).
Groups belong to the term, never to one timetable version. `split_unplaced` breaks up tutorial
groups the solver could not place, using the timetable as it stands.

Names: every sync ends by naming each component's automatic groups `Tut 1..n` / `Group 1..n` (or
with a head) from the groups' actual students (`renumber_auto_groups`, `domain.group_labels`): a
group inside ONE section carries "Section A" in its name and is numbered per section, a group of
several sections carries none and is numbered with the other mixed groups over the whole course
(M.Com tutorial groups stay mixed across sections). Hand-named groups are never renamed.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.errors import AppError
from saarini.db.models import (
    Batch,
    BatchTeacher,
    Cohort,
    Component,
    Group,
    GroupSet,
    Offering,
    Placement,
    SolverSettings,
    Teacher,
    Term,
    User,
    Version,
)
from saarini.db.models import Session as SessionRow
from saarini.domain.group_labels import GroupRow, member_sections, plan_heads
from saarini.domain.model import Cell, SessionInfo, TimetableModel, hall_fit_order
from saarini.domain.students import (
    BALANCED_SPLIT_PREFIX,
    MAX_UNITS_PER_CLASS,
    UnitIndex,
    balanced_parts,
    compile_units,
    elective_guess_cohorts,
    evaluate,
)
from saarini.domain.tutorial_groups import (
    Key,
    Member,
    Plan,
    choose_teacher,
    pack,
    pack_priority,
    parts_needed,
    reconcile,
    split_by_free_slots,
    split_parts,
)
from saarini.domain.validator import Placed
from saarini.messages import msg
from saarini.services.session_sync import batch_audience, batch_teacher_ids, sync_batch
from saarini.services.term_compile import unit_index

SPLIT_PREFIX = "Auto split "
WHOLE = "Whole class"
HALVES = "Practical halves"  # hidden set that cuts every section of a plain class in two
HALF_NAMES = ("Group A", "Group B")
TUT_PARTS = (
    BALANCED_SPLIT_PREFIX  # hidden sets "Tutorial parts 3": every section of a plain class in 3
)


# ---------------------------------------------------------------------------- configuration
def default_auto_group(kind: str) -> dict[str, Any]:
    """The settings an automatic component starts with (tutorial and practical differ)."""
    base: dict[str, Any] = {
        "mode": "max_size",
        "max_size": None,
        "parts": None,
        "scope": "cohort",
        # None = automatic: classes that share their lectures (the 1-year and 2-year X year)
        # also share tutorial groups, since the 1-year numbers arrive late; others stay apart
        "mix_cohorts": None,
        "periods": 1,
        "block_pattern": "auto",
        "cabin": True,
        "teacher_source": "pool",
        "teacher_pool": {},
    }
    if kind == "practical":
        base.update(
            mode="parts",
            parts=2,
            scope="lecture_batch",
            mix_cohorts=True,
            cabin=False,
            teacher_source="lecture",
        )
    return base


@dataclass(frozen=True)
class Cfg:
    mode: str
    max_size: int | None
    parts: int
    scope: str
    mix_cohorts: bool | None
    periods: int
    block_pattern: str
    teacher_source: str
    teacher_pool: dict[str, list[int]]


def resolve(comp: Component) -> Cfg:
    raw = {**default_auto_group(comp.kind), **(comp.auto_group or {})}
    return Cfg(
        mode=str(raw["mode"]),
        max_size=raw.get("max_size"),
        parts=int(raw.get("parts") or 2),
        scope=str(raw["scope"]),
        mix_cohorts=None if raw.get("mix_cohorts") is None else bool(raw["mix_cohorts"]),
        periods=int(raw.get("periods") or 1),
        block_pattern=str(raw["block_pattern"]),
        teacher_source=str(raw["teacher_source"]),
        teacher_pool={
            str(k): [int(t) for t in v] for k, v in (raw.get("teacher_pool") or {}).items()
        },
    )


# ---------------------------------------------------------------------------- reports
@dataclass
class SyncReport:
    groups: int = 0
    created: int = 0
    changed: int = 0
    removed: int = 0
    cut_codes: list[str] = field(default_factory=list)  # codes now cut into parts
    splits_changed: int = 0
    waiting: list[str] = field(default_factory=list)  # classes with subject totals but no codes yet
    problems: list[str] = field(default_factory=list)  # plain sentences

    @property
    def touched(self) -> bool:
        return bool(self.created or self.changed or self.removed or self.splits_changed)

    def as_dict(self) -> dict[str, Any]:
        return {
            "groups": self.groups,
            "created": self.created,
            "changed": self.changed,
            "removed": self.removed,
            "cut_codes": self.cut_codes,
            "splits_changed": self.splits_changed,
            "waiting": self.waiting,
            "problems": self.problems,
        }


@dataclass
class SplitReport:
    placed: int = 0
    still_unplaced: int = 0
    new_groups: int = 0
    stuck_codes: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------- unit table
@dataclass(frozen=True)
class _UInfo:
    key: Key
    section: str
    electives: frozenset[str]
    strength: int | None  # the department's own students (a tutorial counts only them)
    split: dict[str, list[str]]  # group filter that selects this part
    total: int | None = None  # every student of the code, other colleges' included (lectures)


def unit_table(index: UnitIndex) -> dict[int, _UInfo]:
    """For every unit that belongs to a student code: the code's key, section, electives and
    strength. A unit is exactly one code or one part of a code. `strength` counts the department's
    own students only (students of other colleges attend lectures, never DOC tutorials or
    practicals); `total` counts everyone."""
    out: dict[int, _UInfo] = {}
    for u in index.units:
        cohort = index.cohorts[u.cohort_id]
        cset = next((gs for gs in cohort.group_sets if gs.kind == "combinations"), None)
        gid = u.group_in(cset.id) if cset else None
        if gid is None:
            continue
        g = index.groups[gid]
        parts: list[str] = []
        flt: dict[str, list[str]] = {}
        for set_id, part_gid in u.groups:
            if index.sets[set_id].kind == "local_split":
                name = index.groups[part_gid].name
                parts.append(name)
                flt[str(set_id)] = [name]
        out[u.index] = _UInfo(
            (u.cohort_id, g.name, "+".join(parts)),
            index.sections[u.section_id].name,
            frozenset(g.electives),
            None if g.strength is None else max(0, g.strength - g.outside),
            flt,
            g.strength,
        )
    return out


def part_sizes(table: dict[int, _UInfo], everyone: bool = False) -> dict[int, int]:
    """Whole codes keep their strength; a code cut into k parts shares it out evenly, so the
    sizes add up exactly. The department's own students, or everyone when `everyone` (lectures)."""
    by_code: dict[tuple[int, str], list[int]] = defaultdict(list)
    for idx, info in table.items():
        by_code[(info.key[0], info.key[1])].append(idx)
    sizes: dict[int, int] = {}
    for units in by_code.values():
        units.sort()
        first = table[units[0]]
        total = (first.total if everyone else first.strength) or 0
        k = len(units)
        for i, idx in enumerate(units):
            sizes[idx] = total // k + (1 if i < total % k else 0)
    return sizes


# ---------------------------------------------------------------------------- context
@dataclass
class _Parent:
    label: str
    mask: int
    lecture_batch_id: int | None = None


class _Ctx:
    def __init__(self, session: Session, term_id: int, rebuild: bool) -> None:
        self.session = session
        self.term_id = term_id
        self.rebuild = rebuild
        self.report = SyncReport()
        settings = session.scalar(select(SolverSettings).where(SolverSettings.term_id == term_id))
        self.tutorial_max = settings.tutorial_max if settings else 30
        self.index: UnitIndex = unit_index(session, term_id)
        self.table: dict[int, _UInfo] = {}
        self.sizes: dict[int, int] = {}
        self.teacher_ids: set[int] = set(session.scalars(select(Teacher.id)))
        self.load: dict[int, int] = defaultdict(int)
        self.limits: dict[int, int] = {}
        cohorts = list(session.scalars(select(Cohort).where(Cohort.term_id == term_id)))
        self.lectures_with: dict[int, int | None] = {c.id: c.lectures_with for c in cohorts}
        self.tracked: set[int] = {c.id for c in cohorts if c.track_rules}
        self.plain_parts: dict[tuple[int, int, str], int] = {}  # (component, class, section) -> k
        self.cut_notes: dict[int, list[str]] = {}  # class -> plain sentences about its cut
        self.refresh()

    def refresh(self) -> None:
        self.index = unit_index(self.session, self.term_id)
        self.table = unit_table(self.index)
        self.sizes = part_sizes(self.table)


# ---------------------------------------------------------------------------- step b: cut codes
def _cut_big_codes(
    ctx: _Ctx, work: list[tuple[Component, Offering]], everything: list[tuple[Component, Offering]]
) -> None:
    needs: dict[tuple[int, str], int] = {}
    for comp, off in everything:
        cfg = resolve(comp)
        if cfg.mode != "max_size":
            continue
        cap = cfg.max_size or ctx.tutorial_max
        for u in ctx.index.units_in(evaluate(ctx.index, off.audience)):
            info = ctx.table.get(u.index)
            if info and info.strength and info.strength > cap:
                k = (info.key[0], info.key[1])
                needs[k] = max(needs.get(k, 1), parts_needed(info.strength, cap))
    cohort_ids = list(ctx.session.scalars(select(Cohort.id).where(Cohort.term_id == ctx.term_id)))
    sets = list(
        ctx.session.scalars(
            select(GroupSet).where(
                GroupSet.cohort_id.in_(cohort_ids or [-1]), GroupSet.kind == "local_split"
            )
        )
    )
    existing = {(s.cohort_id, s.name): s for s in sets if s.name.startswith(SPLIT_PREFIX)}
    wanted: set[tuple[int, str]] = set()
    changed = False
    for (cid, code), n in sorted(needs.items()):
        code_changed = False
        name = f"{SPLIT_PREFIX}{code}"
        wanted.add((cid, name))
        applies = {"any": [{"cohort": cid, "combinations": [code]}]}
        gs = existing.get((cid, name))
        if gs is None:
            gs = GroupSet(
                cohort_id=cid,
                name=name,
                kind="local_split",
                scope="whole_class",
                is_hidden=True,
                applies_to=applies,
            )
            ctx.session.add(gs)
            ctx.session.flush()
            code_changed = True
        elif gs.applies_to != applies:
            gs.applies_to = applies
            code_changed = True
        have = {
            g.name: g for g in ctx.session.scalars(select(Group).where(Group.group_set_id == gs.id))
        }
        for i in range(1, n + 1):
            if f"Part {i}" not in have:
                ctx.session.add(Group(group_set_id=gs.id, name=f"Part {i}", sort_order=i))
                code_changed = True
        for gname, g in have.items():
            if gname not in {f"Part {i}" for i in range(1, n + 1)}:
                ctx.session.delete(g)
                code_changed = True
        ctx.report.cut_codes.append(code)
        if code_changed:
            ctx.report.splits_changed += 1
            changed = True
    for key, gs in existing.items():
        if key not in wanted:
            ctx.session.delete(gs)
            ctx.report.splits_changed += 1
            changed = True
    if changed:
        ctx.session.flush()
        ctx.refresh()


# ---------------------------------------------------------------------------- step c: members
def members_in(
    index: UnitIndex, mask: int, everyone: bool = False
) -> tuple[list[Member], dict[int, _UInfo]]:
    """The student codes (or parts of codes) inside a mask, as groupable members, plus the unit
    table that `audience_of` needs to write them back as an audience. Sizes are the department's
    own students (tutorial and practical groups); `everyone=True` counts students of other
    colleges too (lecture groups). A code with no department student is not a member."""
    table = unit_table(index)
    sizes = part_sizes(table, everyone)
    members = [
        Member(
            table[u.index].key,
            table[u.index].section,
            table[u.index].electives,
            sizes[u.index],
            1 << u.index,
        )
        for u in index.units_in(mask)
        if u.index in table and sizes.get(u.index, 0) > 0
    ]
    return members, table


def _class_problem(ctx: _Ctx, cohort_id: int) -> str | None:
    """None when the class has student codes to group; else the plain reason (or 'waiting')."""
    cohort = ctx.index.cohorts[cohort_id]
    cset = next((gs for gs in cohort.group_sets if gs.kind == "combinations" and gs.groups), None)
    others = [gs for gs in cohort.group_sets if gs.kind not in ("combinations", "local_split")]
    if others:
        return msg("g_other_groups", cls=cohort.name)
    if cset is None:
        return "waiting" if cohort.elective_totals else msg("g_no_numbers", cls=cohort.name)
    return None


def _members(
    ctx: _Ctx, mask: int, guessed: frozenset[int] = frozenset()
) -> tuple[list[Member], list[str], list[str]]:
    """(members, problems, waiting classes). Any problem means the component is skipped.

    `guessed` are the classes whose electives in this audience have no student data at all (the
    whole class stands in for them): they wait for the numbers like a class with subject totals
    only, instead of being an error."""
    problems: list[str] = []
    waiting: list[str] = []
    members: list[Member] = []
    checked: dict[int, str | None] = {}
    for u in ctx.index.units_in(mask):
        if u.cohort_id not in checked:
            checked[u.cohort_id] = (
                "waiting" if u.cohort_id in guessed else _class_problem(ctx, u.cohort_id)
            )
            why = checked[u.cohort_id]
            if why == "waiting":
                waiting.append(ctx.index.cohorts[u.cohort_id].name)
            elif why:
                problems.append(why)
        if checked[u.cohort_id]:
            continue
        info = ctx.table.get(u.index)
        cohort = ctx.index.cohorts[u.cohort_id]
        if info is None:
            if u.doc_size > 0:
                section = ctx.index.sections[u.section_id].name
                problems.append(msg("g_no_codes", cls=cohort.name, section=section))
            continue
        if info.strength is None:
            problems.append(msg("g_no_strength", code=info.key[1]))
            continue
        size = ctx.sizes.get(u.index, 0)
        if size <= 0:
            continue  # a code whose count went to 0 is ignored
        members.append(Member(info.key, info.section, info.electives, size, 1 << u.index))
    return members, list(dict.fromkeys(problems)), waiting


# ---------------------------------------------------------------------------- helpers
def _mask_of(ctx: _Ctx, batch: Batch, off: Offering) -> int:
    return evaluate(ctx.index, batch_audience(batch, off))


def _class_masks(ctx: _Ctx, off: Offering) -> list[tuple[int, int]]:
    """(cohort id, mask) for each class of the offering, terms of one class joined."""
    by_class: dict[int, list[dict[str, Any]]] = {}
    for term in (off.audience or {}).get("any") or []:
        if term.get("cohort") is not None:
            by_class.setdefault(int(term["cohort"]), []).append(term)
    return [(cid, evaluate(ctx.index, {"any": terms})) for cid, terms in by_class.items()]


def _joined(ctx: _Ctx, off: Offering) -> bool:
    """True if two classes of the offering share their lectures (`lectures_with`)."""
    ids = {cid for cid, _mask in _class_masks(ctx, off)}
    return any(ctx.lectures_with.get(cid) in ids for cid in ids)


def _lecture_batches(session: Session, off: Offering) -> list[Batch]:
    comps = session.scalars(
        select(Component)
        .where(Component.offering_id == off.id, Component.kind == "lecture")
        .order_by(Component.sort_order)
    )
    out: list[Batch] = []
    for c in comps:
        out.extend(
            session.scalars(
                select(Batch).where(Batch.component_id == c.id).order_by(Batch.sort_order)
            )
        )
    return out


def _overlap(a: int, b: int) -> int:
    return (a & b).bit_count()


def audience_of(table: dict[int, _UInfo], members: list[Member]) -> dict[str, Any]:
    """Whole codes of a class in one term; each part of a cut code in a term of its own."""
    terms: list[dict[str, Any]] = []
    by_class: dict[int, list[Member]] = defaultdict(list)
    for m in members:
        by_class[m.cohort_id].append(m)
    for cid in sorted(by_class):
        ms = by_class[cid]
        whole = sorted({m.code for m in ms if not m.key[2]})
        if whole:
            terms.append({"cohort": cid, "combinations": whole})
        for m in sorted((m for m in ms if m.key[2]), key=lambda m: (m.key[1], m.key[2])):
            idx = m.mask.bit_length() - 1
            terms.append({"cohort": cid, "combinations": [m.code], "groups": table[idx].split})
    return {"any": terms}


def _free_name(taken: Iterable[str], prefix: str) -> str:
    used: set[int] = set()
    for name in taken:
        if name.startswith(prefix + " ") and name[len(prefix) + 1 :].isdigit():
            used.add(int(name[len(prefix) + 1 :]))
    n = 1
    while n in used:
        n += 1
    return f"{prefix} {n}"


_TUT_NAME = re.compile(r"^(?P<head>(?:.*\s)?)Tut (?P<n>\d+)$")
_PRACTICAL_NAME = re.compile(r"^(?:Group (?P<n>\d+)|(?P<head>.+) G(?P<m>\d+))$")


def renumber_auto_groups(
    batches: Sequence[Batch], kind: str, sections: Mapping[int, Sequence[str]] | None = None
) -> int:
    """Name the automatic groups of one component `Tut 1..n` (or `<head> Tut 1..n`), or for a
    practical `Group 1..n` / `<head> G1..n`, per name head, with no gap and no duplicate, in the
    order of the numbers they have now (ties by sort order, then id). A hand-named group (not
    `is_auto`) and a name that is not in these shapes are never touched, and their names count as
    taken. Names only: nothing else of a batch changes. Returns how many were renamed; 0 when the
    names are already right (so it is safe to run after every sync).

    `sections` (batch id -> the section of every class-and-section its students come from, see
    `domain.group_labels.member_sections`) makes the head follow the students, not the old name:
    a group inside ONE section gets "Section A" in its head, a group of several sections gets none
    (M.Com tutorial groups are mixed across sections), so the mixed groups of a class are numbered
    1..n together and a section's own groups 1..m. A group missing from `sections` keeps its head."""
    pattern = _PRACTICAL_NAME if kind == "practical" else _TUT_NAME
    rows: list[GroupRow] = []
    by_id: dict[int, Batch] = {}
    fixed: set[str] = set()
    for b in batches:
        m = pattern.match(b.name) if b.is_auto else None
        if m is None:
            fixed.add(b.name)
            continue
        if kind == "practical":
            head = m.group("head") or ""
            n = int(m.group("n") or m.group("m"))
        else:
            head, n = m.group("head"), int(m.group("n"))
        by_id[b.id] = b
        rows.append(
            GroupRow(b.id, head.strip(), n, (b.sort_order, b.id), tuple(sections.get(b.id, ())))
            if sections is not None
            else GroupRow(b.id, head.strip(), n, (b.sort_order, b.id))
        )
    renamed = 0
    for head, keys in plan_heads(rows).items():
        k = 0
        for key in keys:
            while True:
                k += 1
                if kind == "practical":
                    tail = f" G{k}" if head else f"Group {k}"
                else:
                    tail = f" Tut {k}" if head else f"Tut {k}"
                name = f"{head}{tail}"
                if len(name) > 60:
                    name = f"{head[: 60 - len(tail)]}{tail}"
                if name not in fixed:
                    break
            b = by_id[key]
            if b.name != name:
                b.name = name
                renamed += 1
    return renamed


def _match_old(
    plans: list[Plan], old: dict[int, tuple[int, set[Key]]], keys_of: list[set[Key]]
) -> None:
    """Give each new group the old batch it overlaps most (largest overlaps first)."""
    pairs = sorted(
        (
            (len(keys_of[i] & okeys), i, bid)
            for i in range(len(plans))
            for bid, (_mask, okeys) in old.items()
            if keys_of[i] & okeys
        ),
        key=lambda t: (-t[0], t[1], t[2]),
    )
    taken_plan: set[int] = set()
    taken_batch: set[int] = set()
    for _n, i, bid in pairs:
        if i in taken_plan or bid in taken_batch:
            continue
        plans[i].batch_id = bid
        taken_plan.add(i)
        taken_batch.add(bid)


# ---------------------------------------------------------------------------- one component
def _parents(
    ctx: _Ctx,
    cfg: Cfg,
    off: Offering,
    off_mask: int,
    lecture_info: list[tuple[int, list[int], Batch]],
) -> tuple[list[_Parent], bool]:
    """The places groups are made inside: classes, lecture groups or the whole audience. The flag
    says the parents are several classes (then group names carry the class name)."""
    classes = [
        _Parent(ctx.index.cohorts[cid].name, m & off_mask) for cid, m in _class_masks(ctx, off)
    ]
    lectures = [_Parent(b.name, m & off_mask, b.id) for m, _t, b in lecture_info]
    if cfg.mode == "max_size":
        mix = cfg.mix_cohorts if cfg.mix_cohorts is not None else _joined(ctx, off)
        if mix:
            return [_Parent(WHOLE, off_mask)], False
        if cfg.scope == "lecture_batch" and lectures:
            return lectures, False
        return classes, len(classes) > 1
    if cfg.scope == "cohort":
        return classes, False
    return (lectures or [_Parent(WHOLE, off_mask)]), False


def _drop_dead_group_refs(ctx: _Ctx, auto: list[Batch]) -> None:
    """A tutorial group made while its class had only sections points at a hidden "Tutorial parts"
    set, which is dropped once the class gets student codes. Take that part out of its audience, so
    the group still covers its section and the code-based groups reuse it (keeping its teacher
    and its placements) instead of it covering nobody and being deleted."""
    live = {str(i) for i in ctx.index.sets}
    for b in auto:
        terms = (b.audience or {}).get("any") or []
        fixed: list[dict[str, Any]] = []
        changed = False
        for t in terms:
            groups = t.get("groups") or {}
            alive = {k: v for k, v in groups.items() if k in live}
            plain = t.get("sections") and not t.get("combinations")  # a plain group's audience
            if plain and len(alive) != len(groups):
                changed = True
                t = {k: v for k, v in t.items() if k != "groups"} | (
                    {"groups": alive} if alive else {}
                )
            fixed.append(t)
        if changed:
            b.audience = {"any": fixed}


def _sync_component(ctx: _Ctx, comp: Component, off: Offering) -> None:
    session, report = ctx.session, ctx.report
    cfg = resolve(comp)
    batches = list(
        session.scalars(
            select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order, Batch.id)
        )
    )
    auto = [b for b in batches if b.is_auto]
    if _wants_halves(ctx, comp, off):
        _sync_halves(ctx, comp, off, cfg, batches)
        return
    if _wants_plain_tutorials(ctx, comp, off):
        _sync_plain_tutorials(ctx, comp, off, cfg, batches)
        return
    manual_mask = 0
    for b in batches:
        if not b.is_auto and b.audience:  # a blank manual batch covers nobody in particular
            manual_mask |= _mask_of(ctx, b, off)
    off_mask = evaluate(ctx.index, off.audience)
    members, problems, waiting = _members(
        ctx, off_mask, frozenset(elective_guess_cohorts(ctx.index, off.audience))
    )
    report.waiting.extend(w for w in waiting if w not in report.waiting)
    if problems:
        report.problems.extend(p for p in problems if p not in report.problems)
        return  # leave the groups as they are until the data is fixed
    # a class that is still waiting for its student codes has no groups yet: any old ones go
    members = [m for m in members if not m.mask & manual_mask]
    asked = {
        e.lower() for t in (off.audience or {}).get("any") or [] for e in t.get("electives") or ()
    }
    own = frozenset(e for m in members for e in m.electives if e.lower() in asked)
    lecture_info = [
        (_mask_of(ctx, b, off), batch_teacher_ids(session, b.id), b)
        for b in _lecture_batches(session, off)
    ]
    parents, class_named = _parents(ctx, cfg, off, off_mask, lecture_info)

    _drop_dead_group_refs(ctx, auto)
    keys_of: dict[int, tuple[int, set[Key]]] = {}
    for b in auto:
        bmask = _mask_of(ctx, b, off)
        keys_of[b.id] = (bmask, {m.key for m in members if m.mask & bmask})
    by_id = {b.id: b for b in auto}
    owner: dict[int, int] = {}  # existing auto batch -> index of the parent it belongs to
    for bid, (bmask, ks) in keys_of.items():
        best = max(range(len(parents)), key=lambda j: (_overlap(bmask, parents[j].mask), -j))
        if ks and _overlap(bmask, parents[best].mask):
            owner[bid] = best

    # ---- plan the groups, parent by parent
    planned: list[tuple[Plan, _Parent]] = []
    for pi, parent in enumerate(parents):
        pm = [m for m in members if m.mask & parent.mask]
        if not pm:
            continue
        pkeys = {m.key for m in pm}
        mine = {bid: keys_of[bid] for bid, j in owner.items() if j == pi}
        if cfg.mode == "max_size":
            cap = cfg.max_size or ctx.tutorial_max
            later = [m for m in pm if ctx.lectures_with.get(m.cohort_id) is not None]
            if ctx.rebuild or (not mine and later and len(later) < len(pm)):
                # a fresh build: the 2-year class first, the later-admitted 1-year class after it
                plans = (
                    pack_priority([m for m in pm if m not in later], later, cap, own)
                    if later and len(later) < len(pm)
                    else [Plan(g) for g in pack(pm, cap, own)]
                )
                _match_old(plans, mine, [{m.key for m in p.members} for p in plans])
            else:
                existing = [(bid, sorted(ks)) for bid, (_mk, ks) in sorted(mine.items())]
                plans = reconcile(pm, cap, existing, own)
        else:
            same = [bid for bid in sorted(mine) if by_id[bid].chain_group == parent.label]
            held = [keys_of[bid][1] for bid in same]
            exact = (
                not ctx.rebuild
                and len(same) == cfg.parts
                and set().union(*held) == pkeys
                and sum(len(h) for h in held) == len(pkeys)
            )
            if exact:
                by_key = {m.key: m for m in pm}
                plans = [
                    Plan([by_key[k] for k in sorted(h)], bid)
                    for bid, h in zip(same, held, strict=True)
                ]
            else:
                plans = [Plan(g) for g in split_parts(pm, cfg.parts, own)]
                _match_old(
                    plans,
                    {bid: keys_of[bid] for bid in same},
                    [{m.key for m in p.members} for p in plans],
                )
        planned.extend((p, parent) for p in plans)

    # ---- write the batches
    used: set[int] = set()
    sort = max((b.sort_order for b in batches if not b.is_auto), default=-1) + 1
    kept = {p.batch_id for p, _pa in planned if p.batch_id is not None}
    names = [b.name for b in batches if not b.is_auto or b.id in kept]  # the old ones go
    for plan, parent in planned:
        b = by_id.get(plan.batch_id) if plan.batch_id is not None else None
        created = b is None
        if b is None:
            if comp.kind == "practical":
                prefix = "Group" if parent.label == WHOLE else f"{parent.label} G"
                n = 1
                sep = " " if prefix == "Group" else ""
                while f"{prefix}{sep}{n}" in names:
                    n += 1
                name = f"{prefix}{sep}{n}"
            else:
                head = f"{parent.label} " if class_named else ""
                name = _free_name(names, f"{head}Tut")
            name = name[:60]
            names.append(name)
            b = Batch(component_id=comp.id, name=name, periods_per_week=cfg.periods, is_auto=True)
            session.add(b)
            session.flush()
            by_id[b.id] = b
            report.created += 1
        used.add(b.id)
        wanted: dict[str, Any] = {
            "audience": audience_of(ctx.table, plan.members),
            "is_auto": True,
            "periods_per_week": cfg.periods,
            "block_pattern": cfg.block_pattern,
            "teaching_mode": "co_teach",
            "chain_group": parent.label if cfg.mode == "parts" else "",
            "sort_order": sort,
        }
        sort += 1
        touched = False
        for attr, value in wanted.items():
            if getattr(b, attr) != value:
                setattr(b, attr, value)
                touched = True
        mask = 0
        for m in plan.members:
            mask |= m.mask
        new_teachers = _teachers_for(ctx, cfg, b, mask, parent, lecture_info)
        if new_teachers != batch_teacher_ids(session, b.id):
            for row in session.scalars(select(BatchTeacher).where(BatchTeacher.batch_id == b.id)):
                session.delete(row)
            session.flush()
            for pos, tid in enumerate(new_teachers):
                session.add(BatchTeacher(batch_id=b.id, teacher_id=tid, position=pos))
            touched = True
        for tid in new_teachers:
            ctx.load[tid] += cfg.periods
        if touched and not created:
            report.changed += 1
        session.flush()
        sync_batch(session, ctx.index, off, b)
    for b in auto:
        if b.id not in used:
            session.delete(b)
            report.removed += 1
    session.flush()
    report.groups += len(planned)


# ---------------------------------------------------------------------------- practical halves
# A plain class (sections only: no student codes, no tracks, no hand-made practical groups) cannot
# use code-based groups. Its automatic practicals are cut in two instead: every section is split
# once, class-wide, into "Group A" and "Group B" (a hidden `local_split` set), whatever the size,
# and each practical becomes one batch per lecture group and half. The halves are the same
# students in every course, so a student's lab periods line up from one course to the next.
def _is_plain(ctx: _Ctx, cohort_id: int) -> bool:
    cohort = ctx.index.cohorts[cohort_id]
    if cohort_id in ctx.tracked:
        return False
    return not any(gs.kind in ("combinations", "practical", "track") for gs in cohort.group_sets)


def _offering_classes(ctx: _Ctx, off: Offering) -> list[int]:
    return [cid for cid, _mask in _class_masks(ctx, off)]


def _wants_halves(ctx: _Ctx, comp: Component, off: Offering) -> bool:
    """A practical with automatic groups in "parts" mode, whose classes are all plain."""
    if comp.kind != "practical" or resolve(comp).mode != "parts":
        return False
    ids = _offering_classes(ctx, off)
    return bool(ids) and all(c in ctx.index.cohorts and _is_plain(ctx, c) for c in ids)


def halves_set_id(ctx: _Ctx, cohort_id: int) -> int | None:
    for gs in ctx.index.cohorts[cohort_id].group_sets:
        if gs.kind == "local_split" and gs.name == HALVES:
            return gs.id
    return None


def _sync_halves_sets(ctx: _Ctx, everything: list[tuple[Component, Offering]]) -> None:
    """Create the hidden halves set for every plain class that has an automatic practical, and
    drop it from a class that no longer needs it."""
    session = ctx.session
    wanted: set[int] = set()
    for comp, off in everything:
        if _wants_halves(ctx, comp, off):
            wanted.update(_offering_classes(ctx, off))
    rows = list(
        session.scalars(
            select(GroupSet)
            .join(Cohort, GroupSet.cohort_id == Cohort.id)
            .where(Cohort.term_id == ctx.term_id, GroupSet.kind == "local_split")
        )
    )
    have = {gs.cohort_id: gs for gs in rows if gs.name == HALVES}
    changed = False
    for cid in sorted(wanted):
        if cid in have:
            continue
        gs = GroupSet(
            cohort_id=cid,
            name=HALVES,
            kind="local_split",
            scope="whole_class",
            is_hidden=True,
            applies_to={"any": [{"cohort": cid}]},
        )
        session.add(gs)
        session.flush()
        for i, name in enumerate(HALF_NAMES, start=1):
            session.add(Group(group_set_id=gs.id, name=name, sort_order=i))
        changed = True
    for cid, gs in have.items():
        if cid not in wanted:
            session.delete(gs)
            changed = True
    if changed:
        session.flush()
        ctx.refresh()


def _half_audience(ctx: _Ctx, parent: dict[str, Any], half: str) -> dict[str, Any]:
    terms: list[dict[str, Any]] = []
    for term in parent.get("any") or []:
        cid = term.get("cohort")
        sid = (
            halves_set_id(ctx, int(cid))
            if cid is not None and int(cid) in ctx.index.cohorts
            else None
        )
        if sid is None:
            continue
        groups = {**(term.get("groups") or {}), str(sid): [half]}
        terms.append({**term, "groups": groups})
    return {"any": terms}


def _sync_halves(ctx: _Ctx, comp: Component, off: Offering, cfg: Cfg, batches: list[Batch]) -> None:
    """Group A and Group B for each lecture group (or the whole audience) of a plain class; one
    group each when the practical is set to 1 group."""
    session, report = ctx.session, ctx.report
    lecture_info = [
        (_mask_of(ctx, b, off), batch_teacher_ids(session, b.id), b)
        for b in _lecture_batches(session, off)
    ]
    parents: list[tuple[str, dict[str, Any], int | None]] = [
        (b.name, batch_audience(b, off), b.id) for _m, _t, b in lecture_info
    ] or [(WHOLE, off.audience or {}, None)]
    auto = {b.name: b for b in batches if b.is_auto}
    sort = max((b.sort_order for b in batches if not b.is_auto), default=-1) + 1
    used: set[int] = set()
    planned = 0
    one = cfg.parts == 1  # the office chose not to divide: one group per lecture group
    for label, parent_audience, lecture_id in parents:
        if elective_guess_cohorts(ctx.index, parent_audience):
            continue  # an elective nobody has numbers for: its groups wait for the numbers
        for half in ("",) if one else HALF_NAMES:
            audience = parent_audience if one else _half_audience(ctx, parent_audience, half)
            mask = evaluate(ctx.index, audience)
            if not mask:
                continue
            if one:
                name = "Group 1" if label == WHOLE else f"{label} G1"
            else:
                name = half if label == WHOLE else f"{label} {half}"
            name = name[:60]
            b = auto.get(name)
            created = b is None
            if b is None:
                b = Batch(
                    component_id=comp.id, name=name, periods_per_week=cfg.periods, is_auto=True
                )
                session.add(b)
                session.flush()
                auto[name] = b
                report.created += 1
            used.add(b.id)
            wanted: dict[str, Any] = {
                "audience": audience,
                "is_auto": True,
                "periods_per_week": cfg.periods,
                "block_pattern": cfg.block_pattern,
                "teaching_mode": "co_teach",
                "chain_group": label,
                "sort_order": sort,
            }
            sort += 1
            touched = False
            for attr, value in wanted.items():
                if getattr(b, attr) != value:
                    setattr(b, attr, value)
                    touched = True
            parent = _Parent(label, mask, lecture_id)
            new_teachers = _teachers_for(ctx, cfg, b, mask, parent, lecture_info)
            if new_teachers != batch_teacher_ids(session, b.id):
                for row in session.scalars(
                    select(BatchTeacher).where(BatchTeacher.batch_id == b.id)
                ):
                    session.delete(row)
                session.flush()
                for pos, tid in enumerate(new_teachers):
                    session.add(BatchTeacher(batch_id=b.id, teacher_id=tid, position=pos))
                touched = True
            for tid in new_teachers:
                ctx.load[tid] += cfg.periods
            if touched and not created:
                report.changed += 1
            session.flush()
            sync_batch(session, ctx.index, off, b)
            planned += 1
    for b in batches:
        if b.is_auto and b.id not in used:
            session.delete(b)
            report.removed += 1
    session.flush()
    report.groups += planned


# ---------------------------------------------------------------------------- plain tutorials
# A plain class (sections only: no student codes, no tracks, no hand-made groups) cannot use
# code-based tutorial groups either. Each section is cut instead into as few equal parts as keep
# every group within the size limit (a section at or under the limit is one group, no cut). The
# cut is a hidden `local_split` set per number of parts ("Tutorial parts 3") that every course of
# the class reuses, so "Tut 1" is the same students in each course. Groups never mix sections.
# Offerings that pick students by elective, code or track keep the code-based path.
def _is_plain_tut(ctx: _Ctx, cohort_id: int) -> bool:
    """Sections only: no tracks, no codes or other groups, and no subject totals waiting for the
    student codes (such a class keeps the code-based path and waits for them)."""
    cohort = ctx.index.cohorts[cohort_id]
    return (
        cohort_id not in ctx.tracked
        and not cohort.elective_totals
        and all(gs.kind == "local_split" for gs in cohort.group_sets)
    )


def _wants_plain_tutorials(ctx: _Ctx, comp: Component, off: Offering) -> bool:
    """An automatic tutorial (by size) whose students are whole sections of plain classes. An
    explicit `mix_cohorts: true` on the component keeps the code-based path (groups mixed across
    the classes that sit together)."""
    cfg = resolve(comp)
    if comp.kind != "tutorial" or cfg.mode != "max_size" or cfg.mix_cohorts is True:
        return False
    terms = (off.audience or {}).get("any") or []
    if not terms or any(t.get(k) for t in terms for k in ("electives", "combinations", "tracks")):
        return False
    ids = _offering_classes(ctx, off)
    if not ids or not all(c in ctx.index.cohorts and _is_plain_tut(ctx, c) for c in ids):
        return False
    manual = ctx.session.scalars(
        select(Batch).where(Batch.component_id == comp.id, Batch.is_auto.is_(False))
    )
    return not any(b.audience for b in manual)  # hand-made tutorial groups: left to the old path


def _parts_needed(sizes: list[float], cap: int) -> int:
    """The fewest parts a section's units can be cut into with every part group within `cap`,
    counted exactly as the cut will share the students out."""
    total = sum(sizes)
    if total <= cap + 1e-9:
        return 1
    k = max(2, math.ceil(total / cap - 1e-9))
    while (
        k < 500
        and max(sum(cut[j] for cut in balanced_parts(sizes, k)) for j in range(k)) > cap + 1e-9
    ):
        k += 1
    return k


def _plain_plan(
    ctx: _Ctx, everything: list[tuple[Component, Offering]]
) -> dict[tuple[int, int, str], int]:
    """(component, class, section) -> parts, for every plain tutorial, from the sizes the sections
    have before any tutorial cut."""
    wanting = [(c, o) for c, o in everything if _wants_plain_tutorials(ctx, c, o)]
    if not wanting:
        return {}
    base = compile_units(
        [
            replace(
                c, group_sets=tuple(g for g in c.group_sets if not g.name.startswith(TUT_PARTS))
            )
            for c in ctx.index.cohorts.values()
        ]
    )
    out: dict[tuple[int, int, str], int] = {}
    for comp, off in wanting:
        cap = resolve(comp).max_size or ctx.tutorial_max
        sizes: dict[tuple[int, str], list[float]] = defaultdict(list)
        for u in base.units_in(evaluate(base, off.audience)):
            sizes[(u.cohort_id, base.sections[u.section_id].name)].append(u.doc_size)
        for (cid, section), zs in sizes.items():
            if sum(zs) > 0:
                out[(comp.id, cid, section)] = _parts_needed(zs, cap)
    _one_cut_per_section(ctx, base, out)
    return out


def _one_cut_per_section(ctx: _Ctx, base: UnitIndex, plan: dict[tuple[int, int, str], int]) -> None:
    """Every course of a section is cut into the same number of parts: the most any of them
    needs. Two different cuts of one section would multiply (3 x 4 = 12 pieces). A class whose
    cut would still pass the units limit is not cut at all (one group per section)."""
    ctx.cut_notes = {}
    ks: dict[tuple[int, str], set[int]] = defaultdict(set)
    for (_comp, cid, section), k in plan.items():
        ks[(cid, section)].add(k)
    top = {key: max(v) for key, v in ks.items()}
    for (cid, section), found in sorted(ks.items()):
        if len(found) > 1:
            name = ctx.index.cohorts[cid].name
            sizes = ", ".join(str(k) for k in sorted(found))
            ctx.cut_notes.setdefault(cid, []).append(
                msg(
                    "g_parts_differ",
                    section=section,
                    cls=name,
                    sizes=sizes,
                    top=top[(cid, section)],
                )
            )
    for key in list(plan):
        plan[key] = top[(key[1], key[2])]
    pieces: dict[int, int] = defaultdict(int)
    for u in base.units:
        section = base.sections[u.section_id].name
        pieces[u.cohort_id] += top.get((u.cohort_id, section), 1)
    for cid, n in pieces.items():
        if n > MAX_UNITS_PER_CLASS:
            ctx.cut_notes.setdefault(cid, []).append(
                msg("g_too_many_parts", cls=ctx.index.cohorts[cid].name)
            )
            for key in list(plan):
                if key[1] == cid:
                    plan[key] = 1


def _sync_tutorial_parts_sets(ctx: _Ctx, everything: list[tuple[Component, Offering]]) -> bool:
    """Create the hidden "Tutorial parts k" sets the plain tutorials need, drop the others.
    True when the sets changed (the tutorial groups of the class then need rewriting)."""
    session = ctx.session
    ctx.plain_parts = _plain_plan(ctx, everything)
    wanted: dict[tuple[int, int], set[str]] = defaultdict(set)  # (class, k) -> sections
    for (_comp, cid, section), k in ctx.plain_parts.items():
        if k > 1:
            wanted[(cid, k)].add(section)
    rows = list(
        session.scalars(
            select(GroupSet)
            .join(Cohort, GroupSet.cohort_id == Cohort.id)
            .where(Cohort.term_id == ctx.term_id, GroupSet.kind == "local_split")
        )
    )
    have = {(gs.cohort_id, gs.name): gs for gs in rows if gs.name.startswith(TUT_PARTS)}
    changed = False
    keep: set[tuple[int, str]] = set()
    for (cid, k), sections in sorted(wanted.items()):
        name = f"{TUT_PARTS} {k}"
        keep.add((cid, name))
        order = {s.name: i for i, s in enumerate(ctx.index.cohorts[cid].sections)}
        applies = {"any": [{"cohort": cid, "sections": sorted(sections, key=lambda n: order[n])}]}
        gs = have.get((cid, name))
        if gs is None:
            gs = GroupSet(
                cohort_id=cid,
                name=name,
                kind="local_split",
                scope="whole_class",
                is_hidden=True,
                sort_order=1000,  # after the practical halves, so both cut as they are counted
                applies_to=applies,
            )
            session.add(gs)
            session.flush()
            changed = True
        elif gs.applies_to != applies:
            gs.applies_to = applies
            changed = True
        have_groups = {
            g.name: g for g in session.scalars(select(Group).where(Group.group_set_id == gs.id))
        }
        for i in range(1, k + 1):
            if f"Part {i}" not in have_groups:
                session.add(Group(group_set_id=gs.id, name=f"Part {i}", sort_order=i))
                changed = True
        for gname, g in have_groups.items():
            if gname not in {f"Part {i}" for i in range(1, k + 1)}:
                session.delete(g)
                changed = True
    for key, gs in have.items():
        if key not in keep:
            session.delete(gs)
            changed = True
    if changed:
        session.flush()
        ctx.refresh()
    return changed


def _prune_hidden_sets(session: Session, term_id: int) -> None:
    """Drop the hidden halves and tutorial-parts sets of a term that has no automatic component
    left (an import was undone, the last automatic group was switched off or deleted)."""
    rows = session.scalars(
        select(GroupSet)
        .join(Cohort, GroupSet.cohort_id == Cohort.id)
        .where(Cohort.term_id == term_id, GroupSet.kind == "local_split")
    )
    if not any(gs.name == HALVES or gs.name.startswith(TUT_PARTS) for gs in rows):
        return
    ctx = _Ctx(session, term_id, False)
    _sync_halves_sets(ctx, [])
    _sync_tutorial_parts_sets(ctx, [])


def _part_of(audience: dict[str, Any] | None) -> tuple[int, str, int] | None:
    """(class, section, part number) a plain tutorial group stands for, read from its audience;
    None for a group that is not one section (or part of one) of one class."""
    terms = (audience or {}).get("any") or []
    if not terms or any(
        t.get("cohort") is None or len(t.get("sections") or ()) != 1 for t in terms
    ):
        return None
    if len({(t["cohort"], t["sections"][0]) for t in terms}) != 1:
        return None
    parts = {
        int(name.split()[-1])
        for t in terms
        for names in (t.get("groups") or {}).values()
        for name in names
        if name.startswith("Part ") and name.split()[-1].isdigit()
    }
    if len(parts) > 1:
        return None
    return int(terms[0]["cohort"]), str(terms[0]["sections"][0]).lower(), next(iter(parts), 1)


def _plain_audience(ctx: _Ctx, off: Offering, cid: int, section: str, part: tuple[int, str] | None):
    terms: list[dict[str, Any]] = []
    for term in (off.audience or {}).get("any") or []:
        if term.get("cohort") != cid:
            continue
        asked = {x.lower() for x in term.get("sections") or ()}
        if asked and section.lower() not in asked:
            continue
        groups = dict(term.get("groups") or {})
        if part is not None:
            groups[str(part[0])] = [part[1]]
        terms.append({**term, "sections": [section], **({"groups": groups} if groups else {})})
    return {"any": terms}


def _sync_plain_tutorials(
    ctx: _Ctx, comp: Component, off: Offering, cfg: Cfg, batches: list[Batch]
) -> None:
    """One group per section, or per part of a section too big for one group."""
    session, report = ctx.session, ctx.report
    lecture_info = [
        (_mask_of(ctx, b, off), batch_teacher_ids(session, b.id), b)
        for b in _lecture_batches(session, off)
    ]
    wanted: list[
        tuple[int, str, int, dict[str, Any], int]
    ] = []  # class, section, j, audience, mask
    for cid in _offering_classes(ctx, off):
        cohort = ctx.index.cohorts[cid]
        for section in cohort.sections:
            k = ctx.plain_parts.get((comp.id, cid, section.name), 0)
            if not k:
                continue
            set_id = next(
                (
                    gs.id
                    for gs in cohort.group_sets
                    if gs.kind == "local_split" and gs.name == f"{TUT_PARTS} {k}"
                ),
                None,
            )
            for j in range(1, k + 1):
                part = (set_id, f"Part {j}") if k > 1 and set_id is not None else None
                audience = _plain_audience(ctx, off, cid, section.name, part)
                mask = evaluate(ctx.index, audience)
                if mask:
                    wanted.append((cid, section.name, j, audience, mask))
    classes = {w[0] for w in wanted}
    # an existing group is the one for the same class, section and part, whatever it is called now
    # (so adding a section or renaming never deletes a group with its teachers and placements);
    # one that is not recognised that way is found by its name
    by_place: dict[tuple[int, str, int], Batch] = {}
    by_name: dict[str, Batch] = {}
    for b in sorted((b for b in batches if b.is_auto), key=lambda b: (b.sort_order, b.id)):
        place = _part_of(b.audience)
        if place is not None and place not in by_place:
            by_place[place] = b
        else:
            by_name.setdefault(b.name, b)
    sort = max((b.sort_order for b in batches if not b.is_auto), default=-1) + 1
    used: set[int] = set()
    for cid, section, j, audience, mask in wanted:
        head = f"{ctx.index.cohorts[cid].name} " if len(classes) > 1 else ""
        head += f"Section {section} "  # a plain group is always inside one section
        name = f"{head}Tut {j}"[:60]
        b = by_place.pop((cid, section.lower(), j), None) or by_name.pop(name, None)
        created = b is None
        if b is None:
            b = Batch(component_id=comp.id, name=name, periods_per_week=cfg.periods, is_auto=True)
            session.add(b)
            session.flush()
            report.created += 1
        used.add(b.id)
        values: dict[str, Any] = {
            "name": name,
            "audience": audience,
            "is_auto": True,
            "periods_per_week": cfg.periods,
            "block_pattern": cfg.block_pattern,
            "teaching_mode": "co_teach",
            "chain_group": "",
            "sort_order": sort,
        }
        sort += 1
        touched = False
        for attr, value in values.items():
            if getattr(b, attr) != value:
                setattr(b, attr, value)
                touched = True
        parent = _Parent(name, mask)
        new_teachers = _teachers_for(ctx, cfg, b, mask, parent, lecture_info)
        if new_teachers != batch_teacher_ids(session, b.id):
            for row in session.scalars(select(BatchTeacher).where(BatchTeacher.batch_id == b.id)):
                session.delete(row)
            session.flush()
            for pos, tid in enumerate(new_teachers):
                session.add(BatchTeacher(batch_id=b.id, teacher_id=tid, position=pos))
            touched = True
        for tid in new_teachers:
            ctx.load[tid] += cfg.periods
        if touched and not created:
            report.changed += 1
        session.flush()
        sync_batch(session, ctx.index, off, b)
    for b in batches:
        if b.is_auto and b.id not in used:
            session.delete(b)
            report.removed += 1
    session.flush()
    report.groups += len(wanted)


def _plain_state(ctx: _Ctx, comp: Component, off: Offering, cfg: Cfg) -> ComponentState:
    state = ComponentState(
        off.id,
        comp.id,
        comp.kind,
        off.course_id,
        [ctx.index.cohorts[c].name for c in _offering_classes(ctx, off)],
        cfg.mode,
        plain=True,
        notes=[n for c in _offering_classes(ctx, off) for n in ctx.cut_notes.get(c, [])],
    )
    off_mask = evaluate(ctx.index, off.audience)
    count: dict[int, int] = defaultdict(int)
    batches = ctx.session.scalars(
        select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order, Batch.id)
    )
    for b in batches:
        if not b.is_auto and not b.audience:
            continue
        units = ctx.index.units_in(_mask_of(ctx, b, off))
        for u in units:
            count[u.index] += 1
        sections = sorted({ctx.index.sections[u.section_id].name for u in units})
        state.groups.append(
            GroupState(
                b.id,
                b.name,
                round(sum(u.doc_size for u in units)),
                sections,
                batch_teacher_ids(ctx.session, b.id),
                b.is_auto,
            )
        )
    inside = ctx.index.units_in(off_mask)
    state.missing = sorted(
        {ctx.index.sections[u.section_id].name for u in inside if count[u.index] == 0}
    )
    state.doubled = sorted(
        {ctx.index.sections[u.section_id].name for u in inside if count[u.index] > 1}
    )
    return state


def _teachers_for(
    ctx: _Ctx,
    cfg: Cfg,
    batch: Batch,
    mask: int,
    parent: _Parent,
    lecture_info: list[tuple[int, list[int], Batch]],
) -> list[int]:
    have = [t for t in batch_teacher_ids(ctx.session, batch.id) if t in ctx.teacher_ids]
    if cfg.teacher_source == "lecture":
        src = None
        if parent.lecture_batch_id is not None:
            src = next((t for _m, t, b in lecture_info if b.id == parent.lecture_batch_id), None)
        elif lecture_info:
            best = max(lecture_info, key=lambda x: _overlap(x[0], mask))
            src = best[1] if _overlap(best[0], mask) else None
        return list(src or [])
    classes = sorted({k for k in _classes_in(ctx, mask)})
    pool: list[int] = []
    for cid in classes:
        pool.extend(cfg.teacher_pool.get(str(cid), []))
    if not pool:
        pool = list(cfg.teacher_pool.get("all", []))
    pool = [t for t in dict.fromkeys(pool) if t in ctx.teacher_ids]
    if have and (not pool or all(t in pool for t in have)):
        return have  # a hand-picked teacher stays while still on the list
    if not pool:
        return []
    avoid = {t for m, ts, _b in lecture_info if m & mask for t in ts}
    chosen = choose_teacher(pool, avoid, ctx.load, ctx.limits, cfg.periods)
    return [chosen] if chosen is not None else []


def _classes_in(ctx: _Ctx, mask: int) -> set[int]:
    return {u.cohort_id for u in ctx.index.units_in(mask)}


# ---------------------------------------------------------------------------- the entry points
def _work(session: Session, term_id: int) -> list[tuple[Component, Offering]]:
    rows = session.execute(
        select(Component, Offering)
        .join(Offering, Component.offering_id == Offering.id)
        .where(Offering.term_id == term_id)
        .order_by(Offering.id, Component.sort_order, Component.id)
    ).all()
    return [(c, o) for c, o in rows if c.auto_group]


def _renumber_component(ctx: _Ctx, comp: Component, off: Offering) -> None:
    """Every sync ends with the names of the component's automatic groups starting at 1, and with
    a section in the name only for a group whose students all sit in one section."""
    batches = list(ctx.session.scalars(select(Batch).where(Batch.component_id == comp.id)))
    sections = {
        b.id: member_sections(ctx.index, _mask_of(ctx, b, off)) for b in batches if b.is_auto
    }
    n = renumber_auto_groups(batches, comp.kind, sections)
    if n:
        ctx.report.changed += n
        ctx.session.flush()


def rename_groups(session: Session, term_id: int, component_ids: Iterable[int]) -> int:
    """Rename the automatic groups of these components after their students moved (a regroup):
    a group that is now inside one section (or in several) takes the name that says so. Names
    only; returns how many were renamed."""
    ctx = _Ctx(session, term_id, False)
    for comp_id in sorted(set(component_ids)):
        comp = session.get(Component, comp_id)
        off = session.get(Offering, comp.offering_id) if comp is not None else None
        if comp is not None and off is not None:
            _renumber_component(ctx, comp, off)
    return ctx.report.changed


def sync_term(
    session: Session, term_id: int, rebuild: bool = False, only_offering: int | None = None
) -> SyncReport:
    """Build (or rebuild) the automatic groups of a term. Safe to repeat."""
    everything = _work(session, term_id)
    term = session.get(Term, term_id)
    if not everything:
        if term is None or term.status != "archived":
            _prune_hidden_sets(session, term_id)
        return SyncReport()
    if term is not None and term.status == "archived":
        raise AppError(409, "read_only", msg("term_archived"))
    work = [(c, o) for c, o in everything if only_offering in (None, o.id)]
    ctx = _Ctx(session, term_id, rebuild)
    in_work = {c.id for c, _o in work}
    # teacher load: everyone's fixed teaching, plus automatic groups we are not rebuilding now
    for b, c, _o in session.execute(
        select(Batch, Component, Offering)
        .join(Component, Batch.component_id == Component.id)
        .join(Offering, Component.offering_id == Offering.id)
        .where(Offering.term_id == term_id)
    ).all():
        if b.is_auto and c.id in in_work:
            continue
        for tid in batch_teacher_ids(session, b.id):
            ctx.load[tid] += b.periods_per_week
    for t in session.scalars(select(Teacher)):
        if t.max_periods_week is not None and t.max_periods_week_strength == "must":
            ctx.limits[t.id] = t.max_periods_week
    _cut_big_codes(ctx, work, everything)
    _sync_halves_sets(ctx, everything)
    if _sync_tutorial_parts_sets(ctx, everything) and only_offering is not None:
        # the cut of a class changed: the other plain tutorials of its classes must follow in the
        # same call, or their groups would point at sets that are gone
        mine = {c for _comp, off in work for c in _offering_classes(ctx, off)}
        have = {c.id for c, _o in work}
        for comp, off in everything:
            if (
                comp.id not in have
                and _wants_plain_tutorials(ctx, comp, off)
                and mine & set(_offering_classes(ctx, off))
            ):
                work.append((comp, off))
                for b in session.scalars(select(Batch).where(Batch.component_id == comp.id)):
                    if b.is_auto:  # its load was counted as fixed: it is rebuilt now
                        for tid in batch_teacher_ids(session, b.id):
                            ctx.load[tid] -= b.periods_per_week
    for comp, off in work:
        _sync_component(ctx, comp, off)
        _renumber_component(ctx, comp, off)
    session.flush()
    return ctx.report


def sync_offering(session: Session, offering: Offering) -> SyncReport:
    return sync_term(session, offering.term_id, only_offering=offering.id)


# ---------------------------------------------------------------------------- inspection
@dataclass
class GroupState:
    batch_id: int
    name: str
    size: int
    codes: list[str]
    teacher_ids: list[int]
    is_auto: bool


@dataclass
class ComponentState:
    offering_id: int
    component_id: int
    kind: str
    course_id: int
    classes: list[str]
    mode: str
    groups: list[GroupState] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # codes in no group
    doubled: list[str] = field(default_factory=list)  # codes in two groups
    problems: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)
    plain: bool = False  # sections only: `missing` and `doubled` then name sections, not codes
    notes: list[str] = field(default_factory=list)  # plain sentences that are not problems


def _halves_state(ctx: _Ctx, comp: Component, off: Offering, cfg: Cfg) -> ComponentState:
    state = ComponentState(
        off.id,
        comp.id,
        comp.kind,
        off.course_id,
        [ctx.index.cohorts[c].name for c in _offering_classes(ctx, off)],
        "halves",
    )
    batches = ctx.session.scalars(
        select(Batch).where(Batch.component_id == comp.id).order_by(Batch.sort_order, Batch.id)
    )
    for b in batches:
        if not b.is_auto and not b.audience:
            continue
        units = ctx.index.units_in(_mask_of(ctx, b, off))
        sections = sorted({ctx.index.sections[u.section_id].name for u in units})
        state.groups.append(
            GroupState(
                b.id,
                b.name,
                round(sum(u.doc_size for u in units)),
                sections,
                batch_teacher_ids(ctx.session, b.id),
                b.is_auto,
            )
        )
    return state


def inspect_term(session: Session, term_id: int) -> list[ComponentState]:
    """What the automatic groups look like now, and which codes are in no group or in two."""
    work = _work(session, term_id)
    if not work:
        return []
    ctx = _Ctx(session, term_id, False)
    ctx.plain_parts = _plain_plan(ctx, work)  # also says where one cut could not be kept apart
    out: list[ComponentState] = []
    for comp, off in work:
        cfg = resolve(comp)
        if _wants_halves(ctx, comp, off):
            out.append(_halves_state(ctx, comp, off, cfg))
            continue
        if _wants_plain_tutorials(ctx, comp, off):
            out.append(_plain_state(ctx, comp, off, cfg))
            continue
        members, problems, waiting = _members(
            ctx,
            evaluate(ctx.index, off.audience),
            frozenset(elective_guess_cohorts(ctx.index, off.audience)),
        )
        state = ComponentState(
            off.id,
            comp.id,
            comp.kind,
            off.course_id,
            [ctx.index.cohorts[c].name for c, _m in _class_masks(ctx, off)],
            cfg.mode,
            problems=problems,
            waiting=waiting,
        )
        batches = list(
            session.scalars(
                select(Batch)
                .where(Batch.component_id == comp.id)
                .order_by(Batch.sort_order, Batch.id)
            )
        )
        count: dict[Key, int] = defaultdict(int)
        for b in batches:
            if not b.is_auto and not b.audience:
                continue
            bmask = _mask_of(ctx, b, off)
            inside = [m for m in members if m.mask & bmask]
            for m in inside:
                count[m.key] += 1
            state.groups.append(
                GroupState(
                    b.id,
                    b.name,
                    sum(m.size for m in inside),
                    sorted({m.code + (f" ({m.key[2]})" if m.key[2] else "") for m in inside}),
                    batch_teacher_ids(session, b.id),
                    b.is_auto,
                )
            )
        state.missing = sorted({m.code for m in members if count[m.key] == 0})
        state.doubled = sorted({m.code for m in members if count[m.key] > 1})
        out.append(state)
    return out


# ---------------------------------------------------------------------------- split unplaced
def split_unplaced(session: Session, version: Version, actor: User) -> SplitReport:
    """Break up automatic tutorial groups that could not be placed, so each piece sits where all
    its students are free. Draft versions only. A code with no free period at all is reported by
    name and never placed in a clash."""
    from saarini.services.issues import placed_rows
    from saarini.services.model_cache import get_compiled

    if version.status != "draft":
        raise AppError(409, "read_only", msg("version_published"))
    report = SplitReport()
    model, index = get_compiled(session, version.term_id)
    placed = {p.session_id: p for p in placed_rows(session, version.id)}
    todo = sorted(
        (
            s
            for s in model.sessions.values()
            if s.id not in placed and s.auto_group and s.kind == "tutorial"
        ),
        key=lambda s: (s.headcount, s.id),  # hardest first: fewest members
    )
    stuck: set[str] = set()
    done: set[int] = set()
    for s in todo:
        if s.batch_id in done:
            report.still_unplaced += 1
            continue
        done.add(s.batch_id)
        batch = session.get(Batch, s.batch_id)
        comp = session.get(Component, batch.component_id) if batch else None
        off = session.get(Offering, comp.offering_id) if comp else None
        if batch is None or comp is None or off is None:
            continue
        members, table = members_in(index, s.mask)
        if not members:  # a plain class's group (cut by sections): left as it is
            report.still_unplaced += 1
            continue
        groups, lost = split_by_free_slots(model, placed.values(), s.id, members)
        stuck.update(m.code for m in lost)
        if not groups:
            report.still_unplaced += 1
            continue
        cfg = resolve(comp)
        taken = [
            b.name for b in session.scalars(select(Batch).where(Batch.component_id == comp.id))
        ]
        for n, (start, ms) in enumerate(groups):
            target = batch
            if n:
                name = _free_name(taken, "Tut")
                taken.append(name)
                target = Batch(
                    component_id=comp.id,
                    name=name,
                    periods_per_week=cfg.periods,
                    block_pattern=cfg.block_pattern,
                    teaching_mode="co_teach",
                    is_auto=True,
                    sort_order=batch.sort_order + n,
                    updated_by=actor.id,
                )
                session.add(target)
                session.flush()
                report.new_groups += 1
                for pos, tid in enumerate(batch_teacher_ids(session, batch.id)):
                    session.add(BatchTeacher(batch_id=target.id, teacher_id=tid, position=pos))
            target.audience = audience_of(table, ms)
            target.updated_by = actor.id
            session.flush()
            rows = sync_batch(session, index, off, target)
            row = next((r for r in rows if r.id == s.id), rows[0] if rows else None)
            if row is not None and _place_somewhere(
                session, version, placed, row, start, target, cfg, actor
            ):
                report.placed += 1
            else:
                report.still_unplaced += 1
        model, index = get_compiled(session, version.term_id)
    report.stuck_codes = sorted(stuck)
    if stuck:
        report.messages.append(msg("g_stuck", codes=", ".join(report.stuck_codes)))
    return report


def _place_somewhere(
    session: Session,
    version: Version,
    placed: dict[int, Placed],
    row: SessionRow,
    start: tuple[int, int],
    batch: Batch,
    cfg: Cfg,
    actor: User,
) -> bool:
    """Place at the best start if its teacher and a hall are free there; else at any other time
    all its students are free and the same holds; last, at the best start with another teacher
    from the pool (or TBA)."""
    from saarini.services.model_cache import get_compiled

    if _place(session, version, placed, row, start, batch, cfg, actor, lenient=False):
        return True
    model, _index = get_compiled(session, version.term_id)
    s = model.sessions.get(row.id)
    if s is not None:
        busy: dict[tuple[int, int], int] = {}
        for pid, p in placed.items():
            o = model.sessions.get(pid)
            if o is None or o.id == s.id:
                continue
            for c in model.cells_of(p.day, p.start, o.duration):
                busy[c] = busy.get(c, 0) | o.mask
        probe = replace(s, pin=None, hall_optional=True)
        for alt in model.candidate_starts(probe):
            if alt == start:
                continue
            if any(busy.get(c, 0) & s.mask for c in model.cells_of(alt[0], alt[1], s.duration)):
                continue
            if _place(session, version, placed, row, alt, batch, cfg, actor, lenient=False):
                return True
    return _place(session, version, placed, row, start, batch, cfg, actor, lenient=True)


def _place(
    session: Session,
    version: Version,
    placed: dict[int, Placed],
    row: SessionRow,
    start: tuple[int, int],
    batch: Batch,
    cfg: Cfg,
    actor: User,
    lenient: bool,
) -> bool:
    """Put one new session at `start`: keep the batch's teacher if free there (a lenient try
    may take a free teacher from the pool, else leave it TBA); a hall only if the session needs
    one. Returns False, changing nothing, when it does not fit."""
    from saarini.services.model_cache import get_compiled

    model, index = get_compiled(session, version.term_id)
    s = model.sessions.get(row.id)
    if s is None:
        return False
    day, period = start
    cells = set(model.cells_of(day, period, s.duration))
    busy_teachers: set[int] = set()
    busy_halls: set[int] = set()
    for pid, p in placed.items():
        o = model.sessions.get(pid)
        if (
            o is not None
            and o.id != s.id
            and cells & set(model.cells_of(p.day, p.start, o.duration))
        ):
            busy_teachers.update(o.teacher_ids)
            if p.hall_id is not None:
                busy_halls.add(p.hall_id)
    if set(s.teacher_ids) & busy_teachers and not lenient:
        return False

    hall: int | None = None
    if s.needs_hall and not s.hall_optional:
        hall = _pick_hall(model, s, busy_halls, cells)
        if hall is None:
            return False
    if set(s.teacher_ids) & busy_teachers:
        pool = [
            t
            for ids in cfg.teacher_pool.values()
            for t in ids
            if t in model.teachers and t not in busy_teachers
        ]
        chosen = _swap_teacher(model, list(dict.fromkeys(pool)), hall, cfg.periods)
        if hall is not None:
            # The new teacher may not be ticked for a hall kept for extra tutorials: look at the
            # hall again with the swapped session before anything is changed.
            swapped = replace(s, teacher_ids=(chosen,) if chosen is not None else ())
            hall = _pick_hall(model, swapped, busy_halls, cells)
            if hall is None:
                return False
        for r in session.scalars(select(BatchTeacher).where(BatchTeacher.batch_id == batch.id)):
            session.delete(r)
        session.flush()
        if chosen is not None:
            session.add(BatchTeacher(batch_id=batch.id, teacher_id=chosen, position=0))
        session.flush()
        sync_batch(session, index, _offering_of(session, batch), batch)
        model, index = get_compiled(session, version.term_id)
        s = model.sessions[row.id]
    session.add(
        Placement(
            version_id=version.id,
            session_id=row.id,
            day=day,
            start_period=period,
            hall_id=hall,
            source="solver",
            updated_by=actor.id,
        )
    )
    session.flush()
    placed[row.id] = Placed(row.id, day, period, hall)
    return True


def _pick_hall(
    model: TimetableModel, s: SessionInfo, busy_halls: set[int], cells: set[Cell]
) -> int | None:
    """The smallest allowed free hall that fits (if none fits, the largest); None if no hall."""
    options = [
        h
        for h in model.candidate_halls(s)
        if h not in busy_halls and not any(c in model.halls[h].unavailable for c in cells)
    ]
    if not options:
        return None
    return min(options, key=lambda h: (*hall_fit_order(model.halls[h].capacity, s.headcount), h))


def _swap_teacher(
    model: TimetableModel, pool: Sequence[int], hall: int | None, periods: int
) -> int | None:
    """A pool teacher for a session whose own teacher is busy. In a hall kept for extra tutorials
    only teachers who are ticked for it are preferred; None means TBA."""
    prefer = None
    if hall is not None and model.halls[hall].reserved:
        prefer = {t for t in pool if model.teachers[t].reserved_ok}
    return choose_teacher(pool, (), {}, None, periods, prefer)


def _offering_of(session: Session, batch: Batch) -> Offering:
    comp = session.get(Component, batch.component_id)
    off = session.get(Offering, comp.offering_id) if comp else None
    if off is None:
        raise LookupError("offering")
    return off
