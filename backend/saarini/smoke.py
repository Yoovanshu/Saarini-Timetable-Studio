"""The packaged-app smoke test: talk to a running Saarini over HTTP and check that the parts
most likely to break in a bundled build work: the database, the solver in its child
process, and PDF and Excel export (fonts, theme files). Used by `Saarini --smoke-test` in CI on
Windows and macOS.

Depends on: standard library only (it must run inside any build).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any


class _Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener()

    def call(
        self, method: str, path: str, body: Any = None, timeout: float = 120
    ) -> tuple[bytes, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "Origin": self.base,
            },
        )
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return r.read(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{method} {path} -> {exc.code}: {exc.read()[:300]!r}") from exc

    def json(self, method: str, path: str, body: Any = None) -> Any:
        raw, _ = self.call(method, path, body)
        return json.loads(raw or b"null")


def run(base: str) -> dict[str, Any]:
    report: dict[str, Any] = {"ok": False, "steps": []}

    def step(name: str, detail: Any = "") -> None:
        report["steps"].append({"step": name, "detail": detail})

    try:
        c = _Client(base)
        health = c.json("GET", "/api/health")
        step("health", health)

        step("solver self-test", c.json("GET", "/api/debug/solver-selftest")["ok"])
        term = c.json(
            "POST",
            "/api/terms",
            {
                "name": "Smoke term",
                "parity": "odd",
                "start_month": 7,
                "start_year": 2026,
                "end_month": 12,
                "end_year": 2026,
            },
        )["id"]
        c.json("POST", "/api/demo/load", {"term_id": term, "scale": "tiny"})
        step("demo data loaded")
        version = c.json("POST", f"/api/terms/{term}/versions", {"name": "Smoke"})["id"]
        job = c.json(
            "POST",
            "/api/solver/jobs",
            {"version_id": version, "budget_seconds": 6, "target": "current"},
        )
        state: dict[str, Any] = {"status": "unknown"}
        end = time.time() + 90
        while time.time() < end:
            state = c.json("GET", f"/api/solver/jobs/{job['id']}")
            if state["status"] in ("done", "stopped", "failed"):
                break
            time.sleep(0.5)
        if (
            state["status"] != "done"
            or state["summary"]["clashes"] != 0
            or state["summary"]["placed"] < 5
        ):
            raise RuntimeError(f"generation did not work: {state}")
        step(
            "generated timetable",
            {k: state["summary"][k] for k in ("placed", "unplaced", "clashes")},
        )

        pdf, _ = c.call(
            "POST",
            "/api/exports/timetable",
            {"version_id": version, "views": ["hall", "class"], "format": "pdf"},
        )
        if not pdf.startswith(b"%PDF-") or len(pdf) < 2000:
            raise RuntimeError("the PDF export is not a valid PDF")
        step("pdf export", len(pdf))
        xlsx, _ = c.call(
            "POST",
            "/api/exports/timetable",
            {"version_id": version, "views": ["hall", "list"], "format": "xlsx"},
        )
        if not xlsx.startswith(b"PK"):
            raise RuntimeError("the Excel export is not a valid .xlsx file")
        step("excel export", len(xlsx))
        diag, _ = c.call("GET", "/api/system/diagnostics")
        if not diag.startswith(b"PK"):
            raise RuntimeError("diagnostics did not produce a zip")
        step("diagnostics", len(diag))
        report["ok"] = True
    except Exception as exc:  # report every failure the same way
        report["error"] = str(exc)
    return report
