"""POST /terms/{term_id}/student-groups: upload a student sheet, get back an Excel file that says
which group (lecture, tutorial, practical) every student is in, with a clash check per student.

Depends on: services.student_groups, io.student_groups_xlsx, api.{deps,errors}. Stores NOTHING: the
sheet is read in memory, the Excel file is built in memory and returned; there is no database
write, no audit row and no log line with a name or roll number. The file holds student names, so
the reply is marked `no-store` and the screen tells the admin to keep it private. Only counts and
the college names as the sheet spells them go in the reply headers (never a student).
"""

from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.api.deps import DB, require_viewer
from saarini.api.errors import bad_request, not_found
from saarini.db.models import SolverSettings, User, Version
from saarini.io.student_groups_xlsx import to_xlsx
from saarini.messages import msg
from saarini.services import student_groups as svc

router = APIRouter(tags=["student-groups"])
MAX_UPLOAD = 25 * 1024 * 1024
EXPOSED = (
    "Content-Disposition",
    "X-Students-Matched",
    "X-Students-Not-Matched",
    "X-Students-With-Clash",
    "X-Students-Unplaced",
    "X-Sessions-Unplaced",
    "X-Students-Replaced",
    "X-Students-Doc",
    "X-Students-Other-College",
    "X-Students-Unrecognised-College",
    "X-Colleges",
)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post("/terms/{term_id}/student-groups")
async def student_groups(
    term_id: int,
    file: UploadFile,
    version: int,
    cohort_id: int | None = None,
    _: User = Depends(require_viewer),
    session: Session = DB,
) -> Response:
    v = session.get(Version, version)
    if v is None or v.term_id != term_id:
        raise not_found("timetable")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise bad_request(msg("sg_too_big"))
    try:
        sheet = svc.read_sheet(file.filename or "", data)
        report = svc.generate(session, version, sheet, cohort_id)
    except svc.StudentGroupsError as exc:
        raise bad_request(str(exc)) from exc
    limit = session.scalar(
        select(SolverSettings.tutorial_max).where(SolverSettings.term_id == term_id)
    )
    body = to_xlsx(report, v.name, limit or 30)
    s = report.summary
    spellings = sorted(report.colleges.items(), key=lambda kv: (-kv[1][0], kv[0]))[:12]
    colleges = quote(json.dumps([[name[:60], n, how] for name, (n, how) in spellings]))
    stamp = datetime.now().strftime("%Y-%m-%d")
    return Response(
        content=body,
        media_type=XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="saarini-student-groups-{stamp}.xlsx"',
            "Cache-Control": "no-store",
            "X-Students-Matched": str(s.get("matched", 0)),
            "X-Students-Not-Matched": str(s.get("not_matched", 0)),
            "X-Students-With-Clash": str(s.get("clashes", 0)),
            "X-Students-Unplaced": str(s.get("students_with_unplaced_sessions", 0)),
            "X-Sessions-Unplaced": str(s.get("sessions_unplaced", 0)),
            "X-Students-Replaced": str(s.get("replaced", 0)),
            "X-Students-Doc": str(s.get("matched_doc", 0)),
            "X-Students-Other-College": str(s.get("matched_other_college", 0)),
            "X-Students-Unrecognised-College": str(s.get("college_unrecognised", 0)),
            "X-Colleges": colleges,
            "Access-Control-Expose-Headers": ", ".join(EXPOSED),
        },
    )
