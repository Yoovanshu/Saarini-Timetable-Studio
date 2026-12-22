"""Student units and audiences (spec section 8): the heart of clash-free electives.

PURE. A class (cohort) is split into student units: the smallest sets of students who always sit
together (one group from every group set that applies to a section). Units of the whole term are
numbered, and an audience compiles to a bitset of units (a Python int). Two sessions clash for
students if and only if their bitsets intersect.

An elective that nobody has said anything about (no student codes and no subject totals in its
class) is open to the WHOLE class: any student may choose it, so its audience (`evaluate`) is every
student of the class and it is kept off every compulsory course (`elective_guess_cohorts`,
`planned_headcount`). Two such electives may share a time, though: nobody knows which pairs a
student takes, and real students choose a few and meet side by side in common slots. That is
written down with stand-in units (`Echo`): the clash view of an audience (`evaluate_clash`, what a
session's `mask` in the timetable model holds) gives every compulsory session its students AND a
stand-in of each of them for every elective of the class, and an elective only the stand-ins of its
own key, so compulsory and elective meet in a stand-in, two electives never do.

Audience expression: {"any": [term, ...]} where a term is
  {"cohort": id, "sections": [names], "groups": {set_id: [names]}, "electives": [keys],
   "combinations": [codes], "tracks": ["T1", ...]}
Filters inside a term are ANDed; values inside one filter are ORed; a missing filter means no
restriction. Local splits (hidden "local_split" sets) refine only the units inside their
`applies_to` audience into N parts.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import product
from typing import Any

COMBINATION_KINDS = ("combinations",)
BASKET_KINDS = ("elective_basket",)


@dataclass(frozen=True)
class SectionDef:
    id: int
    name: str
    strength: int  # every student of the section, other colleges' students included
    outside: int = 0  # of those, from other colleges: lectures only, never in a DOC tutorial


@dataclass(frozen=True)
class GroupDef:
    id: int
    name: str
    section_id: int | None  # None for whole-class sets
    strength: int | None  # the total, other colleges' students included
    electives: tuple[str, ...] = ()
    track: str | None = None  # T1 | T2 | T3 on a combination code (not a group set)
    outside: int = 0  # of the strength, from other colleges (lectures only)


@dataclass(frozen=True)
class GroupSetDef:
    id: int
    name: str
    kind: str  # practical | tutorial | elective_basket | combinations | track | other | local_split
    scope: str  # per_section | whole_class
    groups: tuple[GroupDef, ...]
    applies_to: dict[str, Any] | None = None  # local splits only

    def groups_for(self, section_id: int) -> tuple[GroupDef, ...]:
        if self.scope == "whole_class":
            return self.groups
        return tuple(g for g in self.groups if g.section_id == section_id)


@dataclass(frozen=True)
class CohortDef:
    id: int
    name: str
    strength: int
    sections: tuple[SectionDef, ...]
    group_sets: tuple[GroupSetDef, ...] = ()
    elective_totals: tuple[tuple[str, int], ...] = ()  # (elective key, students enrolled)
    elective_keys: tuple[str, ...] = ()  # every elective the class offers, with or without a total


@dataclass(frozen=True)
class Unit:
    index: int  # bit position in the term
    cohort_id: int
    section_id: int
    groups: tuple[tuple[int, int], ...]  # (group_set_id, group_id)
    size: float  # every student of the unit: lectures and hall sizes count all of them
    estimated: bool
    outside: float = 0.0  # of `size`, the students of other colleges (never in a DOC tutorial)

    @property
    def doc_size(self) -> float:
        """The department's own students: the size a tutorial or practical group counts."""
        return max(0.0, self.size - self.outside)

    def group_in(self, set_id: int) -> int | None:
        for s, g in self.groups:
            if s == set_id:
                return g
        return None


@dataclass(frozen=True)
class Echo:
    """A stand-in for one real unit, for ONE elective of a class that has no student data at all.

    Who takes which elective is unknown, so every student is a possible taker of every elective.
    A compulsory session holds a student's unit AND the stand-ins of that unit for every elective
    of the class; an elective session holds only the stand-ins of its own key. So an elective and a
    compulsory course of the same students always share a stand-in (a clash), while two electives
    never do (they may sit in the same period). A stand-in copies its unit's size, class and
    rules; its bit is numbered after every real unit."""

    index: int  # bit position in the term
    cohort_id: int
    unit: int  # the real unit it stands in for
    key: str  # the elective key, lower case


@dataclass
class UnitIndex:
    """All units of a term plus lookups needed to evaluate audiences."""

    units: list[Unit]
    cohorts: dict[int, CohortDef]
    groups: dict[int, GroupDef] = field(default_factory=dict)
    sets: dict[int, GroupSetDef] = field(default_factory=dict)
    sections: dict[int, SectionDef] = field(default_factory=dict)
    # stand-in units of the electives of a class with no student data at all (see `Echo`); their
    # bit positions follow every real unit, so `units`, `units_in` and `mask` never see them
    echoes: list[Echo] = field(default_factory=list)
    echo_bit: dict[tuple[int, str, int], int] = field(default_factory=dict)  # (class, key, unit)
    echo_keys: dict[int, frozenset[str]] = field(default_factory=dict)  # class -> keys it has
    echo_all: dict[int, int] = field(default_factory=dict)  # real unit -> every stand-in bit of it

    def with_echoes(self, mask: int) -> int:
        """`mask` (real units) plus every stand-in of those units: the clash view of a compulsory
        audience."""
        out = mask
        for u, bits in self.echo_all.items():
            if mask >> u & 1:
                out |= bits
        return out

    def mask(self, units: Iterable[Unit]) -> int:
        m = 0
        for u in units:
            m |= 1 << u.index
        return m

    def cohort_mask(self, cohort_id: int) -> int:
        return self.mask(u for u in self.units if u.cohort_id == cohort_id)

    def units_in(self, mask: int) -> list[Unit]:
        return [u for u in self.units if mask >> u.index & 1]


MAX_UNITS_PER_CLASS = 5000
# a class that would need more stand-ins than this keeps the whole-class audience for its electives
MAX_ECHOES_PER_CLASS = 6000


class TooManyUnits(ValueError):
    pass


def _shares(gs: GroupSetDef, groups: tuple[GroupDef, ...]) -> tuple[dict[int, float], bool]:
    """Share of each group within its set (for one section or the whole class)."""
    known = [g.strength for g in groups]
    if groups and all(s is not None and s > 0 for s in known):
        total = float(sum(known))  # type: ignore[arg-type]
        return {g.id: (g.strength or 0) / total for g in groups}, False
    return {g.id: 1 / len(groups) for g in groups}, True


def compile_units(cohorts: Iterable[CohortDef]) -> UnitIndex:
    """Number every unit of every class. Local splits are applied after the base units."""
    units: list[Unit] = []
    index = UnitIndex(units=units, cohorts={})
    for c in cohorts:
        index.cohorts[c.id] = c
        for gs in c.group_sets:
            index.sets[gs.id] = gs
            for g in gs.groups:
                index.groups[g.id] = g
        for s in c.sections:
            index.sections[s.id] = s
        base_sets = [gs for gs in c.group_sets if gs.kind != "local_split"]
        cohort_units: list[Unit] = []
        for section in c.sections:
            applicable = [(gs, gs.groups_for(section.id)) for gs in base_sets]
            applicable = [(gs, gr) for gs, gr in applicable if gr]
            share_maps = [_shares(gs, gr) for gs, gr in applicable]
            combos = list(product(*[gr for _, gr in applicable])) if applicable else [()]
            if len(cohort_units) + len(combos) > MAX_UNITS_PER_CLASS:
                raise TooManyUnits(
                    f"{c.name} would have more than {MAX_UNITS_PER_CLASS} student units. "
                    "Simplify its groups or combinations."
                )
            only_one = len(applicable) == 1
            for choice in combos:
                size = float(section.strength)
                doc = float(max(0, section.strength - section.outside))
                estimated = False
                for (gs, _), g, (shares, est) in zip(applicable, choice, share_maps, strict=True):
                    if only_one and g.strength is not None and gs.scope == "per_section":
                        size = float(g.strength)  # an exact group (e.g. a combination)
                        doc = float(max(0, g.strength - g.outside))
                    else:
                        size *= shares[g.id]
                        doc *= shares[g.id]
                        estimated = estimated or est or len(applicable) > 1
                cohort_units.append(
                    Unit(
                        index=0,
                        cohort_id=c.id,
                        section_id=section.id,
                        groups=tuple(
                            (gs.id, g.id) for (gs, _), g in zip(applicable, choice, strict=True)
                        ),
                        size=size,
                        estimated=estimated,
                        outside=max(0.0, size - doc),
                    )
                )
        cohort_units = _apply_local_splits(c, cohort_units, index)
        for u in cohort_units:
            units.append(
                Unit(
                    len(units), u.cohort_id, u.section_id, u.groups, u.size, u.estimated, u.outside
                )
            )
    _add_echoes(index)
    return index


def _add_echoes(index: UnitIndex) -> None:
    """Number the stand-ins of every class whose electives have no student data at all (after all
    the real units, so no real unit changes its number)."""
    n = len(index.units)
    for c in index.cohorts.values():
        keys = sorted({k.lower() for k in c.elective_keys})
        mine = [u for u in index.units if u.cohort_id == c.id]
        if not keys or not mine or not _no_data(c) or len(keys) * len(mine) > MAX_ECHOES_PER_CLASS:
            continue
        index.echo_keys[c.id] = frozenset(keys)
        for key in keys:
            for u in mine:
                bit = n + len(index.echoes)
                index.echoes.append(Echo(bit, c.id, u.index, key))
                index.echo_bit[(c.id, key, u.index)] = bit
                index.echo_all[u.index] = index.echo_all.get(u.index, 0) | (1 << bit)


def _part_size(total: float, parts: int, k: int) -> float:
    """Part `k` of a unit cut into `parts`. A whole number of students is shared out in whole
    students, the first parts one larger (61 in two is 31 + 30, never 30.5 + 30.5), exactly as the
    tutorial groups count them; an estimated size is shared evenly."""
    if float(total).is_integer():
        whole = int(total)
        return float(whole // parts + (1 if k < whole % parts else 0))
    return total / parts


BALANCED_SPLIT_PREFIX = "Tutorial parts"  # hidden sets of this name share students out evenly


def balanced_parts(sizes: list[float], parts: int) -> list[list[float]]:
    """Each unit's size cut into `parts`, the extra students rotating from one unit to the next
    so the groups made of "part j of every unit" differ by at most one student in a whole-number
    class (three units of 35 in 3 parts give groups of 24, 23 and 23, not 24, 24 and 22)."""
    out: list[list[float]] = []
    carry = 0
    for total in sizes:
        if not float(total).is_integer():
            out.append([total / parts] * parts)
            continue
        whole = int(total)
        rem = whole % parts
        out.append(
            [float(whole // parts + (1 if (k - carry) % parts < rem else 0)) for k in range(parts)]
        )
        carry = (carry + rem) % parts
    return out


def _apply_local_splits(c: CohortDef, cohort_units: list[Unit], index: UnitIndex) -> list[Unit]:
    for gs in c.group_sets:
        if gs.kind != "local_split" or not gs.groups:
            continue
        tmp = UnitIndex(
            units=[
                Unit(i, u.cohort_id, u.section_id, u.groups, u.size, u.estimated, u.outside)
                for i, u in enumerate(cohort_units)
            ],
            cohorts=index.cohorts,
            groups=index.groups,
            sets=index.sets,
            sections=index.sections,
        )
        target = evaluate(tmp, gs.applies_to or {"any": [{"cohort": c.id}]})
        parts = len(gs.groups)
        balanced_doc: dict[int, list[float]] = {}
        balanced_out: dict[int, list[float]] = {}
        if gs.name.startswith(BALANCED_SPLIT_PREFIX):
            hit = [i for i in range(len(cohort_units)) if target >> i & 1]
            # rotate within each section: a group never mixes sections. The department's own
            # students and the other colleges' are shared out each on their own (a tutorial counts
            # only the first); a part's size is the two added, so no student is lost or counted
            # twice whatever the remainders do.
            for section_id in dict.fromkeys(cohort_units[i].section_id for i in hit):
                ids = [i for i in hit if cohort_units[i].section_id == section_id]
                doc_cuts = balanced_parts([cohort_units[i].doc_size for i in ids], parts)
                out_cuts = balanced_parts(
                    [max(0.0, cohort_units[i].size - cohort_units[i].doc_size) for i in ids], parts
                )
                for i, doc_cut, out_cut in zip(ids, doc_cuts, out_cuts, strict=True):
                    balanced_doc[i] = doc_cut
                    balanced_out[i] = out_cut
        out: list[Unit] = []
        for i, u in enumerate(cohort_units):
            if target >> i & 1:
                for k, g in enumerate(gs.groups):
                    if i in balanced_doc:
                        doc = balanced_doc[i][k]
                        outside = balanced_out[i][k]
                        part = doc + outside
                    else:
                        part = _part_size(u.size, parts, k)
                        doc = _part_size(u.doc_size, parts, k)
                        outside = max(0.0, part - doc)
                    out.append(
                        Unit(
                            0,
                            u.cohort_id,
                            u.section_id,
                            (*u.groups, (gs.id, g.id)),
                            part,
                            True,
                            outside,
                        )
                    )
            else:
                out.append(u)
        cohort_units = out
    return cohort_units


# --------------------------------------------------------------------------- audiences
def _has_choices(cohort: CohortDef) -> bool:
    return any(
        gs.groups for gs in cohort.group_sets if gs.kind in (*COMBINATION_KINDS, *BASKET_KINDS)
    )


def _no_choices_yet(cohort: CohortDef) -> bool:
    """Subject totals but no student codes yet: keep every elective apart (any combination is
    safe), so an elective filter covers whole sections."""
    return bool(cohort.elective_totals) and not _has_choices(cohort)


def _no_data(cohort: CohortDef) -> bool:
    """No student codes and no subject totals at all: nobody can say who takes which elective.
    An elective filter then covers the whole class, exactly as in "no choices yet" (an empty
    audience would let the elective sit on top of a compulsory course, and the validator would
    call that clash-free because nobody attends it)."""
    return not cohort.elective_totals and not _has_choices(cohort)


def elective_guess_cohorts(index: UnitIndex, audience: dict[str, Any] | None) -> set[int]:
    """The classes in which an elective filter of this audience has no student data at all (the
    audience is then the whole class, and its headcount is only an estimate)."""
    out: set[int] = set()
    for term in (audience or {}).get("any") or []:
        cid = term.get("cohort")
        cohort = index.cohorts.get(int(cid)) if cid is not None else None
        if cohort is not None and term.get("electives") and _no_data(cohort):
            out.add(cohort.id)
    return out


def _term_mask(index: UnitIndex, term: dict[str, Any]) -> int:
    cohort_id = term.get("cohort")
    if cohort_id is None or cohort_id not in index.cohorts:
        return 0
    cohort = index.cohorts[int(cohort_id)]
    section_names = {s.lower() for s in term.get("sections") or []}
    section_ids = {s.id for s in cohort.sections if s.name.lower() in section_names}
    group_filters: dict[int, set[str]] = {
        int(k): {n.lower() for n in v} for k, v in (term.get("groups") or {}).items() if v
    }
    electives = {e.lower() for e in term.get("electives") or []}
    combos = {c.lower() for c in term.get("combinations") or []}
    tracks = {t.lower() for t in term.get("tracks") or []}
    combo_sets = [gs for gs in cohort.group_sets if gs.kind in COMBINATION_KINDS]
    basket_sets = [gs for gs in cohort.group_sets if gs.kind in BASKET_KINDS]
    no_choices_yet = _no_choices_yet(cohort)
    # who takes an elective is unknown (subject totals only, or nothing at all): whole class
    unknown = no_choices_yet or (bool(electives) and _no_data(cohort))
    m = 0
    for u in index.units:
        if u.cohort_id != cohort.id:
            continue
        if section_names and u.section_id not in section_ids:
            continue
        ok = True
        for set_id, names in group_filters.items():
            gid = u.group_in(set_id)
            if gid is None or index.groups[gid].name.lower() not in names:
                ok = False
                break
        if not ok:
            continue
        if combos:
            codes = {
                index.groups[g].name.lower()
                for gs in combo_sets
                if (g := u.group_in(gs.id)) is not None
            }
            if not codes & combos:
                continue
        if tracks and not unknown:
            unit_tracks = {
                (index.groups[g].track or "").lower()
                for gs in combo_sets
                if (g := u.group_in(gs.id)) is not None
            }
            if not unit_tracks & tracks:
                continue
        if electives and not unknown:
            taken: set[str] = set()
            for gs in (*combo_sets, *basket_sets):
                g = u.group_in(gs.id)
                if g is not None:
                    taken |= {e.lower() for e in index.groups[g].electives}
            if not taken & electives:
                continue
        m |= 1 << u.index
    return m


def evaluate(index: UnitIndex, audience: dict[str, Any] | None) -> int:
    """Bitset of the units an audience covers (0 for an empty or invalid audience)."""
    if not audience:
        return 0
    m = 0
    for term in audience.get("any") or []:
        m |= _term_mask(index, term)
    return m


def _clash_term(index: UnitIndex, term: dict[str, Any]) -> int:
    base = _term_mask(index, term)
    cid = term.get("cohort")
    if not base or cid is None or int(cid) not in index.echo_keys:
        return base
    cohort_id = int(cid)
    electives = {e.lower() for e in term.get("electives") or []}
    if not electives:  # a compulsory audience: its students and their stand-ins for every elective
        return index.with_echoes(base)
    units = index.units_in(base)
    out = 0
    loose = False  # a key the class does not list (no stand-ins): the whole class, as before
    for key in electives:
        if key in index.echo_keys[cohort_id]:
            for u in units:
                out |= 1 << index.echo_bit[(cohort_id, key, u.index)]
        else:
            loose = True
    return out | (base if loose else 0)


def evaluate_clash(index: UnitIndex, audience: dict[str, Any] | None) -> int:
    """The audience as the timetable model clashes it: `evaluate`, except in a class whose
    electives have no student data at all (`Echo`). There a compulsory audience also holds the
    stand-ins of its students for every elective, and an elective filter holds only the stand-ins
    of its own electives (none of the real units), so an elective meets every compulsory course of
    the class but not another elective. Identical to `evaluate` for every other class."""
    if not audience:
        return 0
    m = 0
    for term in audience.get("any") or []:
        m |= _clash_term(index, term)
    return m


def _guessed_headcount(cohort: CohortDef, keys: set[str], names: set[str], doc: bool) -> int:
    """A safe headcount for electives of a class with no student data at all: the students of the
    chosen sections (all sections when there is no section filter) shared evenly over the
    electives the class offers (never fewer than the keys the audience names), at least 1.

    Why this and not the whole class: the audience IS the whole class (so nothing can clash), but
    a hall must seat the students who really come, and no hall seats 400. Why this and not 0: a
    session of 0 students fits a hall of any size and hides a real shortage. It is an estimate
    (shown as one) until the subject totals or the student codes arrive."""

    def own(s: SectionDef) -> int:  # what a section counts: all students, or the DOC ones
        return max(0, s.strength - s.outside) if doc else s.strength

    chosen = sum(own(s) for s in cohort.sections if not names or s.name.lower() in names)
    offered = max(len({k.lower() for k in cohort.elective_keys}), len(keys), 1)
    share = math.ceil(chosen / offered - 1e-9)
    return max(1, min(chosen, share * len(keys)))


def planned_headcount(
    index: UnitIndex, audience: dict[str, Any] | None, doc: bool = False
) -> int | None:
    """Headcount from subject totals, for audiences on classes in the "no choices yet" state with
    an elective filter. None when no term of the audience is in that state.

    Per such term: the sum of the totals of its keys, scaled by the share of the selected sections
    when the term has a section filter (rounded up). A class with neither totals nor codes gets
    `_guessed_headcount`. Other terms add their ordinary headcount."""
    if not audience:
        return None
    planned = False
    total = 0
    for term in audience.get("any") or []:
        cohort = index.cohorts.get(term.get("cohort")) if term.get("cohort") is not None else None
        keys = {e.lower() for e in term.get("electives") or []}
        if cohort is not None and keys and _no_choices_yet(cohort):
            planned = True
            totals = {k.lower(): n for k, n in cohort.elective_totals}
            n = float(sum(totals.get(k, 0) for k in keys))
            names = {s.lower() for s in term.get("sections") or []}
            whole = sum(s.strength for s in cohort.sections)

            def own(s: SectionDef) -> int:  # what a section counts: all students, or the DOC ones
                return max(0, s.strength - s.outside) if doc else s.strength

            if names:
                chosen = sum(own(s) for s in cohort.sections if s.name.lower() in names)
                n = n * chosen / whole if whole else 0.0
            elif doc:  # the department's share of the whole class
                n = n * sum(own(s) for s in cohort.sections) / whole if whole else 0.0
            total += math.ceil(n - 1e-9)
        elif cohort is not None and keys and _no_data(cohort):
            planned = True
            total += _guessed_headcount(
                cohort, keys, {s.lower() for s in term.get("sections") or []}, doc
            )
        else:
            total += headcount(index, _term_mask(index, term), doc).count
    return total if planned else None


@dataclass(frozen=True)
class Headcount:
    count: int
    estimated: bool


def headcount(index: UnitIndex, mask: int, doc: bool = False) -> Headcount:
    """Exact when the units are exactly whole sections or whole groups of one set with known
    strengths; otherwise the sum of (possibly estimated) unit sizes, rounded up.

    `doc=True` counts the department's own students only (a tutorial or practical group's size):
    the students of other colleges, who attend lectures only, are left out."""
    units = index.units_in(mask)
    if not units:
        return Headcount(0, False)
    exact = _exact_count(index, units, mask, doc)
    if exact is not None:
        return Headcount(exact, False)
    total = sum(u.doc_size if doc else u.size for u in units)
    return Headcount(math.ceil(total - 1e-9), any(u.estimated for u in units))


def _group_count(g: GroupDef, doc: bool) -> int | None:
    """A group's students: all of them, or (doc) the department's own. None when not known."""
    if g.strength is None:
        return None
    return max(0, g.strength - g.outside) if doc else g.strength


def _exact_count(index: UnitIndex, units: list[Unit], mask: int, doc: bool = False) -> int | None:
    by_cohort: dict[int, list[Unit]] = {}
    for u in units:
        by_cohort.setdefault(u.cohort_id, []).append(u)
    total = 0
    for cohort_id, cu in by_cohort.items():
        cohort = index.cohorts[cohort_id]
        cmask = index.mask(cu)
        found = None
        # whole sections
        secs = {u.section_id for u in cu}
        sec_mask = index.mask(
            u for u in index.units if u.cohort_id == cohort_id and u.section_id in secs
        )
        if sec_mask == cmask:
            found = sum(
                max(0, index.sections[s].strength - (index.sections[s].outside if doc else 0))
                for s in secs
            )
        else:
            for gs in cohort.group_sets:
                if gs.kind == "local_split":
                    continue
                gids = {u.group_in(gs.id) for u in cu}
                if None in gids:
                    continue
                gmask = index.mask(
                    u for u in index.units if u.cohort_id == cohort_id and u.group_in(gs.id) in gids
                )
                strengths = [_group_count(index.groups[g], doc) for g in gids if g is not None]
                if gmask == cmask and all(s is not None for s in strengths):
                    found = sum(s for s in strengths if s is not None)
                    break
        if found is None:
            return None
        total += found
    return total


def describe(index: UnitIndex, mask: int) -> dict[str, Any]:
    """Summary for the audience builder: counts, sections and combination codes covered."""
    units = index.units_in(mask)
    hc = headcount(index, mask)
    sections = sorted({index.sections[u.section_id].name for u in units})
    combos: set[str] = set()
    for u in units:
        cohort = index.cohorts[u.cohort_id]
        for gs in cohort.group_sets:
            if gs.kind in COMBINATION_KINDS and (g := u.group_in(gs.id)) is not None:
                combos.add(index.groups[g].name)
    return {
        "unit_count": len(units),
        "headcount": hc.count,
        "estimated": hc.estimated,
        "sections": sections,
        "combinations": sorted(combos),
        "cohorts": sorted({u.cohort_id for u in units}),
    }
