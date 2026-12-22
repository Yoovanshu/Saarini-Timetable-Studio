"""Round 1 design directions for Saarini (spec 11.1) and the shared palette machinery.

PURE Python. Depends on colour.py. Each Direction holds:
- identity: id, name, one-line concept, fonts, shape
- `tokens`: flat map of semantic token name -> OKLCH (the same names every direction uses,
  so the chosen one drops straight into frontend/src/styles/tokens.css)
- `categorical`: 12 programme/course colours (bar, tint, text) sharing lightness and chroma

"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, product

from colour import OKLCH, delta_e, oklch, simulate

STEPS = (50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950)
LIGHTNESS = {
    50: 0.985,
    100: 0.964,
    200: 0.925,
    300: 0.87,
    400: 0.785,
    500: 0.655,
    600: 0.53,
    700: 0.47,
    800: 0.385,
    900: 0.30,
    950: 0.225,
}
NEUTRAL_CURVE = dict(zip(STEPS, (0.35, 0.45, 0.6, 0.75, 0.9, 1, 1, 0.95, 0.9, 0.85, 0.8), strict=True))
HUE_CURVE = dict(zip(STEPS, (0.1, 0.2, 0.38, 0.6, 0.85, 1, 1, 0.9, 0.8, 0.7, 0.6), strict=True))
CATEGORICAL_NAMES = {
    25: "Brick",
    60: "Amber",
    110: "Citron",
    145: "Leaf",
    175: "Jade",
    200: "Lagoon",
    225: "Azure",
    250: "Cornflower",
    275: "Iris",
    300: "Orchid",
    325: "Magenta",
    350: "Rose",
}
VISIONS = ("normal", "protanopia", "deuteranopia", "tritanopia")


def scale(hue: float, cmax: float, curve: dict[int, float]) -> dict[int, OKLCH]:
    return {s: oklch(LIGHTNESS[s], cmax * curve[s], hue) for s in STEPS}


@dataclass
class Fonts:
    display: str
    body: str
    dense: str
    deva: str
    face_css: str  # @font-face rules, paths relative to design/tiles/
    display_weight: int = 600
    display_tracking: str = "-0.01em"
    body_size_px: int = 14
    card_size_px: int = 12


@dataclass
class Shape:
    radius_panel: int
    radius_card: int
    radius_input: int
    radius_chip: int
    shadow: str
    rule: str  # how grid rules are drawn: "ledger" | "soft" | "signal"


@dataclass
class Direction:
    id: str
    name: str
    concept: str
    story: str
    fonts: Fonts
    shape: Shape
    tokens: dict[str, OKLCH] = field(default_factory=dict)
    categorical: list[dict[str, OKLCH | str]] = field(default_factory=list)
    scales: dict[str, dict[int, OKLCH]] = field(default_factory=dict)


def _state_tokens(t: dict[str, OKLCH]) -> None:
    """Clash, warning and success are shared across directions (meaning must stay constant)."""
    t["clash"] = oklch(0.46, 0.19, 27)
    t["clash-text"] = oklch(0.47, 0.17, 27)
    t["clash-tint"] = oklch(0.966, 0.022, 20)
    t["clash-border"] = oklch(0.72, 0.13, 25)
    t["warning"] = oklch(0.65, 0.13, 72)
    t["warning-text"] = oklch(0.47, 0.095, 68)
    t["warning-tint"] = oklch(0.972, 0.04, 92)
    t["warning-border"] = oklch(0.8, 0.11, 85)
    t["success"] = oklch(0.53, 0.13, 152)
    t["success-text"] = oklch(0.44, 0.1, 152)
    t["success-tint"] = oklch(0.966, 0.03, 152)
    t["success-border"] = oklch(0.78, 0.09, 152)


def _base_tokens(
    n: dict[int, OKLCH],
    p: dict[int, OKLCH],
    a: dict[int, OKLCH],
    size_hue: float,
    pinned_hue: float,
) -> dict[str, OKLCH]:
    t: dict[str, OKLCH] = {}
    for s in STEPS:
        t[f"n-{s}"] = n[s]
        t[f"p-{s}"] = p[s]
        t[f"a-{s}"] = a[s]
    nh = n[500].h
    t["bg"] = n[50]
    t["surface"] = oklch(0.998, 0.002, nh)
    t["surface-2"] = n[100]
    t["surface-3"] = n[200]
    t["border"] = n[200]
    t["border-strong"] = n[300]
    t["border-input"] = n[500]
    t["text"] = n[900]
    t["text-muted"] = n[700]
    t["text-subtle"] = n[600]
    t["primary"] = p[600]
    t["primary-hover"] = p[700]
    t["primary-fg"] = oklch(0.995, 0.003, p[600].h)
    t["primary-tint"] = p[50]
    t["primary-tint-strong"] = p[100]
    t["primary-border"] = p[300]
    t["primary-text"] = p[700]
    t["focus"] = p[600]
    t["accent"] = a[600]
    t["accent-fg"] = oklch(0.995, 0.003, a[600].h)
    t["accent-tint"] = a[50]
    t["accent-tint-strong"] = a[100]
    t["accent-border"] = a[300]
    t["accent-text"] = a[700]
    _state_tokens(t)
    t["locked"] = n[700]
    t["locked-tint"] = n[100]
    t["locked-text"] = n[800]
    t["pinned"] = oklch(0.44, 0.1, pinned_hue)
    t["pinned-tint"] = oklch(0.97, 0.02, pinned_hue)
    t["pinned-text"] = oklch(0.42, 0.09, pinned_hue)
    # Hall size classes: an ordinal ramp in one hue (plus 1-4 bar glyphs in the UI)
    t["size-small-bg"] = oklch(0.955, 0.025, size_hue)
    t["size-small-fg"] = oklch(0.38, 0.08, size_hue)
    t["size-medium-bg"] = oklch(0.885, 0.055, size_hue)
    t["size-medium-fg"] = oklch(0.33, 0.08, size_hue)
    t["size-mediumhigh-bg"] = oklch(0.765, 0.085, size_hue)
    t["size-mediumhigh-fg"] = oklch(0.24, 0.07, size_hue)
    t["size-max-bg"] = oklch(0.47, 0.11, size_hue)
    t["size-max-fg"] = oklch(0.995, 0.003, size_hue)
    # Availability painter (colour + icon + pattern)
    t["avail-preferred-bg"] = oklch(0.925, 0.07, 152)
    t["avail-preferred-fg"] = oklch(0.38, 0.09, 152)
    t["avail-neutral-bg"] = t["surface"]
    t["avail-neutral-fg"] = n[600]
    t["avail-avoid-bg"] = oklch(0.935, 0.075, 88)
    t["avail-avoid-fg"] = oklch(0.42, 0.09, 70)
    t["avail-avoid-hatch"] = oklch(0.8, 0.11, 85)
    t["avail-unavailable-bg"] = n[300]
    t["avail-unavailable-fg"] = n[950]
    t["avail-unavailable-hatch"] = n[500]
    return t


def _first_ok(hue: float) -> bool:
    """Hues allowed among the first 8 colours: no cream, peach or pink tints (the office
    dislikes warm paper tones, and pink cards would echo the clash tint)."""
    return 105 <= hue <= 315


def _categorical(
    bar_ls: tuple[float, float],
    bar_c: float,
    tint_lc: tuple[float, float],
    anchors: dict[str, float] | None = None,
) -> list[dict]:
    """12 colours sharing chroma. Tints (card fills) share lightness too, so no programme looks
    louder. Bars (thin identity strips) use one of two lightness tiers, chosen per hue, so
    neighbouring colours stay distinguishable under colour-blindness simulation. Ordered so the
    first colours (used first, for programmes) differ most for every kind of vision.
    `anchors` maps colour names to hues (default: evenly spread hues)."""
    anchors = anchors or {v: k for k, v in CATEGORICAL_NAMES.items()}
    candidates = []
    for name, h in anchors.items():
        for bl in bar_ls:
            candidates.append(
                {
                    "name": name,
                    "hue": h,
                    "bar": oklch(bl, bar_c, h),
                    "tint": oklch(tint_lc[0], tint_lc[1], h),
                    "text": oklch(0.37, 0.085, h),
                }
            )
    sims = {id(c): [simulate(c["bar"], v) for v in VISIONS] for c in candidates}

    def dist(x: dict, y: dict) -> float:
        return min(delta_e(a, b) for a, b in zip(sims[id(x)], sims[id(y)], strict=True))

    by_key = {(c["name"], c["bar"].l): c for c in candidates}
    names = [n for n, h in anchors.items() if _first_ok(h)]
    best6: tuple[float, list[dict]] | None = None
    for combo in combinations(names, 6):
        for tiers in product(bar_ls, repeat=6):
            chosen = [by_key[(n, oklch(t, bar_c, anchors[n]).l)] for n, t in zip(combo, tiers, strict=True)]
            score = min(dist(x, y) for x, y in combinations(chosen, 2))
            if best6 is None or score > best6[0]:
                best6 = (score, chosen)
    assert best6 is not None
    first6 = best6[1]
    head = min(first6, key=lambda c: abs(c["hue"] - 230))
    ordered = [head]
    rest6 = [c for c in first6 if c is not head]
    while rest6:
        nxt = max(rest6, key=lambda c: min(dist(c, o) for o in ordered))
        ordered.append(nxt)
        rest6.remove(nxt)
    used = {c["name"] for c in ordered}
    rest = [c for c in candidates if c["name"] not in used]
    while rest:
        pool = [c for c in rest if _first_ok(c["hue"])] if len(ordered) < 8 else rest
        best = max(pool or rest, key=lambda c: min(dist(c, o) for o in ordered))
        ordered.append(best)
        rest = [c for c in rest if c["name"] != best["name"]]
    return ordered


def min_pairwise(colours: list[OKLCH], vision: str) -> float:
    pts = [simulate(c, vision) for c in colours]
    return min(delta_e(a, b) for a, b in combinations(pts, 2))


def _ledger() -> Direction:
    n = scale(168, 0.016, NEUTRAL_CURVE)
    p = scale(165, 0.1, HUE_CURVE)
    a = scale(255, 0.09, HUE_CURVE)
    t = _base_tokens(n, p, a, size_hue=255, pinned_hue=255)
    t["rule"] = oklch(0.86, 0.035, 165)
    t["rule-strong"] = oklch(0.62, 0.07, 165)
    t["ink"] = oklch(0.36, 0.075, 255)
    return Direction(
        id="ledger",
        name="Ledger",
        concept="A commerce department's columnar ledger: mint-ruled paper, green rules, "
        "blue-black ink, and red ink only where something doesn't balance.",
        story="Numbers are first-class and every column lines up. Rules replace boxes, "
        "a double rule closes each header like a ledger total, and serif titles give the "
        "printed-register authority the office already trusts.",
        fonts=Fonts(
            display="'Source Serif 4'",
            body="'Source Sans 3'",
            dense="'Source Sans 3'",
            deva="'Martel'",
            face_css=_faces(
                [
                    ("Source Serif 4", "source-serif-4-latin-wght-normal.woff2", "200 900"),
                    ("Source Sans 3", "source-sans-3-latin-wght-normal.woff2", "200 900"),
                    ("Martel", "martel-devanagari-700-normal.woff2", "700"),
                ]
            ),
            display_weight=600,
            display_tracking="-0.005em",
            body_size_px=14,
            card_size_px=12,
        ),
        shape=Shape(
            radius_panel=10,
            radius_card=6,
            radius_input=6,
            radius_chip=4,
            shadow="0 1px 0 oklch(0.86 0.035 165 / 0.9)",
            rule="ledger",
        ),
        tokens=t,
        categorical=_categorical((0.44, 0.64), 0.12, (0.955, 0.036)),
        scales={"neutral": n, "primary": p, "accent": a},
    )


def _sky() -> Direction:
    n = scale(235, 0.02, NEUTRAL_CURVE)
    p = scale(240, 0.14, HUE_CURVE)
    a = scale(150, 0.14, HUE_CURVE)
    t = _base_tokens(n, p, a, size_hue=240, pinned_hue=240)
    t["rule"] = n[200]
    t["rule-strong"] = n[300]
    t["ink"] = n[900]
    return Direction(
        id="sky",
        name="Morning",
        concept="8:25 on a North Campus morning: clear sky, crisp light and fresh neem leaves. "
        "Open, friendly and easy to read.",
        story="Lots of air around dense information. One highly legible family "
        "(Atkinson Hyperlegible Next) keeps codes like BF3F5I5 unambiguous: its I, l and 1 "
        "and its 0 and O never look alike. Soft 12px panels, a single gentle shadow, "
        "cerulean for actions and neem green for things that are fine.",
        fonts=Fonts(
            display="'Atkinson Hyperlegible Next'",
            body="'Atkinson Hyperlegible Next'",
            dense="'Atkinson Hyperlegible Next'",
            deva="'Mukta'",
            face_css=_faces(
                [
                    (
                        "Atkinson Hyperlegible Next",
                        "atkinson-hyperlegible-next-latin-wght-normal.woff2",
                        "200 800",
                    ),
                    ("Mukta", "mukta-devanagari-700-normal.woff2", "700"),
                ]
            ),
            display_weight=700,
            display_tracking="-0.02em",
            body_size_px=14,
            card_size_px=12,
        ),
        shape=Shape(
            radius_panel=12,
            radius_card=8,
            radius_input=8,
            radius_chip=999,
            shadow="0 1px 2px oklch(0.4 0.05 240 / 0.06), 0 4px 14px oklch(0.4 0.05 240 / 0.06)",
            rule="soft",
        ),
        tokens=t,
        categorical=_categorical((0.5, 0.64), 0.13, (0.955, 0.04)),
        scales={"neutral": n, "primary": p, "accent": a},
    )


def _signal() -> Direction:
    n = scale(250, 0.012, NEUTRAL_CURVE)
    p = scale(256, 0.1, HUE_CURVE)
    a = scale(100, 0.16, HUE_CURVE)
    t = _base_tokens(n, p, a, size_hue=256, pinned_hue=256)
    # Signal navy is darker than the default primary step; yellow is a highlighter fill
    t["primary"] = oklch(0.4, 0.1, 256)
    t["primary-hover"] = oklch(0.33, 0.09, 256)
    t["primary-text"] = oklch(0.42, 0.1, 256)
    t["focus"] = oklch(0.45, 0.12, 256)
    t["accent"] = oklch(0.91, 0.15, 100)
    t["accent-fg"] = oklch(0.3, 0.07, 256)
    t["accent-tint"] = oklch(0.975, 0.05, 102)
    t["accent-tint-strong"] = oklch(0.94, 0.11, 100)
    t["accent-border"] = oklch(0.82, 0.14, 98)
    t["accent-text"] = oklch(0.42, 0.08, 95)
    t["rule"] = n[200]
    t["rule-strong"] = oklch(0.4, 0.1, 256)
    t["ink"] = oklch(0.3, 0.07, 256)
    return Direction(
        id="signal",
        name="Signal",
        concept="Delhi Metro wayfinding meets the printed timetable board: crisp white, "
        "navy signage, line colours for programmes and a highlighter yellow for 'you are here'.",
        story="Built like signage: square corners, a bold line-colour stripe on every card, "
        "route dots on the period header, and Barlow (drawn from public road and transit "
        "signs) with its semi-condensed cut inside dense cells so long names fit.",
        fonts=Fonts(
            display="'Barlow Condensed'",
            body="'Barlow'",
            dense="'Barlow Semi Condensed'",
            deva="'Anek Devanagari'",
            face_css=_faces(
                [
                    ("Barlow", "barlow-latin-400-normal.woff2", "400"),
                    ("Barlow", "barlow-latin-500-normal.woff2", "500"),
                    ("Barlow", "barlow-latin-600-normal.woff2", "600"),
                    ("Barlow", "barlow-latin-700-normal.woff2", "700"),
                    ("Barlow Semi Condensed", "barlow-semi-condensed-latin-400-normal.woff2", "400"),
                    ("Barlow Semi Condensed", "barlow-semi-condensed-latin-500-normal.woff2", "500"),
                    ("Barlow Semi Condensed", "barlow-semi-condensed-latin-600-normal.woff2", "600"),
                    ("Barlow Condensed", "barlow-condensed-latin-500-normal.woff2", "500"),
                    ("Barlow Condensed", "barlow-condensed-latin-600-normal.woff2", "600"),
                    ("Anek Devanagari", "anek-devanagari-devanagari-wght-normal.woff2", "100 800"),
                ]
            ),
            display_weight=600,
            display_tracking="0",
            body_size_px=15,
            card_size_px=13,
        ),
        shape=Shape(
            radius_panel=10,
            radius_card=4,
            radius_input=6,
            radius_chip=4,
            shadow="0 1px 2px oklch(0.3 0.05 256 / 0.08)",
            rule="signal",
        ),
        tokens=t,
        categorical=_categorical((0.5, 0.64), 0.14, (0.955, 0.04)),
        scales={"neutral": n, "primary": p, "accent": a},
    )


def _faces(items: list[tuple[str, str, str]]) -> str:
    return "\n".join(
        f"@font-face {{ font-family: '{fam}'; src: url('../fonts/{file}') format('woff2'); "
        f"font-weight: {w}; font-style: normal; font-display: swap; }}"
        for fam, file, w in items
    )


ROUND_1: list[Direction] = [_ledger(), _sky(), _signal()]
