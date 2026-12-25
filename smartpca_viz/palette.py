"""Color palettes and symbol list for smartpca visualization.

Palettes for publication figures. Every colour here is checked numerically
(see ``tests/test_palette.py``): a point must clear 2.8:1 contrast against the
white page or it reads as absent, and no two colours in either palette may sit
closer than ΔE 12 (CIE76) or two groups look like one group.

Hues come from the qualitative schemes Paul Tol publishes for scientific
figures and from the Okabe-Ito colorblind-safe set popularised by Wong,
*Nature Methods* 2011 (https://www.nature.com/articles/nmeth.1618), reordered
and pruned to satisfy the two rules above: the source schemes mix in grey,
black and pale yellows that are fine for lines and fills but disappear as
small scatter points.
"""

from __future__ import annotations

import re
from typing import Any

# ─── Group palette ─────────────────────────────────────────────────
# 28 colours, ordered so that consecutive entries alternate hue family and
# lightness: metadata order is usually "all the Han, then all the
# Austronesian, ...", so neighbours in the list end up next to each other in
# the figure. Measured: min ΔE 12.8 across all 28 (nearest pair #2E8B57 /
# #117733), 33.4 between list neighbours, min contrast against white 2.82:1.

GROUP_PALETTE = [
    "#1F6FB2",  # Blue
    "#D9822B",  # Amber
    "#2E8B57",  # Sea green
    "#CC5A7F",  # Rose
    "#00A3C4",  # Cyan
    "#C0392B",  # Brick red
    "#7B5AA6",  # Violet
    "#9A8C2E",  # Olive
    "#7048A8",  # Indigo
    "#EF6C00",  # Orange
    "#117733",  # Green
    "#AD1457",  # Berry
    "#44AA99",  # Teal
    "#CC3311",  # Vermilion
    "#332288",  # Deep indigo
    "#B85C00",  # Copper
    "#4C9F38",  # Leaf green
    "#CC79A7",  # Pink
    "#00838F",  # Dark cyan
    "#882222",  # Maroon
    "#5C6BC0",  # Periwinkle
    "#8C6D1F",  # Bronze
    "#6B8E23",  # Yellow-green
    "#AA3377",  # Purple
    "#3F51B5",  # Royal blue
    "#1B6E5F",  # Pine
    "#A3562E",  # Cinnamon
    "#6E2C5F",  # Plum
]

# 20 colours for the same reason, ordered independently of the group list so
# that ``color_by: population`` does not look like a truncated group palette.
# Consecutive entries are >= 26 apart in CIE76 (populations usually arrive in
# runs, so list neighbours land on neighbouring clusters); worst pair overall is
# 14.6 and the palest entry still holds 3.24:1 against white.
POP_PALETTE = [
    "#0072B2",  # Blue
    "#E07000",  # Orange
    "#4C9F38",  # Leaf green
    "#AD1457",  # Berry
    "#8A6D1F",  # Bronze
    "#7048A8",  # Indigo-violet
    "#2C8C6E",  # Green-teal
    "#C0392B",  # Brick red
    "#6E2C5F",  # Plum
    "#994455",  # Rose-brown
    "#117733",  # Green
    "#5C6BC0",  # Periwinkle
    "#9C5A1F",  # Sienna
    "#CC5A7F",  # Rose
    "#6B8E23",  # Yellow-green
    "#AA3377",  # Purple
    "#CC3311",  # Vermilion
    "#B85C00",  # Copper
    "#3F51B5",  # Royal blue
    "#9A8C2E",  # Olive
]

SYMBOLS = ["circle", "square", "triangle", "diamond", "cross", "x", "pentagon", "hexagon"]

# ─── Modern background color (single muted tone) ──────────────────
MODERN_BACKGROUND_COLOR = "#B0B8C4"  # Neutral grey-blue, minimal visual weight


def muted_color(hex_color: str, strength: float = 1.0) -> str:
    """Turn a palette colour into a background tint that keeps its hue identity.

    Args:
        hex_color: Hex color string (e.g. "#4477AA")
        strength: How much colour to keep (0.0 = near grey, 1.0 = soft tint)

    Saturation is scaled *proportionally* and only then capped, and lightness is
    floored rather than forced. The previous version clamped saturation to
    ``0.28 * strength`` and pushed lightness to ``0.78 + 0.10 * (1 - strength)``,
    which collapsed every hue onto the same pale grey: measured on the demo
    metadata, the seven modern groups came out at ΔE 0.0 from each other at the
    Nature strength of 0.25, so the background cloud carried no grouping
    information at all. At ``strength=0.42`` the same seven groups sit ΔE 6.5
    apart (8.1 across the first eight palette entries), while each tint stays
    more than ΔE 30 away from its own foreground colour.
    """
    r, g, b = hex_to_rgb(hex_color)

    mx = max(r, g, b)
    mn = min(r, g, b)
    l = (mx + mn) / 2

    if mx == mn:
        s = 0.0
        h = 0.0
    else:
        d = mx - mn
        s = d / (2 - mx - mn) if l > 0.5 else d / (mx + mn)
        if mx == r:
            h = ((g - b) / d + (g < b and 6 or 0)) / 6
        elif mx == g:
            h = ((b - r) / d + 2) / 6
        else:
            h = ((r - g) / d + 4) / 6

    s = min(s * (0.45 + 0.30 * strength), 0.30 + 0.30 * strength)
    l = max(l, 0.80 - 0.06 * strength)

    def hue2(p, q, t):
        if t < 0:
            t += 1
        if t > 1:
            t -= 1
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p

    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    rr = hue2(p, q, h + 1 / 3)
    gg = hue2(p, q, h)
    bb = hue2(p, q, h - 1 / 3)

    r_out = max(0, min(1, rr))
    g_out = max(0, min(1, gg))
    b_out = max(0, min(1, bb))

    return "#" + "".join(
        f"{round(c * 255):02x}" for c in (r_out, g_out, b_out)
    )


def nature_modern_color(group_color: str) -> str:
    """Generate a very muted background color for modern groups in Nature style.

    Low saturation, high lightness — barely discernible hue hint.
    """
    return muted_color(group_color, strength=0.3)


_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_MAX_PREFIX_BYTES = 180


def normalize_hex_color(hex_color: Any, fallback: str = "#999999") -> str:
    """Normalize #RGB/RGB/#RRGGBB/RRGGBB to uppercase #RRGGBB, else fallback."""
    if not isinstance(hex_color, str):
        return fallback
    match = _HEX_COLOR_RE.match(hex_color.strip())
    if not match:
        return fallback
    body = match.group(1)
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    return f"#{body.upper()}"


def hex_to_rgb(hex_color: Any) -> tuple[float, float, float]:
    """Convert hex color (#RRGGBB or #RGB) to (R, G, B) in 0-1 range.

    Unparseable input degrades to mid-grey rather than raising: this is called
    on config-supplied colors during rendering, where a bad color should not
    abort an hour-long run.
    """
    normalized = normalize_hex_color(hex_color, fallback="")
    if not normalized:
        return 0.5, 0.5, 0.5
    return (
        int(normalized[1:3], 16) / 255,
        int(normalized[3:5], 16) / 255,
        int(normalized[5:7], 16) / 255,
    )


def _truncate_utf8_bytes(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def sanitize_prefix(value: str) -> str:
    """Sanitize a string for use as a filename prefix.

    ``\\w`` is Unicode-aware, so CJK labels survive; a Python-identifier-style
    blacklist (``[^A-Za-z0-9_.-]``) turned every Chinese project name into ``_``.
    Caps length by UTF-8 byte count without splitting multi-byte characters.
    """
    cleaned = re.sub(r"[^\w.-]+", "_", value.strip(), flags=re.UNICODE)
    cleaned = cleaned.strip("._-")
    cleaned = _truncate_utf8_bytes(cleaned, _MAX_PREFIX_BYTES).strip("._-")
    return cleaned or "smartpca_viz"
