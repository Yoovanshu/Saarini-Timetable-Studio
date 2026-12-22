"""Column definitions and value parsers for imports and templates.

PURE (no database). Each parser returns a value or raises ValueError with a plain sentence.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

TRUE = {"yes", "y", "true", "1", "active", "on", "x"}
FALSE = {"no", "n", "false", "0", "inactive", "off"}


def parse_text(v: str) -> str:
    return " ".join(v.split())


def parse_int(v: str) -> int | None:
    v = v.strip().replace(",", "")
    if not v:
        return None
    try:
        f = float(v)
    except ValueError as exc:
        raise ValueError("Enter a whole number.") from exc
    if not f.is_integer():
        raise ValueError("Enter a whole number.")
    return int(f)


def parse_float(v: str) -> float | None:
    v = v.strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError as exc:
        raise ValueError("Enter a number.") from exc


def parse_bool(v: str) -> bool | None:
    t = v.strip().lower()
    if not t:
        return None
    if t in TRUE:
        return True
    if t in FALSE:
        return False
    raise ValueError("Write Yes or No.")


def parse_list(v: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;,]", v) if p.strip()]


def enum_parser(choices: dict[str, Sequence[str]]) -> Callable[[str], str | None]:
    """choices: value -> accepted spellings (case-insensitive)."""

    def parse(v: str) -> str | None:
        t = v.strip().lower()
        if not t:
            return None
        for value, spellings in choices.items():
            if t == value.lower() or t in (s.lower() for s in spellings):
                return value
        names = ", ".join(
            spellings[0] if spellings else value for value, spellings in choices.items()
        )
        raise ValueError(f"Use one of: {names}.")

    return parse


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    required: bool = False
    parse: Callable[[str], Any] = parse_text
    synonyms: tuple[str, ...] = ()
    help: str = ""
    choices: tuple[str, ...] = ()  # shown as a dropdown in the template
    ref: str = ""  # reference kind resolved by the engine, e.g. "building", "lookup:designation"
    example: tuple[str, ...] = field(default_factory=tuple)
