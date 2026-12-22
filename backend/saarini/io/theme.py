"""Design colours for exports, read from theme_tokens.json (generated from design/).

Depends on: json (stdlib). Returns hex without '#', as openpyxl and ReportLab expect.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path


@cache
def tokens() -> dict[str, str]:
    data = json.loads((Path(__file__).parent / "theme_tokens.json").read_text(encoding="utf-8"))
    return {k: v.lstrip("#").upper() for k, v in data["tokens"].items()}


def colour(name: str) -> str:
    return tokens()[name]


@cache
def _categorical() -> list[dict[str, str]]:
    data = json.loads((Path(__file__).parent / "theme_tokens.json").read_text(encoding="utf-8"))
    return [{k: v.lstrip("#").upper() for k, v in c.items()} for c in data["categorical"]]


def category(index: int, part: str = "tint") -> str:
    """Categorical colour 1-12: 'bar', 'tint' or 'text' (hex without '#')."""
    cats = _categorical()
    return cats[(max(1, index) - 1) % len(cats)][part]
