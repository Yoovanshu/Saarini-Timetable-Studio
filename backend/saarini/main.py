"""App factory: builds the FastAPI app, prepares the database, mounts /api routers and serves
the built React app.

Depends on: config, logging_setup, db.engine, services.startup, api.* routers, api.guard.
Run in dev with:  uv run uvicorn saarini.main:create_app --factory --reload --port 8765
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from saarini import __version__
from saarini.api import (
    audit,
    availability,
    backups,
    board,
    buildings,
    cohorts,
    compare,
    course_plan,
    courses,
    debug,
    demo,
    elective_offers,
    exports,
    halls,
    health,
    imports,
    issues,
    lifecycle,
    lookups,
    offerings,
    programmes,
    reports,
    rules,
    settings,
    setup,
    solver,
    student_groups,
    system,
    teachers,
    term_setup,
    terms,
    tutorial_groups,
    versions,
)
from saarini.api.errors import AppError, app_error_handler, validation_handler
from saarini.api.guard import LocalOnlyGuard
from saarini.config import AppConfig
from saarini.db.engine import Database
from saarini.logging_setup import setup_logging
from saarini.messages import msg
from saarini.services import archive_guard
from saarini.services.startup import prepare_database

ROUTERS = [
    health.router,
    debug.router,
    demo.router,
    setup.router,
    settings.router,
    lookups.router,
    terms.router,
    buildings.router,
    halls.router,
    teachers.router,
    courses.router,
    programmes.router,
    availability.router,
    imports.router,
    course_plan.router,
    term_setup.router,
    cohorts.router,
    elective_offers.router,
    offerings.router,
    compare.router,
    versions.router,
    issues.router,
    lifecycle.router,
    board.router,
    rules.router,
    solver.router,
    exports.router,
    reports.router,
    backups.router,
    audit.router,
    system.router,
    tutorial_groups.router,
    student_groups.router,
]

log = logging.getLogger(__name__)

_FALLBACK_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Saarini</title></head><body style="font-family:sans-serif;padding:40px">
<h1>Saarini is running</h1><p>The web app has not been built yet.
Run <code>npm run build</code> in the frontend folder.</p></body></html>"""


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Create the application. Tests pass a config with a temporary data folder."""
    config = config or AppConfig()
    config.ensure_dirs()
    setup_logging(config)

    app = FastAPI(
        title="Saarini",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.config = config
    app.state.db = Database(config.db_path)
    if config.run_startup_tasks:
        prepare_database(config, app.state.db)

    archive_guard.install()
    app.add_middleware(LocalOnlyGuard)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_handler)
    app.add_exception_handler(StaleDataError, _stale_handler)
    app.add_exception_handler(IntegrityError, _integrity_handler)
    for router in ROUTERS:
        app.include_router(router, prefix="/api")

    _mount_spa(app, config.static_dir)
    log.info("Saarini %s ready (data: %s)", __version__, config.data_dir)
    return app


async def _stale_handler(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=409, content={"code": "conflict", "message": msg("conflict_rev")}
    )


async def _integrity_handler(_: Request, exc: Exception) -> JSONResponse:
    log.warning("Integrity error: %s", exc)
    return JSONResponse(
        status_code=409, content={"code": "integrity", "message": msg("integrity"), "fields": {}}
    )


def _mount_spa(app: FastAPI, static_dir: Path | None) -> None:
    """Serve index.html for every non-API path so client-side routing works."""
    if static_dir and (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def spa(path: str) -> FileResponse | HTMLResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        if static_dir is None:
            return HTMLResponse(_FALLBACK_PAGE)
        candidate = (static_dir / path).resolve()
        if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})
