"""Structure checks for M.Com style terms: codes that do not fit their track or credits, lecture
groups that overlap or miss students, research courses reaching others, groups not built, small
electives, subject totals that disagree with the student list, shared tutorial lists, and classes
still waiting for final numbers.

PURE. The caller (services/structure_facts.py) turns database rows into the small dataclasses
below. Strict checks run only for classes with `track_rules`, so older terms (MBA, demo data) see
no new noise. Each result is a `prechecks.Check` with a stable key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from saarini.domain.combos import CodeError, infer_track
from saarini.domain.prechecks import Check


@dataclass(frozen=True)
class CodeFact:
    code: str
    section: str
    track: str | None
    electives: tuple[str, ...]
    strength: int
    credits: float | None  # credits of every course the code attends; None if one has none set


@dataclass(frozen=True)
class OptionFact:
    key: str
    course: str
    enrolled: int | None
    listed: int  # students in the codes that take it


@dataclass(frozen=True)
class ClassFact:
    id: int
    name: str
    track_rules: dict[str, Any] | None
    codes: tuple[CodeFact, ...] = ()
    skill_keys: frozenset[str] = frozenset()
    ge_keys: frozenset[str] = frozenset()
    options: tuple[OptionFact, ...] = ()


@dataclass(frozen=True)
class OfferingFact:
    id: int
    course: str
    course_type: str
    strict: bool  # the offering reaches a class that has track rules
    headcount: int
    lecture_overlap: bool = False
    lecture_missing: int = 0  # students in no lecture group (0 when there is no lecture)
    outsiders: int = 0  # students outside the research track (research courses only)
    pool_overlap: tuple[str, ...] = ()  # teachers on two classes' tutorial lists
    guessed: bool = False  # headcount is only an estimate (no student numbers at all yet)


@dataclass(frozen=True)
class ComponentFact:
    id: int
    course: str
    problems: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()
    missing: int = 0
    doubled: int = 0
    offering_id: int = 0
    plain: bool = False  # sections only: missing and doubled count sections, not codes
    notes: tuple[str, ...] = ()  # plain sentences that are not problems


@dataclass
class Facts:
    classes: list[ClassFact] = field(default_factory=list)
    offerings: list[OfferingFact] = field(default_factory=list)
    components: list[ComponentFact] = field(default_factory=list)
    min_elective_size: int = 20


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _expected(rules: dict[str, Any], track: str | None) -> tuple[int | None, float]:
    """(electives, credits off the timetable) a code of this track should have."""
    if "tracks" in rules:
        entry = (rules["tracks"] or {}).get(track or "")
        if entry is None:
            return None, 0
        return entry.get("electives"), float(entry.get("extra_credits", 0))
    return rules.get("electives"), float(rules.get("extra_credits", 0))


def _class_checks(c: ClassFact) -> list[Check]:
    out: list[Check] = []
    rules = c.track_rules
    link = f"/classes?class={c.id}"
    if rules:
        wrong: list[tuple[str, str]] = []
        off: list[tuple[str, float]] = []
        for code in c.codes:
            if code.strength <= 0:
                continue
            counted = sum(1 for e in code.electives if e not in c.skill_keys)
            ges = sum(1 for e in code.electives if e in c.ge_keys)
            skills = sum(1 for e in code.electives if e in c.skill_keys)
            track = code.track
            if track is None and "tracks" in rules:
                try:
                    track = infer_track(rules, code.section, counted)
                except CodeError:
                    wrong.append((code.code, "has no clear track"))
                    continue
            want, extra = _expected(rules, track)
            label = f"Track {track[1:]}" if track else "its track"
            if want is None or counted != want:
                shown = "a track" if want is None else f"{want} electives"
                wrong.append((code.code, f"in {label} should have {shown}"))
            elif ges > 1:
                wrong.append((code.code, "has more than one generic elective"))
            elif skills > 1:
                wrong.append((code.code, "has more than one skill course"))
            if code.credits is not None and "credits" in rules:
                have = code.credits + extra
                if abs(have - float(rules["credits"])) > 1e-9:
                    off.append((code.code, code.credits + extra))
        if wrong:
            ex, why = wrong[0]
            out.append(
                Check(
                    f"combo-composition:{c.id}",
                    "warning",
                    f"{_n(len(wrong), 'code', 'codes')} of {c.name} don't match their track, "
                    f"for example {ex} {why}. If these are preferences and not final choices, "
                    "use the final list.",
                    link,
                )
            )
        if off:
            ex, have = off[0]
            out.append(
                Check(
                    f"code-credits:{c.id}",
                    "warning",
                    f"{_n(len(off), 'code', 'codes')} of {c.name} don't add up to "
                    f"{rules['credits']:g} credits, for example {ex} has {have:g}.",
                    link,
                )
            )
    totals = [o for o in c.options if o.enrolled is not None]
    if totals and not any(code.strength > 0 for code in c.codes):
        out.append(
            Check(
                f"planning:{c.id}",
                "warning",
                f"{c.name}: final student numbers are not in yet. Electives are kept apart so "
                "any combination works. Tutorials will wait.",
                link,
            )
        )
    elif totals:
        for o in totals:
            if o.enrolled != o.listed:
                out.append(
                    Check(
                        f"enrolled-mismatch:{c.id}:{o.key}",
                        "warning",
                        f"{o.course}: the subject total says {o.enrolled}, the student list "
                        f"says {o.listed}.",
                        link,
                    )
                )
    return out


def _offering_checks(o: OfferingFact, min_size: int) -> list[Check]:
    out: list[Check] = []
    link = f"/offerings?offering={o.id}"
    if o.strict:
        if o.lecture_overlap:
            out.append(
                Check(
                    f"lecture-coverage:{o.id}",
                    "warning",
                    f"{o.course}: some students are in two lecture groups.",
                    link,
                )
            )
        elif o.lecture_missing:
            out.append(
                Check(
                    f"lecture-coverage:{o.id}",
                    "warning",
                    f"{o.course}: {_n(o.lecture_missing, 'student is', 'students are')} "
                    "in no lecture group.",
                    link,
                )
            )
        if o.course_type == "research" and o.outsiders:
            out.append(
                Check(
                    f"research-only:{o.id}",
                    "warning",
                    f"{o.course} is for research students but also reaches others.",
                    link,
                )
            )
        if o.course_type == "elective" and not o.guessed and o.headcount < min_size:
            out.append(
                Check(
                    f"small-elective:{o.id}",
                    "warning",
                    f"{o.course} has {o.headcount} students, below the usual {min_size}.",
                    link,
                )
            )
    for teacher in o.pool_overlap:
        out.append(
            Check(
                f"pool-overlap:{o.id}",
                "warning",
                f"{teacher} is on both tutorial lists for {o.course}.",
                link,
            )
        )
    return out


def structure_checks(facts: Facts) -> list[Check]:
    out: list[Check] = []
    for c in facts.classes:
        out += _class_checks(c)
    for o in facts.offerings:
        out += _offering_checks(o, facts.min_elective_size)
    for comp in facts.components:
        link = f"/offerings?offering={comp.offering_id}"
        if comp.notes:
            out.append(Check(f"auto-cut:{comp.id}", "warning", " ".join(comp.notes), link))
        if comp.problems:
            out.append(Check(f"auto-group:{comp.id}", "error", " ".join(comp.problems), link))
        elif not comp.waiting:
            parts = []
            one, many = ("section", "sections") if comp.plain else ("code", "codes")
            if comp.missing:
                parts.append(
                    f"{_n(comp.missing, one + ' has', many + ' have')} no tutorial group for "
                    f"{comp.course}. Press Build groups (Generate does it too)."
                )
            if comp.doubled:
                parts.append(
                    f"{_n(comp.doubled, one + ' is', many + ' are')} in two groups for "
                    f"{comp.course}."
                )
            if parts:
                out.append(Check(f"auto-stale:{comp.id}", "warning", " ".join(parts), link))
    return out
