"""Run solver work in a separate 'spawn' process so the web server stays responsive.

Depends on: multiprocessing only. Callers pass a picklable top-level function.
Works inside PyInstaller builds because the launcher calls multiprocessing.freeze_support().
"""

from __future__ import annotations

import multiprocessing as mp
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from typing import Any


def run_in_child[T](fn: Callable[..., T], *args: Any, timeout: float = 120) -> T:
    """Run fn(*args) in a fresh spawned process and return its result."""
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
        return pool.submit(fn, *args).result(timeout=timeout)
