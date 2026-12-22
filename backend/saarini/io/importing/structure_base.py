"""Shared pieces of the term-scoped imports: the spec type, finding classes and courses by the
words a spreadsheet uses, parsing rows, and reading an audience written as text.

Depends on: db.models, domain.combos, io.importing.{columns,mapping,refs,engine}. Used by
structure_import (classes, groups, options, combinations, choices, offerings) and
course_plan_import (course plan, teacher allocation).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from rapidfuzz import process
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import Cohort, Course, Group, GroupSet, Programme
from saarini.domain.combos import normalise_track
from saarini.io.importing.columns import Column, parse_int
from saarini.io.importing.engine import ImportRequest, RowResult
from saarini.io.importing.mapping import auto_map
from saarini.io.importing.refs import RefContext, norm
from saarini.io.importing.tracker import Tracker
from saarini.services.term_compile import cohort_name

PROG = Column(
    "programme", "Programme", True, synonyms=("programme code", "program", "course of study")
)
SEM = Column("semester", "Semester", True, parse_int, synonyms=("sem",))


@dataclass
class StructSpec:
    entity: str
    label: str
    columns: list[Column]
    instructions: list[str]
    examples: list[list[str]]
    analyse: Callable[[Session, int, list[tuple[int, dict[str, Any], RowResult]], RefContext], Any]
    apply: Callable[[Session, int, Any, Tracker, int | None, str], None]
    # reads the headings in its own way (Student choices: repeated headings); None: `auto_map`
    mapper: Callable[[list[str], list[Column]], dict[int, str]] | None = None


# ------------------------------------------------------------------ shared
class ClassFinder:
    def __init__(self, session: Session, term_id: int, refs: RefContext) -> None:
        self.session, self.term_id, self.refs = session, term_id, refs
        self.cohorts = {
            (c.programme_id, c.semester): c
            for c in session.scalars(select(Cohort).where(Cohort.term_id == term_id))
        }

    def find(self, rec: dict[str, Any], res: RowResult) -> Cohort | None:
        prog_ref = self.refs.resolve("programme", rec.get("programme") or "")
        if prog_ref is None or prog_ref.startswith("create:"):
            res.errors["programme"] = f"No programme called “{rec.get('programme')}”. Add it first."
            return None
        c = self.cohorts.get((int(prog_ref), rec.get("semester") or 0))
        if c is None:
            prog = self.session.get(Programme, int(prog_ref))
            res.errors["semester"] = (
                f"There is no class {cohort_name(prog.code if prog else '', rec.get('semester') or 0)} in this term. Import classes first."
            )
        return c


def _parse_rows(
    req: ImportRequest,
    cols: list[Column],
    mapper: Callable[[list[str], list[Column]], dict[int, str]] | None = None,
) -> tuple[dict[int, str], list[str], list[tuple[int, dict[str, Any], RowResult]]]:
    mapping = req.mapping if req.mapping is not None else (mapper or auto_map)(req.headers, cols)
    by_key = {c.key: c for c in cols}
    missing = [c.label for c in cols if c.required and c.key not in mapping.values()]
    out = []
    for i, cells in enumerate(req.rows):
        if not any(c.strip() for c in cells):
            continue
        res = RowResult(index=i, status="new")
        rec: dict[str, Any] = {}
        for idx, key in mapping.items():
            col = by_key[key]
            text = cells[idx] if idx < len(cells) else ""
            try:
                v = col.parse(text)
            except ValueError as exc:
                res.errors[key] = str(exc)
                continue
            if v in (None, "", []) and col.required:
                res.errors[key] = "This is required."
            rec[key] = v
        if missing:
            res.errors.setdefault("_", "Some required columns are not matched.")
        res.record = rec
        out.append((i, rec, res))
    return mapping, missing, out


def _course_index(session: Session) -> dict[str, int]:
    idx: dict[str, int] = {}
    for c in session.scalars(select(Course)):
        idx.setdefault(norm(c.name), c.id)
        if c.short_name:
            idx.setdefault(norm(c.short_name), c.id)
        if c.code:
            idx[norm(c.code)] = c.id
    return idx


def course_error(value: str, index: dict[str, int]) -> str:
    """The sentence for a course that is not in the Courses list, with the closest name."""
    near = process.extractOne(norm(value), list(index), score_cutoff=70) if index else None
    hint = f" Did you mean “{near[0]}”?" if near else ""
    return f"No course with the code or name “{value}”.{hint} Import courses first."


def parse_audience_text(text: str, cohort: Cohort, session: Session) -> dict[str, Any]:
    """'All', 'Section A', 'Sections A+B', 'Elective F3', 'Track 1', 'Combos: X; Y', 'Group G1'
    (comma-separated)."""
    term: dict[str, Any] = {"cohort": cohort.id}
    t = (text or "").strip()
    if not t or t.lower() in ("all", "whole class", "everyone"):
        return {"any": [term]}
    sets = list(session.scalars(select(GroupSet).where(GroupSet.cohort_id == cohort.id)))
    for clause in [c.strip() for c in re.split(r",(?![^:]*;)", t) if c.strip()]:
        low = clause.lower()
        if low.startswith("combos:") or low.startswith("combinations:"):
            term["combinations"] = [
                x.strip() for x in re.split(r"[;,]", clause.split(":", 1)[1]) if x.strip()
            ]
            continue
        m = re.fullmatch(
            r"(sections?|electives?|groups?|tracks?)\s+(.+)", clause, flags=re.IGNORECASE
        )
        if not m:
            raise ValueError(
                f"“{clause}” is not an audience. Use All, Section A, Elective F3, Track 1, Group G1 or Combos: code; code."
            )
        what, values = (
            m.group(1).lower(),
            [v.strip() for v in re.split(r"[+;/&]| and ", m.group(2)) if v.strip()],
        )
        if what.startswith("track"):
            term["tracks"] = [t for t in (normalise_track(v) for v in values) if t]
        elif what.startswith("section"):
            term["sections"] = values
        elif what.startswith("elective"):
            term["electives"] = values
        else:
            for v in values:
                matches = [
                    gs
                    for gs in sets
                    if session.scalar(
                        select(Group.id).where(Group.group_set_id == gs.id, Group.name == v)
                    )
                ]
                if not matches:
                    raise ValueError(f"{cohort.display_name} has no group called {v}.")
                if len(matches) > 1:
                    raise ValueError(
                        f"{v} is in more than one group set of {cohort.display_name}; set it in the app instead."
                    )
                term.setdefault("groups", {}).setdefault(str(matches[0].id), []).append(v)
    return {"any": [term]}
