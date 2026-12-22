"""Debug endpoints. /api/debug/solver-selftest proves CP-SAT runs in a child process.

Depends on: solver.selftest, solver.process, messages.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from saarini.api.deps import require_admin
from saarini.messages import msg
from saarini.solver.process import run_in_child
from saarini.solver.selftest import run_selftest

router = APIRouter(prefix="/debug", tags=["debug"])


@router.get("/solver-selftest", dependencies=[Depends(require_admin)])
async def solver_selftest() -> dict[str, object]:
    try:
        result = await run_in_threadpool(run_in_child, run_selftest)
    except Exception as exc:  # report, never crash the server
        return {"ok": False, "message": msg("solver_selftest_failed", error=str(exc))}
    key = "solver_selftest_ok" if result["ok"] else "solver_selftest_failed"
    return {**result, "message": msg(key, error=result["status"])}
