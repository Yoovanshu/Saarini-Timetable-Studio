"""One error shape for the whole API: {"code", "message", "fields"}.

Depends on: fastapi, messages. Raise AppError (or the helpers) from routers and services;
main.py installs the handlers.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from saarini.messages import msg


class AppError(Exception):
    def __init__(
        self, status: int, code: str, message: str, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


def not_found(thing: str) -> AppError:
    return AppError(404, "not_found", msg("not_found", thing=thing))


def conflict() -> AppError:
    return AppError(409, "conflict", msg("conflict_rev"))


def bad_request(message: str, fields: dict[str, str] | None = None) -> AppError:
    return AppError(400, "invalid", message, fields)


def duplicate(field: str, message: str) -> AppError:
    return AppError(409, "duplicate", message, {field: message})


async def app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return JSONResponse(
        status_code=exc.status,
        content={"code": exc.code, "message": exc.message, "fields": exc.fields},
    )


async def validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields: dict[str, str] = {}
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", []) if p not in ("body", "query", "path")]
        key = ".".join(loc) or "_"
        fields.setdefault(key, _friendly(err))
    return JSONResponse(
        status_code=422,
        content={"code": "validation", "message": msg("validation_summary"), "fields": fields},
    )


def _friendly(err: dict[str, Any]) -> str:
    kind = str(err.get("type", ""))
    ctx = err.get("ctx") or {}
    if kind == "missing":
        return "This is required."
    if kind in ("string_too_short",) and ctx.get("min_length") == 1:
        return "This is required."
    if kind == "string_too_short":
        return f"Use at least {ctx.get('min_length')} characters."
    if kind == "string_too_long":
        return f"Use at most {ctx.get('max_length')} characters."
    if kind in ("greater_than_equal", "greater_than"):
        return f"Must be at least {ctx.get('ge', ctx.get('gt'))}."
    if kind in ("less_than_equal", "less_than"):
        return f"Must be at most {ctx.get('le', ctx.get('lt'))}."
    if kind.startswith("int_"):
        return "Enter a whole number."
    if kind == "literal_error" or kind == "enum":
        return "Choose one of the options."
    return str(err.get("msg", "Check this value."))
