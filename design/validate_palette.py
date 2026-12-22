"""Validate every design direction: WCAG AA contrast for all text/background pairs and
colour-blind distinguishability for the categorical set and the state colours.

Usage:  python3 design/validate_palette.py        (writes design/palette-report.txt)
Exit code 1 if any required check fails.
Depends on: colour.py, palettes.py (stdlib only).

Thresholds:
- body text 4.5:1; large text and UI marks (icons, input borders, focus rings) 3:1 (WCAG 2.1 AA)
- categorical bars: min pairwise OKLab distance >= 0.05 for normal vision (all 12),
  >= 0.03 for the first 6 under protanopia, deuteranopia and tritanopia (programmes are
  coloured in order, and a department has about 6). All 12 are reported. Labels, borders and
  icons back up colour everywhere, as the spec requires.
- state colours (clash, warning, success, pinned, locked): pairwise >= 0.05 for every vision.
"""

from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from colour import OKLCH, contrast, delta_e, simulate  # noqa: E402
from directions import DIRECTIONS  # noqa: E402
from palettes import VISIONS, Direction, min_pairwise  # noqa: E402

TEXT = 4.5
UI = 3.0


def contrast_pairs(d: Direction) -> list[tuple[str, str, float]]:
    pairs: list[tuple[str, str, float]] = []
    for fg in ("text", "text-muted", "text-subtle"):
        for bg in ("bg", "surface", "surface-2"):
            pairs.append((fg, bg, TEXT))
    pairs += [
        ("text", "primary-tint", TEXT),
        ("text", "accent-tint", TEXT),
        ("text", "surface-3", TEXT),
        ("primary-fg", "primary", TEXT),
        ("primary-fg", "primary-hover", TEXT),
        ("primary-text", "bg", TEXT),
        ("primary-text", "surface", TEXT),
        ("primary-text", "primary-tint", TEXT),
        ("primary-text", "primary-tint-strong", TEXT),
        ("accent-fg", "accent", TEXT),
        ("accent-text", "surface", TEXT),
        ("accent-text", "accent-tint", TEXT),
        ("ink", "bg", TEXT),
        ("ink", "surface", TEXT),
        ("clash-text", "clash-tint", TEXT),
        ("clash-text", "surface", TEXT),
        ("warning-text", "warning-tint", TEXT),
        ("warning-text", "surface", TEXT),
        ("success-text", "success-tint", TEXT),
        ("success-text", "surface", TEXT),
        ("locked-text", "locked-tint", TEXT),
        ("pinned-text", "pinned-tint", TEXT),
        ("avail-preferred-fg", "avail-preferred-bg", TEXT),
        ("avail-neutral-fg", "avail-neutral-bg", TEXT),
        ("avail-avoid-fg", "avail-avoid-bg", TEXT),
        ("avail-unavailable-fg", "avail-unavailable-bg", TEXT),
        # UI marks
        ("border-input", "surface", UI),
        ("border-input", "bg", UI),
        ("focus", "surface", UI),
        ("focus", "bg", UI),
        ("primary", "bg", UI),
        ("clash", "surface", UI),
        ("clash", "clash-tint", UI),
        ("warning", "surface", UI),
        ("warning", "warning-tint", UI),
        ("success", "surface", UI),
        ("success", "success-tint", UI),
        ("pinned", "surface", UI),
        ("locked", "surface", UI),
    ]
    for size in ("small", "medium", "mediumhigh", "max"):
        pairs.append((f"size-{size}-fg", f"size-{size}-bg", TEXT))
    if "selected" in d.tokens:
        pairs.append(("selected-fg", "selected", TEXT))
    return [p for p in pairs if p[0] in d.tokens and p[1] in d.tokens]


def check(d: Direction) -> tuple[list[str], list[str]]:
    """Return (report lines, failures)."""
    t = d.tokens
    lines = [f"## {d.name} (`{d.id}`)", "", "| Foreground | Background | Ratio | Needs | |", "|---|---|---|---|---|"]
    failures: list[str] = []
    for fg, bg, need in contrast_pairs(d):
        ratio = contrast(t[fg], t[bg])
        ok = ratio >= need
        lines.append(f"| {fg} | {bg} | {ratio:.2f} | {need} | {'ok' if ok else 'FAIL'} |")
        if not ok:
            failures.append(f"{d.id}: {fg} on {bg} = {ratio:.2f} (needs {need})")
    for i, c in enumerate(d.categorical, 1):
        tint, text, bar = c["tint"], c["text"], c["bar"]
        assert isinstance(tint, OKLCH) and isinstance(text, OKLCH) and isinstance(bar, OKLCH)
        for fg_name, fg, bg_name, bg, need in (
            ("cat text", text, "cat tint", tint, TEXT),
            ("text", t["text"], "cat tint", tint, TEXT),
            ("cat bar", bar, "surface", t["surface"], UI),
        ):
            ratio = contrast(fg, bg)
            ok = ratio >= need
            if not ok:
                failures.append(f"{d.id}: cat {i} {c['name']} {fg_name} on {bg_name} = {ratio:.2f}")
        lines.append(
            f"| cat-{i} {c['name']} text | tint | {contrast(text, tint):.2f} | {TEXT} | "
            f"{'ok' if contrast(text, tint) >= TEXT else 'FAIL'} |"
        )
        lines.append(
            f"| cat-{i} {c['name']} bar | surface | {contrast(bar, t['surface']):.2f} | {UI} | "
            f"{'ok' if contrast(bar, t['surface']) >= UI else 'FAIL'} |"
        )

    lines += ["", "**Categorical bars, minimum pairwise OKLab distance**", ""]
    lines += ["| Vision | first 6 | first 8 | all 12 |", "|---|---|---|---|"]
    bars = [c["bar"] for c in d.categorical]
    for v in VISIONS:
        m6, m8, m12 = (min_pairwise(bars[:k], v) for k in (6, 8, 12))  # type: ignore[arg-type]
        lines.append(f"| {v} | {m6:.3f} | {m8:.3f} | {m12:.3f} |")
        if v == "normal" and m12 < 0.05:
            failures.append(f"{d.id}: categorical all-12 normal distance {m12:.3f} < 0.05")
        if v != "normal" and m6 < 0.03:
            failures.append(f"{d.id}: categorical first-6 {v} distance {m6:.3f} < 0.03")

    states = ["clash", "warning", "success", "pinned", "locked"]
    lines += ["", "**State colours, minimum pairwise OKLab distance**", ""]
    for v in VISIONS:
        pts = {s: simulate(t[s], v) for s in states}
        worst = min(
            ((delta_e(pts[a], pts[b]), f"{a}/{b}") for a, b in combinations(states, 2)),
            key=lambda x: x[0],
        )
        lines.append(f"- {v}: {worst[0]:.3f} (closest pair {worst[1]})")
        if worst[0] < 0.05:
            failures.append(f"{d.id}: state colours {worst[1]} too close under {v} ({worst[0]:.3f})")
    lines.append("")
    return lines, failures


def main() -> int:
    report = [
        "# Palette validation report",
        "",
        "Generated by `design/validate_palette.py`. Do not edit by hand.",
        "",
    ]
    all_failures: list[str] = []
    for d in DIRECTIONS:
        lines, failures = check(d)
        report += lines
        all_failures += failures
    report += ["## Result", ""]
    report += [f"- {f}" for f in all_failures] or ["All checks pass."]
    out = Path(__file__).parent / "palette-report.txt"
    out.write_text("\n".join(report) + "\n", encoding="utf-8")
    for f in all_failures:
        print("FAIL", f)
    print(f"{len(all_failures)} failure(s). Report: {out}")
    return 1 if all_failures else 0


if __name__ == "__main__":
    sys.exit(main())
