"""GET /api/health: liveness probe used by the launcher and smoke tests.

Depends on: saarini.__version__.
"""

from __future__ import annotations

from fastapi import APIRouter

from saarini import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "saarini", "version": __version__}
