"""The full setup workbook (spec 12): every list of a term in one Excel file, in import order.
Export it, edit it in Excel, import it back (a safe round trip). The synthetic data generator
writes the same format.

Depends on: openpyxl, io.{tables,templates}, io.importing.{engine,specs,availability_import,
structure_import}. Importing runs every sheet in order inside one transaction; a preview runs
the same steps inside a savepoint and rolls them back.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.domain.colleges import rows_from_header
from saarini.io import tables
from saarini.io.importing import availability_import, engine, structure_import
from saarini.io.importing.engine import ImportBlocked, ImportRequest
from saarini.io.importing.specs import SPECS
from saarini.io.importing.structure_import import STRUCT_SPECS, trim_unused
from saarini.io.templates import _header

ORDER = [
    "programmes",
    "halls",
    "teachers",
    "courses",
    "teacher_availability",
    "hall_availability",
    "classes",
    "groups",
    "elective_options",
    "combinations",
    "student_choices",
    "offerings",
    "course_plan",
    "teacher_allocation",
]
# Other names a sheet may carry: the office's own words for the same list.
ALIASES = {
    "subjects": "elective_options",
    "electives offered": "elective_options",
    "student numbers": "combinations",
    "teachers allocated": "teacher_allocation",
}
LABELS = {
    **{k: s.label for k, s in SPECS.items()},
    **{k: s.label for k, s in STRUCT_SPECS.items()},
    "teacher_availability": "Teacher availability",
    "hall_availability": "Hall availability",
}
AVAIL = {"teacher_availability": "teacher", "hall_availability": "hall"}


def columns(entity: str) -> list[Any]:
    if entity in AVAIL:
        return availability_import.columns(AVAIL[entity])
    if entity in STRUCT_SPECS:
        return STRUCT_SPECS[entity].columns
    return SPECS[entity].columns


def export_rows(session: Session, entity: str, term_id: int) -> list[list[str]]:
    if entity in AVAIL:
        return availability_import.export_rows(session, AVAIL[entity])
    if entity in STRUCT_SPECS:
        return structure_import.export_rows(session, entity, term_id)
    spec = SPECS[entity]
    q = select(spec.model)
    if spec.order_by is not None:
        q = q.order_by(spec.order_by)
    return [spec.export_row(r, session) for r in session.scalars(q)]


def build_workbook(sheets: Sequence[tuple[str, Sequence[Sequence[str]]]]) -> bytes:
    """sheets: (entity, rows without header) in ORDER."""
    wb = Workbook()
    first = wb.active
    assert first is not None
    wb.remove(first)
    for entity, rows in sheets:
        ws = wb.create_sheet(LABELS[entity][:31])
        cols, rows = trim_unused(entity, columns(entity), [list(r) for r in rows])
        _header(ws, cols, mark_required=False)
        for r in rows:
            ws.append(
                [
                    int(v)
                    if isinstance(v, str) and v.isdigit() and len(v) < 10 and not v.startswith("0")
                    else v
                    for v in r
                ]
            )
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_workbook(session: Session, term_id: int) -> bytes:
    return build_workbook(
        [(e, export_rows(session, e, term_id)) for e in ORDER if e != "student_choices"]
    )


@dataclass
class SheetResult:
    entity: str
    label: str
    summary: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _run(
    session: Session,
    data: bytes,
    filename: str,
    term_id: int,
    actor_id: int | None,
    skip_errors: bool,
) -> tuple[list[SheetResult], list[tuple[str, dict[str, Any]]]]:
    sheets = {s.name.strip().lower(): s for s in tables.read_any(filename, data)}
    for alias, entity in ALIASES.items():  # the office's own sheet names
        if alias in sheets:
            sheets.setdefault(LABELS[entity].lower(), sheets[alias])
    results: list[SheetResult] = []
    parts: list[tuple[str, dict[str, Any]]] = []
    for entity in ORDER:
        sheet = sheets.get(LABELS[entity].lower())
        if sheet is None or len(sheet.rows) < 2:
            continue
        rows = rows_from_header(sheet.rows) if entity == "student_choices" else sheet.rows
        req = ImportRequest(headers=rows[0], rows=rows[1:], mode="upsert", skip_errors=skip_errors)
        res = SheetResult(entity, LABELS[entity])
        if entity == "student_choices" and any(r.entity == "combinations" for r in results):
            res.warnings.append(
                "This file has both Combinations and Student choices. Student choices are read "
                "second, so they win."
            )
        try:
            if entity in STRUCT_SPECS:
                pre = structure_import.analyse(session, entity, term_id, req)
                bad = [r for r in pre["rows"] if r.status == "error"]
                res.errors = [
                    f"Row {r.index + 2}: {'; '.join(r.errors.values())}" for r in bad[:20]
                ]
                summary, undo = structure_import.commit(session, entity, term_id, req, actor_id)
            elif entity in AVAIL:
                pre = availability_import.analyse(session, AVAIL[entity], req)
                res.errors = [
                    f"Row {r.index + 2}: {'; '.join(r.errors.values())}"
                    for r in pre["rows"]
                    if r.status == "error"
                ][:20]
                summary, undo = availability_import.commit(session, AVAIL[entity], req, actor_id)
            else:
                an = engine.analyse(session, SPECS[entity], req)
                res.errors = [
                    f"Row {r.index + 2}: {'; '.join(r.errors.values())}"
                    for r in an.rows
                    if r.status == "error"
                ][:20]
                summary, undo = engine.commit(session, SPECS[entity], req, actor_id)
            res.summary = summary
            parts.append((entity, undo))
        except ImportBlocked as exc:
            res.errors = res.errors or [str(exc)]
            res.summary = {"error": len(res.errors)}
        results.append(res)
        session.flush()
    return results, parts


def preview_workbook(
    session: Session, data: bytes, filename: str, term_id: int
) -> list[SheetResult]:
    nested = session.begin_nested()
    try:
        results, _ = _run(session, data, filename, term_id, None, skip_errors=True)
    finally:
        nested.rollback()
    return results


def import_workbook(
    session: Session,
    data: bytes,
    filename: str,
    term_id: int,
    actor_id: int | None,
    skip_errors: bool,
) -> tuple[list[SheetResult], dict[str, Any]]:
    results, parts = _run(session, data, filename, term_id, actor_id, skip_errors)
    if not skip_errors and any(r.errors for r in results):
        raise ImportBlocked(
            "Some sheets have problems. Fix them, or choose to skip rows with problems."
        )
    return results, {"workbook": True, "parts": parts, "term_id": term_id}
