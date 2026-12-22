"""Block patterns and session generation (spec 7.2 "Block patterns" and the sessions table).

PURE. A batch with 3 periods a week and pattern "auto" becomes two sessions: a double and a
single (2+1). Sessions are identified by (batch, index) so placements survive edits.
"""

from __future__ import annotations

from dataclasses import dataclass


def auto_pattern(periods: int) -> list[int]:
    """1=1, 2=2, 3=2+1, 4=2+2, 5=2+2+1, 6=2+2+2 ..."""
    if periods <= 0:
        return []
    return [2] * (periods // 2) + ([1] if periods % 2 else [])


def parse_pattern(pattern: str | None, periods: int) -> list[int]:
    """'2+1' -> [2, 1]. 'auto' or blank uses auto_pattern. Raises ValueError if it doesn't add up."""
    p = (pattern or "auto").strip().lower().replace(" ", "")
    if p in ("", "auto"):
        return auto_pattern(periods)
    try:
        parts = [int(x) for x in p.split("+")]
    except ValueError as exc:
        raise ValueError(f"“{pattern}” is not a pattern like 2+1.") from exc
    if any(x <= 0 for x in parts):
        raise ValueError("Each block needs at least 1 period.")
    if sum(parts) != periods:
        raise ValueError(
            f"{pattern} adds up to {sum(parts)}, but the batch has {periods} periods a week."
        )
    return parts


@dataclass(frozen=True)
class SessionPlan:
    index: int
    duration: int
    teacher_ids: tuple[int, ...]


def plan_sessions(
    periods: int, pattern: str | None, teacher_ids: list[int], mode: str
) -> list[SessionPlan]:
    """Co-teaching puts every teacher on every session; split mode rotates them (round robin)."""
    blocks = parse_pattern(pattern, periods)
    out = []
    for i, d in enumerate(blocks):
        if mode == "split" and teacher_ids:
            ts: tuple[int, ...] = (teacher_ids[i % len(teacher_ids)],)
        else:
            ts = tuple(teacher_ids)
        out.append(SessionPlan(i, d, ts))
    return out
