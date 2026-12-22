"""Browser safety without a sign-in: only this computer's own pages may use the API.

Depends on: messages. Added as middleware in main.py, for paths under /api only.
(a) The Host header must be a local name: this blocks DNS-rebinding, where a web page on another
    site points its own name at this computer to talk to Saarini.
(b) For a change (POST, PUT, PATCH, DELETE), any Origin header must be this same site, so a page
    on another website cannot make the browser change timetable data.
Requests with no Origin (the launcher, scripts, curl) are fine.
"""

from __future__ import annotations

from urllib.parse import urlparse

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from saarini.messages import msg

LOCAL_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "testserver"}
CHANGE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _hostname(host: str) -> str:
    """The name part of a Host header value: 'localhost:8765' -> 'localhost', '[::1]:80' -> '::1'."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host[1:]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _refuse(code: str, key: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={"code": code, "message": msg(key), "fields": {}})


class LocalOnlyGuard:
    """ASGI middleware: refuse /api requests that did not come from a page on this computer."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        response = None
        if _hostname(host) not in LOCAL_HOSTNAMES:
            response = _refuse("bad_host", "bad_host")
        elif scope["method"] in CHANGE_METHODS:
            origin = headers.get("origin")
            if origin and urlparse(origin).netloc != host:
                response = _refuse("forbidden", "bad_origin")
        if response is not None:
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
