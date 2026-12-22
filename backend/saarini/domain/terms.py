"""Term naming helpers: suggest a term from a date, and build the printed title.

PURE. The half-year is the one master choice: July to December is the odd term (Semesters I and
III) and January to June is the even term (II and IV). A term's parity follows from the month it
starts in; its other fields (name, end month) are editable in the app.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


@dataclass(frozen=True)
class TermSuggestion:
    name: str
    parity: str
    start_month: int
    start_year: int
    end_month: int
    end_year: int


def parity_for_start(start_month: int) -> str:
    """The half-year decides the parity: a term starting July to December is odd, else even."""
    return "odd" if start_month >= 7 else "even"


def suggest_term(today: date) -> TermSuggestion:
    if 6 <= today.month <= 11:
        y = today.year
        return TermSuggestion(f"July-December {y}", "odd", 7, y, 12, y)
    y = today.year + 1 if today.month == 12 else today.year
    return TermSuggestion(f"January-June {y}", "even", 1, y, 6, y)


def following_term(s: TermSuggestion) -> TermSuggestion:
    """The semester after this one: July-December Y -> January-June Y+1 -> July-December Y+1."""
    if s.parity == "odd":
        y = s.start_year + 1
        return TermSuggestion(f"January-June {y}", "even", 1, y, 6, y)
    y = s.start_year
    return TermSuggestion(f"July-December {y}", "odd", 7, y, 12, y)


def printed_title(
    fmt: str, start_month: int, start_year: int, end_month: int, end_year: int
) -> str:
    """Fill in the settings' title format (month names in upper case)."""
    return (
        fmt.replace("{START_MONTH}", MONTHS[start_month - 1].upper())
        .replace("{START_YEAR}", str(start_year))
        .replace("{END_MONTH}", MONTHS[end_month - 1].upper())
        .replace("{END_YEAR}", str(end_year))
    )
