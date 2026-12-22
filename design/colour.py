"""Colour science helpers: OKLCH <-> sRGB, gamut mapping, WCAG contrast, colour-blind simulation.

PURE Python (stdlib only). Used by palettes.py, validate_palette.py and the token generator.
References: Björn Ottosson's OKLab (2020); WCAG 2.1 relative luminance;
Machado, Oliveira & Fernandes (2009) dichromacy matrices at severity 1.0.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class OKLCH:
    """A colour in OKLCH. Construct with `oklch(...)`, which maps it into the sRGB gamut."""

    l: float  # noqa: E741 - lightness 0..1
    c: float  # chroma
    h: float  # hue in degrees

    def css(self) -> str:
        return f"oklch({self.l * 100:.1f}% {self.c:.3f} {self.h:.1f})"

    def lab(self) -> Vec3:
        rad = math.radians(self.h)
        return (self.l, self.c * math.cos(rad), self.c * math.sin(rad))

    def linear_rgb(self) -> Vec3:
        return oklab_to_linear(self.lab())

    def rgb(self) -> Vec3:
        r, g, b = self.linear_rgb()
        return (_encode(r), _encode(g), _encode(b))

    def hex(self) -> str:
        r, g, b = (min(1.0, max(0.0, v)) for v in self.rgb())
        return "#{:02x}{:02x}{:02x}".format(round(r * 255), round(g * 255), round(b * 255))

    def luminance(self) -> float:
        r, g, b = (min(1.0, max(0.0, v)) for v in self.linear_rgb())
        return 0.2126 * r + 0.7152 * g + 0.0722 * b


def oklab_to_linear(lab: Vec3) -> Vec3:
    L, a, b = lab
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_**3, m_**3, s_**3
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def linear_to_oklab(rgb: Vec3) -> Vec3:
    r, g, b = rgb
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b  # noqa: E741
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l, m, s))
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def _encode(x: float) -> float:
    if x <= 0.0031308:
        return 12.92 * x
    return 1.055 * math.copysign(abs(x) ** (1 / 2.4), x) - 0.055


def _in_gamut(l: float, c: float, h: float, eps: float = 1e-4) -> bool:  # noqa: E741
    rgb = OKLCH(l, c, h).linear_rgb()
    return all(-eps <= v <= 1 + eps for v in rgb)


def oklch(l: float, c: float, h: float) -> OKLCH:  # noqa: E741
    """Make an OKLCH colour, reducing chroma (keeping L and h) until it fits in sRGB."""
    if _in_gamut(l, c, h):
        return OKLCH(l, c, h)
    lo, hi = 0.0, c
    for _ in range(30):
        mid = (lo + hi) / 2
        if _in_gamut(l, mid, h):
            lo = mid
        else:
            hi = mid
    return OKLCH(l, round(lo, 4), h)


def contrast(a: OKLCH, b: OKLCH) -> float:
    """WCAG 2.1 contrast ratio between two colours."""
    la, lb = a.luminance(), b.luminance()
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


CVD_MATRICES: dict[str, tuple[Vec3, Vec3, Vec3]] = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}


def simulate(colour: OKLCH, kind: str) -> Vec3:
    """OKLab coordinates of `colour` as seen with the given dichromacy ('normal' = unchanged)."""
    rgb = tuple(min(1.0, max(0.0, v)) for v in colour.linear_rgb())
    if kind == "normal":
        return linear_to_oklab(rgb)  # type: ignore[arg-type]
    m = CVD_MATRICES[kind]
    sim = tuple(min(1.0, max(0.0, sum(m[i][j] * rgb[j] for j in range(3)))) for i in range(3))
    return linear_to_oklab(sim)  # type: ignore[arg-type]


def delta_e(a: Vec3, b: Vec3) -> float:
    """Euclidean distance in OKLab (about 0.02 is a just-noticeable difference)."""
    return math.dist(a, b)


def from_hex(value: str) -> OKLCH:
    """Convert '#rrggbb' to OKLCH (exact, already in gamut)."""
    v = value.lstrip("#")
    r, g, b = (int(v[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def decode(x: float) -> float:
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    L, a, bb = linear_to_oklab((decode(r), decode(g), decode(b)))
    c = math.hypot(a, bb)
    h = math.degrees(math.atan2(bb, a)) % 360 if c > 1e-6 else 0.0
    return OKLCH(round(L, 5), round(c, 5), round(h, 3))
