"""Timetable export (spec 13): Excel, PDF or both (a zip), for chosen views and entities.

Depends on: services.{export_data,issues}, domain.export_doc, io.{export_excel,export_pdf},
api.{crud,deps}. `GET /versions/{id}/export-check` says whether the version is a draft or still
has clashes, so the UI can warn before exporting.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from saarini.api.crud import get_or_404
from saarini.api.deps import DB, require_viewer
from saarini.api.errors import bad_request
from saarini.db.models import User, Version
from saarini.domain import export_doc as doc
from saarini.io.export_excel import write_workbook
from saarini.io.export_pdf import write_pdf
from saarini.messages import msg
from saarini.services import audit
from saarini.services.export_data import export_input
from saarini.services.issues import version_report

router = APIRouter(tags=["exports"])
View = Literal["hall", "day", "class", "teacher", "list", "workload", "utilisation"]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ExportIn(BaseModel):
    version_id: int
    views: list[View] = Field(default_factory=lambda: ["hall"], min_length=1)
    format: Literal["xlsx", "pdf", "both"] = "pdf"
    hall_ids: list[int] | None = None
    class_ids: list[int] | None = None
    teacher_ids: list[int] | None = None
    paper: Literal["A4", "A3"] = "A4"
    colour: bool = True
    font_size: float = Field(default=8.0, ge=5, le=14)
    include_teachers: bool = True
    merge_doubles: bool = True
    show_breaks: bool = False
    footer_extras: bool = True
    office_format: bool = False  # repeated cells, black and white, no footer extras
    show_codes: bool = False  # tutorial cells list the students' codes, like the official sheet


class ExportCheck(BaseModel):
    status: str
    is_draft: bool
    clashes: int
    unplaced: int


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "timetable"


@router.get("/versions/{version_id}/export-check", response_model=ExportCheck)
def export_check(
    version_id: int, _: User = Depends(require_viewer), session: Session = DB
) -> ExportCheck:
    v = get_or_404(session, Version, version_id, "timetable")
    _model, report = version_report(session, v)
    hard = sum(1 for i in report.issues if i.severity == "clash" and i.type != "unplaced")
    return ExportCheck(
        status=v.status, is_draft=v.status == "draft", clashes=hard, unplaced=report.unplaced
    )


class NoticeIn(BaseModel):
    a: int  # the earlier version
    b: int  # the newer version
    format: Literal["xlsx", "pdf", "both"] = "pdf"


@router.post("/exports/revision-notice")
def revision_notice(
    body: NoticeIn, actor: User = Depends(require_viewer), session: Session = DB
) -> Response:
    """What changed between two versions, by teacher and by class, as PDF and/or Excel."""
    from saarini.api.compare import compare_versions

    va, vb, changes = compare_versions(session, body.a, body.b)
    if not changes:
        raise bad_request(msg("notice_empty"))
    inp = export_input(session, vb)
    inp.title = f"REVISION NOTICE - {va.name} TO {vb.name}".upper()
    pages: list[doc.Page] = list(doc.notice_pages(changes, va.name, vb.name))
    opts = doc.Options(views=("workload",), footer_extras=True)
    audit.record(
        session, actor, "export", "version", vb.id, f"Revision notice {va.name} to {vb.name}"
    )
    base = f"revision-notice-{_slug(vb.name)}"
    files: dict[str, tuple[bytes, str]] = {}
    if body.format in ("xlsx", "both"):
        files[f"{base}.xlsx"] = (write_workbook(pages, inp, opts), XLSX)
    if body.format in ("pdf", "both"):
        files[f"{base}.pdf"] = (write_pdf(pages, inp, opts), "application/pdf")
    return _bundle(files, base)


@router.post("/exports/timetable")
def export_timetable(
    body: ExportIn, actor: User = Depends(require_viewer), session: Session = DB
) -> Response:
    v = get_or_404(session, Version, body.version_id, "timetable")
    inp = export_input(session, v)
    if not inp.placements:
        raise bad_request(msg("export_empty"))
    opts = doc.Options(
        views=tuple(body.views),
        hall_ids=tuple(body.hall_ids) if body.hall_ids is not None else None,
        class_ids=tuple(body.class_ids) if body.class_ids is not None else None,
        teacher_ids=tuple(body.teacher_ids) if body.teacher_ids is not None else None,
        merge_doubles=body.merge_doubles and not body.office_format,
        include_teachers=body.include_teachers,
        show_breaks=body.show_breaks,
        colour=body.colour and not body.office_format,
        paper=body.paper,
        font_size=body.font_size,
        footer_extras=body.footer_extras and not body.office_format,
        show_codes=body.show_codes,
    )
    pages = doc.build_pages(inp, opts)
    if not pages:
        raise bad_request(msg("export_empty"))
    audit.record(session, actor, "export", "version", v.id, f"Exported {v.name} ({body.format})")
    base = f"timetable-{_slug(v.name)}" + ("-draft" if inp.is_draft else "")
    files: dict[str, tuple[bytes, str]] = {}
    if body.format in ("xlsx", "both"):
        files[f"{base}.xlsx"] = (write_workbook(pages, inp, opts), XLSX)
    if body.format in ("pdf", "both"):
        files[f"{base}.pdf"] = (write_pdf(pages, inp, opts), "application/pdf")
    return _bundle(files, base)


def _bundle(files: dict[str, tuple[bytes, str]], base: str) -> Response:
    if len(files) == 1:
        ((name, (data, mime)),) = files.items()
        return _download(data, mime, name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (data, _mime) in files.items():
            z.writestr(name, data)
    return _download(buf.getvalue(), "application/zip", f"{base}.zip")


def _download(data: bytes, mime: str, name: str) -> Response:
    headers: dict[str, Any] = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content=data, media_type=mime, headers=headers)
