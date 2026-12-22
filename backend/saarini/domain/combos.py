"""Elective combination codes (spec 8.4): parse 'BF3F5I5' into section B + electives F3, F5, I5,
and aggregate a student-choice sheet into combinations with strengths.

PURE. Parsing tries every split (section prefix, then a sequence of elective keys) and accepts
exactly one reading; none or several readings are reported as plain-language errors.

Also the track helpers for M.Com style classes: normalise a track name (`T1`), read and write the
"structure" text of a class (`credits=22; T1=3; T2=2+6; T3=1+10@S3`) and work out a code's track.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ParsedCode:
    section: str
    electives: tuple[str, ...]


class CodeError(ValueError):
    pass


def _splits(rest: str, keys: list[str]) -> list[list[str]]:
    if not rest:
        return [[]]
    out: list[list[str]] = []
    for k in keys:
        if rest.upper().startswith(k.upper()):
            for tail in _splits(rest[len(k) :], keys):
                out.append([k, *tail])
    return out


def parse_code(code: str, sections: list[str], keys: list[str]) -> ParsedCode:
    raw = "".join(code.split())
    if not raw:
        raise CodeError("The code is empty.")
    readings: list[ParsedCode] = []
    for sec in sorted(sections, key=len, reverse=True):
        if raw.upper().startswith(sec.upper()):
            for seq in _splits(raw[len(sec) :], sorted(keys, key=len, reverse=True)):
                readings.append(ParsedCode(sec, tuple(seq)))
    unique = list(dict.fromkeys(readings))
    if len(unique) == 1:
        return unique[0]
    if not unique:
        if not any(raw.upper().startswith(s.upper()) for s in sections):
            raise CodeError(f"“{code}” does not start with a section name ({', '.join(sections)}).")
        raise CodeError(
            f"“{code}” has letters that are not elective keys. Known keys: {', '.join(keys)}."
        )
    options = "; ".join(f"Section {r.section}: {' '.join(r.electives)}" for r in unique[:3])
    raise CodeError(
        f"“{code}” can be read more than one way ({options}). List the electives in their own column."
    )


def natural_key(key: str) -> tuple[str, int, str]:
    """Order keys the way the office writes them: F3 before F10, letters first."""
    m = re.fullmatch(r"([A-Za-z]*)(\d*)(.*)", key)
    letters, digits, rest = m.groups() if m else (key, "", "")
    return (letters.upper(), int(digits) if digits else -1, rest)


def make_code(section: str, electives: list[str], key_order: list[str]) -> str:
    """The code as the office writes it: section, then the electives in natural order."""
    return section + "".join(sorted(electives, key=natural_key))


@dataclass(frozen=True)
class ChoiceRow:
    section: str
    electives: tuple[str, ...]
    practical_group: str = ""
    track: str | None = None  # T1 | T2 | T3 when the sheet says so
    # a student of another college (lectures only, no DOC tutorial); None: the sheet does not say
    outside: bool | None = None


@dataclass
class DerivedCombos:
    combinations: list[
        tuple[str, str, tuple[str, ...], int]
    ]  # (section, code, electives, strength)
    practical_groups: dict[tuple[str, str], int]  # (section, group) -> students
    section_strengths: dict[str, int]
    tracks: dict[str, str] = field(default_factory=dict)  # code -> its most common given track
    # students of other colleges: counted inside the strengths above, and again here
    outside: dict[str, int] = field(default_factory=dict)  # code -> how many of its students
    section_outside: dict[str, int] = field(default_factory=dict)  # section -> how many
    # False when no row said which college the student is from: then `outside` knows nothing
    # (it is not 0) and the numbers already stored are kept
    outside_known: bool = False


def derive(rows: list[ChoiceRow], key_order: list[str]) -> DerivedCombos:
    """Aggregate per-student choices into combinations. Raw rows are not kept."""
    combos: Counter[tuple[str, tuple[str, ...]]] = Counter()
    practical: Counter[tuple[str, str]] = Counter()
    sections: Counter[str] = Counter()
    given: dict[str, Counter[str]] = {}
    outside: Counter[str] = Counter()
    section_outside: Counter[str] = Counter()
    known = False
    for r in rows:
        known = known or r.outside is not None
        el = tuple(sorted(set(r.electives), key=natural_key))
        combos[(r.section, el)] += 1
        sections[r.section] += 1
        if r.outside:
            outside[make_code(r.section, list(el), key_order)] += 1
            section_outside[r.section] += 1
        if r.practical_group:
            practical[(r.section, r.practical_group)] += 1
        if r.track:
            given.setdefault(make_code(r.section, list(el), key_order), Counter())[r.track] += 1
    out = [
        (sec, make_code(sec, list(el), key_order), el, n) for (sec, el), n in sorted(combos.items())
    ]
    tracks = {code: c.most_common(1)[0][0] for code, c in given.items()}
    return DerivedCombos(
        out, dict(practical), dict(sections), tracks, dict(outside), dict(section_outside), known
    )


# --------------------------------------------------------------------------- tracks
_TRACK_RE = re.compile(r"^(?:track\s*|structure\s*|t\s*)?(\d)$", re.IGNORECASE)


def normalise_track(text: str | None) -> str | None:
    """'Track 1', 'T1', '1' -> 'T1'. Blank -> None. Raises CodeError if it isn't one."""
    raw = (text or "").strip()
    if not raw:
        return None
    m = _TRACK_RE.match(raw)
    if m is None:
        raise CodeError(f"“{raw}” is not a track. Use Track 1, Track 2 or Track 3.")
    return f"T{m.group(1)}"


_RULE_RE = re.compile(r"^(\d+)(?:\s*\+\s*(\d+))?(?:\s*@\s*(\S+))?$")


def parse_track_rules(text: str) -> dict[str, Any] | None:
    """'credits=22; T1=3; T2=2+6; T3=1+10@S3' or 'credits=22; all=2'. Blank -> None. The result never
    has `students`: that number is kept beside the rule (see `keep_students`)."""
    raw = (text or "").strip()
    if not raw:
        return None
    credits: int | None = None
    tracks: dict[str, dict[str, Any]] = {}
    plain: dict[str, Any] | None = None
    for part in (p.strip() for p in raw.split(";")):
        if not part:
            continue
        name, eq, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if not eq:
            raise CodeError(f"“{part}” should look like T1=3 or credits=22.")
        if name.lower() == "credits":
            if not value.isdigit():
                raise CodeError(f"credits should be a number, not “{value}”.")
            credits = int(value)
            continue
        m = _RULE_RE.match(value)
        if m is None:
            raise CodeError(
                f"“{part}” should look like T2=2+6 (electives, then credits off the timetable)."
            )
        entry: dict[str, Any] = {
            "electives": int(m.group(1)),
            "extra_credits": int(m.group(2) or 0),
        }
        if name.lower() == "all":
            plain = entry
            continue
        track = normalise_track(name)
        if track is None:
            raise CodeError(f"“{name}” is not a track.")
        if m.group(3):
            entry["section"] = m.group(3)
        tracks[track] = entry
    if plain is not None and tracks:
        raise CodeError("Use either all=N or one rule per track, not both.")
    if plain is not None:
        return {"credits": credits if credits is not None else 22, **plain}
    if not tracks:
        raise CodeError("Give a rule for each track (T1=3) or all=N.")
    return {"credits": credits if credits is not None else 22, "tracks": tracks}


def format_track_rules(rules: dict[str, Any] | None) -> str:
    """The text form of `parse_track_rules`. None or empty -> ''."""
    if not rules:
        return ""

    def one(e: dict[str, Any]) -> str:
        s = str(e.get("electives", 0))
        if e.get("extra_credits"):
            s += f"+{e['extra_credits']}"
        if e.get("section"):
            s += f"@{e['section']}"
        return s

    parts = [f"credits={rules.get('credits', 22)}"]
    if "tracks" in rules:
        parts += [f"{k}={one(v)}" for k, v in sorted(rules["tracks"].items())]
    else:
        parts.append(f"all={one(rules)}")
    return "; ".join(parts)


def keep_students(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any] | None:
    """`new` rules with each track's `students` (the number the offer-electives screen stores
    inside a track's rule) carried over from `old` for a track both have, unless `new` gives its own.
    The text form (`parse_track_rules`) has no such number, so a rewrite from text must not lose it."""
    if not new or not old:
        return new
    old_tracks: dict[str, Any] = old.get("tracks") or {}
    new_tracks: dict[str, Any] = new.get("tracks") or {}
    if not old_tracks or not new_tracks:
        return new
    tracks = {
        name: {**entry, "students": old_tracks[name]["students"]}
        if "students" not in entry and (old_tracks.get(name) or {}).get("students") is not None
        else entry
        for name, entry in new_tracks.items()
    }
    return {**new, "tracks": tracks}


def resolve_track(
    given: str | None,
    rules: dict[str, Any] | None,
    section: str,
    electives: list[str],
    sections: list[str],
    skill_keys: set[str],
) -> tuple[str | None, str]:
    """(track, section) for a code. A given track must be one of the class's tracks; with none
    given, infer it. A track bound to a section (research students) moves the code there, since
    the office may list them under A, B or C. Raises CodeError when the track is impossible."""
    track = normalise_track(given)
    tracks: dict[str, Any] = (rules or {}).get("tracks") or {}
    if not tracks:
        return track, section
    if track is not None and track not in tracks:
        names = ", ".join("Track " + k[1:] for k in sorted(tracks))
        raise CodeError(f"Track {track[1:]} is not one of this class's tracks ({names}).")
    if track is None:
        track = infer_track(rules, section, sum(1 for e in electives if e not in skill_keys))
    want = (tracks.get(track or "") or {}).get("section")
    if want and want.upper() != section.upper():
        match = next((s for s in sections if s.upper() == str(want).upper()), None)
        if match is None:
            raise CodeError(
                f"Track {track[1:] if track else ''} belongs in section {want}, which this class does not have."
            )
        section = match
    return track, section


def infer_track(rules: dict[str, Any] | None, section: str, counted: int) -> str | None:
    """Section rule first, then the number of counted electives if that fits only one track.
    No rules or a class without tracks -> None. Ambiguous -> raises CodeError."""
    tracks: dict[str, dict[str, Any]] = (rules or {}).get("tracks") or {}
    if not tracks:
        return None
    for name, entry in sorted(tracks.items()):
        if entry.get("section") and str(entry["section"]).lower() == section.lower():
            return name
    # Section-bound tracks (research) are reached by their section only.
    open_tracks = [n for n, e in sorted(tracks.items()) if not e.get("section")]
    fits = [n for n in open_tracks if tracks[n].get("electives") == counted]
    if len(fits) == 1:
        return fits[0]
    if not fits:
        raise CodeError(
            f"{counted} electives do not fit any track. Add a Track column to say which one."
        )
    names = " or ".join(f"Track {n[1:]}" for n in fits)
    raise CodeError(f"{counted} electives fit {names}. Add a Track column to say which one.")
