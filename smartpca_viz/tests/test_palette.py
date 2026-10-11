"""Acceptance tests for the shipped colour palettes.

These encode the two rules the palettes were built against, so a future
"let me just add one more colour" cannot silently undo them:

1. **Contrast.** A scatter point is a few pixels of ink on a white page. Below
   roughly 2.8:1 against white it stops reading as a point at all, which is why
   the source schemes (Tol, Okabe-Ito) had to be pruned: they mix in pale
   yellows and greys that are fine as lines and fills but vanish as markers.
2. **Separation.** Two groups whose colours sit within about 12 units of CIE76
   look like one group, especially to the colour-blind reader the palettes are
   meant to serve.

The modern-background muting is tested too: it used to clamp every hue onto the
same pale grey, so the background cloud carried no grouping information. The
JavaScript twin in ``templates/app.js`` is checked against the Python function
because the interactive page and the PDF must show the same tint.
"""

from __future__ import annotations

import json
import math
import colorsys
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from smartpca_viz.palette import (  # noqa: E402
    GROUP_PALETTE,
    POP_PALETTE,
    muted_color,
)

TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

MIN_CONTRAST = 2.8
MIN_DELTA_E = 12.0
MIN_NEIGHBOUR_DELTA_E = 15.0


# ─── Colour science helpers ──────────────────────────────────────

def _rgb(hexc: str) -> tuple[float, float, float]:
    return tuple(int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def contrast_vs_white(hexc: str) -> float:
    """WCAG 2.x contrast ratio of a colour against the white page."""
    r, g, b = (_linear(c) for c in _rgb(hexc))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return 1.05 / (luminance + 0.05)


def _lab(hexc: str) -> tuple[float, float, float]:
    r, g, b = (_linear(c) for c in _rgb(hexc))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a: str, b: str) -> float:
    """CIE76 distance. Good enough to rank "do these two look alike"."""
    return math.dist(_lab(a), _lab(b))


def _chroma(hexc: str) -> float:
    _, a, b = _lab(hexc)
    return math.hypot(a, b)


def _min_pair_distance(colors: list[str]) -> tuple[float, str, str]:
    best: tuple[float, str, str] = (float("inf"), "", "")
    for i, a in enumerate(colors):
        for b in colors[i + 1:]:
            d = delta_e(a, b)
            if d < best[0]:
                best = (d, a, b)
    return best


# ─── Palette rules ───────────────────────────────────────────────

@pytest.mark.parametrize("palette", [GROUP_PALETTE, POP_PALETTE], ids=["group", "population"])
class TestPaletteIsPrintable:
    def test_every_colour_is_dark_enough_to_see(self, palette):
        pale = [(c, round(contrast_vs_white(c), 2)) for c in palette
                if contrast_vs_white(c) < MIN_CONTRAST]
        assert not pale, (
            f"colours below {MIN_CONTRAST}:1 against white disappear as scatter "
            f"points: {pale}"
        )

    def test_no_two_colours_are_alike(self, palette):
        d, a, b = _min_pair_distance(palette)
        assert d >= MIN_DELTA_E, f"{a} and {b} are only ΔE {d:.1f} apart"

    def test_list_neighbours_alternate(self, palette):
        """Metadata order arrives in runs, so consecutive entries land on adjacent clusters."""
        worst = min(
            (delta_e(palette[i], palette[i + 1]), palette[i], palette[i + 1])
            for i in range(len(palette) - 1)
        )
        assert worst[0] >= MIN_NEIGHBOUR_DELTA_E, (
            f"{worst[1]} and {worst[2]} are consecutive in the palette but only "
            f"ΔE {worst[0]:.1f} apart"
        )

    def test_no_grey_black_or_mud(self, palette):
        """Achromatic and near-black entries pass ΔE tests while being unusable."""
        dull = [c for c in palette if _chroma(c) < 25]
        dark = [c for c in palette if _lab(c)[0] < 20]
        assert not dull, f"desaturated entries read as 'no data': {dull}"
        assert not dark, f"near-black entries dominate the figure: {dark}"

    def test_no_duplicates(self, palette):
        assert len(palette) == len(set(palette))

    def test_well_formed_hex(self, palette):
        for c in palette:
            assert c.startswith("#") and len(c) == 7, c


def test_population_palette_is_not_a_prefix_of_the_group_palette():
    """``color_by: population`` should not look like a truncated group figure."""
    assert POP_PALETTE[:len(GROUP_PALETTE)] != GROUP_PALETTE
    assert set(POP_PALETTE) != set(GROUP_PALETTE)


# ─── Modern-background muting ────────────────────────────────────

MODERN_GROUPS = 8  # the demo/monk metadata has eight modern groups


def test_muted_tints_keep_their_hue_identity():
    """The regression: clamping saturation collapsed every modern group onto one grey."""
    tints = [muted_color(c, strength=0.42) for c in GROUP_PALETTE[:MODERN_GROUPS]]
    d, a, b = _min_pair_distance(tints)
    assert d >= 4.0, f"modern groups {a} and {b} are indistinguishable (ΔE {d:.1f})"
    assert len(set(tints)) == MODERN_GROUPS


def test_muted_tints_stay_behind_the_foreground():
    """Background must not compete with the samples in front of it."""
    tints = [muted_color(c, strength=0.42) for c in GROUP_PALETTE[:MODERN_GROUPS]]
    lightness = [colorsys.rgb_to_hls(*_rgb(t))[1] for t in tints]
    assert min(lightness) > 0.68, f"a tint is as dark as a data point: {min(lightness):.2f}"
    shifts = [
        delta_e(GROUP_PALETTE[i], tints[i]) for i in range(MODERN_GROUPS)
    ]
    assert min(shifts) > 15, "the tint is not visibly softer than its own points"


def test_muted_color_is_stable_across_strengths():
    for strength in (0.2, 0.42, 0.6, 1.0):
        for color in GROUP_PALETTE[:6] + POP_PALETTE[:6]:
            out = muted_color(color, strength=strength)
            assert out.startswith("#") and len(out) == 7, (color, strength, out)


# ─── Python / JavaScript parity ──────────────────────────────────

def _balanced_block(text: str, brace_index: int) -> str:
    """Return the ``{...}`` block opened at ``brace_index``, ignoring strings/comments."""
    depth = 0
    i = brace_index
    quote = ""
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "/" and text[i + 1:i + 2] == "*":
            end = text.find("*/", i + 2)
            i = end if end != -1 else i + 2
        elif ch == "/" and text[i + 1:i + 2] == "/":
            end = text.find("\n", i + 2)
            i = end if end != -1 else i + 2
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[brace_index:i + 1]
        i += 1
    raise AssertionError("unbalanced braces in app.js")


def _js_muted_color_source() -> str:
    js = (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")
    start = js.index("function mutedColor(")
    decl = js.rindex("var MUTED_STRENGTH", 0, start)
    body = _balanced_block(js, js.index("{", start))
    return js[decl:js.index("{", start)] + body


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_javascript_muted_color_matches_python():
    """The page and the PDF must not disagree about what a background looks like."""
    cases = [
        [color, strength]
        for color in GROUP_PALETTE[:10] + POP_PALETTE[:10]
        for strength in (0.25, 0.42, 0.6)
    ]
    harness = (
        _js_muted_color_source()
        + "\nconst cases = JSON.parse(process.argv[2]);"
        + "process.stdout.write(JSON.stringify("
        + "cases.map(([c, s]) => mutedColor(c, s))));\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write(harness)
        path = fh.name
    try:
        proc = subprocess.run(
            [NODE, path, json.dumps(cases)],  # type: ignore[list-item]
            capture_output=True, text=True, timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        got = json.loads(proc.stdout)
    finally:
        Path(path).unlink(missing_ok=True)

    # ±1 per channel: Python's round() is banker's rounding, Math.round() is not,
    # so an exact .5 can differ by one unit. Anything larger is a real drift.
    for (color, strength), js_out in zip(cases, got):
        py = muted_color(color, strength=strength)
        py_rgb = _rgb(py)
        js_rgb = _rgb(js_out)
        worst = max(abs(a - b) for a, b in zip(py_rgb, js_rgb))
        assert worst <= 1.0 / 255 + 1e-9, (
            f"mutedColor({color}, {strength}) -> JS {js_out} vs Python {py}"
        )


def test_javascript_defaults_to_the_pdf_strength():
    """app.js must mute at the strength render_matplotlib._nature_modern_color uses."""
    from smartpca_viz.render_matplotlib import _nature_modern_color

    js = _js_muted_color_source()
    declared = float(js.split("=")[1].split(";")[0].strip())
    probe = "#1F6FB2"
    assert muted_color(probe, strength=declared) == _nature_modern_color(probe), (
        f"JS MUTED_STRENGTH {declared} does not reproduce the PDF's "
        f"{_nature_modern_color(probe)}"
    )
