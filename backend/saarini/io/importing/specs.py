"""What each importable list looks like: columns, how rows match existing records, how they
become database fields, and how existing records export back to the same columns.

Depends on: db.models, io.importing.columns, io.importing.refs, domain.names.
Columns follow spec section 12. Example rows are synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Building, Course, Hall, Lookup, Programme, Teacher
from saarini.domain.names import display_name, short_teacher_name, tokens
from saarini.io.importing.columns import (
    Column,
    enum_parser,
    parse_bool,
    parse_float,
    parse_int,
    parse_list,
    parse_text,
)
from saarini.io.importing.refs import RefContext, norm

YES_NO = ("Yes", "No")
STRENGTHS = enum_parser(
    {
        "must": ["Must"],
        "low": ["Prefer low", "Low"],
        "medium": ["Prefer medium", "Medium"],
        "high": ["Prefer high", "High"],
        "very_high": ["Prefer very high", "Very high"],
    }
)


@dataclass
class Spec:
    entity: str
    label: str
    model: Any
    columns: list[Column]
    instructions: list[str]
    examples: list[list[str]]
    match_key: Callable[[dict[str, Any]], str | None]
    row_key: Callable[[Any], list[str]]
    to_fields: Callable[[dict[str, Any], RefContext, Session], dict[str, Any]]
    export_row: Callable[[Any, Session], list[str]]
    order_by: Any = None
    allow_replace: bool = True
    warn_similar: Callable[[dict[str, Any], Session], list[tuple[int, str]]] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def column(self, key: str) -> Column:
        return next(c for c in self.columns if c.key == key)


def _yn(v: bool) -> str:
    return "Yes" if v else "No"


def _num(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _lookup_labels(session: Session, kind: str) -> dict[str, str]:
    return {r.key: r.label for r in session.scalars(select(Lookup).where(Lookup.kind == kind))}


def _ref(refs: RefContext, kind: str, v: str | None) -> str | None:
    return refs.final(kind, v) if v else None


# ---------------------------------------------------------------- halls
def _hall_fields(r: dict[str, Any], refs: RefContext, session: Session) -> dict[str, Any]:
    out: dict[str, Any] = {"name": r["name"], "capacity": r["capacity"]}
    for k in ("code", "notes"):
        if r.get(k) is not None:
            out[k] = r[k]
    if "building" in r:
        b = _ref(refs, "building", r["building"])
        out["building_id"] = int(b) if b else None
    if r.get("size_class") is not None:
        out["size_class"] = _ref(refs, "lookup:size_class", r["size_class"])
    if r.get("features") is not None:
        out["features"] = [refs.final("lookup:hall_feature", f) for f in r["features"]]
    if r.get("is_active") is not None:
        out["is_active"] = r["is_active"]
    if r.get("keep_free") is not None:
        out["keep_free"] = r["keep_free"]
    return out


def _hall_export(h: Hall, session: Session) -> list[str]:
    b = session.get(Building, h.building_id) if h.building_id else None
    sizes = _lookup_labels(session, "size_class")
    feats = _lookup_labels(session, "hall_feature")
    return [
        h.name,
        h.code,
        b.name if b else "",
        str(h.capacity),
        sizes.get(h.size_class or "", ""),
        "; ".join(str(feats.get(f, f)) for f in h.features),
        _yn(h.is_active),
        h.notes,
        _yn(h.keep_free),
    ]


HALLS = Spec(
    entity="halls",
    label="Halls",
    model=Hall,
    columns=[
        Column(
            "name",
            "Name",
            True,
            synonyms=("hall", "hall name", "room", "room name"),
            example=("Hall 1", "Room A1"),
        ),
        Column("code", "Code", synonyms=("short name", "hall code")),
        Column("building", "Building", ref="building", synonyms=("block",)),
        Column(
            "capacity",
            "Capacity",
            True,
            parse_int,
            synonyms=("seats", "strength", "size"),
            help="Number of seats.",
        ),
        Column(
            "size_class",
            "Size class",
            ref="lookup:size_class",
            help="Leave blank to set it from the capacity.",
        ),
        Column(
            "features",
            "Features",
            parse=parse_list,
            ref="lookup:hall_feature",
            help="Separate several with ;",
        ),
        Column("is_active", "Active", parse=parse_bool, choices=YES_NO),
        Column("notes", "Notes"),
        Column(
            "keep_free",
            "Keep free for activities",
            parse=parse_bool,
            choices=YES_NO,
            help="Yes: avoid this hall once the activity time on the Rules page starts.",
        ),
    ],
    instructions=[
        "One row per hall. Halls are matched by name: an existing name updates that hall."
    ],
    examples=[
        ["Hall 1", "H1", "Main building", "60", "", "Projector", "Yes", "", ""],
        ["Room A1", "A1", "Annexe", "36", "", "", "Yes", "Shared with another department", "Yes"],
    ],
    match_key=lambda r: norm(r["name"]) if r.get("name") else None,
    row_key=lambda h: [norm(h.name)],
    to_fields=_hall_fields,
    export_row=_hall_export,
    order_by=Hall.sort_order,
)


# ---------------------------------------------------------------- teachers
PRIORITY = enum_parser(
    {
        "top": ["Top", "Level 1"],
        "highest": ["Highest", "Level 2"],
        "high": ["High", "Level 3"],
        "normal": ["Normal", "Level 4"],
        "low": ["Low", "Level 5"],
    }
)
AFFILIATION = enum_parser(
    {"department": ["Department", "Dept"], "guest": ["Guest", "Guest faculty"], "other": ["Other"]}
)


def _teacher_key(r: dict[str, Any]) -> str | None:
    if r.get("email"):
        return "email:" + r["email"].lower()
    return "name:" + " ".join(tokens(r["full_name"])) if r.get("full_name") else None


def _teacher_row_key(t: Teacher) -> list[str]:
    keys = ["name:" + " ".join(tokens(t.full_name))]
    if t.email:
        keys.append("email:" + t.email.lower())
    return keys


def _teacher_fields(r: dict[str, Any], refs: RefContext, session: Session) -> dict[str, Any]:
    from saarini.services.lookups import designation_priorities

    out: dict[str, Any] = {"full_name": r["full_name"]}
    for k in (
        "title",
        "short_name",
        "email",
        "phone",
        "notes",
        "affiliation",
        "priority",
        "important",
        "max_periods_week",
        "max_periods_day",
        "max_days_week",
        "is_active",
    ):
        if r.get(k) is not None:
            out[k] = r[k]
    if r.get("designation") is not None:
        out["designation"] = _ref(refs, "lookup:designation", r["designation"]) or ""
        if "priority" not in out:
            out["priority"] = designation_priorities(session).get(out["designation"], "normal")
    out["display_name"] = display_name(out.get("title", ""), out["full_name"])
    if not out.get("short_name"):
        out["short_name"] = short_teacher_name(out.get("title", ""), out["full_name"])
    return out


def _teacher_export(t: Teacher, session: Session) -> list[str]:
    des = _lookup_labels(session, "designation")
    return [
        t.title,
        t.full_name,
        t.short_name,
        des.get(t.designation, t.designation),
        t.priority.capitalize(),
        t.affiliation.capitalize(),
        t.email,
        t.phone,
        _num(t.max_periods_week),
        _num(t.max_periods_day),
        _num(t.max_days_week),
        _yn(t.is_active),
        t.notes,
        _yn(t.important),
    ]


def _teacher_similar(r: dict[str, Any], session: Session) -> list[tuple[int, str]]:
    return [(i, n) for i, n in session.execute(select(Teacher.id, Teacher.full_name)).all()]


TEACHERS = Spec(
    entity="teachers",
    label="Teachers",
    model=Teacher,
    columns=[
        Column(
            "title", "Title", synonyms=("salutation",), choices=("Prof.", "Dr", "Mr", "Ms", "Mrs")
        ),
        Column(
            "full_name", "Full name", True, synonyms=("name", "teacher", "faculty", "teacher name")
        ),
        Column("short_name", "Short name", synonyms=("initials", "short")),
        Column("designation", "Designation", ref="lookup:designation", synonyms=("post", "rank")),
        Column(
            "priority",
            "Priority",
            parse=PRIORITY,
            choices=("Top", "Highest", "High", "Normal", "Low"),
            help="Level 1 is Top, Level 5 is Low. Leave blank to use the designation's priority.",
        ),
        Column(
            "affiliation",
            "Affiliation",
            parse=AFFILIATION,
            choices=("Department", "Guest", "Other"),
        ),
        Column("email", "Email", synonyms=("e-mail", "mail")),
        Column("phone", "Phone", synonyms=("mobile", "contact")),
        Column(
            "max_periods_week",
            "Max periods/week",
            parse=parse_int,
            synonyms=("max periods per week", "weekly load"),
        ),
        Column(
            "max_periods_day", "Max periods/day", parse=parse_int, synonyms=("max periods per day",)
        ),
        Column("max_days_week", "Max days/week", parse=parse_int, synonyms=("max days per week",)),
        Column("is_active", "Active", parse=parse_bool, choices=YES_NO),
        Column("notes", "Notes"),
        Column(
            "important",
            "Important",
            parse=parse_bool,
            choices=YES_NO,
            help="Yes: this teacher's timing wishes are hard rules, whatever their level.",
        ),
    ],
    instructions=[
        "One row per teacher. Teachers are matched by email, otherwise by full name.",
        "Titles (Dr, Prof.) can go in the Title column or at the start of the name.",
    ],
    examples=[
        [
            "Dr",
            "Demo Teacher 017",
            "",
            "Associate Professor",
            "",
            "Department",
            "",
            "",
            "16",
            "",
            "",
            "Yes",
            "",
            "",
        ],
        [
            "",
            "Demo Guest 101",
            "",
            "Guest Faculty",
            "",
            "Guest",
            "",
            "",
            "6",
            "",
            "2",
            "Yes",
            "Mon and Thu only",
            "",
        ],
    ],
    match_key=_teacher_key,
    row_key=_teacher_row_key,
    to_fields=_teacher_fields,
    export_row=_teacher_export,
    order_by=Teacher.full_name,
    warn_similar=_teacher_similar,
)


# ---------------------------------------------------------------- courses
COURSE_TYPE_SPELLINGS = {
    "dsc": "Core",
    "core (dsc)": "Core",
    "dse": "Elective",
    "elective (dse)": "Elective",
    "sbc": "Skill",
    "skill (sbc)": "Skill",
    "ge": "Open elective",
    "generic elective": "Open elective",
    "generic elective (ge)": "Open elective",
}


def parse_course_type(v: str) -> str:
    """DSC, DSE, SBC and GE are accepted as spellings for Core, Elective, Skill, Open elective."""
    text = " ".join(v.split())
    return COURSE_TYPE_SPELLINGS.get(text.lower(), text)


def parse_ltp(v: str) -> tuple[int, int, int] | None:
    """'3-1-0' -> (lecture, tutorial, practical) periods a week."""
    text = v.strip()
    if not text:
        return None
    parts = [p.strip() for p in text.replace("/", "-").replace(",", "-").split("-")]
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError("Write lecture-tutorial-practical periods like 3-1-0.")
    a, b, c = (int(p) for p in parts)
    return a, b, c


def _course_key(r: dict[str, Any]) -> str | None:
    if r.get("code"):
        return "code:" + norm(r["code"])
    return "name:" + norm(r["name"]) if r.get("name") else None


def _course_row_key(c: Course) -> list[str]:
    keys = ["name:" + norm(c.name)]
    if c.code:
        keys.insert(0, "code:" + norm(c.code))
    return keys


def _course_fields(r: dict[str, Any], refs: RefContext, session: Session) -> dict[str, Any]:
    out: dict[str, Any] = {"name": r["name"]}
    if r.get("code"):
        out["code"] = " ".join(r["code"].split()).upper()
    ltp = r.get("ltp")
    for k, f in (
        ("short_name", "short_name"),
        ("credits", "credits"),
        ("lecture", "default_lecture_periods"),
        ("tutorial", "default_tutorial_periods"),
        ("practical", "default_practical_periods"),
        ("block_pattern", "default_block_pattern"),
        ("notes", "notes"),
    ):
        if r.get(k) is not None:
            out[f] = r[k]
        elif ltp is not None and k in ("lecture", "tutorial", "practical"):
            out[f] = ltp[("lecture", "tutorial", "practical").index(k)]  # L-T-P fills blanks
    if r.get("type") is not None:
        out["type"] = _ref(refs, "lookup:course_type", r["type"]) or ""
    if r.get("required_features") is not None:
        out["required_features"] = [
            refs.final("lookup:hall_feature", f) for f in r["required_features"]
        ]
    if r.get("programme"):
        pid = int(refs.final("programme", r["programme"]))
        out["programme_hints"] = [{"programme_id": pid, "semester": r.get("semester")}]
    return out


def _course_export(c: Course, session: Session) -> list[str]:
    types = _lookup_labels(session, "course_type")
    feats = _lookup_labels(session, "hall_feature")
    hint = c.programme_hints[0] if c.programme_hints else {}
    prog = session.get(Programme, hint.get("programme_id")) if hint.get("programme_id") else None
    return [
        c.code or "",
        c.name,
        c.short_name,
        types.get(c.type, c.type),
        prog.code if prog else "",
        _num(hint.get("semester")),
        _num(c.credits),
        _num(c.default_lecture_periods),
        _num(c.default_tutorial_periods),
        _num(c.default_practical_periods),
        "" if c.default_block_pattern == "auto" else c.default_block_pattern,
        "; ".join(str(feats.get(f, f)) for f in c.required_features),
        c.notes,
        "",
    ]


COURSES = Spec(
    entity="courses",
    label="Courses",
    model=Course,
    columns=[
        Column("code", "Code", synonyms=("course code", "paper code")),
        Column("name", "Name", True, synonyms=("course", "course name", "title", "paper")),
        Column("short_name", "Short name", synonyms=("short",)),
        Column(
            "type",
            "Type",
            parse=parse_course_type,
            ref="lookup:course_type",
            synonyms=("course type", "kind"),
            help="Core (DSC), Elective (DSE), Skill (SBC), Open elective (GE) or Research.",
        ),
        Column("programme", "Programme", ref="programme", synonyms=("programme code", "program")),
        Column("semester", "Semester", parse=parse_int, synonyms=("sem",)),
        Column("credits", "Credits", parse=parse_float),
        Column("lecture", "Lecture periods", parse=parse_int, synonyms=("lectures", "l")),
        Column("tutorial", "Tutorial periods", parse=parse_int, synonyms=("tutorials", "t")),
        Column("practical", "Practical periods", parse=parse_int, synonyms=("practicals", "p")),
        Column(
            "block_pattern", "Block pattern", help="For example 2+1. Leave blank for automatic."
        ),
        Column(
            "required_features", "Required features", parse=parse_list, ref="lookup:hall_feature"
        ),
        Column("notes", "Notes"),
        Column(
            "ltp",
            "L-T-P",
            parse=parse_ltp,
            synonyms=("ltp", "l t p", "lecture tutorial practical"),
            help="Periods a week as lecture-tutorial-practical, like 3-1-0. "
            "Fills the three period columns when they are blank.",
        ),
    ],
    instructions=[
        "One row per course. Courses are matched by code, otherwise by name.",
        "Lecture, tutorial and practical periods are a week's defaults; offerings can change them.",
    ],
    examples=[
        [
            "DC 3.4",
            "Demo Course 3.4",
            "Demo Analytics",
            "Core",
            "DMBA",
            "3",
            "4",
            "3",
            "",
            "2",
            "2+1",
            "",
            "",
            "",
        ],
        [
            "EL F3",
            "Demo Elective F3",
            "",
            "Elective",
            "DMCOM",
            "3",
            "4",
            "3",
            "1",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "EL F4",
            "Demo Elective F4",
            "",
            "DSE",
            "DMCOM",
            "3",
            "4",
            "",
            "",
            "",
            "",
            "",
            "",
            "3-1-0",
        ],
    ],
    match_key=_course_key,
    row_key=_course_row_key,
    to_fields=_course_fields,
    export_row=_course_export,
    order_by=Course.code,
)


# ---------------------------------------------------------------- programmes
LEVEL = enum_parser(
    {
        "pg": ["PG", "Postgraduate"],
        "phd": ["Ph.D.", "PhD", "Doctoral"],
        "ug": ["UG", "Undergraduate"],
        "other": ["Other"],
    }
)


def _programme_fields(r: dict[str, Any], refs: RefContext, session: Session) -> dict[str, Any]:
    out: dict[str, Any] = {"name": r["name"], "code": r["code"]}
    if r.get("level") is not None:
        out["level"] = r["level"]
    if r.get("duration") is not None:
        out["duration_semesters"] = r["duration"]
    if r.get("colour") is not None:
        if not 1 <= r["colour"] <= 12:
            raise ValueError("Colour must be a number from 1 to 12.")
        out["colour"] = r["colour"]
    if r.get("rank_courses") is not None:
        out["rank_courses"] = r["rank_courses"]
    return out


PROGRAMMES = Spec(
    entity="programmes",
    label="Programmes",
    model=Programme,
    columns=[
        Column("name", "Name", True, synonyms=("programme", "programme name", "program")),
        Column("code", "Code", True, synonyms=("programme code", "short code")),
        Column("level", "Level", parse=LEVEL, choices=("PG", "Ph.D.", "UG", "Other")),
        Column(
            "duration", "Duration (semesters)", parse=parse_int, synonyms=("duration", "semesters")
        ),
        Column(
            "colour",
            "Colour",
            parse=parse_int,
            help="1 to 12, from the app's colour set. Blank picks one.",
        ),
        Column(
            "rank_courses",
            "Core courses first",
            parse=parse_bool,
            choices=YES_NO,
            help="Yes (M.Com): if something has to give, core courses are kept first, then "
            "electives, skill courses and tutorials. Leave No for other programmes.",
        ),
    ],
    instructions=["One row per programme. Programmes are matched by code."],
    examples=[
        ["Demo MBA (Analytics)", "DMBA", "PG", "4", "", "No"],
        ["Demo M.Com", "DMCOM", "PG", "4", "", "Yes"],
    ],
    match_key=lambda r: norm(r["code"]) if r.get("code") else None,
    row_key=lambda p: [norm(p.code)],
    to_fields=_programme_fields,
    export_row=lambda p, s: [
        p.name,
        p.code,
        {"pg": "PG", "phd": "Ph.D.", "ug": "UG"}.get(p.level, "Other"),
        str(p.duration_semesters),
        _num(p.colour),
        _yn(p.rank_courses),
    ],
    order_by=Programme.sort_order,
)

SPECS: dict[str, Spec] = {s.entity: s for s in (HALLS, TEACHERS, COURSES, PROGRAMMES)}
_ = (parse_text, STRENGTHS)  # available for later specs
