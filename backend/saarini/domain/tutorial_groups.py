"""Automatic tutorial and practical groups: pack student codes into groups of a limited size.

PURE. A member is one student code (a combination such as AF3F5H3, or one part of a code too big
for a single group). `pack` makes the fewest groups it can, pulling together codes that share a
section and other electives, because those students are busy at the same times and so share the
most free periods. `reconcile` keeps existing groups stable when numbers change, so sessions and
their placements survive. `split_parts` divides one lecture class into N similar practical groups.
`choose_teacher` picks a teacher from a pool. `split_by_free_slots` breaks up a group that could
not be placed, using the timetable as it stands. Depends on: domain.model, domain.validator.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from saarini.domain.model import Cell, TimetableModel
from saarini.domain.validator import Placed

Key = tuple[int, str, str]  # (cohort id, combination code, part name or "")
TOLERATED_SCORE = -3  # an orphan joins an existing group only if it costs at most this much


@dataclass(frozen=True)
class Member:
    key: Key
    section: str
    electives: frozenset[str]
    size: int
    mask: int = 0

    @property
    def cohort_id(self) -> int:
        return self.key[0]

    @property
    def code(self) -> str:
        return self.key[1]


@dataclass
class Plan:
    members: list[Member]
    batch_id: int | None = None  # the existing batch this group continues, if any

    @property
    def size(self) -> int:
        return sum(m.size for m in self.members)


def parts_needed(size: int, cap: int) -> int:
    """How many parts a code must be cut into so each part fits in one group."""
    return max(1, math.ceil(size / cap))


def _features(m: Member, own: frozenset[str]) -> frozenset[str]:
    """What decides when these students are busy: their section (its core lectures) and their
    other electives. The course being grouped (`own`) is left out, because all members share it."""
    return frozenset({f"sec:{m.section}"}) | (m.electives - own)


def _score(f: frozenset[str], have: set[str]) -> int:
    return len(f & have) - 3 * len(f - have)


def pack(
    members: Iterable[Member], cap: int, own: frozenset[str] = frozenset()
) -> list[list[Member]]:
    """Largest code first, then repeatedly add the code that fits and brings the fewest new busy
    times. Deterministic: ties go to the first code in (size, key) order."""
    left = sorted(members, key=lambda m: (-m.size, m.key))
    groups: list[list[Member]] = []
    while left:
        first = left.pop(0)
        group, total, have = [first], first.size, set(_features(first, own))
        while True:
            best, best_score = None, 0
            for i, m in enumerate(left):
                if total + m.size > cap:
                    continue
                s = _score(_features(m, own), have)
                if best is None or s > best_score:
                    best, best_score = i, s
            if best is None:
                break
            m = left.pop(best)
            group.append(m)
            total += m.size
            have |= _features(m, own)
        groups.append(group)
    return groups


def pack_priority(
    first: Iterable[Member],
    later: Iterable[Member],
    cap: int,
    own: frozenset[str] = frozenset(),
) -> list[Plan]:
    """Groups for two kinds of students where `first` (the 2-year class) comes before `later` (the
    1-year class, admitted afterwards): `first` is packed on its own, then each code of `later`
    goes into the group it suits best that still has room, and only what is left over gets groups
    of its own. So a 2-year student is never pushed out by a 1-year one, and a new 1-year group
    appears only when the 2-year groups are full."""
    plans = [Plan(g) for g in pack(first, cap, own)]
    rest: list[Member] = []
    for m in sorted(later, key=lambda m: (-m.size, m.key)):
        f = _features(m, own)
        best: Plan | None = None
        best_score = 0
        for p in plans:
            if p.size + m.size > cap:
                continue
            have: set[str] = set()
            for x in p.members:
                have |= _features(x, own)
            s = _score(f, have)
            if best is None or s > best_score:
                best, best_score = p, s
        if best is not None and best_score >= TOLERATED_SCORE:
            best.members.append(m)
        else:
            rest.append(m)
    plans.extend(Plan(g) for g in pack(rest, cap, own))
    return plans


def reconcile(
    members: Iterable[Member],
    cap: int,
    existing: Sequence[tuple[int, Sequence[Key]]],
    own: frozenset[str] = frozenset(),
) -> list[Plan]:
    """Keep each existing group where it can stay: drop codes that are gone, push out the smallest
    codes if it grew past the cap, re-home leftover codes where they fit well, and make new groups
    for the rest. With no change in the data this returns exactly the existing groups."""
    members = list(members)
    by_key = {m.key: m for m in members}
    plans: list[Plan] = []
    used: set[Key] = set()
    for batch_id, keys in existing:
        kept = [by_key[k] for k in dict.fromkeys(keys) if k in by_key and k not in used]
        kept.sort(key=lambda m: (-m.size, m.key))
        group: list[Member] = []
        total = 0
        for m in kept:
            if total + m.size <= cap:
                group.append(m)
                total += m.size
                used.add(m.key)
        if group:
            plans.append(Plan(group, batch_id))
    rest: list[Member] = []
    for m in sorted((m for m in members if m.key not in used), key=lambda m: (-m.size, m.key)):
        f = _features(m, own)
        best: Plan | None = None
        best_score = 0
        for p in plans:
            if p.size + m.size > cap:
                continue
            have: set[str] = set()
            for x in p.members:
                have |= _features(x, own)
            s = _score(f, have)
            if best is None or s > best_score:
                best, best_score = p, s
        if best is not None and best_score >= TOLERATED_SCORE:
            best.members.append(m)
        else:
            rest.append(m)
    plans.extend(Plan(g) for g in pack(rest, cap, own))
    return plans


def split_parts(
    members: Iterable[Member], parts: int, own: frozenset[str] = frozenset()
) -> list[list[Member]]:
    """Divide one lecture class into `parts` groups of about equal size, similar codes together."""
    ordered = sorted(members, key=lambda m: (m.section, sorted(m.electives - own), m.key))
    total = sum(m.size for m in ordered)
    out: list[list[Member]] = [[] for _ in range(max(1, parts))]
    target = total / len(out)
    i = filled = 0
    for m in ordered:
        if i < len(out) - 1 and out[i] and filled + m.size / 2 > target * (i + 1):
            i += 1
        out[i].append(m)
        filled += m.size
    return [g for g in out if g]


def choose_teacher(
    pool: Sequence[int],
    avoid: Iterable[int],
    load: Mapping[int, int],
    limits: Mapping[int, int] | None = None,
    periods: int = 1,
    prefer: Container[int] | None = None,
) -> int | None:
    """The least-loaded pool teacher who does not teach these students' lectures; if everyone
    does, the least-loaded one (the validator then adds a note). None means TBA. A teacher at a
    Must weekly limit is never chosen. `prefer` (teachers allowed in the session's reserved hall)
    narrows the choice when any such teacher is left."""
    limits = limits or {}
    avoided = set(avoid)
    allowed = [t for t in pool if t not in limits or load.get(t, 0) + periods <= limits[t]]
    if not allowed:
        return None
    if prefer is not None:
        allowed = [t for t in allowed if t in prefer] or allowed
    preferred = [t for t in allowed if t not in avoided] or allowed
    return min(preferred, key=lambda t: (load.get(t, 0), pool.index(t)))


def split_by_free_slots(
    model: TimetableModel, placed: Iterable[Placed], session_id: int, members: Sequence[Member]
) -> tuple[list[tuple[Cell, list[Member]]], list[Member]]:
    """A group that could not be placed: choose the start most of its codes are free for, take
    those codes as one group, and repeat. Returns (start, codes) pairs and the codes with no free
    period at all. Each code ends in exactly one list."""
    s = model.sessions[session_id]
    busy: dict[Cell, int] = defaultdict(int)
    for p in placed:
        o = model.sessions.get(p.session_id)
        if o is None or o.id == session_id:
            continue
        for c in model.cells_of(p.day, p.start, o.duration):
            busy[c] |= o.mask
    free: dict[Key, set[Cell]] = {}
    for m in members:
        mine = model.expand(m.mask)  # the students and their stand-ins for undecided electives
        probe = replace(s, mask=mine, pin=None, hall_optional=True)
        free[m.key] = {
            t
            for t in model.candidate_starts(probe)
            if not any(busy[c] & mine for c in model.cells_of(t[0], t[1], s.duration))
        }
    left = {m.key: m for m in members}
    out: list[tuple[Cell, list[Member]]] = []
    while left:
        counts: dict[Cell, list[Key]] = defaultdict(list)
        for k in left:
            for t in free[k]:
                counts[t].append(k)
        if not counts:
            break
        best = max(sorted(counts), key=lambda t: len(counts[t]))
        out.append((best, [left.pop(k) for k in sorted(counts[best])]))
    return out, sorted(left.values(), key=lambda m: m.key)


def split_sections(sizes: Mapping[str, int], parts: int) -> list[list[str]]:
    """Share whole sections between `parts` lecture groups: the largest section first, each into
    the currently lightest group. `sizes` maps a section name to its students across every class
    of the offering, so one group covers the same section letter in all of them. Empty groups are
    left out and each group's sections keep their original order."""
    order = {name: i for i, name in enumerate(sizes)}
    bins: list[list[str]] = [[] for _ in range(max(1, parts))]
    loads = [0] * len(bins)
    for name in sorted(sizes, key=lambda n: (-sizes[n], order[n])):
        i = min(range(len(bins)), key=lambda k: (loads[k], k))
        bins[i].append(name)
        loads[i] += sizes[name]
    return [sorted(b, key=order.__getitem__) for b in bins if b]
