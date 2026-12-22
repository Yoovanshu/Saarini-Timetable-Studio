"""Import availability rows: owner (teacher or hall), day, periods ("P1-P4" or "08:25-12:15"),
state. Rows are merged into each owner's default grid (for every term).

Depends on: db.models (Availability, Term, TimeTemplate), domain.availability,
io.importing.{columns,refs,engine}. Periods are read using the newest term's time grid.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Availability, Term, TimeTemplate
from saarini.domain.availability import clean_grid, parse_period_range
from saarini.domain.timegrid import default_period_dicts
from saarini.io.importing.columns import Column, enum_parser
from saarini.io.importing.engine import ImportBlocked, ImportRequest, RowResult
from saarini.io.importing.mapping import auto_map
from saarini.io.importing.refs import RefContext
from saarini.services.availability import get_row

DAY = enum_parser(
    {
        "0": ["Monday", "Mon", "M"],
        "1": ["Tuesday", "Tue", "Tues"],
        "2": ["Wednesday", "Wed"],
        "3": ["Thursday", "Thu", "Thur", "Thurs"],
        "4": ["Friday", "Fri"],
        "5": ["Saturday", "Sat"],
    }
)
STATE = enum_parser(
    {
        "preferred": ["Preferred", "Prefer", "Yes"],
        "neutral": ["Neutral", "Clear", "Any"],
        "avoid": ["Avoid", "Rather not"],
        "unavailable": ["Unavailable", "No", "Not available", "Busy"],
    }
)


def columns(owner: str) -> list[Column]:
    label = "Teacher" if owner == "teacher" else "Hall"
    syn = (
        ("faculty", "teacher name", "name") if owner == "teacher" else ("room", "hall name", "name")
    )
    return [
        Column("owner", label, True, ref=owner, synonyms=syn),
        Column(
            "day",
            "Day",
            True,
            DAY,
            synonyms=("weekday",),
            choices=("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"),
        ),
        Column(
            "periods",
            "Periods",
            True,
            synonyms=("period", "time", "times", "slots"),
            help="P1-P4, P3, 1-4 or 08:25-12:15",
        ),
        Column(
            "state",
            "State",
            True,
            STATE,
            synonyms=("availability", "status"),
            choices=("Preferred", "Neutral", "Avoid", "Unavailable"),
        ),
    ]


def _periods(session: Session) -> tuple[list[str], list[tuple[str, str]]]:
    term = session.scalar(select(Term).order_by(Term.id.desc()).limit(1))
    t = (
        session.scalar(select(TimeTemplate).where(TimeTemplate.term_id == term.id))
        if term
        else None
    )
    periods = t.periods if t else default_period_dicts()
    return [str(p["label"]) for p in periods], [(str(p["start"]), str(p["end"])) for p in periods]


def analyse(
    session: Session, owner: str, req: ImportRequest, refs: RefContext | None = None
) -> dict[str, Any]:
    refs = refs or RefContext(session, resolutions=req.resolutions)
    cols = columns(owner)
    by_key = {c.key: c for c in cols}
    mapping = req.mapping if req.mapping is not None else auto_map(req.headers, cols)
    missing = [c.label for c in cols if c.required and c.key not in mapping.values()]
    labels, times = _periods(session)
    results: list[RowResult] = []
    changes: dict[int, dict[str, dict[str, str]]] = {}
    for i, cells in enumerate(req.rows):
        if not any(c.strip() for c in cells):
            continue
        res = RowResult(index=i, status="update")
        rec: dict[str, Any] = {}
        for idx, key in mapping.items():
            text = cells[idx] if idx < len(cells) else ""
            try:
                v = by_key[key].parse(text)
            except ValueError as exc:
                res.errors[key] = str(exc)
                continue
            if v in (None, ""):
                res.errors[key] = "This is required."
                continue
            rec[key] = v
        if "owner" in rec:
            got = refs.resolve(owner, rec["owner"])
            if got is None:
                res.errors["owner"] = (
                    f"No {owner} called “{rec['owner']}”. Add them first or pick a match."
                )
            else:
                rec["owner_id"] = int(got)
        if "periods" in rec:
            try:
                rec["period_list"] = parse_period_range(rec["periods"], labels, times)
            except ValueError as exc:
                res.errors["periods"] = str(exc)
        if missing:
            res.errors.setdefault("_", "Some required columns are not matched.")
        res.record = rec
        if res.errors:
            res.status = "error"
        else:
            cells_ = changes.setdefault(rec["owner_id"], {}).setdefault(rec["day"], {})
            for p in rec["period_list"]:
                cells_[str(p)] = rec["state"]
        results.append(res)
    summary = {"new": 0, "update": 0, "unchanged": 0, "skip": 0, "error": 0, "delete": 0}
    for r in results:
        summary[r.status] += 1
    return {
        "mapping": mapping,
        "missing": missing,
        "rows": results,
        "changes": changes,
        "summary": summary,
        "refs": refs,
        "columns": cols,
    }


def commit(
    session: Session, owner: str, req: ImportRequest, actor_id: int | None
) -> tuple[dict[str, int], dict[str, Any]]:
    a = analyse(session, owner, req)
    if a["missing"]:
        raise ImportBlocked("Match these required columns first: " + ", ".join(a["missing"]))
    if a["summary"]["error"] and not req.skip_errors:
        raise ImportBlocked("Some rows have problems. Fix them, or choose to skip them.")
    before: list[dict[str, Any]] = []
    for owner_id, days in a["changes"].items():
        row = get_row(session, owner, owner_id, None)
        before.append({"owner_id": owner_id, "grid": row.grid if row else None})
        base: dict[str, dict[str, str]] = (
            {}
            if (row is None or req.mode == "replace")
            else {d: dict(cells) for d, cells in row.grid.items()}
        )
        for day, cells in days.items():
            base.setdefault(day, {}).update(cells)
        grid = clean_grid(base)
        if row is None:
            session.add(
                Availability(
                    owner_type=owner,
                    owner_id=owner_id,
                    term_id=None,
                    grid=grid,
                    updated_by=actor_id,
                )
            )
        else:
            row.grid = grid
            row.updated_by = actor_id
    session.flush()
    return a["summary"], {"availability": owner, "before": before}


def undo(session: Session, data: dict[str, Any]) -> None:
    owner = data["availability"]
    for item in data["before"]:
        row = get_row(session, owner, item["owner_id"], None)
        if item["grid"] is None:
            if row is not None:
                session.delete(row)
        elif row is not None:
            row.grid = item["grid"]
        else:
            session.add(
                Availability(
                    owner_type=owner, owner_id=item["owner_id"], term_id=None, grid=item["grid"]
                )
            )
    session.flush()


def export_rows(session: Session, owner: str) -> list[list[str]]:
    """One row per owner, day and run of equal states, using the newest term's period labels."""
    from saarini.db.models import Hall, Teacher

    labels, _ = _periods(session)
    if owner == "teacher":
        names = {t.id: t.full_name for t in session.scalars(select(Teacher))}
    else:
        names = {h.id: h.name for h in session.scalars(select(Hall))}
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    out: list[list[str]] = []
    rows = session.scalars(
        select(Availability).where(Availability.owner_type == owner, Availability.term_id.is_(None))
    )
    for row in rows:
        if row.owner_id not in names:
            continue
        for d in sorted(row.grid, key=int):
            cells = {int(p): s for p, s in row.grid[d].items()}
            ps = sorted(cells)
            start = 0
            while start < len(ps):
                end = start
                while (
                    end + 1 < len(ps)
                    and ps[end + 1] == ps[end] + 1
                    and cells[ps[end + 1]] == cells[ps[start]]
                ):
                    end += 1
                a, b = ps[start], ps[end]
                label = labels[a - 1] if a == b else f"{labels[a - 1]}-{labels[b - 1]}"
                out.append([names[row.owner_id], days[int(d)], label, cells[a].capitalize()])
                start = end + 1
    return out
