"""Round 2 design directions, inspired by the published colour systems of large companies
(the office asked for "colours like Apple, Google etc.: attractive and professional").

PURE Python. Depends on colour.py and palettes.py. No logos, names or brand assets are used in
the product; only the colour logic and open-licence stand-in fonts:
- Clarity  (Apple-inspired):   greys #f5f5f7/#1d1d1f, action blue #0071e3, system colours.
                               Font: Inter (the usual open stand-in for SF Pro); Hind for Devanagari.
- Material (Google-inspired):  Material 3 tonal surfaces, primary #0b57d0, pill shapes.
                               Font: Google Sans (OFL since 2025), incl. its Devanagari.
- Fluent   (Microsoft-inspired): Fluent 2 greys, brand blue #0f6cbd, 4px controls, Office chart
                               colours familiar from Excel. Font: Open Sans (drawn by Segoe UI's
                               designer); Noto Sans Devanagari.
Brand hex values are kept where they pass WCAG AA; otherwise the nearest accessible shade
the same company publishes is used (for example Apple's high-contrast system colours).
"""

from __future__ import annotations

from colour import OKLCH, contrast, from_hex, oklch
from palettes import (
    STEPS,
    Direction,
    Fonts,
    Shape,
    _categorical,
    _faces,
    _state_tokens,
    min_pairwise,
)


def hx(value: str) -> OKLCH:
    return from_hex(value)


def hue_of(value: str) -> float:
    return from_hex(value).h


def ramp(hexes: list[str]) -> dict[int, OKLCH]:
    return {s: hx(h) for s, h in zip(STEPS, hexes, strict=True)}


def tone_scale(brand: str) -> dict[int, OKLCH]:
    """An 11-step scale around a brand colour, keeping its hue; the brand sits at step 600."""
    b = hx(brand)
    ls = (0.975, 0.945, 0.89, 0.81, 0.71, 0.61, b.l, 0.46, 0.39, 0.31, 0.24)
    cs = (0.25, 0.4, 0.6, 0.8, 0.95, 1, 1, 0.92, 0.82, 0.7, 0.6)
    out = {s: oklch(lv, b.c * cv, b.h) for s, lv, cv in zip(STEPS, ls, cs, strict=True)}
    out[600] = b
    return out


def best_categorical(anchors: dict[str, float]) -> list[dict]:
    """Search bar lightness tiers and chroma for the best colour-blind separation of the first
    6 colours, keeping all 12 distinct for normal vision and bars at 3:1 on white."""
    white = hx("#ffffff")
    best: tuple[float, list[dict]] | None = None
    for lo in (0.42, 0.44, 0.46, 0.48, 0.5, 0.52):
        for hi in (0.58, 0.6, 0.62, 0.64, 0.66):
            for c in (0.11, 0.12, 0.13, 0.14, 0.15, 0.16):
                cats = _categorical((lo, hi), c, (0.955, 0.04), anchors)
                bars = [x["bar"] for x in cats]
                if min(contrast(b, white) for b in bars) < 3.0:
                    continue
                if min_pairwise(bars, "normal") < 0.05:
                    continue
                score = min(
                    min_pairwise(bars[:6], v) for v in ("protanopia", "deuteranopia", "tritanopia")
                )
                if best is None or score > best[0]:
                    best = (score, cats)
    assert best is not None, "no categorical set met the constraints"
    return best[1]


def _sizes(t: dict[str, OKLCH], hue: float) -> None:
    t["size-small-bg"] = oklch(0.955, 0.025, hue)
    t["size-small-fg"] = oklch(0.38, 0.09, hue)
    t["size-medium-bg"] = oklch(0.885, 0.06, hue)
    t["size-medium-fg"] = oklch(0.33, 0.09, hue)
    t["size-mediumhigh-bg"] = oklch(0.77, 0.095, hue)
    t["size-mediumhigh-fg"] = oklch(0.24, 0.08, hue)
    t["size-max-bg"] = oklch(0.47, 0.13, hue)
    t["size-max-fg"] = oklch(0.995, 0.003, hue)


def _avail(t: dict[str, OKLCH], n: dict[int, OKLCH]) -> None:
    t["avail-preferred-bg"] = oklch(0.925, 0.07, 152)
    t["avail-preferred-fg"] = oklch(0.38, 0.09, 152)
    t["avail-neutral-bg"] = t["surface"]
    t["avail-neutral-fg"] = t["text-subtle"]
    t["avail-avoid-bg"] = oklch(0.935, 0.075, 88)
    t["avail-avoid-fg"] = oklch(0.42, 0.09, 70)
    t["avail-avoid-hatch"] = oklch(0.8, 0.11, 85)
    t["avail-unavailable-bg"] = n[300]
    t["avail-unavailable-fg"] = n[950]
    t["avail-unavailable-hatch"] = n[500]


def _common(t: dict[str, OKLCH], n: dict, p: dict, a: dict) -> None:
    for s in STEPS:
        t[f"n-{s}"] = n[s]
        t[f"p-{s}"] = p[s]
        t[f"a-{s}"] = a[s]
    t["selected"] = p[100]
    t["selected-fg"] = p[900]


def _clarity() -> Direction:
    # Apple web greys; 950 is a deepened step of the same family
    n = ramp(
        ["#fbfbfd", "#f5f5f7", "#e8e8ed", "#d2d2d7", "#aeaeb2", "#86868b",
         "#6e6e73", "#515154", "#424245", "#1d1d1f", "#0b0b0c"]
    )
    p = tone_scale("#0071e3")
    a = tone_scale("#0c817b")  # Apple high-contrast mint
    t: dict[str, OKLCH] = {}
    _common(t, n, p, a)
    t |= {
        "bg": hx("#f5f5f7"),
        "surface": hx("#ffffff"),
        "surface-2": hx("#fafafc"),
        "surface-3": hx("#e8e8ed"),
        "border": hx("#e3e3e8"),
        "border-strong": hx("#d2d2d7"),
        "border-input": hx("#86868b"),
        "text": hx("#1d1d1f"),
        "text-muted": hx("#515154"),
        "text-subtle": hx("#6e6e73"),
        "primary": hx("#0071e3"),
        "primary-hover": hx("#0062c4"),
        "primary-fg": hx("#ffffff"),
        "primary-tint": hx("#eef5fe"),
        "primary-tint-strong": hx("#dcebfc"),
        "primary-border": hx("#8fc1f5"),
        "primary-text": hx("#0066cc"),
        "focus": hx("#0071e3"),
        "accent": hx("#0c817b"),
        "accent-fg": hx("#ffffff"),
        "accent-tint": hx("#ebf7f6"),
        "accent-tint-strong": hx("#d3efec"),
        "accent-border": hx("#86cfc9"),
        "accent-text": hx("#0a6f6a"),
        "ink": hx("#1d1d1f"),
        "rule": hx("#e8e8ed"),
        "rule-strong": hx("#d2d2d7"),
    }
    _state_tokens(t)
    t |= {
        "clash-tint": hx("#fff1f1"),
        "clash-border": hx("#ff9d97"),
        "success-tint": hx("#effaf2"),
        "success-border": hx("#8fd8a1"),
        "locked": hx("#6e6e73"),
        "locked-tint": hx("#f2f2f5"),
        "locked-text": hx("#424245"),
        "pinned": hx("#0040dd"),  # Apple high-contrast blue
        "pinned-tint": hx("#eef3ff"),
        "pinned-text": hx("#0036b8"),
    }
    _sizes(t, hx("#0071e3").h)
    _avail(t, n)
    # Apple system colour families (hues), spread so no two sit closer than ~20 degrees
    apple = {
        "Red": 29, "Orange": 63, "Yellow": 96, "Lime": 122, "Green": 147, "Mint": 189,
        "Teal": 213, "Cyan": 234, "Blue": 257, "Indigo": 280, "Purple": 312, "Pink": 350,
    }
    return Direction(
        id="clarity",
        name="Clarity",
        concept="Apple-inspired: bright white panels on a soft grey page, near-black text, "
        "one confident blue for actions, and the familiar system colours for programmes.",
        story="Calm and premium. Large, tightly set titles, generous space, pill buttons and a "
        "segmented day switcher. Inter stands in for Apple's SF font; colour is used only where "
        "it means something.",
        fonts=Fonts(
            display="'Inter'",
            body="'Inter'",
            dense="'Inter'",
            deva="'Hind'",
            face_css=_faces(
                [
                    ("Inter", "inter-latin-opsz-normal.woff2", "100 900"),
                    ("Hind", "hind-devanagari-600-normal.woff2", "600"),
                ]
            ),
            display_weight=650,
            display_tracking="-0.025em",
            body_size_px=14,
            card_size_px=12,
        ),
        shape=Shape(
            radius_panel=16,
            radius_card=8,
            radius_input=10,
            radius_chip=999,
            shadow="0 2px 8px oklch(0 0 0 / 0.06), 0 12px 28px oklch(0 0 0 / 0.06)",
            rule="soft",
        ),
        tokens=t,
        categorical=best_categorical(apple),
        scales={"neutral": n, "primary": p, "accent": a},
    )


def _material() -> Direction:
    # Google greys
    n = ramp(
        ["#f8f9fa", "#f1f3f4", "#e8eaed", "#dadce0", "#bdc1c6", "#9aa0a6",
         "#80868b", "#5f6368", "#3c4043", "#202124", "#141414"]
    )
    p = tone_scale("#0b57d0")
    a = tone_scale("#00639b")  # Material secondary (blue-cyan)
    t: dict[str, OKLCH] = {}
    _common(t, n, p, a)
    t |= {
        "bg": hx("#f8fafd"),
        "surface": hx("#ffffff"),
        "surface-2": hx("#f0f4f9"),
        "surface-3": hx("#e9eef6"),
        "border": hx("#e1e3e1"),
        "border-strong": hx("#c4c7c5"),
        "border-input": hx("#747775"),
        "text": hx("#1f1f1f"),
        "text-muted": hx("#444746"),
        "text-subtle": hx("#5f6368"),
        "primary": hx("#0b57d0"),
        "primary-hover": hx("#0842a0"),
        "primary-fg": hx("#ffffff"),
        "primary-tint": hx("#ecf3fe"),
        "primary-tint-strong": hx("#d3e3fd"),
        "primary-border": hx("#a8c7fa"),
        "primary-text": hx("#0b57d0"),
        "focus": hx("#0b57d0"),
        "accent": hx("#00639b"),
        "accent-fg": hx("#ffffff"),
        "accent-tint": hx("#e7f4fc"),
        "accent-tint-strong": hx("#c2e7ff"),
        "accent-border": hx("#7fcfff"),
        "accent-text": hx("#004a77"),
        "selected": hx("#c2e7ff"),
        "selected-fg": hx("#001d35"),
        "ink": hx("#1f1f1f"),
        "rule": hx("#e1e3e1"),
        "rule-strong": hx("#c4c7c5"),
    }
    _state_tokens(t)
    t |= {
        "clash-tint": hx("#fcecea"),
        "clash-border": hx("#f2b8b5"),
        "success-tint": hx("#e6f4ea"),
        "success-border": hx("#a8dab5"),
        "warning-tint": hx("#fef7e0"),
        "warning-border": hx("#fdd663"),
        "locked": hx("#5f6368"),
        "locked-tint": hx("#f1f3f4"),
        "locked-text": hx("#3c4043"),
        "pinned": hx("#041e49"),
        "pinned-tint": hx("#ecf3fe"),
        "pinned-text": hx("#041e49"),
    }
    _sizes(t, hx("#0b57d0").h)
    _avail(t, n)
    # Google / Material colour families (hues)
    google = {
        "Red": 29, "Orange": 51, "Yellow": 84, "Lime": 121, "Green": 150, "Teal": 185,
        "Cyan": 216, "Blue": 260, "Indigo": 280, "Purple": 304, "Magenta": 330, "Pink": 352,
    }
    return Direction(
        id="material",
        name="Material",
        concept="Google-inspired: Material 3 tonal surfaces in soft blue-greys, a deep "
        "Google blue for actions, pill-shaped buttons and navigation, and "
        "Google's colour families for programmes.",
        story="Friendly and modern, like Gmail or Google Calendar. Depth comes from tinted "
        "surfaces instead of shadows. Google Sans (now open-licence) covers both English and "
        "Devanagari, so the wordmark and the interface share one voice.",
        fonts=Fonts(
            display="'Google Sans'",
            body="'Google Sans'",
            dense="'Google Sans'",
            deva="'Google Sans'",
            face_css=_faces(
                [
                    ("Google Sans", "google-sans-latin-opsz-normal.woff2", "400 700"),
                    ("Google Sans", "google-sans-devanagari-wght-normal.woff2", "400 700"),
                ]
            ),
            display_weight=500,
            display_tracking="0",
            body_size_px=14,
            card_size_px=12,
        ),
        shape=Shape(
            radius_panel=16,
            radius_card=8,
            radius_input=8,
            radius_chip=8,
            shadow="0 1px 2px oklch(0.3 0.02 250 / 0.12), 0 2px 6px oklch(0.3 0.02 250 / 0.08)",
            rule="soft",
        ),
        tokens=t,
        categorical=best_categorical(google),
        scales={"neutral": n, "primary": p, "accent": a},
    )


def _fluent() -> Direction:
    # Fluent 2 neutral greys
    n = ramp(
        ["#fafafa", "#f5f5f5", "#ebebeb", "#d1d1d1", "#bdbdbd", "#8a8a8a",
         "#707070", "#616161", "#424242", "#242424", "#141414"]
    )
    p = tone_scale("#0f6cbd")
    a = tone_scale("#038387")  # Fluent teal
    t: dict[str, OKLCH] = {}
    _common(t, n, p, a)
    t |= {
        "bg": hx("#f5f5f5"),
        "surface": hx("#ffffff"),
        "surface-2": hx("#fafafa"),
        "surface-3": hx("#ebebeb"),
        "border": hx("#e0e0e0"),
        "border-strong": hx("#d1d1d1"),
        "border-input": hx("#858585"),
        "text": hx("#242424"),
        "text-muted": hx("#424242"),
        "text-subtle": hx("#616161"),
        "primary": hx("#0f6cbd"),
        "primary-hover": hx("#115ea3"),
        "primary-fg": hx("#ffffff"),
        "primary-tint": hx("#ebf3fc"),
        "primary-tint-strong": hx("#cfe4fa"),
        "primary-border": hx("#96c6fa"),
        "primary-text": hx("#115ea3"),
        "focus": hx("#0f6cbd"),
        "accent": hx("#038387"),
        "accent-fg": hx("#ffffff"),
        "accent-tint": hx("#e6f5f5"),
        "accent-tint-strong": hx("#c6e9ea"),
        "accent-border": hx("#7fcacd"),
        "accent-text": hx("#026c70"),
        "ink": hx("#242424"),
        "rule": hx("#e0e0e0"),
        "rule-strong": hx("#d1d1d1"),
    }
    _state_tokens(t)
    t |= {
        "clash-tint": hx("#fdf3f4"),
        "clash-border": hx("#eeacb2"),
        "success-tint": hx("#f1faf1"),
        "success-border": hx("#9fd89f"),
        "locked": hx("#616161"),
        "locked-tint": hx("#f5f5f5"),
        "locked-text": hx("#424242"),
        "pinned": hx("#0c3b5e"),
        "pinned-tint": hx("#ebf3fc"),
        "pinned-text": hx("#0c3b5e"),
    }
    _sizes(t, hx("#0f6cbd").h)
    _avail(t, n)
    # Fluent shared colour families (hues)
    office = {
        "Cranberry": 26, "Pumpkin": 50, "Marigold": 80, "Forest": 125, "Seafoam": 160,
        "Teal": 195, "Steel": 220, "Blue": 250, "Lavender": 280, "Lilac": 305, "Grape": 328,
        "Magenta": 352,
    }
    return Direction(
        id="fluent",
        name="Fluent",
        concept="Microsoft-inspired: the clean greys and trusted blue of Outlook, Teams and "
        "Excel, crisp 4px corners, and Fluent colour families for programmes. The option "
        "that will feel most familiar next to Excel and Outlook.",
        story="The most familiar option for staff who live in Microsoft Office on Windows: "
        "command bars with icon and label, tabs with a blue underline, inputs with a stronger "
        "bottom edge. Open Sans was drawn by the designer of Windows' Segoe UI.",
        fonts=Fonts(
            display="'Open Sans'",
            body="'Open Sans'",
            dense="'Open Sans'",
            deva="'Noto Sans Devanagari'",
            face_css=_faces(
                [
                    ("Open Sans", "open-sans-latin-wght-normal.woff2", "300 800"),
                    (
                        "Noto Sans Devanagari",
                        "noto-sans-devanagari-devanagari-wght-normal.woff2",
                        "100 900",
                    ),
                ]
            ),
            display_weight=600,
            display_tracking="-0.01em",
            body_size_px=14,
            card_size_px=12,
        ),
        shape=Shape(
            radius_panel=8,
            radius_card=4,
            radius_input=4,
            radius_chip=4,
            shadow="0 0 2px oklch(0 0 0 / 0.12), 0 2px 4px oklch(0 0 0 / 0.1)",
            rule="soft",
        ),
        tokens=t,
        categorical=best_categorical(office),
        scales={"neutral": n, "primary": p, "accent": a},
    )


ROUND_2: list[Direction] = [_clarity(), _material(), _fluent()]
