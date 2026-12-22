"""Imports: templates, reading uploaded files, preview, commit (with a backup first), recent
imports and undo. Also list exports in the same columns.

Depends on: io.tables, io.templates, io.importing.{engine,specs,availability_import,refs},
services.backups, api.deps, services.audit.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_editor, require_viewer
from saarini.api.errors import AppError, bad_request, not_found
from saarini.db.models import Building, ImportRecord, Lookup, Programme, Term, User
from saarini.domain.colleges import college_sheets, college_verdict, rows_from_header
from saarini.io import tables, templates
from saarini.io.importing import availability_import, engine, structure_import
from saarini.io.importing.columns import Column
from saarini.io.importing.engine import ImportBlocked, ImportRequest
from saarini.io.importing.specs import SPECS
from saarini.io.importing.structure_import import STRUCT_SPECS
from saarini.io.importing.tracker import undo_tracked
from saarini.services import audit, backups, tutorial_sync
from saarini.services.session_sync import sync_term
from saarini.services.term_compile import unit_index

router = APIRouter(tags=["imports"])
AVAILABILITY = {"teacher_availability": "teacher", "hall_availability": "hall"}
LABELS = {
    **{k: s.label for k, s in SPECS.items()},
    "teacher_availability": "Teacher availability",
    "hall_availability": "Hall availability",
    **{k: s.label for k, s in STRUCT_SPECS.items()},
}
ORDER = [
    "halls",
    "teachers",
    "teacher_availability",
    "hall_availability",
    "programmes",
    "courses",
    "classes",
    "groups",
    "elective_options",
    "combinations",
    "student_choices",
    "offerings",
    "course_plan",
    "teacher_allocation",
]
TERM_SCOPED = set(STRUCT_SPECS)
MAX_UPLOAD = 25 * 1024 * 1024
REF_TABLES = {"buildings": Building, "lookups": Lookup, "programmes": Programme}


class ColumnOut(BaseModel):
    key: str
    label: str
    required: bool
    help: str


class EntityOut(BaseModel):
    entity: str
    label: str
    columns: list[ColumnOut]
    term_scoped: bool = False


class SheetOut(BaseModel):
    name: str
    rows: list[list[str]]
    joined: bool = False  # the table made by joining one worksheet per college (student choices)


class ParseOut(BaseModel):
    filename: str
    sheets: list[SheetOut]


class ImportBody(BaseModel):
    headers: list[str]
    rows: list[list[str]] = Field(max_length=20_000)
    mapping: dict[str, str] | None = None  # header index (as text) -> column key; "" ignores
    mode: Literal["add", "upsert", "replace"] = "upsert"
    resolutions: dict[str, dict[str, str]] = Field(default_factory=dict)
    row_matches: dict[str, int] = Field(default_factory=dict)
    skip_errors: bool = False
    filename: str = ""
    term_id: int | None = None


class RowOut(BaseModel):
    index: int
    status: str
    errors: dict[str, str]
    warnings: list[str]
    match_id: int | None
    match_label: str
    similar: list[dict[str, Any]]


class UnknownOut(BaseModel):
    kind: str
    column: str
    value: str
    suggestions: list[dict[str, Any]]
    creatable: bool
    resolution: str


class PreviewOut(BaseModel):
    mapping: dict[str, str]
    columns: list[ColumnOut]
    missing_columns: list[str]
    rows: list[RowOut]
    unknown: list[UnknownOut]
    summary: dict[str, int]


class CommitOut(BaseModel):
    import_id: int
    summary: dict[str, int]


class ImportOut(BaseModel):
    id: int
    at: datetime
    username: str
    entity: str
    label: str
    filename: str
    mode: str
    stats: dict[str, Any]
    undone_at: datetime | None


def _columns(entity: str) -> list[Column]:
    if entity in AVAILABILITY:
        return availability_import.columns(AVAILABILITY[entity])
    if entity in SPECS:
        return SPECS[entity].columns
    if entity in STRUCT_SPECS:
        return STRUCT_SPECS[entity].columns
    raise not_found("list")


def _term(body_term: int | None, entity: str) -> int:
    if entity in TERM_SCOPED and not body_term:
        raise bad_request("Choose a term first.")
    return int(body_term or 0)


def _cols_out(cols: list[Column]) -> list[ColumnOut]:
    return [ColumnOut(key=c.key, label=c.label, required=c.required, help=c.help) for c in cols]


def _request(body: ImportBody) -> ImportRequest:
    mapping = None
    if body.mapping is not None:
        mapping = {int(k): v for k, v in body.mapping.items() if v}
    return ImportRequest(
        headers=body.headers,
        rows=body.rows,
        mapping=mapping,
        mode=body.mode,
        resolutions=body.resolutions,
        row_matches={int(k): v for k, v in body.row_matches.items()},
        skip_errors=body.skip_errors,
    )


def _choices(session: Session) -> dict[str, list[str]]:
    def labels(kind: str) -> list[str]:
        return [
            r.label
            for r in session.scalars(
                select(Lookup).where(Lookup.kind == kind).order_by(Lookup.sort_order)
            )
        ]

    return {
        "designation": labels("designation"),
        "type": labels("course_type"),
        "size_class": labels("size_class"),
        "programme": [p.code for p in session.scalars(select(Programme))],
    }


def _xlsx(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/imports/entities", response_model=list[EntityOut])
def entities(_: User = Depends(require_viewer)) -> list[EntityOut]:
    return [
        EntityOut(
            entity=e, label=LABELS[e], columns=_cols_out(_columns(e)), term_scoped=e in TERM_SCOPED
        )
        for e in ORDER
    ]


@router.get("/imports/templates/{entity}")
def template(entity: str, _: User = Depends(require_viewer), session: Session = DB) -> Response:
    cols = _columns(entity)
    if entity in AVAILABILITY:
        who = "Teacher" if entity == "teacher_availability" else "Hall"
        examples = [
            [
                "Dr Demo Teacher 017" if who == "Teacher" else "Hall 1",
                "Monday",
                "P1-P2",
                "Unavailable",
            ],
            ["Dr Demo Teacher 017" if who == "Teacher" else "Hall 1", "Friday", "P9-P10", "Avoid"],
        ]
        instructions = [
            f"One row per {who.lower()}, day and run of periods. Later rows win if they overlap.",
            "Periods can be written as P1-P4, P3, 1-4 or as times like 08:25-12:15.",
        ]
    elif entity in STRUCT_SPECS:
        sspec = STRUCT_SPECS[entity]
        examples, instructions = sspec.examples, sspec.instructions
    else:
        spec = SPECS[entity]
        examples, instructions = spec.examples, spec.instructions
    data = templates.build_template(LABELS[entity], cols, instructions, examples, _choices(session))
    return _xlsx(data, f"saarini-{entity}-template.xlsx")


@router.get("/exports/{entity}")
def export(
    entity: str,
    term_id: int | None = None,
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> Response:
    if entity in STRUCT_SPECS:
        rows = structure_import.export_rows(session, entity, _term(term_id, entity))
    elif entity in AVAILABILITY:
        rows = availability_import.export_rows(session, AVAILABILITY[entity])
    elif entity in SPECS:
        spec = SPECS[entity]
        q = select(spec.model)
        if spec.order_by is not None:
            q = q.order_by(spec.order_by)
        rows = [spec.export_row(r, session) for r in session.scalars(q)]
    else:
        raise not_found("list")
    stamp = datetime.now().strftime("%Y-%m-%d")
    cols, rows = structure_import.trim_unused(entity, _columns(entity), rows)
    return _xlsx(
        templates.build_export(LABELS[entity], cols, rows),
        f"saarini-{entity}-{stamp}.xlsx",
    )


class SheetResultOut(BaseModel):
    entity: str
    label: str
    summary: dict[str, int]
    errors: list[str]
    warnings: list[str] = Field(default_factory=list)


class WorkbookOut(BaseModel):
    sheets: list[SheetResultOut]
    import_id: int | None = None


@router.get("/exports/workbook/{term_id}")
def export_setup_workbook(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> Response:
    from saarini.io.workbook import export_workbook

    stamp = datetime.now().strftime("%Y-%m-%d")
    return _xlsx(export_workbook(session, term_id), f"saarini-setup-{stamp}.xlsx")


@router.get("/imports/setup-template/{term_id}")
def setup_template(
    term_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> Response:
    """The pre-filled workbook the office fills in and uploads (current state, drafted tabs)."""
    from saarini.io.setup_template import build_setup_template

    if session.get(Term, term_id) is None:
        raise not_found("term")
    stamp = datetime.now().strftime("%Y-%m-%d")
    return _xlsx(build_setup_template(session, term_id), f"saarini-term-setup-{stamp}.xlsx")


@router.post("/imports/workbook/{term_id}/preview", response_model=WorkbookOut)
async def preview_setup_workbook(
    term_id: int, file: UploadFile, _: User = Depends(require_editor), session: Session = DB
) -> WorkbookOut:
    from saarini.io.workbook import preview_workbook

    data = await file.read(MAX_UPLOAD + 1)
    try:
        results = preview_workbook(session, data, file.filename or "", term_id)
    except ValueError as exc:
        raise bad_request(str(exc)) from exc
    return WorkbookOut(sheets=[SheetResultOut(**r.__dict__) for r in results])


@router.post("/imports/workbook/{term_id}/commit", response_model=WorkbookOut)
async def commit_setup_workbook(
    term_id: int,
    file: UploadFile,
    request: Request,
    skip_errors: bool = False,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> WorkbookOut:
    from saarini.io.workbook import import_workbook

    data = await file.read(MAX_UPLOAD + 1)
    cfg = request.app.state.config
    session.commit()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")
    try:
        results, undo = import_workbook(
            session, data, file.filename or "", term_id, actor.id, skip_errors
        )
    except ImportBlocked as exc:
        session.rollback()
        raise AppError(400, "import_blocked", str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise bad_request(str(exc)) from exc
    stats = {
        k: sum(r.summary.get(k, 0) for r in results)
        for k in ("new", "update", "unchanged", "error")
    }
    rec = ImportRecord(
        user_id=actor.id,
        username=actor.username,
        entity="workbook",
        filename=(file.filename or "")[:255],
        mode="upsert",
        stats=stats,
        undo=undo,
    )
    session.add(rec)
    session.flush()
    audit.record(session, actor, "import", "workbook", rec.id, f"{file.filename}: {stats}")
    return WorkbookOut(sheets=[SheetResultOut(**r.__dict__) for r in results], import_id=rec.id)


@router.post("/imports/parse", response_model=ParseOut)
async def parse(
    file: UploadFile, entity: str | None = None, _: User = Depends(require_editor)
) -> ParseOut:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise bad_request("This file is larger than 25 MB. Split it and import the parts.")
    try:
        sheets = tables.read_any(file.filename or "", data)
    except ValueError as exc:
        raise bad_request(str(exc)) from exc
    joined = (
        college_sheets([(s.name, s.rows) for s in sheets]) if entity == "student_choices" else None
    )
    if entity == "student_choices":  # empty or title rows above the headings are not data
        for s in sheets:
            s.rows = rows_from_header(s.rows)
    out = [SheetOut(name=s.name, rows=s.rows) for s in sheets]
    # Student choices only: a workbook with one worksheet per college (the title is the college)
    # is also offered as one table with a College column, so the other colleges are counted apart.
    # First when a title is plainly a college; otherwise last, so a workbook of "Sem III" / "Sem IV"
    # sheets is read exactly as before.
    if joined is not None:
        head, body = joined
        table = SheetOut(
            name=f"All colleges ({len(sheets)} sheets)", rows=[head, *body], joined=True
        )
        looks = any(college_verdict(s.name) in ("doc", "other") and s.name.strip() for s in sheets)
        out = [table, *out] if looks else [*out, table]
    return ParseOut(filename=file.filename or "", sheets=out)


def _undo_structure(session: Session, sub: dict[str, Any]) -> None:
    """Undo a structure import, then bring the automatic groups and sessions back in step: the
    hidden group sets an import made (tutorial parts, practical halves) are not in its record, so
    they are dropped here when no course needs them any more."""
    undo_tracked(session, sub)
    term_id = sub["term_id"]
    tutorial_sync.sync_term(session, term_id)
    sync_term(session, unit_index(session, term_id), term_id)


def undo_workbook(session: Session, data: dict[str, Any]) -> None:
    """Undo a whole-workbook import: each sheet in reverse order."""
    for entity, sub in reversed(data["parts"]):
        if sub.get("tracked"):
            _undo_structure(session, sub)
        elif entity in AVAILABILITY:
            availability_import.undo(session, sub)
        else:
            engine.undo_import(session, SPECS[entity].model, sub, REF_TABLES)


def _unknown_out(refs: Any, cols: list[Column]) -> list[UnknownOut]:
    by_ref = {c.ref: c.label for c in cols if c.ref}
    return [
        UnknownOut(
            kind=u.kind,
            column=by_ref.get(u.kind) or u.kind,
            value=u.value,
            suggestions=u.suggestions,
            creatable=u.creatable,
            resolution=u.resolution,
        )
        for u in refs.unknown.values()
    ]


def _rows_out(rows: list[Any]) -> list[RowOut]:
    return [
        RowOut(
            index=r.index,
            status=r.status,
            errors=r.errors,
            warnings=r.warnings,
            match_id=r.match_id,
            match_label=r.match_label,
            similar=r.similar,
        )
        for r in rows
    ]


@router.post("/imports/{entity}/preview", response_model=PreviewOut)
def preview(
    entity: str, body: ImportBody, _: User = Depends(require_editor), session: Session = DB
) -> PreviewOut:
    cols = _columns(entity)
    req = _request(body)
    if entity in STRUCT_SPECS:
        sa = structure_import.analyse(session, entity, _term(body.term_id, entity), req)
        session.rollback()  # preview never writes
        return PreviewOut(
            mapping={str(k): v for k, v in sa["mapping"].items()},
            columns=_cols_out(cols),
            missing_columns=sa["missing"],
            rows=_rows_out(sa["rows"]),
            unknown=_unknown_out(sa["refs"], cols),
            summary=sa["summary"],
        )
    if entity in AVAILABILITY:
        a = availability_import.analyse(session, AVAILABILITY[entity], req)
        mapping, missing, rows, refs, summary = (
            a["mapping"],
            a["missing"],
            a["rows"],
            a["refs"],
            a["summary"],
        )
    else:
        an = engine.analyse(session, SPECS[entity], req)
        mapping, missing, rows, refs, summary = (
            an.mapping,
            an.missing_columns,
            an.rows,
            an.refs,
            an.summary(),
        )
    session.rollback()  # preview never writes
    return PreviewOut(
        mapping={str(k): v for k, v in mapping.items()},
        columns=_cols_out(cols),
        missing_columns=missing,
        rows=_rows_out(rows),
        unknown=_unknown_out(refs, cols),
        summary=summary,
    )


@router.post("/imports/{entity}/commit", response_model=CommitOut)
def commit(
    entity: str,
    body: ImportBody,
    request: Request,
    actor: User = Depends(require_editor),
    session: Session = DB,
) -> CommitOut:
    _columns(entity)
    cfg = request.app.state.config
    session.commit()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")
    req = _request(body)
    try:
        if entity in STRUCT_SPECS:
            summary, undo = structure_import.commit(
                session, entity, _term(body.term_id, entity), req, actor.id
            )
        elif entity in AVAILABILITY:
            summary, undo = availability_import.commit(session, AVAILABILITY[entity], req, actor.id)
        else:
            summary, undo = engine.commit(session, SPECS[entity], req, actor.id)
    except ImportBlocked as exc:
        session.rollback()
        raise AppError(400, "import_blocked", str(exc)) from exc
    rec = ImportRecord(
        user_id=actor.id,
        username=actor.username,
        entity=entity,
        filename=body.filename[:255],
        mode=body.mode,
        stats=summary,
        undo=undo,
    )
    session.add(rec)
    session.flush()
    audit.record(
        session, actor, "import", entity, rec.id, f"{body.filename or 'pasted rows'}: {summary}"
    )
    return CommitOut(import_id=rec.id, summary=summary)


@router.get("/imports", response_model=list[ImportOut])
def recent(_: User = Depends(require_viewer), session: Session = DB) -> list[ImportOut]:
    rows = session.scalars(select(ImportRecord).order_by(ImportRecord.id.desc()).limit(30))
    return [
        ImportOut(
            id=r.id,
            at=r.at,
            username=r.username,
            entity=r.entity,
            label=LABELS.get(r.entity, r.entity),
            filename=r.filename,
            mode=r.mode,
            stats=r.stats,
            undone_at=r.undone_at,
        )
        for r in rows
    ]


@router.post("/imports/{import_id}/undo", response_model=ImportOut)
def undo(
    import_id: int, request: Request, actor: User = Depends(require_editor), session: Session = DB
) -> ImportOut:
    rec = session.get(ImportRecord, import_id)
    if rec is None:
        raise not_found("import")
    if rec.undone_at is not None:
        raise bad_request("This import has already been undone.")
    cfg = request.app.state.config
    session.commit()
    backups.create_backup(cfg.db_path, cfg.backups_dir, "pre-import")
    if rec.undo.get("workbook"):
        undo_workbook(session, rec.undo)
    elif rec.undo.get("tracked"):
        _undo_structure(session, rec.undo)
    elif rec.entity in AVAILABILITY:
        availability_import.undo(session, rec.undo)
    else:
        engine.undo_import(session, SPECS[rec.entity].model, rec.undo, REF_TABLES)
    rec.undone_at = datetime.now(UTC)
    audit.record(session, actor, "import_undo", rec.entity, rec.id, rec.filename)
    session.flush()
    return ImportOut(
        id=rec.id,
        at=rec.at,
        username=rec.username,
        entity=rec.entity,
        label=LABELS.get(rec.entity, rec.entity),
        filename=rec.filename,
        mode=rec.mode,
        stats=rec.stats,
        undone_at=rec.undone_at,
    )
