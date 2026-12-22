"""Match spreadsheet headers to import columns using labels, synonyms and fuzzy matching.

PURE (uses rapidfuzz).
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from saarini.io.importing.columns import Column


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower().replace("✱", "").replace("*", "")).strip()


def auto_map(headers: list[str], columns: list[Column]) -> dict[int, str]:
    """header index -> column key. Each column is used at most once; weak matches are skipped."""
    scored: list[tuple[float, int, str]] = []
    for i, h in enumerate(headers):
        nh = _norm(h)
        if not nh:
            continue
        for col in columns:
            names = [
                _norm(col.label),
                _norm(col.key.replace("_", " ")),
                *(_norm(s) for s in col.synonyms),
            ]
            best = max(100.0 if nh == n else fuzz.token_sort_ratio(nh, n) for n in names)
            if best >= 80:
                scored.append((best, i, col.key))
    mapping: dict[int, str] = {}
    used: set[str] = set()
    for _, i, key in sorted(scored, key=lambda x: -x[0]):
        if i in mapping or key in used:
            continue
        mapping[i] = key
        used.add(key)
    return mapping
