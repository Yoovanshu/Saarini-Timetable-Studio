"""audit_db: read a Saarini database COPY (read-only) into plain Python structures.

Independent of the `saarini` package: only sqlite3 and json.  Nothing here knows any real
name or number; everything comes from the database file passed in.

Main entry: load_version(db_path, version_id) -> Timetable (see class below).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def connect(path: str) -> sqlite3.Connection:
    """Open a database copy read-only (immutable, so no -wal/-shm file is written)."""
    con = sqlite3.connect(f"file:{path}?immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    return con


@dataclass
class Sess:
    """One placed (or unplaced) session with everything an audit needs."""

    sid: int
    batch_id: int
    index: int
    dur: int
    headcount: int
    teachers: list  # teacher ids
    code: str
    cname: str
    kind: str  # lecture | tutorial | practical
    batch_name: str
    audience: list  # list of clause dicts (effective audience: batch, else offering)
    cohort_ids: list
    day: int | None
    start: int | None
    hall: int | None
    periods_per_week: int
    is_auto: int
    chain_group: str
    needs_hall: int
    offering_id: int
    component_id: int
    term_id: int

    @property
    def periods(self):
        if self.day is None or self.start is None:
            return []
        return [(self.day, self.start + i) for i in range(self.dur)]


@dataclass
class Timetable:
    term_id: int
    version_id: int
    version_name: str
    term_name: str
    parity: str
    periods: list  # time template rows
    halls: dict
    teachers: dict
    cohorts: dict
    sections: dict  # cohort_id -> list of dict(name,strength,outside,hidden)
    groupsets: dict  # id -> dict
    groups: dict  # group_set_id -> list of group dicts
    sessions: list  # list[Sess]
    rules: list
    avail: dict  # (owner_type, owner_id) -> grid (term-specific or default)
    elective_options: dict  # cohort_id -> {key: course code}
    courses: dict  # code -> row dict
    offerings: dict  # id -> dict


def load_version(db_path: str, version_id: int) -> Timetable:
    con = connect(db_path)
    v = con.execute("select * from versions where id=?", (version_id,)).fetchone()
    if v is None:
        raise SystemExit(f"version {version_id} not found in {db_path}")
    term_id = v["term_id"]
    term = con.execute("select * from terms where id=?", (term_id,)).fetchone()
    tt = con.execute("select periods from time_templates where term_id=?", (term_id,)).fetchone()
    periods = json.loads(tt["periods"])
    halls = {r["id"]: dict(r) for r in con.execute("select * from halls")}
    teachers = {r["id"]: dict(r) for r in con.execute("select * from teachers")}
    cohorts = {
        r["id"]: dict(r) for r in con.execute("select * from cohorts where term_id=?", (term_id,))
    }
    progs = {r["id"]: dict(r) for r in con.execute("select * from programmes")}
    for c in cohorts.values():
        c["programme"] = progs[c["programme_id"]]["name"]
    sections = {}
    for r in con.execute("select * from sections"):
        if r["cohort_id"] in cohorts:
            sections.setdefault(r["cohort_id"], []).append(dict(r))
    groupsets = {}
    groups = {}
    for r in con.execute("select * from group_sets"):
        if r["cohort_id"] in cohorts:
            groupsets[r["id"]] = dict(r)
    for r in con.execute(
        "select g.*, gs.cohort_id from groups g join group_sets gs on gs.id=g.group_set_id"
    ):
        if r["cohort_id"] in cohorts:
            d = dict(r)
            d["electives"] = json.loads(d["electives"] or "[]")
            groups.setdefault(r["group_set_id"], []).append(d)
    courses = {}
    for r in con.execute("select * from courses"):
        if r["code"]:
            courses[r["code"]] = dict(r)
    course_by_id = {r["id"]: dict(r) for r in con.execute("select * from courses")}
    offerings = {}
    for r in con.execute("select * from offerings where term_id=?", (term_id,)):
        d = dict(r)
        d["audience"] = json.loads(d["audience"] or "null")
        offerings[r["id"]] = d
    comps = {r["id"]: dict(r) for r in con.execute("select * from components")}
    batches = {r["id"]: dict(r) for r in con.execute("select * from batches")}
    eo = {}
    for r in con.execute("select * from elective_options"):
        if r["cohort_id"] in cohorts:
            eo.setdefault(r["cohort_id"], {})[r["key"]] = course_by_id[r["course_id"]]["code"]
    plc = {
        r["session_id"]: dict(r)
        for r in con.execute("select * from placements where version_id=?", (version_id,))
    }
    sessions = []
    for r in con.execute("select * from sessions where term_id=?", (term_id,)):
        b = batches[r["batch_id"]]
        cp = comps[b["component_id"]]
        o = offerings[cp["offering_id"]]
        course = course_by_id[o["course_id"]]
        aud = json.loads(b["audience"] or "null")
        if not aud:
            aud = o["audience"]
        clauses = (aud or {}).get("any", []) if isinstance(aud, dict) else []
        p = plc.get(r["id"])
        sessions.append(
            Sess(
                sid=r["id"],
                batch_id=r["batch_id"],
                index=r["index"],
                dur=r["duration_periods"],
                headcount=r["headcount"],
                teachers=json.loads(r["teacher_ids"] or "[]"),
                code=course["code"],
                cname=course["name"],
                kind=cp["kind"],
                batch_name=b["name"],
                audience=clauses,
                cohort_ids=sorted({c["cohort"] for c in clauses}),
                day=p["day"] if p else None,
                start=p["start_period"] if p else None,
                hall=p["hall_id"] if p else None,
                periods_per_week=b["periods_per_week"],
                is_auto=b["is_auto"],
                chain_group=b["chain_group"] or "",
                needs_hall=cp["needs_hall"],
                offering_id=o["id"],
                component_id=cp["id"],
                term_id=term_id,
            )
        )
    rules = [dict(r) for r in con.execute("select * from rules where term_id=?", (term_id,))]
    avail = {}
    for r in con.execute(
        "select * from availability where term_id is null or term_id=?", (term_id,)
    ):
        key = (r["owner_type"], r["owner_id"])
        if r["term_id"] is None and key in avail:
            continue
        avail[key] = json.loads(r["grid"])
    return Timetable(
        term_id=term_id,
        version_id=version_id,
        version_name=v["name"],
        term_name=term["name"],
        parity=term["parity"],
        periods=periods,
        halls=halls,
        teachers=teachers,
        cohorts=cohorts,
        sections=sections,
        groupsets=groupsets,
        groups=groups,
        sessions=sessions,
        rules=rules,
        avail=avail,
        elective_options=eo,
        courses=courses,
        offerings=offerings,
    )


def teacher_label(t: dict) -> str:
    """The name printed for a teacher: display_name."""
    return t["display_name"] or (t["title"] + " " + t["full_name"]).strip()


# ---------------------------------------------------------------------------------------------
# The office's hierarchy: senior and Important teachers' wishes outweigh the block rule and the
# MBA 4:35 rule (a department rule).  Pure functions on plain dicts, so the self-test needs no database.
# ---------------------------------------------------------------------------------------------


def is_senior(teacher: dict) -> bool:
    """Senior = priority 'top' or 'highest', or the Important flag (teachers.priority / teachers.important)."""
    return teacher["priority"] in ("top", "highest") or bool(teacher["important"])


def has_wishes(grid: dict | None) -> bool:
    """A teacher has wishes when the availability grid holds at least one 'preferred' cell."""
    return any(v == "preferred" for row in (grid or {}).values() for v in row.values())


def is_preferred(grid: dict | None, day: int, period: int) -> bool:
    """True when the grid marks (day, period) 'preferred' (same reading as check E2)."""
    return (grid or {}).get(str(day), {}).get(str(period)) == "preferred"


def excusing_teacher(teachers: dict, avail: dict, teacher_ids, periods=None):
    """The first teacher (id) among `teacher_ids` whose wishes excuse a rule, or None.

    The teacher must be senior AND have wishes (a non-empty Preferred set).  When `periods` (a list of
    (day, period)) is given, every one of them must also be a Preferred cell of that same teacher.
    `avail` maps ("teacher", id) to the availability grid, as `Timetable.avail` does.
    """
    for t in teacher_ids:
        row = teachers.get(t)
        grid = avail.get(("teacher", t))
        if row is None or not is_senior(row) or not has_wishes(grid):
            continue
        if periods is None or all(is_preferred(grid, d, p) for d, p in periods):
            return t
    return None


# ---------------------------------------------------------------------------------------------
# Student units (built from classes, sections, codes and groups; no names anywhere)
# ---------------------------------------------------------------------------------------------


@dataclass
class Unit:
    cohort: int
    section: str | None
    code: str | None
    electives: set
    groups: dict  # group_set_id (str) -> group name (one choice per local split)
    label: str = ""
    size: int = 0


def build_units(tt: Timetable) -> list:
    """Every kind of student the classes can hold.

    * a class with a combinations group set: one unit per combination code (section + electives);
    * otherwise one unit per section x one choice from each local split (practical halves, tutorial parts).
    """
    units = []
    for cid, coh in tt.cohorts.items():
        gsets = [gs for gs in tt.groupsets.values() if gs["cohort_id"] == cid]
        combos = [gs for gs in gsets if gs["kind"] == "combinations"]
        secs = {s["id"]: s for s in tt.sections.get(cid, [])}
        all_keys = set(tt.elective_options.get(cid, {}).keys())
        if combos:
            for g in tt.groups.get(combos[0]["id"], []):
                sec = secs.get(g["section_id"])
                units.append(
                    Unit(
                        cohort=cid,
                        section=sec["name"] if sec else None,
                        code=g["name"],
                        electives=set(g["electives"]),
                        groups={},
                        label=f"{coh['display_name']} {g['name']}",
                        size=g["strength"] or 0,
                    )
                )
        else:
            splits = [gs for gs in gsets if gs["kind"] == "local_split"]
            choices = [
                [(str(gs["id"]), g["name"]) for g in tt.groups.get(gs["id"], [])] for gs in splits
            ]
            combos_ch = [[]]
            for ch in choices:
                combos_ch = [prev + [x] for prev in combos_ch for x in ch]
            # classes whose students' elective choices the app does not hold: one unit with the compulsory
            # courses only, plus one unit per elective option (a student takes one at a time, so options
            # of the same class may overlap each other but never the compulsory sessions).
            opts = [set()] + [{k} for k in sorted(all_keys)]
            for s in tt.sections.get(cid, []):
                for ch in combos_ch:
                    for el in opts:
                        units.append(
                            Unit(
                                cohort=cid,
                                section=s["name"],
                                code=None,
                                electives=set(el),
                                groups=dict(ch),
                                label=f"{coh['display_name']} {s['name']} {','.join(n for _, n in ch)} {','.join(sorted(el))}".strip(),
                                size=s["strength"],
                            )
                        )
    return units


def clause_matches(unit: Unit, clause: dict) -> bool:
    if clause.get("cohort") != unit.cohort:
        return False
    if "sections" in clause and unit.section not in clause["sections"]:
        return False
    if "combinations" in clause and unit.code not in clause["combinations"]:
        return False
    if "electives" in clause and not (set(clause["electives"]) & unit.electives):
        return False
    if "groups" in clause:
        for gsid, names in clause["groups"].items():
            if unit.groups.get(str(gsid)) not in names:
                return False
    return True


def session_applies(unit: Unit, s: Sess) -> bool:
    return any(clause_matches(unit, c) for c in s.audience)
