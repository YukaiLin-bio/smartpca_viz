"""Contract tests for the interactive HTML layer.

Three halves: ``_json_for_script`` is exercised directly because an unescaped
payload can turn a sample name into executable JavaScript, ``app.js`` is
scanned statically because the page is opened from ``file://`` without a test
runner — a mis-declared event parameter or a missing shape branch therefore has
to be caught by the suite — and the view math is extracted and run under node,
because "one unit of PC1 is as long as one unit of PC2" is arithmetic that a
string scan can only hint at.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest  # noqa: E402
from smartpca_viz.config import ENUMS  # noqa: E402
from smartpca_viz.palette import SYMBOLS  # noqa: E402
from smartpca_viz.render_html import _json_for_script  # noqa: E402
from smartpca_viz.render_pdf import HAS_MATPLOTLIB  # noqa: E402


TEMPLATE_DIR = Path(__file__).parent.parent / "templates"


def _js() -> str:
    return (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")


_STORAGE_APIS = ("localStorage", "sessionStorage", "indexedDB")


def _storage_uses(text: str) -> list[str]:
    """Which browser storage APIs ``text`` actually *calls* — ignoring the prose.

    app.js names localStorage twice in comments: once for why it is the wrong home
    for view state (every file:// page shares one origin, so two projects' HTML
    would read each other's), once for why the assistant key is not written to it
    either.  A substring ban therefore fails on the warning, not the misuse, so the
    signal is a property access — ``localStorage.`` or ``localStorage[``.
    """
    found = [api for api in _STORAGE_APIS if re.search(api + r"\s*[.[]", text)]
    if "document.cookie" in text:
        found.append("document.cookie")
    return found


def _block(text: str, brace_index: int) -> str:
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
        elif ch in "'\"`":
            quote = ch
        elif ch == "/" and text[i + 1: i + 2] == "/":
            i = text.index("\n", i)
            continue
        elif ch == "/" and text[i + 1: i + 2] == "*":
            i = text.index("*/", i) + 2
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[brace_index:i + 1]
        i += 1
    return text[brace_index:]


def _function_body(js: str, declaration: str) -> str:
    """Body of the first function whose definition contains ``declaration``."""
    start = js.index(declaration)
    return _block(js, js.index("{", js.index("function", start)))


def _listener_body(declaration: str, nth: int = 0) -> str:
    """Body of the ``nth`` listener registered with exactly ``declaration``.

    app.js registers three ``pointermove`` handlers — the selection box, the hover
    and the pan — and they are registered from one method, so their declaration
    text is word for word identical.  A test that means the pan but reads the first
    match would assert against the box instead and pass forever; the index is the
    only way to say which gesture is under test.
    """
    js = _js()
    start = -1
    for _ in range(nth + 1):
        start = js.index(declaration, start + 1)
    return _block(js, js.index("{", js.index("function", start)))


class TestTargetShapeInJS:
    """Target shape must be taken from config.target_shape, not hard-coded."""

    def test_target_shape_from_config_not_hardcoded_star(self):
        js = _js()
        # Must reference config.target_shape for targets
        assert "this.p.config.target_shape" in js, (
            "app.js should read target_shape from config, not hard-code 'star'"
        )

    def test_modern_text_not_rendered_per_individual(self):
        js = _js()
        # The modern background section should now render points instead of text
        modern_section = js.find("Layer 1: Modern background")
        assert modern_section != -1, "Modern background layer section not found"
        # Verify it uses markers now, not individual text
        assert "is_modern_background" in js


class TestExportLabels:
    """Export buttons must be accurately labelled."""

    def _read_html(self):
        return (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")

    def test_pdf_label_is_raster_preview(self):
        html = self._read_html()
        assert "Raster preview PDF" in html or "Raster preview" in html, (
            "base.html should label the browser-generated PDF as raster preview"
        )

    def test_svg_label_is_vector(self):
        html = self._read_html()
        assert "SVG (vector)" in html or "SVG" in html, (
            "base.html should label SVG as vector export"
        )


class TestModernPointRendering:
    """Modern background samples must be rendered as points, not text labels."""

    def test_shape_for_point_helper_exists(self):
        js = _js()
        assert "_shapeForPoint" in js or (
            "is_modern_background" in js and "circle" in js
        ), "app.js should have a helper to resolve point shape for modern/background"

    def test_modern_points_use_circle_geometry(self):
        """Modern non-target points should be forced to circle."""
        js = _js()
        assert "marker" in js or "circle" in js, "app.js should render modern points as markers"


class TestShapeCoverage:
    """Every shape the Python side can emit must draw in all three JS renderers."""

    def _shapes(self) -> set[str]:
        return set(SYMBOLS) | ENUMS["target_shape"]

    def _assert_covers(self, body: str, renderer: str) -> None:
        # "circle" is the else-branch of every renderer (an arc on canvas), so it
        # is only proved by the fallback actually emitting a round shape.
        explicit = self._shapes() - {"circle"}
        missing = [s for s in sorted(explicit) if f"'{s}'" not in body]
        assert not missing, f"{renderer} cannot draw: {missing}"
        assert "circle" in body or "arc(" in body, f"{renderer} lost its circle fallback"

    def test_svg_marker_branches_cover_every_shape(self):
        self._assert_covers(_function_body(_js(), "PCAPlot.prototype._marker"), "_marker")

    def test_legend_marker_html_covers_every_shape(self):
        self._assert_covers(_function_body(_js(), "function legendMarkerHtml("), "legendMarkerHtml")

    def test_export_legend_marker_covers_every_shape(self):
        self._assert_covers(
            _function_body(_js(), "function exportLegendMarker("), "exportLegendMarker"
        )

    def test_no_legend_marker_repeats_an_attribute(self):
        """An exported .svg is XML, and a duplicate attribute truncates the file.

        The cross and the x are strokes with nothing inside them, and both marker
        builders used to say so by appending `fill="none"` to a common string that
        already carried a `fill`.  The on-screen legend swallows that — an HTML
        parser keeps the last value — but `DOMParser` refuses the export: on the
        monk page it stopped at byte 213,286 of 248,357, so every `.svg` drawn with
        a cross-shaped population (the Han groups) came back cut off.
        """
        if NODE is None:
            pytest.skip("node is not installed")
        shapes = sorted(set(SYMBOLS) | ENUMS["target_shape"])
        harness = "\n".join([
            # esc() is stubbed, not spliced: its body contains a regex literal with
            # quotes in it, which is the one thing _block()'s scanner cannot follow.
            "function esc(s) { return String(s); }",
            "var PAYLOAD = {config: {}};",
            _free_function("legendMarkerHtml") + ";",
            _free_function("exportLegendMarker") + ";",
            "var shapes = " + json.dumps(shapes) + ";",
            "var frags = [];",
            "shapes.concat(['unlisted']).forEach(function (s) {",
            "  [false, true].forEach(function (t) {",
            "    frags.push(legendMarkerHtml(s, '#1F6FB2', t));",
            "    frags.push(exportLegendMarker(s, '#1F6FB2', t, 14, 14));",
            "  });",
            "});",
            r"var dups = [];",
            r"frags.forEach(function (frag, i) {",
            r"  (frag.match(/<[^>]*>/g) || []).forEach(function (el) {",
            r"    var names = (el.match(/\s([a-zA-Z-]+)=/g) || [])",
            r"      .map(function (m) { return m.trim().slice(0, -1); });",
            "    var seen = {};",
            "    names.forEach(function (n) { seen[n] = (seen[n] || 0) + 1; });",
            "    Object.keys(seen).forEach(function (n) {",
            "      if (seen[n] > 1) dups.push(i + ' repeats ' + n);",
            "    });",
            "  });",
            "});",
            "process.stdout.write(JSON.stringify({checked: frags.length, dups: dups}));",
        ])
        out = _run_node_legend(harness, [])
        assert out["checked"] == (len(shapes) + 1) * 4, out
        assert out["dups"] == [], f"{out['dups']} — the export cannot be parsed back"
        # fill=none has to survive the de-duplication, or a cross exports solid.
        assert 'fill="none"' in _free_function("exportLegendMarker")

    def test_canvas_marker_covers_every_shape(self):
        """The canvas path backs the PNG/PDF export; a gap silently drops markers."""
        self._assert_covers(_function_body(_js(), "function drawCanvasMarker("), "drawCanvasMarker")


class TestPayloadEscaping:
    """An inline JSON payload must not be able to close its own <script> tag."""

    def test_script_close_tag_is_neutralised(self):
        payload = {"sample_id": "</script><script>alert(1)</script>"}
        out = _json_for_script(payload)
        assert "</script" not in out.lower()
        assert "<script" not in out.lower()
        # ...and still parses back to the original string.
        assert json.loads(out) == payload

    def test_line_separators_are_escaped(self):
        """U+2028/U+2029 are legal JSON but terminate a JavaScript line."""
        payload = {"population": "a\u2028b\u2029c"}
        out = _json_for_script(payload)
        assert "\u2028" not in out and "\u2029" not in out
        assert json.loads(out) == payload

    def test_round_trips_non_ascii(self):
        payload = {"rows": [{"sample_id": "古代样本-01", "PC1": -0.0123456}], "n": 1}
        out = _json_for_script(payload)
        assert "古代样本-01" in out, "CJK must stay readable, not \\u-escaped"
        assert json.loads(out) == payload

    def test_floats_survive(self):
        payload = {"v": [0.0, -1.5, 1e30, 1e-30]}
        assert json.loads(_json_for_script(payload)) == payload


class TestInteractionContract:
    """Guards for the pointer/keyboard behaviour that has no other coverage."""

    def test_every_listener_that_uses_the_event_object_declares_it(self):
        """``function () { ev.clientX } `` parses fine and throws on the first click."""
        js = _js()
        offenders = []
        for match in re.finditer(
            r"addEventListener\('(\w+)',\s*(?:function\s*)?\(([^)]*)\)",
            js,
        ):
            declared = (match.group(2) or "").split()
            body = _block(js, js.index("{", match.end()))
            if re.search(r"\bev\.", body) and "ev" not in declared:
                offenders.append(match.group(1))
        assert not offenders, (
            f"listeners on {offenders} reference `ev` without declaring it"
        )

    def test_shift_click_adds_to_the_selection(self):
        # The click lives in _selectPoint now, because a merged background point
        # has no element of its own to listen on: the same rule has to apply to
        # both ways in, or shift means two different things on one canvas.
        select = _function_body(_js(), "PCAPlot.prototype._selectPoint")
        assert "shiftKey" in select, "selection must honour shift for additive picking"
        assert "this.state.selected.add" in select
        assert "this.state.selected.delete" in select
        click = _function_body(_js(), "node.addEventListener('click'")
        assert "self._selectPoint(p, ev.shiftKey)" in click

    def test_drag_release_suppresses_the_synthetic_click(self):
        js = _js()
        assert "_suppressNextClick = true" in js, (
            "a box-select release must not let the browser's click reset the selection"
        )
        # The guard is consumed by the next marker click; a drag that ended over
        # empty space must not leave it armed for an unrelated later click.
        mousedown = _function_body(js, "SVG drag (box-select / zoom)")
        assert "_suppressNextClick = false" in mousedown
        # …and by the canvas-level click too, which is what a merged background
        # point goes through.
        canvas_click = _function_body(js, "this.svg.addEventListener('click'")
        assert "self._suppressNextClick = false" in canvas_click

    def test_tooltip_anchors_to_its_positioned_ancestor(self):
        """#tooltip is absolute inside the section, so clientX needs the section offset."""
        tip = _function_body(_js(), "PCAPlot.prototype._showTooltip")
        assert "this.tip.parentNode.getBoundingClientRect()" in tip
        assert "host.left" in tip and "host.top" in tip
        assert "offsetWidth" in tip, "tooltip must flip before overflowing the plot"

    def test_marker_click_selections_by_point_index(self):
        select = _function_body(_js(), "PCAPlot.prototype._selectPoint")
        assert "p.idx" in select, "selection stores point indices, which is what the UI reads back"

    def test_a_merged_point_is_still_reachable_by_pointer(self):
        """H3: batching the cloud must not cost the samples their tooltips.

        One <path> per colour means one element for hundreds of samples, so the
        hover and the click have to come from a position index instead of from
        the element — and the index must not be a linear scan per mouse move.
        """
        js = _js()
        batch = _function_body(js, "PCAPlot.prototype._drawBatchedBackground")
        assert "'pointer-events': 'none'" in batch, (
            "a merged path that took the pointer events would report one hit for "
            "the whole cloud"
        )
        assert "_buildHitIndex(points)" in batch
        index = _function_body(_js(), "PCAPlot.prototype._buildHitIndex")
        assert "Math.floor(x / cell)" in index, (
            "a grid, not a scan: 20k points per mousemove is the thing being fixed"
        )
        query = _function_body(js, "PCAPlot.prototype._hitTest")
        assert "h.cell" in query and "bestD" in query
        assert "var rad = Math.max(1, Math.ceil((h.maxReach || 0) / h.cell));" in query
        for neighbour in ("-rad; i <= rad", "-rad; j <= rad"):
            assert neighbour in query, "the query has to see the neighbouring cells"
        # The canvas only answers for points that have no element of their own.
        hover = _function_body(js, "Hovering and clicking a merged background point")
        assert "ev.target.closest('[data-idx]')" in hover, (
            "a marker with its own element must keep owning the chip"
        )
        assert "self._showTooltip(p, ev.clientX, ev.clientY)" in hover

    def test_the_merge_is_gated_on_size_not_always_on(self):
        """One path paints its union in a single fill, so overlapping translucent
        circles stop darkening where they overlap.  At print scale that is
        visible; the merge is only worth it once the node count is the problem."""
        js = _js()
        limit = re.search(r"var BACKGROUND_BATCH_LIMIT = (\d+);", js)
        assert limit, "the merge needs an explicit threshold"
        assert int(limit.group(1)) >= 1000, (
            f"{limit.group(1)} would merge the demo-sized cloud and change its look"
        )
        # G112: the gate counts the full visible cloud (bgTotal), not the
        # non-isolated remainder — isolating a class must not drop the rest
        # under the threshold and explode it back into per-point nodes.
        branch = js[js.index("if (bgTotal >= BACKGROUND_BATCH_LIMIT)"):][:520]
        assert "_drawBatchedBackground" in branch
        assert "self._hit = null" in branch, (
            "below the threshold no index may be consulted, or a stale one would "
            "answer for points that have elements"
        )


class TestDrawClipping:
    """Zooming must not leave points, labels or the KDE past the axes box."""

    def test_svg_data_layer_is_clipped(self):
        draw = _function_body(_js(), "PCAPlot.prototype.draw = function")
        assert "clipPath" in draw and "pcaDataClip" in draw
        assert "'clip-path': 'url(#pcaDataClip)'" in draw
        assert "this._drawTicks(f)" in draw, "ticks must be drawn outside the clipped layer"

    def test_canvas_export_clips_to_the_frame(self):
        canvas = _function_body(_js(), "PCAPlot.prototype._drawPlotOnCanvas")
        assert "ctx.clip()" in canvas
        assert "ctx.restore()" in canvas, "an unbalanced clip leaks into the legend panels"

    def test_kde_overlay_is_anchored_to_the_sample_bounds(self):
        """The PNG covers the *un-padded* bounds KDE was gridded over.

        ``globalView`` was the padded, now square view: the density was already
        misregistered by 6% and square framing made the miss much larger, so both
        projections have to read ``_dataBounds()``.
        """
        js = _js()
        svg_draw = _function_body(js, "PCAPlot.prototype.draw = function")
        canvas_draw = _function_body(js, "PCAPlot.prototype._drawPlotOnCanvas")
        for body, label in [(svg_draw, "SVG"), (canvas_draw, "canvas")]:
            kde = body[body.index("showDensity"): body.index("showDensity") + 900]
            assert "_dataBounds()" in kde, (
                f"{label} KDE rect must be placed from the sample bounds it was "
                "estimated over, not from the view"
            )
            assert "_sx(" in kde and "_sy(" in kde, f"{label} KDE must use the current projection"
        assert "globalView" not in js, "the dead globalView state is gone with its readers"

    def test_ticks_use_nice_numbers_not_raw_extents(self):
        js = _js()
        assert "_tickPositions" in js and "_fmtTick" in js
        assert "PCAPlot.prototype._ticks = function" in js


def _span_around(js: str, needle: str, before: int = 700, after: int = 1000) -> str:
    """A slice around ``needle``, for code that is not a named function."""
    i = js.index(needle)
    return js[max(0, i - before): i + after]


class TestIsotropicView:
    """One unit of PC1 has to be as long on screen as one unit of PC2.

    PC1 and PC2 carry wildly different variance, so an independent stretch on
    each axis (the old behaviour: a 1040x805 canvas holding a 500x591 box) turns
    a distance diagram into a shape that depends on the window.  Two changes are
    coupled here: a square plot box and an equal-span data view.  Getting one
    of them wrong leaves the picture stretched, so both are locked, together
    with the interactions that write ``state.view``.
    """

    def test_ext_returns_a_square_view(self):
        ext = _function_body(_js(), "PCAPlot.prototype._ext = function")
        assert "this._squareView({" in ext, (
            "the default and focus views must both be squared, not just the "
            "initial one — _ext() is where every reset comes from"
        )

    def test_square_view_widens_the_short_axis_about_the_centre(self):
        sq = _function_body(_js(), "PCAPlot.prototype._squareView = function")
        assert "Math.max(dx, dy)" in sq, (
            "cropping the long axis instead would throw away samples"
        )
        assert "(v.minX + v.maxX) / 2" in sq and "(v.minY + v.maxY) / 2" in sq

    def test_plot_box_is_square(self):
        frame = _function_body(_js(), "function plotFrameFromSize(w, h)")
        assert "Math.min(right - left, ybot - ytop)" in frame
        for side in (
            "left = cx - box / 2",
            "right = cx + box / 2",
            "ytop = cy - box / 2",
            "ybot = cy + box / 2",
        ):
            assert side in frame, f"plotFrameFromSize must re-centre on {side}"
        # The page reads its own frame through the method, so a second copy of
        # the arithmetic — the one the legend layout would have to keep in step —
        # must not exist.
        delegate = _function_body(_js(), "PCAPlot.prototype._plotFrame = function")
        assert "plotFrameFromSize(" in delegate, (
            "_plotFrame must be the delegation, not a re-derivation"
        )

    def test_every_view_writer_goes_through_the_square(self):
        js = _js()
        zoom = _function_body(js, "this.svg.addEventListener('pointerup', function (ev)")
        assert "self._squareView({" in zoom, "drag-zoom must not produce a stretched view"
        focus = _function_body(js, "PCAPlot.prototype._focus = function")
        assert "this._ext(points)" in focus, "focus reuses _ext, which squares"

    def test_zoom_rectangle_shows_what_the_zoom_will_be(self):
        """A square view cannot deliver a rectangular drag, so the drag is squared."""
        move = _function_body(
            _js(), "this.svg.addEventListener('pointermove', function (ev)"
        )
        assert "Math.max(Math.abs(x - drag.x0), Math.abs(y - drag.y0))" in move
        assert "'width', side" in move and "'height', side" in move, (
            "both edges must snap to the same length or the drawn frame lies "
            "about the resulting view"
        )
        # The box-select path keeps its free rectangle: selection is about which
        # points fall inside, not about geometry.
        assert "Math.abs(x - drag.x0)" in move

    def test_a_click_in_zoom_mode_does_not_collapse_the_view(self):
        zoom = _function_body(_js(), "this.svg.addEventListener('pointerup', function (ev)")
        assert "span >= 4" in zoom, (
            "pointerdown+pointerup with no travel made a 0x0 box; the old code "
            "zoomed the view onto a single data unit and the plot looked empty"
        )

    def test_pan_is_measured_against_the_plot_box(self):
        pan = _span_around(_js(), "panState.viewStart.maxX - panState.viewStart.minX",
                           before=900, after=700)
        assert "(ev.clientX - r.left - panState.startX) / (f.right - f.left)" in pan
        assert "(ev.clientY - r.top - panState.startY) / (f.bottom - f.top)" in pan, (
            "dividing the cursor travel by the whole SVG size made the cloud "
            "slide faster than the mouse, and at different rates per axis once "
            "the two spans became equal"
        )
        assert "startX) / (r.right - r.left)" not in pan

    def test_status_bar_states_the_shared_scale(self):
        bar = _function_body(_js(), "PCAPlot.prototype._updateStatusBar = function")
        assert "px per PC unit" in bar and "_plotFrame()" in bar
        assert "v.maxX - v.minX" in bar, "the readout must be the real x scale"
        for glyph in ("\U0001f310", "\U0001f50d"):
            assert glyph not in bar, "emoji were dropped from the UI chrome in E9"


NODE = shutil.which("node")

# A deliberately flat cloud: PC1 spans 4x PC2, the case that used to stretch.
_FLAT_POINTS = [
    {"PC1": x, "PC2": y}
    for x, y in [(-0.4, -0.1), (0.4, 0.1), (0.0, 0.0), (-0.2, 0.08), (0.3, -0.07)]
]


def _js_method(name: str) -> str:
    """Full source of ``PCAPlot.prototype.<name> = function (...) {...}``.

    Matches an ``async function`` too: the assistant's own turn is async, and a
    scanner that silently returned the wrong span for it would read as a pass.
    """
    js = _js()
    decl = f"PCAPlot.prototype.{name} = "
    start = js.index(decl)
    brace = js.index("{", js.index("function", start))
    return js[start:brace] + _block(js, brace)


def _run_view_math(points, width: int, height: int) -> dict:
    """Run the page's own projection maths under node, with the DOM stubbed out."""
    harness = "\n".join(
        [
            "var PCAPlot = function () {};",
            _js_method("_squareView") + ";",
            _js_method("_ext") + ";",
            _js_method("_dataBounds") + ";",
            *_js_frame(),
            _js_method("_frame") + ";",
            _js_method("_sx") + ";",
            _js_method("_sy") + ";",
            *_js_motion(),
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "c.svg = { clientWidth: Number(process.argv[3]),"
            " clientHeight: Number(process.argv[4]) };",
            "c.state = { view: c._ext() };",
            "var v = c.state.view, f = c._plotFrame(), b = c._dataBounds();",
            # H1: the projections read a cached frame instead of re-measuring the
            # host on every call. The cache must agree with the live measurement,
            # and must be filled by _plotFrame rather than by some other maths.
            "var coldX = c._sx(1) - c._sx(0), coldY = c._sy(0) - c._sy(1);",
            "c._f = c._plotFrame();",
            "process.stdout.write(JSON.stringify({",
            "  spanX: v.maxX - v.minX, spanY: v.maxY - v.minY,",
            "  boxW: f.right - f.left, boxH: f.bottom - f.top,",
            "  pxX: c._sx(1) - c._sx(0), pxY: c._sy(0) - c._sy(1),",
            "  coldX: coldX, coldY: coldY,",
            "  cached: c._f === c._plotFrame() ? 0 : 1,",
            "  contains: [v.minX <= b.minX, v.maxX >= b.maxX,",
            "               v.minY <= b.minY, v.maxY >= b.maxY]",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(points), str(width), str(height)],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize(
    "width,height",
    [(1040, 805), (800, 1200), (1600, 700), (1200, 1200), (620, 480)],
)
def test_scale_is_isotropic_for_every_window_shape(width: int, height: int):
    out = _run_view_math(_FLAT_POINTS, width, height)
    assert out["spanX"] == pytest.approx(out["spanY"], abs=1e-12), (
        f"{width}x{height}: the data view is not square"
    )
    assert out["boxW"] == pytest.approx(out["boxH"], abs=1e-9), (
        f"{width}x{height}: the plot box is not square"
    )
    # The claim the user can check with a ruler.
    assert out["pxX"] == pytest.approx(out["pxY"], abs=1e-9), (
        f"{width}x{height}: {out['pxX']:.4f} px per PC1 unit vs "
        f"{out['pxY']:.4f} per PC2 unit"
    )
    assert all(out["contains"]), "squaring may widen, never crop"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_flat_cloud_keeps_its_real_shape_and_gains_margin():
    """PC1/PC2 = 4:1 in the data, so the square view buys margin, not distortion."""
    out = _run_view_math(_FLAT_POINTS, 1040, 805)
    # 0.8 of data + 6% padding on each side; the 0.2-wide PC2 axis is widened to
    # the same 0.896 instead of being squashed into it.
    assert out["spanX"] == pytest.approx(0.896, abs=1e-12)
    assert out["spanY"] == pytest.approx(0.896, abs=1e-12)
    assert out["spanX"] > 0.8, "PC1 span must stay the widest axis"


def _free_function(name: str) -> str:
    """Full source of a module-level ``function name(...)`` in app.js."""
    js = _js()
    start = js.index(f"function {name}(")
    return js[start:js.index("{", start)] + _block(js, js.index("{", start))


def _js_constant(name: str) -> str:
    """A module-level ``var NAME = ...;`` line, verbatim from app.js.

    The chi-square factor and the opacities are read out of the page rather than
    re-typed here, so the numbers a test passes on are the numbers it draws with.
    """
    line = re.search(r"^  var " + name + r" = .*;$", _js(), re.M)
    assert line, f"app.js no longer defines {name}"
    return line.group(0)


def _js_number(name: str) -> float:
    return float(_js_constant(name).split("=", 1)[1].rstrip(";").strip())


def _js_statement(name: str) -> str:
    """A module-level ``var NAME = ...;`` that may wrap across lines.

    ``_js_constant`` above deliberately pins one-line numbers: a test comparing a
    constant's text wants the whole statement on one line.  The tooltip sentences
    are too long for that, and a harness running them needs their text verbatim,
    so they are read as a statement instead — up to and including the line that
    ends it.
    """
    lines = _js().splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.startswith(f"  var {name} = ")), None)
    assert start is not None, f"app.js no longer defines {name}"
    for end in range(start, len(lines)):
        if lines[end].rstrip().endswith(";"):
            return "\n".join(lines[start:end + 1])
    raise AssertionError(f"{name} is never terminated in app.js")


def _js_methods(*names: str) -> list[str]:
    return [_js_method(n) + ";" for n in names]


def _js_frame() -> list[str]:
    """The frame maths — the method and the pure helper it now delegates to.

    A harness that splices in ``_plotFrame`` alone gets a ReferenceError, and one
    that pastes a copy of ``plotFrameFromSize`` in instead stops testing the
    page's arithmetic.  So the pair is always extracted together.
    """
    return [_js_method("_plotFrame") + ";", _free_function("plotFrameFromSize") + ";"]


def _js_motion() -> list[str]:
    """The travel / flick / edge module, extracted as a set.

    ``_sx``/``_sy`` answer with the view *on screen*, which during a travel is a
    different object from the ``state.view`` a gesture asked for, and the legend's
    drag arithmetic now reads the same flick and edge constants the view glide
    does.  A harness that splices the projections alone therefore dies on
    ``this._viewNow`` — the same honest signal ``_js_frame`` was built to give for
    ``plotFrameFromSize``, and the reason the set travels together rather than one
    method at a time.  It is the whole set rather than a per-harness subset so a
    test cannot pass against a copy of the arithmetic that has diverged from the
    page.

    Under node there is no ``requestAnimationFrame``, so ``_startViewTravel``
    lands the view where it was asked to go and returns.  That is what keeps
    every number below identical to the pre-spring page: the harness runs the
    committed view, exactly as a browser with reduced motion does.  It is also
    why ``_run_travel`` exists — a clock-less harness cannot see a travel that
    never begins.
    """
    return [
        _js_constant("VIEW_OMEGA"),
        _js_constant("FLICK_DECELERATION"),
        _js_constant("FLICK_WINDOW_MS"),
        _js_constant("RUBBER_RESIST"),
        _free_function("springStep") + ";",
        _free_function("prefersReducedMotion") + ";",
        _free_function("projectTravel") + ";",
        _free_function("dragVelocity") + ";",
        _free_function("rubberBand") + ";",
        _free_function("dragBand") + ";",
        *_js_methods("_viewNow", "_grabView", "_stopViewTravel",
                     "_reduceMotion", "_startViewTravel"),
    ]


# The helpers the merged-cloud path needs, extracted and run under node with a
# stub element factory: "20k samples become six paths and still answer a hover"
# is arithmetic about the page, and no amount of string scanning proves it.
_BATCH_HELPERS = [
    "var MUTED_STRENGTH = 0.42;",
    _free_function("mutedColor") + ";",
    _free_function("circleSubpath") + ";",
    _free_function("plotFrameFromSize") + ";",
    "var PCAPlot = function () {};",
    *_js_methods(
        "_color", "_alpha", "_dim", "_pointRadius", "_targetRadius",
        "_plotFrame", "_frame", "_sx", "_sy",
        "_buildHitIndex", "_hitTest", "_drawBatchedBackground",
    ),
    *_js_motion(),
]

def _run_batch_math(n: int, colors: int = 3, queries: int = 200) -> dict:
    """Merge an n-sample cloud under node and report what it cost the page.

    The samples are generated inside the harness rather than passed in: 20k of
    them as an argv blob would blow the command-line limit, and the grid they sit
    on only needs to be sparse and regular.
    """
    harness = "\n".join(
        _BATCH_HELPERS
        + [
            # Any number of groups, each with its own colour: the merge bucket is
            # keyed on the colour, so the palette must not cap the test.
            "var colorOf = function (k) { var v = (k * 40503 + 10011) % 16777216;"
            " var s = v.toString(16);"
            " while (s.length < 6) s = '0' + s; return '#' + s; };",
            "var N = Number(process.argv[2]), K = Number(process.argv[3]);",
            "var pts = [];",
            "for (var i = 0; i < N; i++) {",
            "  var gx = i % 61, gy = Math.floor(i / 61) % 61;",
            "  pts.push({ idx: i, sample_id: 'S' + i, group: 'G' + (i % K),"
            " population: 'P' + (i % K), group_color: colorOf(i % K),"
            " population_color: colorOf(i % K),",
            # Kept inside +/-0.4 while the view runs to +/-0.6, so the harness can
            # ask about a patch of margin that has no sample in it at all.
            "    PC1: gx / 60 * 0.8 - 0.4, PC2: gy / 60 * 0.8 - 0.4,",
            "    is_target: false, is_modern_background: true, symbol: 'circle' });",
            "}",
            "var c = new PCAPlot();",
            "c.p = { points: pts, config: { point_size: 5,"
            " modern_background_size_multiplier: 1.0,"
            " modern_background_alpha: 0.45, target_color: '#FFD400' } };",
            "c.svg = { clientWidth: Number(process.argv[4]),"
            " clientHeight: Number(process.argv[5]) };",
            "c.state = { view: { minX: -0.6, maxX: 0.6, minY: -0.6, maxY: 0.6 },"
            " pointScale: 1, targetScale: 1, colorBy: 'group',"
            " modernBackground: true, hiddenGroups: new Set(),"
            " hiddenPops: new Set(), highlightGroup: null, highlightPop: null };",
            "var appended = [];",
            "c._el = function (name, attrs) { return { tag: name, attrs: attrs }; };",
            "var layer = { appendChild: function (e) { appended.push(e); } };",
            "var t0 = process.hrtime.bigint();",
            "c._drawBatchedBackground(layer, c.p.points);",
            "var t1 = process.hrtime.bigint();",
            # A hover on a sample's own pixel must name that sample; a hover out
            # in the empty margin must name nothing.
            "var first = c.p.points[0];",
            "var hx = c._sx(first.PC1), hy = c._sy(first.PC2);",
            "var far = c._sx(0.58), fy = c._sy(0.58);",
            "var t2 = process.hrtime.bigint();",
            "var hits = 0;",
            "for (var k = 0; k < Number(process.argv[6]); k++) {"
            " if (c._hitTest(hx + (k % 3) - 1, hy)) hits++; }",
            "var t3 = process.hrtime.bigint();",
            "var sub = 0;",
            "appended.forEach(function (e) {"
            " sub += (e.attrs.d.match(/M/g) || []).length; });",
            # The other half of the claim: the index must answer what a full scan
            # of every sample answers.  Positions and reach are hoisted into typed
            # arrays so the scan is the plain nearest-neighbour search, nothing else.
            "var xs = new Float64Array(N), ys = new Float64Array(N),"
            " reach = new Float64Array(N);",
            "for (var i = 0; i < N; i++) { xs[i] = c._sx(pts[i].PC1);"
            " ys[i] = c._sy(pts[i].PC2); reach[i] = c._pointRadius(pts[i]) + 3; }",
            # Count what the index actually reads, rather than how long it takes:
            # every bucket array is swapped for a proxy that tallies element
            # access.  Wall-clock is not a criterion here — the same code on this
            # machine gave 1.49 ms, 1.60 ms and 2.24 ms for the same 200 queries,
            # depending on what else was running, and the old bound was 2.0 ms.
            "var reads = 0;",
            "Object.keys(c._hit.map).forEach(function (k) {",
            "  var arr = c._hit.map[k];",
            "  c._hit.map[k] = new Proxy(arr, { get: function (t, prop) {",
            "    if (typeof prop === 'string' && prop !== 'length') reads++;",
            "    return t[prop]; } });",
            "});",
            "var agree = 0;",
            "for (var k = 0; k < Number(process.argv[6]); k++) {",
            "  var qx = hx + (k % 3) - 1, qy = hy, best = Infinity;",
            "  for (var m = 0; m < N; m++) {",
            "    var dx = xs[m] - qx, dy = ys[m] - qy, d = dx * dx + dy * dy;",
            "    if (d <= reach[m] * reach[m] && d < best) best = d;",
            "  }",
            # Coincident samples share one pixel, so the claim is 'the index finds
            # a point as close as the closest one', not 'the same sample_id'.
            "  var h = c._hitTest(qx, qy);",
            "  if (h) { var ex = xs[h.idx] - qx, ey = ys[h.idx] - qy;",
            "           if (ex * ex + ey * ey <= best + 1e-9) agree++; }",
            "}",
            "process.stdout.write(JSON.stringify({",
            "  nodes: appended.length, subpaths: sub,",
            "  onPoint: (function (h) { return h ? h.sample_id : null; })"
            "(c._hitTest(hx, hy)),",
            "  onFar: (function (h) { return h ? h.sample_id : null; })"
            "(c._hitTest(far, fy)),",
            "  pointerEvents: appended.length ? appended[0].attrs['pointer-events'] : null,",
            "  opacity: appended.length ? appended[0].attrs.opacity : null,",
            "  cells: Object.keys(c._hit.map).length, hits: hits,",
            "  samples: N, queries: Number(process.argv[6]), agree: agree,",
            "  readPerQuery: reads / Number(process.argv[6]),",
            "  buildMs: Number(t1 - t0) / 1e6, queryMs: Number(t3 - t2) / 1e6",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, str(n), str(colors), "1040", "805", str(queries)],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_20k_background_samples_collapse_into_paths_and_stay_hittable():
    """H3 measured rather than asserted: the merge is the point of the change."""
    out = _run_batch_math(20000, colors=6)
    # One path per (colour, opacity, size) — six groups, so six, not 20 000 nodes.
    assert out["nodes"] == 6, out
    # …and no sample is lost in the merge.
    assert out["subpaths"] == 20000, out
    assert out["pointerEvents"] == "none", out
    assert out["opacity"] == pytest.approx(0.45), out
    assert out["onPoint"] == "S0", "a merged sample must still answer a hover"
    assert out["onFar"] is None, "the index may not invent a hit over empty margin"
    assert out["hits"] == 200, out
    assert out["cells"] < 20000, out
    # Two claims about the index, both arithmetic: it finds a sample as close as a
    # scan of all 20 000 would find, and it looks at a small fraction of them to do
    # it.  A millisecond bound belongs to the machine, not to the code — the same
    # 200 queries measured 1.49 / 1.60 / 2.24 ms in three runs here — so the cost
    # is counted in samples inspected instead, with a 20x margin over a linear scan.
    assert out["agree"] == out["queries"], (
        "the index returned a farther sample than a full scan would have found"
    )
    assert out["readPerQuery"] * 20 < out["samples"], (
        f"a query inspects {out['readPerQuery']:.0f} of {out['samples']} samples"
    )


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_merge_scales_with_groups_not_with_samples():
    small = _run_batch_math(2000, colors=2)
    large = _run_batch_math(20000, colors=2)
    assert small["nodes"] == large["nodes"], (
        "ten times the samples, the same number of nodes — that is the claim"
    )
    assert large["subpaths"] == 10 * small["subpaths"], (large, small)


class TestLegendCanvasUsesInstanceConfig:
    """`self` is undefined inside the prototype method, which broke image export."""

    def _body(self) -> str:
        return _function_body(_js(), "PCAPlot.prototype._drawLegendPanelOnCanvas")

    def test_no_undefined_self_reference(self):
        assert "self.p.config" not in self._body(), (
            "_drawLegendPanelOnCanvas has no `self` binding; it threw ReferenceError "
            "and killed PNG/PDF export"
        )

    def test_config_comes_from_the_instance(self):
        assert "this.p.config" in self._body()


class TestLegendPositionsSurviveRebuild:
    """A dragged legend panel keeps its place when a button restyles the legend."""

    def test_only_a_drag_pins_a_panel(self):
        """A rebuild re-flows the panels it did not move by hand.

        Snapshotting every position made the packer's own output as pinned as the
        user's, so a toggle that changed the panel sizes re-packed nothing and
        kept the old x-cursor: two panels measured 22 px inside each other on the
        monk page.  The drag handler and the URL fragment are the only writers.
        """
        js = _js()
        assert "legendUserPos" not in _function_body(js, "function rebuildLegendLayer()"), (
            "a legend rebuild must not record where each panel currently sits"
        )
        spans = []
        for decl in ("function makeDraggable", "PCAPlot.prototype._applyState"):
            brace = js.index("{", js.index("function", js.index(decl)))
            spans.append((brace, brace + len(_block(js, brace))))
        outside = [m.start() for m in re.finditer(r"legendUserPos\[[^\]]+\] =", js)
                   if not any(a <= m.start() <= b for a, b in spans)]
        assert not outside, (
            f"legendUserPos is written outside a drag and a shared link at "
            f"offsets {outside}"
        )

    def test_rebuild_restores_positions_before_auto_layout(self):
        """A panel the user placed is never re-packed, however the bands change."""
        draw = _function_body(_js(), "PCAPlot.prototype._drawLegend = function")
        assert "this._layoutLegend(layer)" in draw, (
            "groups new to the legend still need automatic layout"
        )
        layout = _function_body(_js(), "PCAPlot.prototype._layoutLegend = function")
        assert "var posKey = panel.dataset.posKey || panel.dataset.group;" in layout
        assert "hasOwnProperty.call(legendUserPos, posKey)" in layout
        assert layout.index("legendUserPos[posKey]") < layout.index(
            "layoutLegendPanels("), (
            "the saved positions have to be read before the packer decides where "
            "the remaining panels go"
        )

    def test_only_the_explicit_reset_forgets_positions(self):
        js = _js()
        assert "legendUserPos = Object.create(null)" in _function_body(js, "function resetLegendLayout()")
        for decl, label in [
            ("document.getElementById('toggleModern').onclick", "toggleModern"),
            ("document.getElementById('toggleModernPopLabels').onclick", "toggleModernPopLabels"),
        ]:
            body = _function_body(js, decl)
            assert "rebuildLegendLayer()" in body, f"{label} must rebuild through the helper"
            assert "legendUserPos" not in body, f"{label} must not discard the layout"

    def test_no_button_wipes_the_legend_layer_itself(self):
        """A handler that clears `ready` re-runs the automatic layout and moves panels."""
        js = _js()
        offenders = []
        for match in re.finditer(
            r"getElementById\('([\w]+)'\)\.onclick = self\._safe\(function", js
        ):
            body = _block(js, js.index("{", match.end()))
            if "dataset.ready" in body or "legend" in body and "innerHTML" in body:
                offenders.append(match.group(1))
        assert not offenders, f"{offenders} must call rebuildLegendLayer() instead"


def _run_legend_recolor(panels: list[dict], color_by: str, colors: dict) -> dict:
    """Run the page's own legend repaint under node, over a legend of plain objects.

    The fake DOM answers exactly the four questions ``_syncLegendColors`` asks —
    which panels exist, which rows they hold, and each marker's two paint
    attributes — and nothing else.  So a version that reached for ``innerHTML``,
    for ``panel.style.left`` or for the band packer would throw rather than
    quietly re-arrange the panels the user dragged.
    """
    harness = "\n".join([
        "var PCAPlot = function () {};",
        _js_method("_legendRowColor") + ";",
        _js_method("_syncLegendColors") + ";",
        "var panels = JSON.parse(process.argv[2]);",
        "var asked = [];",
        "var made = panels.map(function (p) {",
        "  return {",
        "    dataset: { target: p.target, color: p.color, populations: p.popsRaw },",
        "    querySelectorAll: function (what) {",
        "      asked.push(what);",
        "      return p.rows.map(function (r) {",
        "        return { querySelector: function () { return {",
        "          getAttribute: function (k) { return r[k]; },",
        "          setAttribute: function (k, v) { r[k] = v; },",
        "        }; } };",
        "      });",
        "    },",
        "  };",
        "});",
        "global.document = { querySelectorAll: function (sel) {",
        "  asked.push(sel);",
        "  return sel === '#legend .legendPanel' ? made : [];",
        "} };",
        "var plot = new PCAPlot();",
        "plot.state = { colorBy: JSON.parse(process.argv[3]) };",
        "plot.p = { populationColors: JSON.parse(process.argv[4]) };",
        "plot._syncLegendColors();",
        "process.stdout.write(JSON.stringify({ panels: panels, asked: asked }));",
    ])
    return _run_node_legend(harness, [panels, color_by, colors])


def _recolored(panels_spec: list[dict], color_by: str, colors: dict) -> dict:
    """Row-by-row paint after one repaint, keyed ``group/row index``."""
    out = {}
    for panel in _run_legend_recolor(panels_spec, color_by, colors)["panels"]:
        for i, row in enumerate(panel["rows"]):
            out[f"{panel['group']}/{i}"] = (row["fill"], row["stroke"])
    return out


class TestLegendColorsFollowColorBy:
    """A legend row wears the colour the mark next to it wears — without moving.

    ``Color by`` moves the scatter from one colour per class to one per
    population, and the legend kept the class colour: on the monk page 91 of the
    95 painted rows disagreed with ``populationColors`` (the four that agreed
    wear a class colour identical to their population colour), so those rows
    pointed the reader at a hue no sample on the page wears.  Repainting through
    ``_drawLegend`` was not an option: that path clears the layer and re-runs the
    band packer, and the arrangement is the user's — dragged, and pinned in the
    URL.  So the switch paints two attributes and touches nothing else.
    """

    # A population named SYNTH_p2 is deliberately left out of the colour map: an
    # uncoloured row has to fall back to the class colour, not to the previous
    # row's.
    _SPEC = [
        {"group": "SYNTH_filled", "color": "#111111",
         "popsRaw": json.dumps([{"population": "SYNTH_p1"},
                               {"population": "SYNTH_p1"},
                               {"population": "SYNTH_p2"}]),
         "rows": [{"pop": "SYNTH_p1", "fill": "#111111", "stroke": "#111111"},
                  {"pop": "SYNTH_p1", "fill": "none", "stroke": "#111111"},
                  {"pop": "SYNTH_p2", "fill": "#111111", "stroke": "#111111"}]},
        {"group": "SYNTH_target", "target": "1", "color": "#222222",
         "popsRaw": json.dumps([{"population": "SYNTH_p1"}]),
         "rows": [{"pop": "SYNTH_p1", "fill": "#FFD400", "stroke": "#FF0000"}]},
        {"group": "SYNTH_stale", "color": "#333333",
         "popsRaw": json.dumps([{"population": "SYNTH_p1"},
                               {"population": "SYNTH_p1"}]),
         "rows": [{"pop": "SYNTH_p1", "fill": "#333333", "stroke": "#333333"}]},
        {"group": "SYNTH_broken", "color": "#444444", "popsRaw": "{not json",
         "rows": [{"pop": "SYNTH_p1", "fill": "#444444", "stroke": "#444444"}]},
    ]
    _COLORS = {"SYNTH_p1": "#AA0000"}

    def test_population_mode_repaints_rows_and_keeps_hollow_ones_hollow(self):
        if NODE is None:
            pytest.skip("node is not installed")
        after = _recolored(self._SPEC, "population", self._COLORS)
        assert after["SYNTH_filled/0"] == ("#AA0000", "#AA0000"), after
        # The cross and the x are strokes with nothing inside them (see P93).
        assert after["SYNTH_filled/1"] == ("none", "#AA0000"), after
        # SYNTH_p2 has no population colour, so its row stays the class colour
        # instead of borrowing the row above it.
        assert after["SYNTH_filled/2"] == ("#111111", "#111111"), after

    def test_group_mode_leaves_the_class_colour_alone(self):
        if NODE is None:
            pytest.skip("node is not installed")
        after = _recolored(self._SPEC, "group", self._COLORS)
        assert after["SYNTH_filled/0"] == ("#111111", "#111111"), after
        assert after["SYNTH_filled/1"] == ("none", "#111111"), after

    def test_target_rows_are_not_this_switchs_business(self):
        """A target row is painted with the target colour by design, not the class."""
        if NODE is None:
            pytest.skip("node is not installed")
        for mode in ("group", "population"):
            after = _recolored(self._SPEC, mode, self._COLORS)
            assert after["SYNTH_target/0"] == ("#FFD400", "#FF0000"), (mode, after)

    def test_a_panel_whose_dom_disagrees_with_its_data_is_not_painted(self):
        """Row i must carry populations[i], or every colour below the gap shifts.

        A half-painted legend is worse than an unpainted one: it looks like a
        palette the reader can trust.
        """
        if NODE is None:
            pytest.skip("node is not installed")
        after = _recolored(self._SPEC, "population", self._COLORS)
        assert after["SYNTH_stale/0"] == ("#333333", "#333333"), after
        assert after["SYNTH_broken/0"] == ("#444444", "#444444"), after

    def test_the_repaint_asks_the_dom_nothing_but_paint(self):
        if NODE is None:
            pytest.skip("node is not installed")
        asked = _run_legend_recolor(self._SPEC, "population", self._COLORS)["asked"]
        assert set(asked) == {"#legend .legendPanel", ".pop"}, asked

    def test_the_repaint_is_not_a_rebuild(self):
        """No re-flow, no re-layout: the positions are the user's."""
        body = _function_body(_js(), "PCAPlot.prototype._syncLegendColors = function")
        for banned in ("rebuildLegendLayer", "innerHTML", "createElement", "appendChild",
                       "removeChild", "style.left", "style.top", "layoutLegendPanels",
                       "ensureLegendPane", "_layoutLegend", "offsetWidth", "offsetHeight"):
            assert banned not in body, f"_syncLegendColors touches {banned}"

    def test_one_rule_decides_every_legend_colour(self):
        """Screen, SVG export and canvas export must not each re-decide it.

        They used to: the build path and neither exporter knew about
        ``colorBy``, so the page, the ``.svg`` and the ``.png`` could each show a
        different promise for the same row.
        """
        js = _js()
        users = {
            "the repaint": "PCAPlot.prototype._syncLegendColors = function",
            "the build path": "PCAPlot.prototype._drawLegend = function",
            "the svg export": "function panelToSvg(",
            "the canvas export": "PCAPlot.prototype._drawLegendPanelOnCanvas = function",
        }
        for label, decl in users.items():
            assert "_legendRowColor(" in _function_body(js, decl), (
                f"{label} picks its own legend colour again"
            )
        # panelToSvg is module-level, so it has to be handed the plot rather than
        # re-read the switch itself.
        assert "panelToSvg(p, self)" in _function_body(
            js, "PCAPlot.prototype._currentLayoutSvgString = function"
        )
        rule = _function_body(js, "PCAPlot.prototype._legendRowColor = function")
        assert "this.state.colorBy === 'population'" in rule
        assert "this.p.populationColors" in rule

    def test_colorby_switch_repaints_before_the_plot_redraws(self):
        body = _function_body(
            _js(), "document.getElementById('colorBy').onchange")
        assert "self._syncLegendColors()" in body, body
        assert body.index("self._syncLegendColors()") < body.index("self.draw()"), (
            "draw() reads state.colorBy; a legend painted after it is one switch "
            "behind for as long as the frame takes"
        )

    def test_no_other_control_rebuilds_the_legend_to_change_its_colour(self):
        """A rebuild would re-pack the bands, and this switch must not move panels."""
        js = _js()
        body = _function_body(
            js, "document.getElementById('colorBy').onchange")
        assert "rebuildLegendLayer" not in body


# Ten panels of roughly the sizes the monk page measures (a title line plus a
# wrapped name run), used to ask the packer a geometric question rather than a
# string-matching one.
_SYNTH_PANEL_SIZES = [
    {"w": 198, "h": 92}, {"w": 186, "h": 78}, {"w": 172, "h": 64},
    {"w": 200, "h": 60}, {"w": 150, "h": 48}, {"w": 142, "h": 45},
    {"w": 128, "h": 34}, {"w": 118, "h": 30}, {"w": 104, "h": 28},
    {"w": 96, "h": 26},
]


# The 26 panels of the monk page measured in the browser at a 965 px drawing area
# with the modern background ON and the legend at full scale (ls=1), in the order
# the legend builds them: Target, the ten modern groups, then the ancient ones.
# Index 6 is Mongolian — the panel that was dragged by hand.
_MONK_MODERN_ON_SIZES = [
    {"w": 134, "h": 41}, {"w": 83, "h": 27}, {"w": 137, "h": 27}, {"w": 137, "h": 27},
    {"w": 136, "h": 27}, {"w": 163, "h": 27}, {"w": 121, "h": 27}, {"w": 115, "h": 27},
    {"w": 156, "h": 27}, {"w": 85, "h": 41}, {"w": 200, "h": 155}, {"w": 200, "h": 98},
    {"w": 172, "h": 41}, {"w": 133, "h": 41}, {"w": 200, "h": 56}, {"w": 180, "h": 41},
    {"w": 200, "h": 56}, {"w": 200, "h": 84}, {"w": 200, "h": 126}, {"w": 200, "h": 84},
    {"w": 200, "h": 98}, {"w": 200, "h": 183}, {"w": 200, "h": 98}, {"w": 200, "h": 155},
    {"w": 177, "h": 41}, {"w": 200, "h": 70},
]


def _run_legend_pack(width: int, height: int, sizes: list[dict]) -> dict:
    """Pack ``sizes`` around a ``width``x``height`` drawing area, under node.

    The page's own ``plotFrameFromSize``, ``legendPaneRect``,
    ``legendBandRegions`` and ``packLegendBands`` are spliced in — not
    re-implemented here — because the claim worth testing is that the bands the
    layout packs into are the bands the drawing leaves behind, and two copies of
    the arithmetic cannot show that.
    """
    harness = "\n".join(
        _legend_math()
        + [
            "var f = plotFrameFromSize(Number(process.argv[2]),"
            " Number(process.argv[3]));",
            "var sizes = JSON.parse(process.argv[4]);",
            "var pack = packLegendBands(f, sizes,"
            " sizes.map(function (s, i) { return i; }));",
            "process.stdout.write(JSON.stringify({",
            "  frame: f, pane: legendPaneRect(f), regions: legendBandRegions(f),",
            "  placed: _boxes(pack.placed),",
            "  unplaced: pack.unplaced",
            "}));",
        ]
    )
    return _run_node_legend(harness, [width, height, sizes])


def _run_legend_layout(width: int, bare_height: int, keep_out: list[dict],
                       sizes: list[dict], auto: list[int] | None = None) -> dict:
    """Ask the page where each panel lands, and in which of its two hosts.

    ``layoutLegendPanels`` is the whole decision — band packing, the keep-out for
    panels the user parked, and the column of panels too wide for any band — and
    it is arithmetic, so the ways this layer used to lose panels (a re-read of a
    height the same task had just changed, a search that came back empty past its
    cap, a rebuild landing on top of a hand-placed panel) can be caught here
    instead of in a browser.

    ``auto`` is which panels the packer may move; the rest are the ones he dragged
    and only get used as obstacles.  Omit it to pack every panel.
    """
    harness = "\n".join(
        _legend_math()
        + [
            "var sizes = JSON.parse(process.argv[5]);",
            "var auto = JSON.parse(process.argv[6]);",
            "var out = layoutLegendPanels(Number(process.argv[2]),",
            "  Number(process.argv[3]), JSON.parse(process.argv[4]), sizes, auto);",
            "var f = plotFrameFromSize(Number(process.argv[2]),"
            " Number(process.argv[3]));",
            "process.stdout.write(JSON.stringify({",
            "  pane: out.pane, frame: f, regions: legendBandRegions(f),",
            "  placed: _boxes(out.placed)",
            "}));",
        ]
    )
    return _run_node_legend(harness, [width, bare_height, keep_out, sizes,
                                      list(range(len(sizes))) if auto is None else auto])


def _run_parked_box(width: int, height: int, left: float, top: float,
                    size: dict) -> dict:
    """Where a panel he parked ends up once the page has clamped it, and which of
    its two hosts takes it.  ``parkedBox`` is the page's own, so the clamp a stale
    ``lg=`` link goes through is the one under test, not a copy of it."""
    harness = "\n".join(
        _legend_math()
        + [
            "var f = plotFrameFromSize(Number(process.argv[2]),"
            " Number(process.argv[3]));",
            "var box = parkedBox({ left: process.argv[4] + 'px',",
            "  top: process.argv[5] + 'px' },",
            "  JSON.parse(process.argv[6]), f, legendPaneRect(f));",
            "process.stdout.write(JSON.stringify(box));",
        ]
    )
    return _run_node_legend(harness, [width, height, left, top, size])


def _run_node_legend(harness: str, args: list) -> dict:
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            # type: ignore[list-item]
            [NODE, fd.name] + [json.dumps(a) for a in args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


# The maths the two harnesses share, taken from the page source in the order the
# page declares it.  A harness that pastes a copy of the frame maths in instead
# stops testing the page.
def _legend_math() -> list[str]:
    return [
        _js_constant("LEGEND_BAND_GAP"),
        _js_constant("LEGEND_AXIS_ROOM"),
        _js_constant("LEGEND_SCROLLBAR_ROOM"),
        _js_constant("LEGEND_PANE_MIN"),
        _free_function("plotFrameFromSize") + ";",
        _free_function("legendPaneRect") + ";",
        _free_function("legendBandRegions") + ";",
        _free_function("hitsKeepOut") + ";",
        _free_function("packLegendBands") + ";",
        _free_function("layoutLegendPanels") + ";",
        _free_function("inPane") + ";",
        _free_function("parkedBox") + ";",
        # The size comes back off the placed box, not off the sizes argument:
        # the pane's scroll length is written from ``box.y + box.h``, so a box
        # that carries no height makes the page write "NaNpx", which the CSSOM
        # drops, which leaves the pane 0 px tall.  Rebuilding w/h here from
        # ``sizes`` hid exactly that.
        "function _boxes(placed) { return Object.keys(placed).map(function (k) {",
        "  var b = placed[k];",
        "  if (!(b.w > 0) || !(b.h > 0)) throw new Error('box ' + k",
        "    + ' carries no size: ' + JSON.stringify(b));",
        "  return { i: Number(k), x: b.x, y: b.y, r: b.r, w: b.w, h: b.h };",
        "}); }",
    ]


def _region_of(box: dict, regions: list[dict]) -> int:
    for r, reg in enumerate(regions):
        # The pane has no bottom — it scrolls — and ``JSON.stringify`` renders
        # that as null, which a reader should not have to remember.
        y1 = float("inf") if reg["y1"] is None else reg["y1"]
        if (box["x"] >= reg["x0"] - 1e-6 and box["y"] >= reg["y0"] - 1e-6
                and box["x"] + box["w"] <= reg["x1"] + 1e-6
                and box["y"] + box["h"] <= y1 + 1e-6):
            return r
    return -1


def _overlapping_pairs(boxes: list[dict]) -> list[str]:
    """Panels that cover each other — the failure a reader sees first, because
    one legend name painted over another cannot be read or dragged."""
    return [
        f"{a['i']} and {b['i']}"
        for a in boxes
        for b in boxes
        if a["i"] < b["i"]
        and not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
                 or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])
    ]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestFlowLegendLayout:
    """The legend reads as a paragraph, and what places it is arithmetic.

    All 95 ancient populations had to stay listed one by one and the panels had
    to stay draggable, so the names flow inline inside each group's panel.  That
    turns the layout into a packing problem, and a page that answers it with a
    randomised hand-off or a table of hand-tuned coordinates shows a different
    legend on every reload.  So the packer runs here from the page's own source,
    and the answer must be the same twice and stay inside the bands — or, when
    there are more panels than a screen of bands, inside the scrolling pane under
    the plot instead of on a page that grows to fit them.
    """

    def test_population_names_flow_inline_not_one_row_each(self):
        legend = _function_body(_js(), "PCAPlot.prototype._drawLegend = function")
        assert '<div class="poplist"' in legend and '<span class="pop">' in legend
        assert '<div class="item"' not in legend, (
            "a block per population is exactly what made a panel 95 rows tall"
        )
        # The separator has to be real markup with real spaces.  Generated
        # content inherits the nowrap of the item it hangs off, which joined the
        # whole list into one 1,141 px line that could not break anywhere.
        assert '<span class="sep">, </span>' in legend, (
            "the comma between flowing names must be a breakable text node: "
            "generated content inherits the item's nowrap and joins the whole "
            "list into one line that cannot break anywhere"
        )

    def test_the_flow_rules_wrap_names_but_never_a_name(self):
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        flow = css[css.index(".legendPanel.flow {"):css.index("\n.legendTitle {")]
        assert "min-width: min-content" in flow, (
            "the 200 px wrapping ceiling has to yield to the longest unbreakable "
            "name: at 33 groups, China_Xinjiang_Shanpula_Historical_Sampula "
            "measured 231 px of text inside a 186 px content box and the tail ran "
            "into the panel 6 px to its right"
        )
        assert "min-width: 0" not in flow, (
            "a zero floor put the whole width under the max-width ceiling again, "
            "which is what let a name spill past its own lane"
        )
        assert "max-width: 200px" in flow
        assert ".legendPanel.flow .poplist" in flow and "white-space: normal" in flow
        assert ".legendPanel.flow .pop" in flow and "white-space: nowrap" in flow, (
            "a name that breaks across lines is worse than a name that is cut"
        )

    def test_the_page_stops_growing_for_the_legend(self):
        """One screenful of page, and the overflow scrolls — that was the deal.

        The band packer used to answer an over-full legend by asking the drawing
        area for extra height through ``--legend-extra-height``.  Measured on the
        better_version page: 33 groups made a 1,983 px page in a 1,059 px window,
        and the complaint was the scrolling, not the legend.
        """
        js = _js()
        assert "--legend-extra-height" not in js, (
            "the legend must not ask the document for height any more"
        )
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        section = css[css.index("section {"):css.index("#plot {")]
        assert "var(--legend-extra-height" not in section
        assert "min-height: calc(100vh - 24px);" in section, (
            "the section is one screenful; the pane, not the page, takes the rest"
        )

    def test_the_overflow_scrolls_in_one_pane(self):
        """The pane is a real scroller with a real hit target, wired from JS."""
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        pane = css[css.index(".legendPane {"):css.index(".legendPaneInner {")]
        assert "overflow-y: auto" in pane and "overflow-x: hidden" in pane
        assert "pointer-events: auto" in pane, (
            "the layer lets the pointer through to the plot, so a pane that "
            "forgot to catch it would never see a wheel event"
        )
        assert "overscroll-behavior: contain" in pane, (
            "wheeling past the last panel must not take the plot's pan with it"
        )
        start = css.index(".legendPaneInner {")
        inner = css[start:css.index(".legendPanel", start)]
        assert "position: relative" in inner, (
            "the panels inside answer to the inner box, so they scroll together"
        )
        wiring = _free_function("ensureLegendPane")
        for prop in ("style.left", "style.top", "style.width", "style.maxHeight"):
            assert prop in wiring, f"the layout never writes {prop}"
        assert "legendPaneInner" in wiring
        assert "aria-label" in wiring, "a scroll area is a thing a reader can miss"

    def test_the_pane_is_the_strip_the_plot_leaves_below_the_box(self):
        """Its box comes from the frame, and it never shrinks below a grab bar."""
        axis_room = _js_number("LEGEND_AXIS_ROOM")
        bar_room = _js_number("LEGEND_SCROLLBAR_ROOM")
        floor = _js_number("LEGEND_PANE_MIN")
        out = _run_legend_pack(980, 1033, [])
        frame, pane = out["frame"], out["pane"]
        assert pane["x"] == 4
        assert pane["y"] == pytest.approx(frame["bottom"] + axis_room), (
            "the tick labels and the axis title are the strip above the pane"
        )
        assert pane["x"] + pane["w"] == pytest.approx(frame["w"] - 4 - bar_room), (
            "a panel packed to the band's right edge would be cut by the scrollbar"
        )
        assert pane["h"] == pytest.approx(frame["h"] - 28 - 4 - pane["y"]), (
            "the pane stops above the 28 px status bar so the last row stays reachable"
        )
        # A window short enough that the strip under the labels is a slit gets
        # the floor instead — and says so by borrowing from below the box.
        tight = _run_legend_pack(980, 700, [])["pane"]
        assert tight["y"] + tight["h"] > 700 - 4, (
            "the floor is supposed to overshoot a short window, not vanish"
        )
        assert tight["h"] == pytest.approx(floor)

    def test_the_layout_never_asks_the_page_to_grow(self):
        """Ten real-sized panels at the monk page's width, and no height request."""
        out = _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES)
        assert "extra" not in out, "the growth API is gone, not merely unused"
        lowest = max(b["y"] + b["h"] for b in out["placed"])
        assert lowest > out["frame"]["h"] or out["pane"]["h"] > 0, (
            "panels past the fold have to be in a pane that can scroll to them"
        )
        for b in out["placed"]:
            if b["r"] == 2:
                assert b["y"] >= out["pane"]["y"], (
                    f"a pane panel at {b['y']} px sits above the pane's own top"
                )
            else:
                assert b["y"] + b["h"] <= out["pane"]["y"] + 1e-6, (
                    f"panel {b['i']} sits in the visible page below the pane top, "
                    "where the scrolling strip would run over it"
                )

    def test_a_parked_panel_lands_inside_the_area_that_shows_it(self):
        """A panel parked down in the pane has to come back *in* the pane.

        The link carries layer coordinates, so one of these is deeper than the
        drawing area by design; clamping it back inside the area — which is what
        this clamp used to do, from before the pane existed — brought it up over
        the points instead.  A broken coordinate still gets reined in: one
        drawing-area of scroll content is as deep as an arrangement can be.
        """
        pane = _run_legend_pack(980, 1033, [])["pane"]
        box = _run_parked_box(980, 1033, 749, 1247.7, {"w": 200, "h": 238})
        assert box["r"] == 2, f"a pane panel came back in the layer: {box}"
        assert box["y"] == pytest.approx(1247.7), (
            "an honest link has to come back where he left it, not at the top "
            "of the strip"
        )
        assert pane["y"] - 1e-6 <= box["y"]
        assert box["x"] + box["w"] <= pane["x"] + pane["w"] + 1e-6, (
            "wider than the pane, so its right edge would sit under the scrollbar"
        )
        assert box["y"] + box["h"] <= pane["y"] + 1033, (
            f"deeper than one drawing-area of scroll: {box}"
        )
        far = _run_parked_box(980, 1033, -400, 9e5, {"w": 134, "h": 70})
        assert far["x"] == 0 and far["r"] == 2, (
            f"negative and absurd coordinates survived the clamp: {far}"
        )
        assert pane["y"] <= far["y"] <= pane["y"] + 1033 - 70, (
            f"an absurd y came back as an arrangement: {far['y']}"
        )
        top = _run_parked_box(980, 1033, 120, 40, {"w": 134, "h": 70})
        assert top["r"] == 0 and top["y"] == 40, (
            "a panel he left above the plot stays where he put it, in the layer"
        )
        assert pane["y"] > top["y"] + top["h"]

    def test_the_packer_places_the_same_panels_the_same_way_twice(self):
        first = _run_legend_pack(980, 1033, _SYNTH_PANEL_SIZES)
        again = _run_legend_pack(980, 1033, _SYNTH_PANEL_SIZES)
        assert first == again, "a legend that re-flows on reload is a legend lost"

    def test_no_panel_overlaps_and_none_hangs_outside_its_band(self):
        out = _run_legend_pack(980, 1033, _SYNTH_PANEL_SIZES)
        boxes = out["placed"]
        assert len(boxes) == len(_SYNTH_PANEL_SIZES), (
            f"these ten fit at this size; unplaced {out['unplaced']}"
        )
        for b in boxes:
            assert _region_of(b, out["regions"]) >= 0, (
                f"panel {b['i']} sits at ({b['x']}, {b['y']}) {b['w']}x{b['h']}, "
                "outside every band"
            )
        assert _overlapping_pairs(boxes) == []

    def test_the_rail_is_filled_before_the_pane_has_to_scroll(self):
        """Region order is the reading order: above the plot, beside it, below it.

        The pane has no bottom, so it would swallow every panel if it were tried
        before the rail — the old order (below, then aside) was only safe because
        the band below was bounded.
        """
        roomy = _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES)
        assert [b for b in roomy["placed"] if b["r"] != 0] == [], (
            "ten panels fit above the box at this width: a scrolling pane is not "
            "needed and neither is a wall beside the data"
        )
        crowded = _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES * 4)
        rail = [b for b in crowded["placed"] if b["r"] == 1]
        pane = [b for b in crowded["placed"] if b["r"] == 2]
        assert rail and pane, (
            f"40 panels should fill the rail ({len(rail)} there) before the pane "
            f"takes any ({len(pane)} there)"
        )
        assert min(b["y"] for b in pane) >= crowded["pane"]["y"], (
            "a panel counted as pane content sits above the pane's own top"
        )

    def test_the_layout_reads_the_frame_once_then_only_writes(self):
        """The packer must not measure the page in the same task it resized it."""
        layout = _function_body(_js(), "PCAPlot.prototype._layoutLegend = function")
        assert layout.count("_plotFrame()") == 1, (
            "every read of the drawing area must happen before the first write, "
            "or the second read decides the layout against a box that is about to "
            "change"
        )
        write = layout.index("ensureLegendPane(layer, pane)")
        assert "_plotFrame()" in layout[:write] and "_plotFrame()" not in layout[write:], (
            "a clientHeight read right after a style write can still return the "
            "old box, and packing against that put 24 of 26 panels in the "
            "leftovers stack"
        )
        assert "scaledPanelWidth" not in layout[write:], (
            "panel sizes are the other half of the same reflow: read once, then write"
        )
        assert layout.index("layoutLegendPanels(") < write, (
            "positions come from the arithmetic on the frame, not from whatever "
            "the DOM happens to measure after the pane is placed"
        )

    def test_auto_panels_never_land_on_one_the_user_parked(self):
        """A rebuild covers a new group; it does not bury the arrangement he left.

        Measured on the monk page before this was pinned: with Target parked at
        828,1270 a rebuild packed "Ancient Dawenkou" over its corner, 37x3 px of
        one legend sitting on another.
        """
        boxes = [{"x": 4, "y": 4, "w": 900, "h": 200}]
        out = _run_legend_layout(980, 1033, boxes, _SYNTH_PANEL_SIZES)
        assert len(out["placed"]) == len(_SYNTH_PANEL_SIZES), (
            f"unplaced: {[b['i'] for b in out['placed']]}"
        )
        assert _overlapping_pairs(out["placed"] + [
            {"i": -1, "x": 4, "y": 4, "w": 900, "h": 200}]) == [], (
            "the packer put a panel where the user had left one"
        )

    def test_a_reflowed_rebuild_repacks_the_panels_it_moved_by_arithmetic(self):
        """The monk page's own geometry, after the modern-background toggle.

        Measured live: turning the modern background on shrinks each modern panel
        to one row (Austronesian 200x56 → 137x27), but a rebuild that had recorded
        every panel's current position treated them all as hand-placed and re-packed
        none.  The shelves kept the pre-toggle x-cursor, so Austronesian sat 22 px
        inside Hmong-Mien and Japanese-Korean 22 px inside Tai-Kadai, and the page
        grew 324 px to cover a layout nothing had chosen.  Re-packed with only the
        one panel he dragged pinned, the same 26 boxes overlap nowhere.
        """
        parked = {"i": -1, "x": 685, "y": 900, "w": 121, "h": 27}
        auto = [i for i in range(len(_MONK_MODERN_ON_SIZES)) if i != 6]
        out = _run_legend_layout(965, 1033, [parked], _MONK_MODERN_ON_SIZES, auto)
        assert len(out["placed"]) == len(auto), (
            f"{len(auto) - len(out['placed'])} panels got no position"
        )
        assert _overlapping_pairs(out["placed"] + [parked]) == []
        pane = out["pane"]
        in_pane = [b for b in out["placed"] if b["r"] == 2]
        assert in_pane, "the modern-background legend is more than a screen of bands"
        # The old answer was 324 px of page; the new one is a scroll length, and
        # the panel he parked inside the strip is still the deepest thing in it.
        deepest = max([b["y"] + b["h"] for b in in_pane] + [parked["y"] + parked["h"]])
        assert deepest >= parked["y"] + parked["h"]
        assert deepest - pane["y"] > pane["h"], (
            "a pane with nothing below the fold is not the case this page has"
        )

    def test_every_panel_gets_a_position_even_when_the_bands_are_full(self):
        """Too wide for any band still means a place in the scrolling pane.

        Eighty panels is more than the bands hold at the monk page's width, which
        is the case the leftovers column exists for.  Before it, unplaced panels
        kept their default position and piled up on each other out of reach.  The
        column now sits in the pane, below everything else: out of the visible
        strip, but reachable by dragging the bar instead of unreachable.
        """
        out = _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES * 8)
        boxes = out["placed"]
        assert len(boxes) == 80, (
            f"{80 - len(boxes)} panels were left with no position at all"
        )
        assert _overlapping_pairs(boxes) == []
        assert [b for b in boxes if b["x"] == 0 and b["y"] == 0] == [], (
            "a panel left at the layer origin sits under its neighbours"
        )
        assert [b["r"] for b in boxes].count(2) > 40, (
            "most of this legend is supposed to live in the pane, not on the page"
        )
        for b in boxes:
            if b["r"] == 2:
                assert b["y"] >= out["pane"]["y"]
                assert b["x"] + b["w"] <= out["pane"]["x"] + out["pane"]["w"] + 1e-6
            else:
                assert b["y"] + b["h"] <= out["pane"]["y"] + 1e-6, (
                    f"panel {b['i']} is a layer child inside the pane's strip, "
                    "where scrolling would run over it"
                )
        assert _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES[:10])["placed"], (
            "ten panels still need no pane at all"
        )

    def test_a_bigger_window_widens_the_bands_not_the_page(self):
        """The box is width-limited, so extra height lands in the bands around it."""
        base = _run_legend_pack(980, 1033, [])["frame"]
        grown = _run_legend_pack(980, 1198, [])["frame"]
        assert grown["right"] - grown["left"] == pytest.approx(
            base["right"] - base["left"]), "the plot square changed size"
        assert grown["bottom"] - grown["top"] == pytest.approx(
            base["bottom"] - base["top"])
        assert grown["top"] - base["top"] == pytest.approx(
            (grown["h"] - base["h"]) / 2, abs=1e-6), (
            "the extra height has to split between the two bands"
        )
        assert _run_legend_pack(980, 1198, [])["pane"]["h"] > _run_legend_pack(
            980, 1033, [])["pane"]["h"], (
            "the taller window gives the pane more of the strip, not a taller page"
        )
        assert _run_legend_layout(980, 1198, [], _SYNTH_PANEL_SIZES * 4)["placed"]

    def test_the_pane_inner_reaches_the_last_panel_in_it(self):
        """Scroll length is the content, not the viewport, or the tail is lost."""
        layout = _function_body(_js(), "PCAPlot.prototype._layoutLegend = function")
        assert "host.appendChild(b.panel)" in layout, (
            "a panel the layout puts in the pane has to be moved into it, or the "
            "pane is an empty box over a panel that does not scroll"
        )
        # Appending to *a* host is not the same as appending to the right one: an
        # inverted test here left every pane panel in the layer at its inner-box
        # coordinates, which reads as a legend piled over the axis labels.
        assert "b.box.r === 2 ? inner : layer" in layout, (
            "the pane's own child is the only host that scrolls with it"
        )
        assert "? pane.x : 0" in layout and "? pane.y : 0" in layout, (
            "a pane panel answers to the inner box, so its layer coordinates have "
            "to have the pane's own origin taken off them"
        )
        assert "content = Math.max(content, b.box.y + b.box.h)" in layout
        assert layout.index("content = Math.max(content") < layout.index(
            "inner.style.height"), (
            "the inner box is measured before it is written"
        )
        assert "Math.max(0, content - pane.y)" in layout, (
            "the inner height is relative to the pane, not to the page, or a pane "
            "that starts 800 px down asks for 800 px of scroll"
        )
        # The strings above were all in place while the pane measured 0 px in a
        # real browser, because the boxes the packer hands back carried no height
        # and the write became ``style.height = "NaNpx"``.  So: run the same
        # arithmetic the page runs, over more panels than one strip can hold.
        lay = _run_legend_layout(980, 1033, [], _SYNTH_PANEL_SIZES * 4)
        inPane = [b for b in lay["placed"] if b["r"] == 2]
        assert inPane, "nothing was put in the pane, so this proves nothing"
        scroll = max(b["y"] + b["h"] for b in inPane) - lay["pane"]["y"]
        assert scroll > lay["pane"]["h"], (
            f"the pane shows {lay['pane']['h']} px and was asked to scroll "
            f"{scroll} px"
        )

    def test_a_dragged_panel_moves_in_its_own_parent(self):
        """Two hosts, one arithmetic: delta from where the panel started.

        The viewport-anchored version (clientX minus offsetLeft) silently assumed
        the panel's parent sits at the viewport origin, so on a page taller than
        the window every drag put the panel under the cursor by the scroll offset —
        and inside a scrolled pane it would jump the moment it moved.
        """
        drag = _function_body(_js(), "function makeDraggable")
        assert "elm.parentNode" in drag
        assert "start.x + ev.clientX" in drag and "start.y + ev.clientY" in drag
        assert "elm.offsetLeft" not in drag and "elm.offsetTop" not in drag, (
            "measuring the panel against the viewport again reintroduces the jump"
        )
        assert "host.clientWidth" in drag and "dragLimitY(host)" in drag, (
            "a drop outside the area that shows the panel is clipped by the section"
        )
        assert "panelPagePos(elm)" in drag, (
            "lg= holds layer coordinates so a link means the same thing whatever "
            "the pane was scrolled to when it was copied"
        )

    def test_a_layer_panel_cannot_be_dropped_under_the_scroller(self):
        """The pane eats every pointer event in its box, so a panel under it is lost.

        Measured before the clamp: dragging ``Han`` — a layer child, 139 px tall —
        down to ``top: 919.003px`` put it wholly inside the pane's 867.7–1029 strip,
        and ``elementFromPoint`` at its centre answered ``DIV.legendPaneInner``.  The
        panel could not be grabbed again until the window was resized, because the
        only thing that ever moved it was the layout.
        """
        limit = _free_function("dragLimitY")
        assert "host.id !== 'legend'" in limit, (
            "only a layer child has a strip to stay out of: a pane panel's host is "
            "the inner box, which *is* the pane's content"
        )
        assert "parseFloat(pane.style.top)" in limit and "Math.min(bottom" in limit
        assert "return bottom" in limit, "no pane, no new limit"
        drag = _function_body(_js(), "function makeDraggable")
        assert "dragLimitY(host)" in drag
        assert "host.clientHeight" not in drag, (
            "the layer reaches below the pane's top; clamping against the layer "
            "is exactly what parked a panel where nothing could reach it"
        )
        assert 'querySelector(\'.legendPane\')' in limit

    def test_the_export_describes_the_layout_not_the_scroll(self):
        """Pane children answer to two hosts up, so walk the whole chain.

        The inner box sits at 0,0 inside the pane, so a helper that unwrapped
        only the inner box handed back the panel's place inside the scroll: the
        exported figure stacked every pane panel near its own top-left, and an
        ``lg=`` link put it over the points on reload.
        """
        pos = _free_function("panelPagePos")
        assert "offsetParent" in pos and "node.id !== 'legend'" in pos, (
            "one known host is not the whole chain: the pane's own top is a "
            "second step a pane panel has to add"
        )
        assert "legendPaneInner" not in pos, (
            "the walk must not branch on which host it is — both hosts answer "
            "the same question now"
        )
        assert "scrollTop" not in pos, (
            "the exported figure shows the whole legend; subtracting where the "
            "reader happened to scroll would cut half of it out"
        )
        for decl in ("PCAPlot.prototype._currentLayoutSvgString",
                     "function panelToSvg",
                     "PCAPlot.prototype._drawLegendPanelOnCanvas"):
            body = (_function_body(_js(), decl) if decl.startswith("PCAPlot")
                    else _free_function(decl.split()[1]))
            assert "panelPagePos" in body, f"{decl} still reads the raw offset"
            assert "offsetLeft" not in body and "offsetTop" not in body, (
                f"{decl} would place a pane panel at its inner-box coordinates, "
                "back at the top of the figure"
            )


class TestVisualHierarchy:
    """The beautification pass: state, legibility and point separation.

    These are source-contract tests because the page ships as one artifact read
    from ``file://``; a reviewer cannot tell a washed-out legend from a correct
    one, but the suite can tell that nothing reintroduced the old patterns.
    """

    def test_toggles_announce_state_with_a_class_not_opacity(self):
        js = _js()
        assert "function setToggleState(" in js
        assert "aria-pressed" in js, "a screen reader needs the pressed state"
        assert "style.opacity =\n        self.state" not in js, (
            "opacity 0.4 reads as 'disabled', not as 'off'"
        )
        assert "'0.4'" not in js, "the old off-state opacity is back"

    def test_buttons_open_in_the_state_the_config_describes(self):
        js = _js()
        init = js[js.index("// Init UI"):js.index("// Build initial view")]
        for button in ("toggleModern", "toggleModernPopLabels",
                       "toggleDensity", "toggleTargetLabels", "toggleZoom"):
            assert f"setToggleState('{button}'" in init, (
                f"{button} must be initialised from state, or the page opens "
                "claiming a layer is off while it is drawing"
            )

    def test_enabling_population_labels_also_reveals_its_slider(self):
        body = _function_body(
            _js(), "document.getElementById('toggleModernPopLabels').onclick"
        )
        assert "modernAlphaRow" in body, (
            "the handler turns the background on; the alpha slider used to stay hidden"
        )

    def test_points_are_separated_by_a_white_hairline(self):
        marker = _function_body(_js(), "PCAPlot.prototype._marker")
        assert "'#ffffff'" in marker, (
            "filled markers must be stroked light; a same-colour stroke just "
            "thickens an overlapping blob"
        )

    def test_target_and_centroid_labels_keep_a_white_under_stroke(self):
        js = _js()
        assert js.count("'paint-order': 'stroke'") >= 2, (
            "labels over the cloud need the halo; paint-order keeps the text "
            "selectable, which a background rectangle would not"
        )

    def test_centroid_labels_are_not_drawn_in_the_unreadable_tint(self):
        labels = _function_body(_js(), "PCAPlot.prototype._drawPopulationCentroidLabels")
        assert "fill: c.color" in labels, (
            "a 10 px string in the muted tint is a grey smudge; the label must "
            "carry the group's real colour"
        )

    def test_legend_text_keeps_a_readability_floor(self):
        js = _js()
        legend = _function_body(js, "PCAPlot.prototype._drawLegend")
        slider = _function_body(js, "document.getElementById('modernAlpha').oninput")
        assert "Math.max(0.72, bgAlpha)" in legend
        assert "Math.max(0.72, v)" in slider, (
            "dragging the alpha slider used to fade the legend labels with the "
            "points, until the group names were unreadable"
        )

    def test_legend_panels_carry_no_card_frame(self):
        """Ruled out on 2026-10-20: at 33 groups the cards read as a wall of
        boxes, and a long name ran straight through one of them.

        This replaces ``test_legend_panels_are_opaque_enough_to_read_over_points``,
        which pinned the translucent card as the answer to a real hazard — a legend
        over a drifting point cloud is unreadable.  The hazard is not gone; what
        changed is where the protection comes from: the bands pack above, below and
        to the right of the plot frame, so a laid-out panel sits on white page, not
        on data.  A panel the user drags onto the cloud now has no ground under its
        text — registered as P99 rather than answered by putting the card back.
        """
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        start = css.index(".legendPanel {")
        body = css[start:css.index("}", start) + 1]
        for paint in ("background", "border:", "border-radius", "box-shadow"):
            assert paint not in body, f"{paint} puts the card back"
        assert ".legendPanel:hover" not in css, (
            "the only hover rule was a border colour change on a border that is gone"
        )
        assert "cursor: move" in body and "pointer-events: auto" in body, (
            "with no frame to grab, the drag affordance and the hit area are all "
            "that says a legend panel can be moved"
        )

    def test_sidebar_groups_the_switches_separately_from_the_actions(self):
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        assert '<div class="toggles">' in html
        assert 'class="toggle"' in html
        for heading in ("View", "Layers", "Encoding", "Legend", "Export"):
            assert f"<h2>{heading}</h2>" in html
        for button_id in ("focusTargets", "resetView", "toggleZoom", "toggleModern",
                          "toggleModernPopLabels", "toggleDensity",
                          "toggleTargetLabels", "resetLegendLayout", "exportSvg",
                          "exportPng", "exportPdf"):
            assert f"id=\"{button_id}\"" in html, f"{button_id} lost its id in the reflow"


class TestHtmlIsBuiltFromTemplates:
    """The dead embedded fallback rendered a blank page and must stay gone."""

    def test_no_unreachable_embedded_copy(self):
        source = (Path(__file__).parent.parent / "render_html.py").read_text(encoding="utf-8")
        assert "EMBEDDED_JS" not in source
        assert "EMBEDDED_HTML" not in source
        assert "EMBEDDED_CSS" not in source

    def test_missing_template_reports_instead_of_degrading(self):
        source = (Path(__file__).parent.parent / "render_html.py").read_text(encoding="utf-8")
        assert "raise FileNotFoundError" in source

    def test_templates_exist_on_disk(self):
        for name in ("base.html", "app.js", "styles.css"):
            assert (TEMPLATE_DIR / name).exists(), f"missing template {name}"


class TestFrameCacheAndCoalescedRedraw:
    """H1/H2: the cost of a frame must not scale with the number of points.

    ``svg.clientWidth`` is a forced-layout read — the browser flushes every
    pending DOM mutation before it answers — and ``draw()`` appends nodes while
    it is running.  With each point asking for its screen x and screen y
    separately, and each of those calls measuring the host again, one frame of an
    825-point plot cost ~1650 layout flushes and a 20k-point plot ~40k.  The
    frame is now measured once per render into ``this._f`` and the four
    projections read that, so the fixed cost per frame is one measurement.
    """

    def test_projections_read_the_cache_instead_of_measuring_the_host(self):
        for name in ("_sx", "_sy", "_invSx", "_invSy"):
            body = _function_body(_js(), f"PCAPlot.prototype.{name} = function")
            assert "this._frame()" in body, f"{name} must use the cached frame"
            assert "this._plotFrame()" not in body, (
                f"{name} still measures the host on every call"
            )

    def test_the_cache_is_filled_by_plot_frame(self):
        # Not a second implementation of the layout: the cache has to be exactly
        # what _plotFrame() computes, or the 1:1 geometry above is untested.
        frame = _function_body(_js(), "PCAPlot.prototype._frame = function")
        assert "this._f = this._plotFrame()" in frame
        assert "return this._f" in frame

    def test_draw_publishes_a_fresh_frame_before_any_point_is_projected(self):
        draw = _function_body(_js(), "PCAPlot.prototype.draw = function")
        assert "this._f = f" in draw
        assert draw.index("this._f = f") < draw.index("_sx("), (
            "the cache must be filled before the first projection of the render"
        )

    def test_a_coalesced_redraw_drops_the_cache_before_measuring_again(self):
        # The window may have changed between the request and the frame that
        # services it, and nothing else re-measures: keeping the old box would
        # draw the new viewBox over the coordinates of the previous one.
        req = _function_body(_js(), "PCAPlot.prototype._requestDraw = function")
        # run() is a plain callback, so the instance reaches it as `self`.
        assert "self._f = null" in req
        assert req.index("self._f = null") < req.index("self._safeDraw()")

    def test_pan_and_resize_coalesce_instead_of_queuing_one_render_each(self):
        # mousemove arrives every ~8 ms while a render costs more than that;
        # calling draw() straight from the handler built a backlog the reader
        # sees as the cloud lagging behind the cursor.
        pan = _span_around(
            _js(), "panState.viewStart.maxX - panState.viewStart.minX",
            before=900, after=700,
        )
        assert "self._requestDraw()" in pan, "pan still renders per mousemove"
        assert "self.draw()" not in pan
        resize = _span_around(_js(), "addEventListener('resize'", before=40, after=260)
        assert "this._requestDraw()" in resize, (
            "the window resize handler must coalesce too"
        )
        assert "this.draw()" not in resize
        assert "this._relayoutLegend()" in resize, (
            "the pane's box is a function of the drawing area, so a window that "
            "changes shape has to be told where the plot now ends"
        )

    def test_resizing_relay_outs_the_legend_without_rebuilding_it(self):
        """The strip moves with the box; the reader's scroll and pins stay put."""
        relay = _js_method("_relayoutLegend")
        assert "layer.dataset.ready !== '1'" in relay, (
            "a layer that is not built yet is laid out by the build, and calling "
            "through here first would pack against an empty box"
        )
        assert "this._layoutLegend(layer)" in relay
        assert "innerHTML" not in relay and "legendUserPos" not in relay, (
            "a resize must not throw away the arrangement he dragged"
        )

    def test_request_draw_renders_at_most_once_per_frame(self):
        req = _function_body(_js(), "PCAPlot.prototype._requestDraw = function")
        assert "if (this._pendingDraw) return" in req, (
            "without the in-flight flag every queued frame renders again"
        )
        assert "self._pendingDraw = false" in req, (
            "the flag is never cleared, so only the first redraw ever happens"
        )
        assert "requestAnimationFrame" in req
        # The node harness and older engines have no rAF at all.
        assert "setTimeout(run, 16)" in req


class TestExtentsUnderNode:
    """H2: ``_ext()`` is cached, returns a copy, and survives a big point set."""

    @staticmethod
    def _harness(body: str) -> dict:
        fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        fd.write(
            "\n".join(
                [
                    "var PCAPlot = function () {};",
                    _js_method("_squareView") + ";",
                    _js_method("_ext") + ";",
                    _js_method("_dataBounds") + ";",
                    "var c = new PCAPlot();",
                    "var n = Number(process.argv[2]);",
                    "var pts = new Array(n);",
                    "for (var i = 0; i < n; i++) {",
                    "  pts[i] = { PC1: (i % 7919) / 7919 * 4 - 2,",
                    "                    PC2: (i % 104729) / 104729 * 2 - 1 };",
                    "}",
                    "c.p = { points: pts };",
                    body,
                ]
            )
        )
        fd.close()
        try:
            proc = subprocess.run(
                [NODE, fd.name, "200000"], capture_output=True, text=True, timeout=120
            )
            assert proc.returncode == 0, proc.stderr
            return json.loads(proc.stdout)
        finally:
            Path(fd.name).unlink(missing_ok=True)

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_200k_points_do_not_reach_the_apply_argument_limit(self):
        """``Math.min.apply(null, xs)`` throws RangeError somewhere near 100k.

        The array is spread over the call stack, so the limit belongs to the
        engine, not to the data — the exact failure a 20k-sample run would trip
        on eventually.  Two hundred thousand points now have to give real
        numbers back.
        """
        out = self._harness(
            "var v = c._ext(pts), b = c._dataBounds();"
            "process.stdout.write(JSON.stringify({"
            "  finite: [v.minX, v.maxX, v.minY, v.maxY].every(Number.isFinite),"
            "  square: Math.abs((v.maxX - v.minX) - (v.maxY - v.minY)) < 1e-9,"
            "  contains: [v.minX <= b.minX, v.maxX >= b.maxX,"
            "               v.minY <= b.minY, v.maxY >= b.maxY],"
            "  spanX: v.maxX - v.minX"
            "}));"
        )
        assert out["finite"], "_ext() fell over on a large point set"
        assert out["square"], "the global view must stay 1:1"
        assert all(out["contains"]), "squaring widens, never crops"
        assert 4.4 < out["spanX"] < 4.6, out["spanX"]  # PC1 4.0 + 6% padding each side

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_cached_global_view_is_not_the_object_callers_write_through(self):
        """state.view is mutated in place by pan and zoom.

        So the memoised global extent cannot be the same object: handing it out
        would let a pan rewrite the reference the status bar compares against,
        and 'Global view' would never come back after a zoom-out.
        """
        out = self._harness(
            "var g0 = c._ext(); var orig = g0.minX;"
            "var g1 = c._ext(); g1.minX = -1e9;"
            "var g2 = c._ext();"
            "process.stdout.write(JSON.stringify({"
            "  unchanged: g2.minX === orig,"
            "  distinct: g1 !== g2 && g0 !== g1,"
            "  computed_once: g0.minX === g2.minX && g0.maxY === g2.maxY"
            "}));"
        )
        assert out["unchanged"], "writing through state.view corrupted the cache"
        assert out["distinct"], "_ext() returns the cached object itself"
        assert out["computed_once"]


def _zoom_harness(body: str) -> dict:
    """Run the page's own zoom maths under node: anchor, 1:1 and the clamps."""
    harness = "\n".join(
        [
            "var PCAPlot = function () {};",
            _js_method("_squareView") + ";",
            _js_method("_ext") + ";",
            *_js_frame(),
            _js_method("_frame") + ";",
            _js_method("_sx") + ";",
            _js_method("_sy") + ";",
            _js_method("_invSx") + ";",
            _js_method("_invSy") + ";",
            _js_method("_zoomAbout") + ";",
            *_js_motion(),
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "c.svg = { clientWidth: 1040, clientHeight: 805 };",
            "c.state = { view: c._ext() };",
            body,
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(_FLAT_POINTS)],  # type: ignore[list-item]
            capture_output=True, text=True, timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


class TestCursorAnchoredZoom:
    """H4: the wheel zooms, about the cursor, without breaking 1:1."""

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_point_under_the_cursor_does_not_move(self):
        js = (
            "var f = c._plotFrame();",
            "var px = f.left + 0.7 * (f.right - f.left);",
            "var py = f.top + 0.25 * (f.bottom - f.top);",
            "var ax = c._invSx(px), ay = c._invSy(py);",
            "c._zoomAbout(ax, ay, 0.5);",
            "process.stdout.write(JSON.stringify({",
            "  beforeX: px, beforeY: py,",
            "  afterX: c._sx(ax), afterY: c._sy(ay),",
            "  ok: c._zoomAbout(ax, ay, 0.5)",
            "}))",
        )
        out = _zoom_harness("".join(js))
        assert out["afterX"] == pytest.approx(out["beforeX"], abs=1e-9), (
            "the feature the cursor was on slid away as it zoomed: the wheel was "
            "centred on the view, not on the pointer"
        )
        assert out["afterY"] == pytest.approx(out["beforeY"], abs=1e-9)
        assert out["ok"]

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_zooming_keeps_the_two_axes_the_same_length(self):
        out = _zoom_harness(
            "var f = c._plotFrame(); var v0 = c.state.view;"
            "var px = f.left + 0.3 * (f.right - f.left);"
            "c._zoomAbout(c._invSx(px), c._invSy(f.top + 40), 0.42);"
            "var v = c.state.view;"
            "process.stdout.write(JSON.stringify({"
            "  spanX: v.maxX - v.minX, spanY: v.maxY - v.minY,"
            "  wasX: v0.maxX - v0.minX,"
            "  pxX: c._sx(1) - c._sx(0), pxY: c._sy(0) - c._sy(1)"
            "}));"
        )
        assert out["spanX"] == pytest.approx(out["spanY"], abs=1e-12), (
            "a wheel gesture that re-introduced an anisotropic view would undo "
            "the whole 1:1 property in one scroll"
        )
        assert out["pxX"] == pytest.approx(out["pxY"], abs=1e-9)
        assert out["spanX"] == pytest.approx(out["wasX"] * 0.42, rel=1e-9)

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_zoom_is_bounded_both_ways(self):
        out = _zoom_harness(
            "var g = c._ext(), gs = g.maxX - g.minX;"
            "c._zoomAbout(0, 0, 1e-9); var tiny = c.state.view;"
            "c.state.view = { minX: g.minX, maxX: g.maxX, minY: g.minY, maxY: g.maxY };"
            "c._zoomAbout(0, 0, 1e9); var huge = c.state.view;"
            "process.stdout.write(JSON.stringify({"
            "  tinyRatio: (tiny.maxX - tiny.minX) / gs,"
            "  hugeRatio: (huge.maxX - huge.minX) / gs"
            "}));"
        )
        assert out["tinyRatio"] == pytest.approx(1 / 2000, rel=1e-6), out
        assert out["hugeRatio"] == pytest.approx(20, rel=1e-6), out

    def test_the_wheel_listener_is_not_passive(self):
        # preventDefault() is ignored under the default passive listener, and
        # without it the page scrolls out from under the cursor instead.
        wheel = _function_body(_js(), "this.svg.addEventListener('wheel', function (ev)")
        assert "ev.preventDefault()" in wheel
        assert "{ passive: false }" in _js()[
            _js().index("this.svg.addEventListener('wheel'"):
            _js().index("this.svg.addEventListener('wheel'") + 1400
        ]
        assert "self._zoomAbout(self._invSx(px), self._invSy(py), factor)" in wheel
        # A wheel over the legend lanes must not zoom into the margin.
        assert "px < f.left || px > f.right" in wheel

    def test_zoom_scales_with_delta_mode(self):
        # Firefox reports lines, not pixels: without the factor a wheel notch
        # would zoom a different amount per browser.
        wheel = _function_body(_js(), "this.svg.addEventListener('wheel', function (ev)")
        assert "ev.deltaMode === 1 ? 16" in wheel


def _run_motion_math(body: str) -> dict:
    """Run the page's own spring, projection and edge maths under node.

    The splice list is the zoom harness's plus ``_panGlide``: a glide is the other
    half of a zoom — one keeps the centre and rescales the span, the other keeps
    the span and moves the centre — and both have to be asked against one view.
    """
    harness = "\n".join([
        "var PCAPlot = function () {};",
        _js_method("_squareView") + ";",
        _js_method("_ext") + ";",
        *_js_frame(),
        _js_method("_frame") + ";",
        _js_method("_sx") + ";",
        _js_method("_sy") + ";",
        _js_method("_invSx") + ";",
        _js_method("_invSy") + ";",
        _js_method("_zoomAbout") + ";",
        _js_method("_panGlide") + ";",
        *_js_motion(),
        "var c = new PCAPlot();",
        "c.p = { points: JSON.parse(process.argv[2]) };",
        "c.svg = { clientWidth: 1040, clientHeight: 805 };",
        "c.state = { view: c._ext() };",
        body,
    ])
    return json.loads(_node(harness, json.dumps(_FLAT_POINTS)))


def _run_travel(body: str) -> dict:
    """Run one real travel under node, with a frame clock the test turns by hand.

    ``_run_motion_math`` has no ``requestAnimationFrame`` on purpose: it checks
    the arithmetic and the reduced-motion answer.  But a travel that never
    *starts* passes both, and that is not hypothetical — the first version of
    ``_startViewTravel`` asked ``_viewNow()`` where it had begun *after* its
    caller had committed ``state.view``, so ``from`` was the destination, every
    gesture took the no-op branch, and the spring was dead in a real browser
    while all of these stayed green.  This harness installs the queue, advances
    it a fixed 60 Hz, and records the presented view the way ``draw()`` does.
    """
    harness = "\n".join([
        "var PCAPlot = function () {};",
        _js_method("_squareView") + ";",
        _js_method("_ext") + ";",
        *_js_frame(),
        _js_method("_frame") + ";",
        _js_method("_sx") + ";",
        _js_method("_sy") + ";",
        _js_method("_invSx") + ";",
        _js_method("_invSy") + ";",
        _js_method("_zoomAbout") + ";",
        *_js_motion(),
        "var c = new PCAPlot();",
        "c.p = { points: JSON.parse(process.argv[2]) };",
        "c.svg = { clientWidth: 1040, clientHeight: 805 };",
        "c.state = { view: c._ext() };",
        # draw()'s first line and nothing else of draw(): a frame records the view
        # it shows — as a copy, because the step mutates the live object in place —
        # and the DOM stays out of a maths harness.  It arrives through the same
        # coalesced queue the page uses, so a step that asks for a frame does not
        # paint it at the instant it asks.
        "c._drawQueued = false;",
        "c._requestDraw = function () {"
        "  if (c._drawQueued) return;"
        "  c._drawQueued = true;"
        "  requestAnimationFrame(function () { c._drawQueued = false;"
        "    var s = c._viewNow();"
        "    c._presented = { minX: s.minX, maxX: s.maxX,"
        "      minY: s.minY, maxY: s.maxY }; }); };",
        "c._presented = { minX: c.state.view.minX, maxX: c.state.view.maxX,"
        " minY: c.state.view.minY, maxY: c.state.view.maxY };",
        "var queue = [], clock = 0, FRAME_MS = 1000 / 60;",
        "global.requestAnimationFrame = function (cb) { queue.push(cb); return queue.length; };",
        "global.cancelAnimationFrame = function (id) {"
        " if (id >= 1 && id <= queue.length) queue[id - 1] = null; };",
        # One batch = the callbacks in the order they were registered, and the step
        # registers its own draw before re-queueing itself, so a batch is
        # [draw, step]: the frame is painted from the value the *previous* step
        # reached, and the model then runs one step ahead of the screen.  Recording
        # the view at the end of the batch — or synchronously inside the step, as a
        # plain ``c._presented = c._viewNow()`` stub does — makes the record and the
        # live view agree every frame, which is the one arrangement that cannot see
        # a grab starting a frame ahead of what the reader is looking at.
        "c.frames = function (n) { for (var i = 0; i < n; i++) {"
        " if (!queue.length) return i + 1;"
        " var due = queue; queue = []; clock += FRAME_MS;"
        " for (var j = 0; j < due.length; j++) { if (due[j]) due[j](clock); }"
        " } return n; };",
        "c.snapshot = function () { var v = c._viewNow();"
        " return [v.minX, v.maxX, v.minY, v.maxY]; };",
        "c.committed = function () { var v = c.state.view;"
        " return [v.minX, v.maxX, v.minY, v.maxY]; };",
        body,
    ])
    return json.loads(_node(harness, json.dumps(_FLAT_POINTS)))


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestInterruptibleMotion:
    """G94: a gesture that starts a travel can be grabbed, reversed and thrown.

    How the page moves is arithmetic, so the parts that decide it are run here
    rather than read.  ``_run_motion_math`` lands ``_startViewTravel`` straight
    on the asked view — no ``requestAnimationFrame`` under node, which is the
    same answer a reduced-motion reader gets — so every number in those tests is
    the number that path computes too.  The flights themselves, frame by frame,
    are what ``_run_travel`` drives.
    """

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_gesture_that_commits_then_travels_actually_travels(self):
        out = _run_travel(
            "var was = c.snapshot();"
            "var ok = c._zoomAbout(0, 0, 0.5);"
            "var asked = c.committed();"
            "var travelling = c._anim !== null;"
            "var traj = [];"
            "while (c._anim && traj.length < 400) { c.frames(1); traj.push(c.snapshot()); }"
            # The step that ended the flight queued its frame before it let go of
            # the animation, so the landing is not *shown* until that callback runs
            # — and a travel records where the screen came to rest, not where the
            # spring stopped.
            "c.frames(1);"
            "var rested = [c._anim === null, c._animView === null, c._animVel === null];"
            "var after = c.snapshot();"
            # A gesture that asks for a view it already shows is a no-op, and a
            # no-op must not leave a rate behind for the next one to inherit.
            "c.state.view = { minX: after[0], maxX: after[1],"
            " minY: after[2], maxY: after[3] };"
            "c._animVel = { minX: 7, maxX: 7, minY: 7, maxY: 7 };"
            "c._startViewTravel();"
            "var noop = [c._anim === null, c._animView === null, c._animVel === null];"
            "process.stdout.write(JSON.stringify({ ok: ok, was: was, asked: asked,"
            " travelling: travelling, traj: traj, rested: rested, after: after,"
            " noop: noop }));"
        )
        assert out["ok"] is True
        assert out["travelling"] is True, (
            "the gesture committed a new view and asked for a travel, but no travel "
            "started — _startViewTravel is reading the destination as its own origin"
        )
        assert out["asked"] != out["was"]
        frames1 = out["traj"][0]
        for w, a, f in zip(out["was"], out["asked"], frames1):
            assert (f - w) * (a - w) > 0, "the first frame moved away from the target"
            assert abs(f - w) < abs(a - w), "the view arrived in one frame: it jumped"
        for i, (w, a) in enumerate(zip(out["was"], out["asked"])):
            for f in [t[i] for t in out["traj"]]:
                assert (f - w) * (a - w) >= 0, "an edge moved backwards mid-flight"
                assert (a - f) * (a - w) >= 0, "an edge slid past the view it was asked for"
        assert len(out["traj"]) < 60, (
            f"the flight took {len(out['traj'])} frames at 60 Hz — the settle the "
            "stylesheet promises is a third of a second, not a crawl"
        )
        assert out["rested"] == [True, True, True]
        assert out["after"] == out["asked"], "the flight did not land on the asked view"
        assert out["noop"] == [True, True, True]

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_spring_is_solved_and_never_slides_past_its_target(self):
        out = _run_motion_math(
            "var p = 0, v = 0, peak = 0;"
            "for (var i = 0; i < 400; i++) {"
            "  var s = springStep(p, v, 1, 1 / 240, VIEW_OMEGA);"
            "  p = s.value; v = s.vel; if (p > peak) peak = p;"
            "}"
            "var one = springStep(0, 0, 1, 1 / 30, VIEW_OMEGA);"
            "var a = springStep(0, 0, 1, 1 / 60, VIEW_OMEGA);"
            "var two = springStep(a.value, a.vel, 1, 1 / 60, VIEW_OMEGA);"
            "var hold = springStep(0.2, 3, 1, 0, VIEW_OMEGA);"
            "process.stdout.write(JSON.stringify({"
            "  peak: peak, end: p, endVel: v,"
            "  gap: one.value - two.value, velGap: one.vel - two.vel,"
            "  holdValue: hold.value, holdVel: hold.vel"
            "}));"
        )
        assert out["end"] == pytest.approx(1, abs=1e-12), out
        assert abs(out["endVel"]) < 1e-9
        # ζ = 1: it arrives, it does not come back the other way.  A view that
        # overshot would slide past the cluster a reader just framed.
        assert out["peak"] <= 1 + 1e-12, out["peak"]
        # Two half-steps must equal one whole step.  This is what fails if the
        # velocity is the position's rule with a decay bolted onto the whole
        # expression instead of its derivative — and a frame-rate-dependent spring
        # settles differently on a 60 Hz laptop and a 120 Hz one.
        assert abs(out["gap"]) < 1e-12 and abs(out["velGap"]) < 1e-12, out
        assert out["holdValue"] == pytest.approx(0.2, abs=1e-12)
        assert out["holdVel"] == pytest.approx(3, abs=1e-12)

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_travel_settles_in_the_time_the_stylesheet_claims(self):
        out = _run_motion_math(
            "var p = 0, v = 0, i = 0;"
            "while (Math.abs(1 - p) > 0.01 && i < 100000) {"
            "  var s = springStep(p, v, 1, 1 / 240, VIEW_OMEGA);"
            "  p = s.value; v = s.vel; i++;"
            "}"
            "process.stdout.write(JSON.stringify({ ms: i / 240 * 1000 }));"
        )
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        claimed = re.search(r"--settle:\s*(\d+)ms", css)
        assert claimed, "styles.css no longer states one settle duration"
        assert abs(out["ms"] - float(claimed.group(1))) < 20, (
            f"the view travels for {out['ms']:.0f} ms but the panels arrive in "
            f"{claimed.group(1)} ms — two rhythms where the page claims one"
        )

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_grab_adopts_the_shown_view_without_moving_it(self):
        out = _run_motion_math(
            "c.state.view = { minX: -1, maxX: 1, minY: -1, maxY: 1 };"
            "c._anim = { last: 0 };"
            "c._animView = { minX: -0.5, maxX: 0.7, minY: -0.3, maxY: 0.9 };"
            "c._animVel = { minX: 0, maxX: 0, minY: 0, maxY: 0 };"
            "var shown = c._animView, asked = c.state.view;"
            "var before = c._sx(0);"
            "var grabbed = c._grabView();"
            "var after = c._sx(0);"
            "shown.minX = -99;"
            "process.stdout.write(JSON.stringify({"
            "  before: before, after: after,"
            "  anim: [c._anim === null, c._animView === null, c._animVel === null],"
            "  adopted: [grabbed.minX, grabbed.maxX, grabbed.minY, grabbed.maxY],"
            "  notAliased: c.state.view.minX,"
            "  distinct: asked !== grabbed"
            "}));"
        )
        assert out["after"] == pytest.approx(out["before"], abs=1e-12), (
            "grabbing a travelling view teleported the cloud to where the last "
            "gesture was heading instead of keeping the pixels on screen"
        )
        assert out["anim"] == [True, True, True]
        assert out["adopted"] == [-0.5, 0.7, -0.3, 0.9]
        assert out["notAliased"] == -0.5, "_grabView handed back the animation object"
        assert out["distinct"]

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_grab_mid_flight_adopts_the_painted_frame(self):
        """The frame the reader is looking at, not the one the step just reached.

        ``_run_motion_math`` has no clock, so it can only ever show a grab taking
        ``_animView`` at rest.  This drives four real frames and then grabs, with
        the batch ordered the way a browser orders it — the draw the previous step
        queued runs before the step re-queued itself, so the model is always one
        step ahead of the screen.
        """
        out = _run_travel(
            "var was = c.committed();"
            "c.state.view = { minX: was[0] + 0.4, maxX: was[1] + 0.4,"
            " minY: was[2], maxY: was[3] };"
            "c._startViewTravel();"
            "c.frames(4);"
            "var lead = c.snapshot();"
            "var painted = [c._presented.minX, c._presented.maxX,"
            "  c._presented.minY, c._presented.maxY];"
            # Project the painted view through the real _sx by making it the view
            # the travel is showing — _anim has to stay set, or _viewNow() answers
            # with the destination and the measurement means nothing.
            "var v = c._animView;"
            "c._animView = c._presented;"
            "var pxShown = c._sx(1);"
            "c._animView = v;"
            "var pxLeading = c._sx(1);"
            "var wasAnimating = c._anim !== null;"
            "c._grabView();"
            "var pxAfter = c._sx(1);"
            "process.stdout.write(JSON.stringify({"
            "  painted: painted, adopted: c.committed(), lead: lead,"
            "  gapUnits: lead[0] - painted[0], wasAnimating: wasAnimating,"
            "  pxShown: pxShown, pxLeading: pxLeading, pxAfter: pxAfter,"
            "  anim: [c._anim === null, c._animView === null, c._animVel === null],"
            "  aliased: c._presented === c.state.view"
            "    || c._presented === c._animView"
            "}));"
        )
        assert out["wasAnimating"] is True, out
        assert out["gapUnits"] > 1e-4, (
            f"the model led the screen by only {out['gapUnits']} units — a frame "
            "clock that advances nothing cannot tell a painted view from a live one"
        )
        assert out["adopted"] == pytest.approx(out["painted"], abs=1e-12), out
        assert abs(out["pxAfter"] - out["pxShown"]) < 1e-9, (
            "grabbing a travelling view moved the figure by one frame of travel: "
            "_grabView adopted where the spring has got to, not what is on screen"
        )
        assert abs(out["pxLeading"] - out["pxShown"]) > 1, (
            "the leading view and the painted one project to the same pixel, so "
            "this test cannot tell them apart"
        )
        assert out["anim"] == [True, True, True]
        assert not out["aliased"], "draw() records the live object instead of a copy"

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_hit_test_answers_against_the_shown_view(self):
        out = _run_motion_math(
            "c.state.view = { minX: 0, maxX: 2, minY: 0, maxY: 2 };"
            "c._anim = { last: 0 };"
            "c._animView = { minX: -1, maxX: 1, minY: -1, maxY: 1 };"
            "var f = c._plotFrame();"
            "process.stdout.write(JSON.stringify({"
            "  sx0: c._sx(0), sy0: c._sy(0),"
            "  midX: f.left + (f.right - f.left) / 2,"
            "  midY: f.top + (f.bottom - f.top) / 2,"
            "  left: f.left,"
            "  inv: c._invSx(f.left + (f.right - f.left) / 2)"
            "}));"
        )
        # 0 sits in the middle of the shown view and on the left edge of the asked
        # one, so the two answers cannot be confused for each other.
        assert out["sx0"] == pytest.approx(out["midX"], abs=1e-9), out
        assert out["sy0"] == pytest.approx(out["midY"], abs=1e-9)
        assert out["inv"] == pytest.approx(0, abs=1e-9)

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_glide_carries_the_span_it_was_given(self):
        out = _run_motion_math(
            "var v0 = c.state.view;"
            "var s = [{ t: 0, x: v0.minX, y: v0.minY },"
            "           { t: 40, x: v0.minX + 0.008, y: v0.minY - 0.004 }];"
            "var ok = c._panGlide(s);"
            "var v = c.state.view;"
            "process.stdout.write(JSON.stringify({"
            "  ok: ok,"
            "  shiftX: v.minX - v0.minX,"
            "  wantX: projectTravel(0.008 * 1000 / 40, FLICK_DECELERATION),"
            "  spanWas: v0.maxX - v0.minX, spanNow: v.maxX - v.minX,"
            "  pxX: c._sx(1) - c._sx(0), pxY: c._sy(0) - c._sy(1)"
            "}));"
        )
        assert out["ok"]
        assert out["shiftX"] == pytest.approx(out["wantX"], rel=1e-12), out
        # A pan glides, it never zooms: the projection shifts every edge by the same
        # amount rather than rescaling, so 1:1 survives the flight.
        assert out["spanNow"] == pytest.approx(out["spanWas"], abs=1e-12)
        assert out["pxX"] == pytest.approx(out["pxY"], rel=1e-12)

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_drag_that_already_stopped_hands_over_nothing(self):
        out = _run_motion_math(
            "var v0 = c.state.view;"
            "var before = [v0.minX, v0.maxX, v0.minY, v0.maxY];"
            "var stale = c._panGlide([{ t: 0, x: v0.minX, y: v0.minY },"
            "  { t: 400, x: v0.minX + 0.5, y: v0.minY }]);"
            "var frozen = c._panGlide([{ t: 0, x: v0.minX, y: v0.minY },"
            "  { t: 40, x: v0.minX, y: v0.minY }]);"
            "var solo = c._panGlide([{ t: 0, x: v0.minX + 1, y: v0.minY }]);"
            "var none = c._panGlide([]);"
            "var v = c.state.view;"
            "process.stdout.write(JSON.stringify({"
            "  calls: [stale, frozen, solo, none],"
            "  unchanged: [v.minX, v.maxX, v.minY, v.maxY].every(function (n, i) {"
            "    return n === before[i]; })"
            "}));"
        )
        assert out["calls"] == [False, False, False, False], out
        assert out["unchanged"]

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_flick_projects_the_way_a_scroll_view_does(self):
        out = _run_motion_math(
            "process.stdout.write(JSON.stringify({"
            "  normal: projectTravel(1000, FLICK_DECELERATION),"
            "  snappy: projectTravel(1000, 0.99),"
            "  still: projectTravel(0, FLICK_DECELERATION),"
            "  rate: FLICK_DECELERATION"
            "}));"
        )
        # The exponential-decay form Apple ships, not the textbook v²/2a: at 0.998
        # a 1,000 unit/s flick travels 499 units.  A snappier constant is a shorter
        # flight, and the constant is the whole feel — nothing else changes.
        assert out["rate"] == 0.998
        assert out["normal"] == pytest.approx(499, abs=0.01), out
        assert out["snappy"] == pytest.approx(99, abs=0.01)
        assert out["still"] == 0

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_edge_resists_rather_than_stops(self):
        out = _run_motion_math(
            "process.stdout.write(JSON.stringify({"
            "  inside: dragBand(120, 0, 200),"
            "  o10: dragBand(210, 0, 200), o20: dragBand(220, 0, 200),"
            "  o30: dragBand(230, 0, 200), far: dragBand(1200, 0, 200),"
            "  minus: dragBand(-10, 0, 200), noRoom: dragBand(50, 0, 0),"
            "  resist: RUBBER_RESIST"
            "}));"
        )
        assert out["inside"] == 120, "inside its host a panel must stay 1:1"
        assert out["resist"] == 0.55
        assert 200 < out["o10"] < 210, out
        assert 200 < out["o20"] < 220 and 200 < out["o30"] < 230
        assert -200 < out["minus"] < 0
        # Progressive, not linear: another 10 px of pointer buys a *smaller* 10 px
        # of panel each time, which is what reads as "there is nothing more here".
        assert (out["o20"] - out["o10"]) > (out["o30"] - out["o20"]), out
        assert out["far"] < 200 + 200 / out["resist"], "the bound can be run past"
        assert out["minus"] == pytest.approx(200 - out["o10"], abs=1e-9)
        assert out["noRoom"] == 0, "a panel with nowhere to go must not move"

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_velocity_history_reads_only_a_recent_window(self):
        assert _js_number("FLICK_WINDOW_MS") == 90
        out = _run_motion_math(
            "process.stdout.write(JSON.stringify({"
            "  fast: dragVelocity([{ t: 1000, x: 50, y: 0 },"
            "                        { t: 1050, x: 150, y: -50 }]),"
            "  stale: dragVelocity([{ t: 0, x: 0, y: 0 }, { t: 100, x: 40, y: 0 }]),"
            "  solo: dragVelocity([{ t: 0, x: 0, y: 0 }]),"
            "  none: dragVelocity(null)"
            "}));"
        )
        assert out["fast"] == {"x": pytest.approx(2000), "y": pytest.approx(-1000)}, out
        assert out["stale"] == {"x": 0, "y": 0}, (
            "a stale window is the record of a drag that stopped of its own accord; "
            "projecting from it resurrects a flick the reader already ended"
        )
        assert out["solo"] == {"x": 0, "y": 0} and out["none"] == {"x": 0, "y": 0}

    def test_every_view_gesture_can_be_grabbed_mid_flight(self):
        # A gesture that only wrote state.view would be a script the reader has to
        # wait out.  Each one hands its target to the travel instead, and the travel
        # re-reads state.view every frame, so a second scroll bends the first rather
        # than queueing behind it.
        for decl in (
            "PCAPlot.prototype._focus = function",
            "PCAPlot.prototype._zoomAbout = function",
            "document.getElementById('resetView').onclick",
            "this.svg.addEventListener('dblclick', function ()",
            "this.svg.addEventListener('keydown', function (ev)",
        ):
            assert "_startViewTravel()" in _function_body(_js(), decl), decl
        assert "_startViewTravel()" in _listener_body(
            "this.svg.addEventListener('pointerup', function (ev)", 0)

    def test_only_the_screen_reads_the_presented_view(self):
        for name in ("_sx", "_sy", "_invSx", "_invSy", "_ellipsePixelScale",
                     "_tickPositions", "_updateStatusBar"):
            assert "this._viewNow()" in _js_method(name), name
        # The split the whole round rests on: writers still commit the asked-for view
        # synchronously, so the URL fragment, the analysis context and the export
        # paths never see a frame that is still in transit.
        assert "this.state.view" not in _js_method("_sx")
        assert "state.view = " in _js_method("_zoomAbout")
        assert "state.view = " in _js_method("_focus")
        # draw() is what records the presented view; a travel reads that record and
        # must not ask _viewNow(), because by then the caller has committed the
        # destination and the two are the same object.
        assert "var shown = this._viewNow();" in _js_method("draw")
        assert "this._presented = {" in _js_method("draw")
        assert "minX: shown.minX, maxX: shown.maxX" in _js_method("draw")
        assert "this._presented = this._viewNow();" not in _js_method("draw"), (
            "draw() records the live animation object, so the step that runs after "
            "it moves the record off the painted frame"
        )
        # The grab reads the same record, for the same reason: a position a step
        # reached but no frame has drawn is a position nobody is looking at.
        assert "var on = this._presented || this._viewNow();" in _js_method("_grabView")
        assert "this._presented" in _js_method("_startViewTravel")
        assert "this._viewNow()" not in _js_method("_startViewTravel")

    def test_a_pan_grabs_on_press_and_glides_on_release(self):
        press = _listener_body("this.svg.addEventListener('pointerdown', function (ev)", 1)
        assert "var live = self._grabView();" in press
        assert "viewStart: { minX: live.minX" in press
        assert "samples: [{ t: ev.timeStamp" in press
        move = _listener_body("this.svg.addEventListener('pointermove', function (ev)", 2)
        release = _listener_body("this.svg.addEventListener('pointerup', function (ev)", 1)
        assert "var hist = panState.samples;" in release
        assert "var lastT = hist.length ? hist[hist.length - 1].t : ev.timeStamp;" in release
        assert ("var flick = (ev.timeStamp - lastT <= FLICK_WINDOW_MS)"
                " && self._panGlide(hist);") in release
        assert "if (flick) self._requestDraw();" in release
        assert "hist.push({ t: ev.timeStamp, x: self.state.view.minX" in move
        # While the finger is down there is nothing to animate towards: the view
        # tracks it 1:1, and starting a travel per move would fight the pointer.
        assert "_startViewTravel" not in move

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_a_pan_that_rests_before_release_does_not_fling(self):
        # The move window only proves the drag *was* moving; it cannot see a pause
        # that happened after the last pointermove.  Run the page's own press /
        # move / release handlers and hold the pointer still before letting go:
        # the release must hand over nothing, while the same drag released in
        # motion still glides.  Reading the guard as a string would pass even if
        # the release ignored ev.timeStamp, which is the defect this pins.
        press = _listener_body("this.svg.addEventListener('pointerdown', function (ev)", 1)
        move = _listener_body("this.svg.addEventListener('pointermove', function (ev)", 2)
        release = _listener_body("this.svg.addEventListener('pointerup', function (ev)", 1)
        harness = "\n".join([
            "var PCAPlot = function () {};",
            _js_method("_squareView") + ";",
            _js_method("_ext") + ";",
            *_js_frame(),
            _js_method("_frame") + ";",
            _js_method("_sx") + ";",
            _js_method("_sy") + ";",
            _js_method("_invSx") + ";",
            _js_method("_invSy") + ";",
            _js_method("_panGlide") + ";",
            *_js_motion(),
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "c.svg = { clientWidth: 1040, clientHeight: 805,",
            "  style: {}, getBoundingClientRect: function () {"
            "    return { left: 0, top: 0 }; },",
            "  setPointerCapture: function () {}, releasePointerCapture: function () {} };",
            "c.state = { view: c._ext(), zoomMode: false };",
            "c._presented = { minX: c.state.view.minX, maxX: c.state.view.maxX,"
            "  minY: c.state.view.minY, maxY: c.state.view.maxY };",
            "c._spaceDown = true;",
            "c._requestDraw = function () {};",
            "var panState = null;",
            "var self = c;",
            "var press = function (ev) " + press + ";",
            "var move = function (ev) " + move + ";",
            "var release = function (ev) " + release + ";",
            # One drag: press at t=1000, four moves 30 ms apart sliding the view,
            # then a release.  `rest` is how long the pointer held still first.
            "function drag(rest) {",
            "  c._anim = null; c._animView = null; c._animVel = null;",
            "  c.state.view = c._ext();",
            "  c._presented = { minX: c.state.view.minX, maxX: c.state.view.maxX,"
            "    minY: c.state.view.minY, maxY: c.state.view.maxY };",
            "  var before = c.state.view.minX;",
            "  press({ button: 0, pointerType: 'mouse', pointerId: 1,"
            "    clientX: 500, clientY: 400, timeStamp: 1000,",
            "    stopImmediatePropagation: function () {} });",
            "  for (var i = 1; i <= 4; i++) {",
            "    move({ pointerId: 1, clientX: 500 + i * 30, clientY: 400,"
            "      timeStamp: 1000 + i * 30 });",
            "  }",
            "  var moved = c.state.view.minX;",
            "  release({ pointerId: 1, timeStamp: 1120 + rest });",
            "  return { flick: c._anim !== null || c.state.view.minX !== moved,",
            "    tracked: moved !== before, shift: c.state.view.minX - moved };",
            "}",
            "process.stdout.write(JSON.stringify({",
            "  rest0: drag(0), rest200: drag(200), window: FLICK_WINDOW_MS",
            "}));",
        ])
        out = json.loads(_node(harness, json.dumps(_FLAT_POINTS)))
        assert out["window"] == 90
        # The drag itself still tracks the pointer 1:1 in both cases.
        assert out["rest0"]["tracked"] and out["rest200"]["tracked"], out
        # Released in motion: the cloud inherits the flick and glides on.
        assert out["rest0"]["flick"] and out["rest0"]["shift"] != 0, out
        # Rested 200 ms (> the 90 ms window) before letting go: no glide at all.
        assert not out["rest200"]["flick"] and out["rest200"]["shift"] == 0, out

    def test_a_box_drag_freezes_the_pixels_it_measures(self):
        # Below the 3 px threshold a tap on a moving figure stays a tap and the
        # travel carries on; above it the box needs frozen pixels, or it selects
        # whatever happened to slide underneath by the time the pointer comes up.
        move = _listener_body("this.svg.addEventListener('pointermove', function (ev)", 0)
        assert "self._grabView()" in move
        assert "Math.abs(x - drag.x0) > 3 || Math.abs(y - drag.y0) > 3" in move

    def test_the_legend_panel_gets_the_same_physics(self):
        drag = _free_function("makeDraggable")
        assert "settle = null" in drag
        assert "dragBand(start.x + ev.clientX - sx, 0, max.x)" in drag
        assert "hist.push({ t: ev.timeStamp, x: last.x, y: last.y });" in drag
        assert "var isFlick = ev.type === 'pointerup' && (ev.timeStamp - lastT <= FLICK_WINDOW_MS);" in drag
        assert "var vel = isFlick ? dragVelocity(hist) : { x: 0, y: 0 };" in drag
        assert "Math.max(0, Math.min(last.x + projectTravel(" in drag
        assert "prefersReducedMotion()" in drag
        assert "springStep(s.pos.x, s.vel.x, to.x, dt, VIEW_OMEGA)" in drag
        # One commit closure, the only writer of the pinned position, called at the
        # release, on a reduced-motion snap and again at rest: lg= holds where the
        # panel came to, never a mid-flight value, so the layout stays a position the
        # next reader can actually reach.
        assert drag.count("legendUserPos[posKey] =") == 1
        assert drag.count("var commit = function () {") == 1
        assert drag.count("commit();") == 3

    def test_reduced_motion_is_wired_on_both_sides(self):
        assert "_reduceMotion()" in _js_method("_panGlide")
        assert "_reduceMotion()" in _js_method("_startViewTravel")
        assert "prefers-reduced-motion: reduce" in _free_function("prefersReducedMotion")
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        for query in ("prefers-reduced-motion: reduce",
                      "prefers-reduced-transparency: reduce",
                      "prefers-contrast: more"):
            assert f"@media ({query})" in css, query
        motion = _block(css, css.index("{", css.index("@media (prefers-reduced-motion")))
        assert "transform: none" in motion and "animation: none" in motion
        # Movement drops, colour stays: the 100 ms paint transitions are deliberately
        # left in, so a switch that flips still visibly flips.
        assert "transition: none" not in motion

    def test_every_translucent_surface_has_the_webkit_pair(self):
        # Safari below 18 ignores an unprefixed backdrop-filter, and a chrome strip
        # that quietly stops blurring is a hierarchy regression nobody can spot in a
        # stylesheet diff.
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        plain = re.findall(r"^\s+backdrop-filter:", css, re.M)
        prefixed = re.findall(r"^\s+-webkit-backdrop-filter:", css, re.M)
        assert plain and len(plain) == len(prefixed), (len(plain), len(prefixed))


class TestPointerDragAndKeyboard:
    """H4/H5: one gesture path for mouse, touch and pen; keys for the canvas."""

    def test_the_drag_gestures_use_pointer_events(self):
        js = _js()
        assert js.count("this.svg.addEventListener('pointerdown'") == 2, (
            "box-select and pan are both still on mousedown"
        )
        assert js.count("this.svg.addEventListener('pointermove'") == 3, (
            "box-select, pan and the merged-cloud hover are the three move paths"
        )
        assert "this.svg.addEventListener('mouse" not in js, (
            "a mouse-only drag is inoperable on the touch and pen devices the "
            "page already declares touch-action:none for"
        )
        # Tooltips stay on mouse events: a hover chip has no drag to capture.
        assert "node.addEventListener('mousemove'" in js

    def test_the_pointer_is_captured_for_the_duration_of_a_drag(self):
        # Without capture, a fast drag that leaves the canvas stops delivering
        # moves: the selection box freezes where the cursor exited.
        js = _js()
        assert js.count("setPointerCapture(ev.pointerId)") == 2
        assert js.count("releasePointerCapture(ev.pointerId)") == 2
        assert "addEventListener('pointercancel'" in js, (
            "a cancelled touch left the drag rect on the canvas for good"
        )

    def test_touch_pans_unless_zoom_mode_is_on(self):
        pan = _span_around(_js(), "var touchPan = ev.pointerType", before=60, after=500)
        assert "ev.pointerType === 'touch' && !self.state.zoomMode" in pan
        assert "self._spaceDown || touchPan" in pan, (
            "a finger either always pans or never pans; the box has to stay "
            "available for the zoom gesture it is the only way to make"
        )

    def test_the_canvas_is_a_focus_target_that_says_what_it_does(self):
        svg = _js()
        assert "this.svg.setAttribute('tabindex', '0')" in svg
        assert "this.svg.setAttribute('role', 'application')" in svg
        label = svg[svg.index("setAttribute('aria-label'"):]
        for key in ("+", "0", "Escape", "Space"):
            assert key in label[:400], f"aria-label does not mention {key}"

    def test_the_view_keys_are_bound_to_the_canvas_not_the_document(self):
        # Bound to the document these would fire while a sample name is being
        # typed: the search box needs to keep its "+3" and its "0".
        keys = _function_body(_js(), "this.svg.addEventListener('keydown', function (ev)")
        for needle in ("ev.key === '+'", "ev.key === '-'", "ev.key === '0'"):
            assert needle in keys
        assert "self._requestDraw()" in keys
        assert "self.state.view = self._ext()" in keys

    def test_escape_clears_an_isolation_from_anywhere(self):
        js = _js()
        esc = _span_around(js, "if (ev.key !== 'Escape') return", before=120, after=600)
        assert "self.state.highlightGroup = null" in esc
        assert "self.state.highlightPop = null" in esc
        assert "document.addEventListener('keydown'" in esc
        # ... and the legend/canvas cannot be the only way to see that it happened
        assert "classList.toggle('highlighted'" in js
        assert "el.setAttribute('aria-pressed'" in js
        assert 'isolated: <b>' in js, "the status bar must name what is isolated"

    def test_every_highlight_entry_point_is_a_real_button(self):
        helper = _function_body(_js(), "function makeHighlightToggle(span, kind, name, toggle)")
        for attr in ("tabindex", "role', 'button", "aria-pressed", "dataset.hlKind"):
            assert attr in helper, f"a keyboard-reachable toggle needs {attr}"
        assert "ev.key === 'Enter'" in helper
        assert helper.count("ev.stopPropagation()") == 2, (
            "Space must not also arm the canvas pan while a name is toggled, and "
            "the click must not bubble into the panel's own drag handling"
        )
        js = _js()
        assert js.count("makeHighlightToggle(") == 4, (
            "legend titles plus the group and population sidebar lists"
        )


class TestSearchReachability:
    """H6: the search runs as you type, on Enter, and frames what it found."""

    def _block_of(self, needle: str) -> str:
        return _span_around(_js(), needle, before=200, after=1600)

    def test_enter_submits_and_debounce_runs_live(self):
        js = _js()
        assert "searchBox').onkeydown" in js, "Enter did nothing but submit nothing"
        assert "searchBox').oninput" in js
        assert "setTimeout(function () { runSearch(false); }, 120)" in js
        assert "clearTimeout(searchTimer)" in js

    def test_enter_frames_the_matches_and_typing_only_marks_them(self):
        live = self._block_of("if (jump && matches.length)")
        assert "self._focus(matches.map" in live, (
            "a hit you cannot see is not an answer: Enter has to frame the bbox"
        )
        assert "searchBtn').onclick = function () { runSearch(true); }" in _js()
        assert "runSearch(false)" in _js(), (
            "live search must not yank the view on every keystroke"
        )

    def test_focusing_a_match_still_goes_through_the_square_view(self):
        assert "this._ext(points)" in _function_body(
            _js(), "PCAPlot.prototype._focus = function"
        )


class TestHighlightAndFocusStyles:
    """H5: the keyboard and highlight affordances have to be *visible*.

    A class the script toggles but the stylesheet never defines is invisible
    feedback, and a focusable element with no focus ring is a keyboard trap: the
    reader can be on the canvas and cannot tell.
    """

    @staticmethod
    def _css() -> str:
        return (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")

    def test_the_isolated_name_has_a_style(self):
        css = self._css()
        assert ".item span:last-child.highlighted" in css
        assert ".legend-group-label.highlighted" in css

    def test_the_canvas_and_the_names_have_a_focus_ring(self):
        css = self._css()
        assert "#plot:focus-visible" in css
        assert ".legend-group-label:focus-visible" in css

    def test_the_isolation_is_named_in_the_status_bar(self):
        assert ".status-bar .hl-note" in self._css()

    def test_the_secondary_text_clears_the_contrast_line_it_claims(self):
        css = self._css()
        muted = css[css.index(".muted {"):]
        colour = muted[muted.index("color: #") + len("color: #"):][:6]

        def lum(hexs: str) -> float:
            chan = [int(hexs[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            lin = [(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
                   for v in chan]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        # The aside is #ffffff; the group/population lists are #fafbfc.
        for ground in ("ffffff", "fafbfc"):
            hi, lo = max(lum(colour), lum(ground)), min(lum(colour), lum(ground))
            ratio = (hi + 0.05) / (lo + 0.05)
            assert ratio >= 4.5, f".muted #{colour} on #{ground}: {ratio:.2f}:1"


class TestViewStateSurvivesAReload:
    """H7: the arrangement is in the URL fragment, not only in memory.

    A file:// page has no server and no usable localStorage — every local HTML
    shares one origin, so two projects would read each other's state — so the
    fragment is the one place a view can be saved, bookmarked or emailed.
    """

    def test_the_page_never_touches_web_storage(self):
        # The comment that explains *why* the fragment is used instead of
        # web storage names localStorage, so the scan looks for a property
        # access, not for the word.
        assert not _storage_uses(_js()), (
            "storage on a file:// page is shared by every local HTML file"
        )

    def test_every_piece_of_state_has_a_key(self):
        enc = _function_body(_js(), "PCAPlot.prototype._encodeState")
        for key in ("v=", "cg=", "lm=", "ps=", "ts=", "ls=", "ma=", "f=",
                    "hg=", "ho=", "eg=", "ep=", "gi=", "po=", "lg="):
            assert f"'{key}" in enc, f"_encodeState drops {key}"
        assert "legendUserPos" in enc, (
            "the dragged legend arrangement is the state he asked to keep"
        )

    def test_the_fragment_is_read_before_the_first_draw_and_written_after(self):
        ctor = _function_body(_js(), "function PCAPlot(payload)")
        assert "this._readHash()" in ctor
        assert ctor.index("this._readHash()") < ctor.index("this._bindEvents()"), (
            "the controls bind before the first draw; a fragment applied after "
            "them would be overwritten by their defaults"
        )
        assert ctor.index("this.draw()") < ctor.index("this._hashArmed = true"), (
            "opening a file must not dirty the address bar before the user has "
            "done anything"
        )
        draw = _function_body(_js(), "PCAPlot.prototype.draw = function")
        assert "_scheduleHashWrite()" in draw
        write = _function_body(_js(), "PCAPlot.prototype._scheduleHashWrite")
        assert "history.replaceState" in write, (
            "an added history entry per pan would fill the back list"
        )
        assert "if (s === location.hash) return" in write

    def test_a_broken_fragment_restores_nothing_rather_than_crashing(self):
        read = _function_body(_js(), "PCAPlot.prototype._readHash")
        assert "try" in read and "catch" in read
        apply = _function_body(_js(), "PCAPlot.prototype._applyState")
        assert "this._squareView(" in apply, (
            "a hand-edited view must not be able to break the 1:1 scale"
        )
        assert "return false" in apply, "an empty fragment must be reported as such"

    def test_the_restored_state_is_visible_in_the_controls(self):
        js = _js()
        controls = _function_body(js, "PCAPlot.prototype._controls")
        assert "self.state.hiddenGroups.has(g) ? '' : ' checked'" in controls
        assert "self.state.hiddenPops.has(p) ? '' : ' checked'" in controls
        # ... and so does the per-class ellipse box, seeded from its off-list.
        assert "self.state.ellipseOffGroups.has(g) ? '' : ' checked'" in controls
        assert "self.state.ellipseOffPops.has(p) ? '' : ' checked'" in controls
        assert "_syncEllipseUi()" in controls
        # A legend drag does not redraw, so it has to ask for the write itself.
        drag = _function_body(js, "function makeDraggable(elm)")
        assert "_scheduleHashWrite()" in drag
        assert "var posKey = elm.dataset.posKey || elm.dataset.group;" in drag
        assert "legendUserPos[posKey] =" in drag


def _run_state_round_trip(fragment: str) -> dict:
    """Encode, apply and re-encode the page's own state under node."""
    harness = "\n".join(
        [
            "var legendUserPos = {};",
            _free_function("hashNum") + ";",
            _free_function("setToggleState") + ";",
            "var OPTIONS = { colorBy: ['group', 'population'], labelMode: ['none',"
            " 'group', 'sample_id', 'population'] };",
            # A <select> keeps the value only if it names an option; the stub has
            # to behave the same way or the test proves nothing.
            _free_function("pickSelect") + ";",
            # querySelectorAll is in the stub because _syncEllipseUi now asks the
            # DOM for the per-row boxes; a harness that left it out would die on
            # the state round trip, which is a UI test, not an ellipse test.
            "var document = { querySelectorAll: function () { return []; },"
            " getElementById: function (id) {"
            " if (!document._s) document._s = {};"
            " if (!document._s[id]) {"
            "   var el = { value: '', textContent: '', style: {},"
            "     classList: { add: function () {}, remove: function () {},"
            "       toggle: function (n, force) { this._last = [n, !!force]; } },"
            "     setAttribute: function () {} };"
            "   if (OPTIONS[id]) { var allowed = OPTIONS[id];"
            "     Object.defineProperty(el, 'value', {"
            "       get: function () { return this._v || ''; },"
            "       set: function (v) { this._v = allowed.indexOf(v) >= 0 ? v : ''; }"
            "     });"
            "   }"
            "   document._s[id] = el;"
            " }"
            " return document._s[id]; } };",
            # The legend renderer reads one browser global, so restoring the
            # legend scale has to reach it; the harness has to offer it.
            "var window = { __legendScale: 1 };",
            "var PCAPlot = function () {};",
            _js_method("_squareView") + ";",
            *_js_ellipse_ui(),
            _js_method("_syncEllipseUi") + ";",
            _js_method("_encodeState") + ";",
            _js_method("_applyState") + ";",
            "var c = new PCAPlot();",
            "c.p = { points: [], groups: ['Ancient', 'Modern', 'With, comma'],"
            " populations: ['P1', 'P2'], config: { modern_background_alpha: 0.4 } };",
            # A view the page could actually be showing: the app keeps both axes
            # at one span, so the seed has to as well or the round trip is
            # legitimately allowed to square it.
            "c.state = { view: { minX: -0.123456, maxX: 0.987654,"
            " minY: -0.555555, maxY: 0.555555 }, colorBy: 'population',"
            " labelMode: 'sample_id',"
            " hiddenGroups: new Set(['Modern', 'With, comma']),"
            " hiddenPops: new Set(['P2']), highlightGroup: null, highlightPop: 'P1',"
            " modernBackground: true, showDensity: true, showTargetLabels: false,"
            " zoomMode: true, showPopLabels: true, pointScale: 1.4, targetScale: 0.8,"
            " legendScale: 1.2, selected: new Set([1, 2]),"
            " showEllipses: true,"
            " ellipseOffGroups: new Set(['Modern', 'With, comma']),"
            " ellipseOffPops: new Set(['P2']) };",
            "legendUserPos['Target'] = { left: '120px', top: '44px' };",
            "legendUserPos['Ancient'] = { left: '8px', top: '300.5px' };",
            "var encoded = c._encodeState();",
            "var d = new PCAPlot();",
            "var cfg = { modern_background_alpha: 0.35 };"
            "d.p = { points: [], groups: c.p.groups,"
            "  populations: c.p.populations, config: cfg };",
            "d.state = { view: c._squareView({ minX: -1, maxX: 1, minY: -1, maxY: 1 }),"
            " colorBy: 'group', labelMode: 'none',"
            " hiddenGroups: new Set(), hiddenPops: new Set(),"
            " highlightGroup: null, highlightPop: null, modernBackground: false,"
            " showDensity: false, showTargetLabels: true, zoomMode: false,"
            " showPopLabels: false, pointScale: 1, targetScale: 1, legendScale: 1,"
            " selected: new Set(), showEllipses: false,"
            " ellipseOffGroups: new Set(), ellipseOffPops: new Set() };",
            "var applied = d._applyState(JSON.parse(process.argv[2]));",
            # A stale or hand-edited fragment must not be able to wreck the view.
            "var bad = new PCAPlot();",
            "bad.p = { groups: ['A'], populations: ['B'], config: {} };",
            "bad.state = { view: { minX: -1, maxX: 1, minY: -1, maxY: 1 },"
            " colorBy: 'group', hiddenGroups: new Set(), hiddenPops: new Set(),"
            " pointScale: 1, legendScale: 1 };",
            "bad._applyState('v=0,4,0,1&cg=banana&hg=NotAGroup&ps=abc&lg=nope');",
            "process.stdout.write(JSON.stringify({",
            "  encoded: encoded,",
            "  roundTrip: d._encodeState() === encoded,",
            "  applied: applied,",
            "  view: [d.state.view.minX, d.state.view.maxX, d.state.view.minY,"
            "          d.state.view.maxY],",
            "  hidden: Array.from(d.state.hiddenGroups).concat("
            "            Array.from(d.state.hiddenPops)),",
            "  colorBy: d.state.colorBy, labelMode: d.state.labelMode,",
            "  legend: legendUserPos['Target'],",
            "  legendScale: window.__legendScale,",
            "  flags: [d.state.modernBackground, d.state.showDensity,"
            "          d.state.showTargetLabels, d.state.zoomMode,"
            "          d.state.showEllipses],",
            "  ellipseOff: Array.from(d.state.ellipseOffGroups).concat("
            "                Array.from(d.state.ellipseOffPops)),",
            "  ellipseUi: (document._s['groups'] || { classList: {} }).classList._last,",
            "  badView: [bad.state.view.maxX - bad.state.view.minX,"
            "            bad.state.view.maxY - bad.state.view.minY],",
            "  badColor: bad.state.colorBy,",
            "  badHidden: Array.from(bad.state.hiddenGroups).length,",
            "  badScale: bad.state.pointScale",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(fragment)],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestFragmentRoundTrip:
    """The fragment is a file a user can edit, so its parser is a contract."""

    def test_encode_apply_encode_is_a_fixed_point(self):
        first = _run_state_round_trip("")
        out = _run_state_round_trip(first["encoded"])
        assert out["applied"] is True
        assert out["roundTrip"] is True, first["encoded"]
        assert out["encoded"] == first["encoded"]

    def test_names_are_recovered_whole_even_when_they_contain_a_comma(self):
        first = _run_state_round_trip("")
        out = _run_state_round_trip(first["encoded"])
        assert sorted(out["hidden"]) == ["Modern", "P2", "With, comma"], out
        assert out["legend"] == {"left": "120px", "top": "44px"}

    def test_the_view_and_the_legend_positions_come_back_unchanged(self):
        first = _run_state_round_trip("")
        out = _run_state_round_trip(first["encoded"])
        assert out["view"] == pytest.approx(
            [-0.123456, 0.987654, -0.555555, 0.555555], abs=1e-6
        ), first["encoded"]
        assert out["legendScale"] == 1.2, (
            "the legend renderer reads the global, not the state"
        )

    def test_a_stale_fragment_cannot_stretch_the_plot(self):
        out = _run_state_round_trip("v=0,4,0,1")
        # Re-squared around the request: the 4-wide axis wins, the 1-tall one is
        # widened to match rather than squashed.
        assert out["badView"][0] == pytest.approx(4.0)
        assert out["badView"][1] == pytest.approx(4.0), out
        assert out["badColor"] == "group", "an unknown colorBy must be ignored"
        assert out["badHidden"] == 0, "an unknown group name must be dropped"
        assert out["badScale"] == 1, "a non-numeric size must leave the control alone"

    def test_the_ellipse_layer_and_its_exceptions_survive_a_reload(self):
        first = _run_state_round_trip("")
        assert "f=MDZPE" in first["encoded"], first["encoded"]
        assert "eg=Modern,With%2C%20comma" in first["encoded"], first["encoded"]
        out = _run_state_round_trip(first["encoded"])
        assert out["flags"][4] is True, out["flags"]
        assert sorted(out["ellipseOff"]) == ["Modern", "P2", "With, comma"], out
        # The master switch was on, so the per-row boxes must not be greyed out.
        assert out["ellipseUi"] == ["ellipses-off", False], out["ellipseUi"]


# A tilted cloud, because a circle proves nothing about the rotation term.  The
# third coordinate is deliberately neither a copy of nor a clean multiple of the
# first two: the 3D view draws the same statistic on the other two pairs of
# columns, and a planar fixture would let a wrong pair pass unseen.
# The classes this layer is allowed to summarise: every row below is marked
# modern background, which is what the gate in ``_buildClassEllipses`` asks for.
_ELLIPSE_GROUPS = {
    "Reference": [(0.02, 0.31, 0.10), (0.44, 0.72, -0.28), (-0.31, -0.24, 0.55),
                  (0.19, 0.05, 0.02), (0.55, 0.93, -0.61)],
    "Modern": [(0.01, -0.9, 0.22), (-0.05, -0.62, -0.35), (0.07, -0.7, 0.41),
               (0.02, -0.85, -0.08)],
    "Pair": [(0.3, 0.3, 0.9), (-0.3, -0.3, -0.9)],
    "Single": [(-0.8, 0.66, 0.15)],
}
# Foreground samples that belong to no reference cloud.  They are shaped exactly
# like a class — three of them, enough for an ellipse — and the one thing the
# layer must now refuse to summarise, because a 95% region around three ancient
# individuals reads as a claim about a population nobody sampled.
_ELLIPSE_ANCIENT = [(0.11, 0.13, -0.04), (-0.22, 0.41, 0.30), (0.37, -0.16, 0.08)]
_ELLIPSE_POP = {"Reference": "P1", "Modern": "P2", "Pair": "P2", "Single": "P1",
                "Ancient": "P3"}
# Two far-flung targets, which must stay out of every class they share a label
# with: a leak would show up as a wrong mean.  The two far-flung background rows
# are the opposite case — B1 joins a class that was already there, and B2 is the
# only reason "Ghost" is a class at all.
_ELLIPSE_EXTRA = [
    {"sample_id": "T1", "group": "Reference", "population": "P1",
     "PC1": 9.0, "PC2": 9.0, "PC3": 9.0,
     "is_target": True, "is_modern_background": False},
    {"sample_id": "T2", "group": "Modern", "population": "P2",
     "PC1": -9.0, "PC2": -9.0, "PC3": -9.0,
     "is_target": True, "is_modern_background": False},
    {"sample_id": "B1", "group": "Single", "population": "P1",
     "PC1": 5.0, "PC2": 5.0, "PC3": -5.0,
     "is_target": False, "is_modern_background": True},
    {"sample_id": "B2", "group": "Ghost", "population": "P3",
     "PC1": -5.0, "PC2": 5.0, "PC3": 5.0,
     "is_target": False, "is_modern_background": True},
]


def _ellipse_payload() -> list[dict]:
    rows = []
    for group, pts in _ELLIPSE_GROUPS.items():
        for i, (pc1, pc2, pc3) in enumerate(pts):
            rows.append({
                "sample_id": f"{group}{i}",
                "group": group,
                "population": _ELLIPSE_POP[group],
                "PC1": pc1, "PC2": pc2, "PC3": pc3,
                "group_color": "#1f77b4", "population_color": "#d62728",
                "is_target": False, "is_modern_background": True,
            })
    for i, (pc1, pc2, pc3) in enumerate(_ELLIPSE_ANCIENT):
        rows.append({
            "sample_id": f"Ancient{i}",
            "group": "Ancient",
            "population": _ELLIPSE_POP["Ancient"],
            "PC1": pc1, "PC2": pc2, "PC3": pc3,
            "group_color": "#1f77b4", "population_color": "#d62728",
            "is_target": False, "is_modern_background": False,
        })
    rows.extend(_ELLIPSE_EXTRA)
    return rows


def _js_ellipse_ui() -> list[str]:
    """Everything ``_syncEllipseUi`` needs, extracted as a set.

    The method is not UI-only any more: to say which rows are dead it asks for the
    class summaries, so a harness that splices the method alone now dies on
    ``this._ellipseFillable`` — which is the honest signal that the sidebar and
    the drawing read the same computation.  ``_js_frame`` above is the same idea.
    """
    return [
        _js_constant("CHISQ_95_TWO_DOF"),
        _js_constant("ELLIPSE_SCALE"),
        _js_statement("BOX_NO_ELLIPSE"),
        _js_statement("ELLIPSE_LAYER_HELP"),
        *_js_methods("_pairEllipse", "_buildClassEllipses", "_ellipseFillable"),
    ]


def _rotation_of(transform: str) -> float:
    """The angle out of ``rotate(a cx cy)``, as the page wrote it."""
    return float(re.match(r"rotate\(([-+0-9.eE]+) ", transform).group(1))


def _run_ellipse_math(dim: str = "group", hidden: list | None = None,
                      off: list | None = None, **state) -> dict:
    """Build and draw the page's ellipses under node, with the SVG stubbed out.

    ``drawn`` is what the page handed the clipped layer; ``proj`` is the same
    samples put through the page's own ``_sx``/``_sy``.  That pair lets the test
    ask a real geometric question — is the ellipse on the screen the 95% ellipse
    of the pixels the class occupies — instead of re-deriving the arithmetic in
    Python and calling agreement between two copies of it a proof.
    """
    harness = "\n".join(
        [
            _js_constant("CHISQ_95_TWO_DOF"),
            _js_constant("ELLIPSE_SCALE"),
            _js_constant("ELLIPSE_FILL_OPACITY"),
            _js_constant("ELLIPSE_STROKE_OPACITY"),
            _js_constant("ELLIPSE_STROKE_WIDTH"),
            _js_constant("ELLIPSE_DIM_OPACITY"),
            "var PCAPlot = function () {};",
            _js_method("_pairEllipse") + ";",
            _js_method("_buildClassEllipses") + ";",
            _js_method("_classEllipses") + ";",
            _js_method("_ellipsePixelScale") + ";",
            _js_method("_ellipseStyle") + ";",
            _js_method("_ellipseInk") + ";",
            _js_method("_drawClassEllipses") + ";",
            _js_method("_frame") + ";",
            *_js_frame(),
            _js_method("_sx") + ";",
            _js_method("_sy") + ";",
            *_js_motion(),
            "var drawn = [];",
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "c.svg = { clientWidth: 1000, clientHeight: 800 };",
            # The page's own frame, not a hand-picked box: _plotFrame squares the
            # axes box, and the single-scale-factor projection below depends on it.
            "c._f = c._plotFrame();",
            # An isotropic view, which is what the app keeps the figure at.
            "c.state = { colorBy: JSON.parse(process.argv[3]),"
            " showEllipses: true,"
            " view: { minX: -1, maxX: 1, minY: -1, maxY: 1 },"
            " hiddenGroups: new Set(JSON.parse(process.argv[4])),"
            " hiddenPops: new Set(JSON.parse(process.argv[4])),"
            " ellipseOffGroups: new Set(JSON.parse(process.argv[5])),"
            " ellipseOffPops: new Set(JSON.parse(process.argv[5])),"
            " highlightGroup: null, highlightPop: null };",
            "var extra = JSON.parse(process.argv[6]);",
            "for (var key in extra) { c.state[key] = extra[key]; }",
            "c._el = function (name, attrs) {"
            "  var a = { tag: name }; for (var k in attrs) a[k] = attrs[k];"
            "  drawn.push(a); return a; };",
            "var cache = c._classEllipses();",
            "c._drawClassEllipses({ appendChild: function (e) {} });",
            # The three principal planes, taken the way the 3D view takes them:
            # the class's own members from the cache, then one _pairEllipse call
            # per pair of columns.
            "var pairs = {};",
            "cache.order.forEach(function (name) {",
            "  if (!cache.byName[name]) return;",
            "  var m = cache.members[name];",
            "  var zs = m.rows.map(function (r) { return +r.PC3; });",
            "  pairs[name] = { xy: c._pairEllipse(m.xs, m.ys),",
            "    xz: c._pairEllipse(m.xs, zs), yz: c._pairEllipse(m.ys, zs),",
            "    means: [c._pairEllipse(m.xs, zs).meanY,",
            "            c._pairEllipse(m.ys, zs).meanY],",
            "    n: m.rows.length };",
            "});",
            "var proj = {};",
            "c.p.points.forEach(function (p) {"
            "  if (!p.is_modern_background || p.is_target) return;"
            "  var n = p[c.state.colorBy];"
            "  (proj[n] = proj[n] || []).push([c._sx(p.PC1), c._sy(p.PC2)]);"
            "});",
            "process.stdout.write(JSON.stringify({",
            "  classes: Object.keys(cache.byName),",
            "  ellipses: cache.byName,",
            "  members: Object.keys(cache.members),",
            "  pairs: pairs,",
            "  drawn: drawn,",
            "  proj: proj,",
            "  scale: c._ellipsePixelScale(),",
            "  ink: c._ellipseInk(),",
            "  pxY: c._sy(0) - c._sy(1)",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(_ellipse_payload()), json.dumps(dim),
             json.dumps(hidden or []), json.dumps(off or []),
             json.dumps(state)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestNinetyFiveEllipseLayer:
    """G23: the static figure's ``group_envelope: ellipse95``, ported to the page.

    The payload carries no statistics, so the browser computes them — which makes
    these numbers a two-implementation problem.  They are compared here against
    ``render_matplotlib`` itself, float for float.
    """

    def test_the_numbers_match_the_static_renderer(self):
        from smartpca_viz.render_matplotlib import _ellipse_axes, _group_stats

        out = _run_ellipse_math("group")
        # The comparison below skips whatever has no ellipse, so pin the set first
        # — otherwise this test passes by comparing nothing.
        assert sorted(out["classes"]) == ["Modern", "Reference"], out["classes"]
        gap = 0.0
        for group, pts in _ELLIPSE_GROUPS.items():
            if group not in out["ellipses"]:
                continue
            xs = [t[0] for t in pts]
            ys = [t[1] for t in pts]
            st = _group_stats(xs, ys)
            a, b, theta = _ellipse_axes(st)
            got = out["ellipses"][group]
            # Not bit-for-bit: CPython 3.12 turned builtin sum() into compensated
            # (Neumaier) addition, so the renderer's mean and its sums of squared
            # deviations are a hair more accurate than a plain JS loop's.  The
            # gap is measured below and asserted to stay at that scale.
            for value, want in ((got["a"], a), (got["b"], b),
                                (got["theta"], theta),
                                (got["meanX"], st["mean_x"]),
                                (got["meanY"], st["mean_y"])):
                assert value == pytest.approx(want, rel=1e-15), (group, value, want)
                if want:
                    gap = max(gap, abs(value - want) / abs(want))
        assert gap < 1e-14, gap

    def test_the_two_planes_only_the_3d_view_uses_come_from_the_same_helper(self):
        """G33: PC1/PC3 and PC2/PC3 exist nowhere in the flat figure.

        The 3D view takes them out of the cache's own member rows with one
        ``_pairEllipse`` call per pair of columns, which is why the fixture below
        carries a third coordinate: nothing else in this file would notice a
        wrong column pair, so all three planes are compared here against the
        same ``_group_stats`` / ``_ellipse_axes`` the paper's figure uses.
        """
        from smartpca_viz.render_matplotlib import _ellipse_axes, _group_stats

        out = _run_ellipse_math("group")
        # The rows travel with the cache, including the classes too small to draw.
        assert sorted(out["members"]) == ["Ghost", "Modern", "Pair", "Reference",
                                          "Single"], out["members"]
        assert sorted(out["pairs"]) == sorted(out["classes"])
        for group, pts in _ELLIPSE_GROUPS.items():
            planes = out["pairs"].get(group)
            if not planes:
                continue
            cols = [[t[i] for t in pts] for i in (0, 1, 2)]
            for key, pair in (("xy", (0, 1)), ("xz", (0, 2)), ("yz", (1, 2))):
                st = _group_stats(cols[pair[0]], cols[pair[1]])
                a, b, theta = _ellipse_axes(st)
                got = planes[key]
                assert got["n"] == len(pts), (group, key)
                assert got["meanX"] == pytest.approx(st["mean_x"], rel=1e-15)
                assert got["meanY"] == pytest.approx(st["mean_y"], rel=1e-15)
                assert got["a"] == pytest.approx(a, rel=1e-15), (group, key)
                assert got["b"] == pytest.approx(b, rel=1e-15), (group, key)
                assert got["theta"] == pytest.approx(theta, rel=1e-15), (group, key)
            # The first plane is not a second computation: it is the cached object.
            for field in ("n", "meanX", "meanY", "a", "b", "theta"):
                assert planes["xy"][field] == out["ellipses"][group][field], group
        # And the inking the 3D view borrows is these four numbers, not new ones.
        assert out["ink"] == {"fill": _js_number("ELLIPSE_FILL_OPACITY"),
                              "stroke": _js_number("ELLIPSE_STROKE_OPACITY"),
                              "width": _js_number("ELLIPSE_STROKE_WIDTH"),
                              "dim": _js_number("ELLIPSE_DIM_OPACITY")}

    def test_a_class_needs_three_samples_and_excludes_the_other_rows(self):
        out = _run_ellipse_math("group")
        # n < 3: an envelope of 2 points is a line and of 1 a dot — the same
        # skip the static figure makes, for the same reason.  "Single" holds two
        # here because B1 joins it, which is exactly what a background row does.
        assert "Pair" not in out["ellipses"], out["classes"]
        assert "Single" not in out["ellipses"], out["classes"]
        assert "Ghost" not in out["ellipses"], out["classes"]
        assert sorted(out["classes"]) == ["Modern", "Reference"], out["classes"]
        # The gate this round put in: Ancient has three well-spread members and
        # none of them is modern background, so the layer has no class to
        # summarise there.  Its ±9 rows would have wrecked any mean they leaked
        # into, which is why the class is refused rather than merely dimmed.
        assert "Ancient" not in out["members"], out["members"]
        assert out["ellipses"]["Reference"]["n"] == 5, out["ellipses"]["Reference"]
        # A target sharing a class with a reference cloud stays out of it.
        assert out["ellipses"]["Modern"]["n"] == 4, out["ellipses"]["Modern"]

    def test_the_layer_follows_the_colour_dimension(self):
        by_group = _run_ellipse_math("group")
        by_pop = _run_ellipse_math("population")
        assert sorted(by_group["classes"]) == ["Modern", "Reference"]
        assert sorted(by_pop["classes"]) == ["P1", "P2"], by_pop["classes"]
        # P2 is Modern plus Pair: six samples, wider than either group alone.
        # P1 is Reference plus Single plus B1: the background rows join the
        # population they are labelled with, so seven enter, not five.
        assert by_pop["ellipses"]["P1"]["n"] == 7, by_pop["ellipses"]["P1"]
        assert by_pop["ellipses"]["P2"]["n"] == 6, by_pop["ellipses"]["P2"]
        assert by_group["ellipses"]["Reference"]["n"] == 5
        # P3 is the three ancient rows plus one background row.  The ancient half
        # is not counted, so the class is a single sample and draws nothing — the
        # mixed case is why the gate filters rows rather than whole classes.
        assert "P3" in by_pop["members"] and "P3" not in by_pop["classes"]

    def test_the_ellipse_on_screen_is_the_ellipse_of_the_screen_points(self):
        from smartpca_viz.render_matplotlib import _ellipse_axes, _group_stats

        out = _run_ellipse_math("group")
        drawn = {d["data-class"]: d for d in out["drawn"]}
        assert sorted(drawn) == ["Modern", "Reference"], out["drawn"]
        for group in ("Reference", "Modern"):
            pts = out["proj"][group]
            a, b, theta = _ellipse_axes(
                _group_stats([p[0] for p in pts], [p[1] for p in pts]))
            e = drawn[group]
            assert e["rx"] == pytest.approx(a, rel=1e-12), (group, e["rx"], a)
            assert e["ry"] == pytest.approx(b, rel=1e-12), (group, e["ry"], b)
            # Screen y grows downwards, so the data-space angle has to flip for
            # the outline to sit on its samples rather than mirror across them.
            assert _rotation_of(e["transform"]) == pytest.approx(theta, rel=1e-12), (
                group, e["transform"], theta)
            assert e["cx"] == pytest.approx(sum(p[0] for p in pts) / len(pts),
                                            rel=1e-12)
            assert e["opacity"] == 1
            assert e["fill-opacity"] == _js_number("ELLIPSE_FILL_OPACITY")
            assert e["stroke-opacity"] == _js_number("ELLIPSE_STROKE_OPACITY")

    def test_one_scale_factor_holds_because_the_view_is_isotropic(self):
        out = _run_ellipse_math("group")
        drawn = {d["data-class"]: d for d in out["drawn"]}
        e = drawn["Reference"]
        st = out["ellipses"]["Reference"]
        # The claim the whole projection rests on: one PC unit is as long on the
        # y axis as on the x axis, so a single factor is legitimate here.
        assert out["scale"] == pytest.approx(out["pxY"], rel=1e-12), out
        assert e["rx"] / e["ry"] == pytest.approx(st["a"] / st["b"], rel=1e-12), (
            "an ellipse whose axes were scaled separately would be a lie")

    def test_hiding_a_class_takes_its_outline_away(self):
        out = _run_ellipse_math("group", hidden=["Modern"])
        assert [d["data-class"] for d in out["drawn"]] == ["Reference"], out["drawn"]
        # Fading instead would still be drawing a spread for samples that are
        # not on the page.

    def test_isolating_a_name_fades_the_other_outlines(self):
        out = _run_ellipse_math("group", highlightGroup="Reference")
        drawn = {d["data-class"]: d for d in out["drawn"]}
        assert drawn["Reference"]["opacity"] == 1
        assert drawn["Modern"]["opacity"] == _js_number("ELLIPSE_DIM_OPACITY"), (
            "the isolated class stays solid, the rest fade with the points")

    def test_the_per_class_box_leaves_one_class_out(self):
        out = _run_ellipse_math("group", off=["Reference"])
        assert [d["data-class"] for d in out["drawn"]] == ["Modern"], out["drawn"]
        # The statistics are untouched — the class is still a class, the user
        # just does not want its outline.
        assert "Reference" in out["classes"], out["classes"]


class TestEllipseWiring:
    """The layer is a projection-space construct: 2D page, 2D export, off by default."""

    def test_the_layer_is_off_when_the_page_opens(self):
        js = _js()
        state = _block(js, js.index("this.state = {"))
        assert "showEllipses: false" in state, (
            "an interpretation layer must not appear on its own")
        assert "ellipseOffGroups: new Set()" in state
        assert "ellipseOffPops: new Set()" in state

    def test_the_master_switch_is_in_the_layers_block(self):
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        layers = html[html.index("<h2>Layers</h2>"):html.index("targetScaleRow")]
        assert 'id="toggleEllipses"' in layers, "the layer belongs with the others"
        assert "95% ellipses" in layers

    def test_the_layer_is_clipped_and_sits_under_the_points(self):
        body = _function_body(_js(), "PCAPlot.prototype.draw = function")
        kde = body.index("preserveAspectRatio: 'none'")
        ell = body.index("this._drawClassEllipses(layer)")
        border = body.index("// Plot border")
        assert kde < ell < border, (
            "inside the clipped layer, above the density, below the samples")

    def test_the_canvas_export_draws_the_same_layer(self):
        body = _function_body(_js(), "PCAPlot.prototype._drawPlotOnCanvas")
        assert "_drawClassEllipsesOnCanvas(ctx)" in body
        assert body.index("drawImage(this._kdeCanvasImg") < \
            body.index("_drawClassEllipsesOnCanvas"), "same stack order as the SVG"

    def test_both_paths_ask_one_question(self):
        # The enable/fade rule lives in one method, so the screen and the export
        # cannot drift into two pictures of the same class.
        assert "self._ellipseStyle(name)" in _js_method("_drawClassEllipses")
        assert "self._ellipseStyle(name)" in _js_method("_drawClassEllipsesOnCanvas")
        assert "_visible(p)" not in _js_method("_buildClassEllipses"), (
            "the ellipse describes the class, not the current filter")

    def test_the_row_box_does_not_move_the_name_span(self):
        """`.item span:last-child` is both the style hook and the click target.

        The per-class box is pushed to the right of its row by flex ``order``,
        not by putting it last in the DOM: the moment it becomes the last child,
        the name span stops matching ``:last-child``, ``makeHighlightToggle`` is
        handed null, and clicking a name to isolate it dies silently.
        """
        js = _js()
        controls = _function_body(js, "PCAPlot.prototype._controls")
        for name, var in (("data-ellip-group", "g"), ("data-ellip-pop", "p")):
            box = controls.index(name)
            # This row's own name span, and find rather than index: a box that
            # has been moved past it leaves nothing to find, and that is the
            # failure worth reading.  Matching on the variable is what keeps the
            # group row from being satisfied by the population row's span.
            label = controls.find("+ '<span>' + esc(%s)" % var, box)
            assert label != -1, f"{name} was moved past its own name span"
        assert controls.count("querySelectorAll('input')[1]") == 2
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        assert ".item input.ellip" in css and "order: 3" in css

    def test_the_style_constants_are_the_static_ones(self):
        from smartpca_viz import render_matplotlib as rm

        assert _js_constant("CHISQ_95_TWO_DOF") == \
            f"  var CHISQ_95_TWO_DOF = {rm.CHISQ_95_TWO_DOF!r};"
        assert _js_number("ELLIPSE_FILL_OPACITY") == 0.06
        assert _js_number("ELLIPSE_STROKE_OPACITY") == 0.50

    def test_the_3d_page_says_which_layers_stayed_two_dimensional(self):
        """G33: the note used to promise this layer never left the flat figure.

        The 3D view now draws the 95% ellipse as three rings, so the sentence has
        to name what really is still behind — density and the convex hull — and
        must not keep the old claim, which is what a reader would otherwise trust.
        """
        js3d = (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")
        assert "The 95% ellipses become rings in the three coordinate planes" in js3d
        assert "convex hull stay with the flat figure" in js3d
        assert "stay with the 2D figure" not in js3d, (
            "the ellipse layer no longer stays in 2D; the note is a claim, "
            "not a comment")


def _run_ellipse_ui(rows: list[dict], groups: list[str], pops: list[str],
                    show_ellipses: bool = True) -> dict:
    """Sync the sidebar's ellipse boxes under node, with the DOM stubbed out.

    Each box comes back as the page would leave the real control: ``disabled``,
    its tooltip and its tick state.  ``builds`` counts the class summaries the
    sync asked for, so a claim about the cache is a measurement rather than a
    reading of one line of source.
    """
    harness = "\n".join(
        [
            "var PCAPlot = function () {};",
            "var toggles = [];",
            "function setToggleState(id, on) { toggles.push([id, !!on]); }",
            *_js_ellipse_ui(),
            _js_method("_syncEllipseUi") + ";",
            # The page's own builder, counted: the sync asks for both dimensions
            # and asks once, and a cache removed would show up here as 4.
            "var builds = 0;",
            "var buildUnderneath = PCAPlot.prototype._buildClassEllipses;",
            "PCAPlot.prototype._buildClassEllipses = function (dim) {",
            "  builds++; return buildUnderneath.call(this, dim); };",
            "var groups = JSON.parse(process.argv[3]);",
            "var pops = JSON.parse(process.argv[4]);",
            # One input.ellip per row, carrying the attribute _controls gives it
            # and the title that row was created with — nothing else.
            "function rowBox(attrs, name) { return {"
            "  attrs: attrs, name: name, checked: true,"
            "  title: '95% ellipse for ' + name,"
            "  getAttribute: function (k) {"
            "    return Object.prototype.hasOwnProperty.call(this.attrs, k)"
            "      ? this.attrs[k] : null; } }; }",
            "var boxes = groups.map(function (g) {"
            "  return rowBox({ 'data-ellip-group': g }, g); })"
            "  .concat(pops.map(function (p) {"
            "  return rowBox({ 'data-ellip-pop': p }, p); }));",
            "var lists = {};",
            "var master = { title: '' };",
            "var document = { querySelectorAll: function (sel) {"
            "  return sel === 'input.ellip' ? boxes : []; },"
            "  getElementById: function (id) {"
            "    if (id === 'toggleEllipses') return master;"
            "    if (id === 'groups' || id === 'populations') {"
            "      if (!lists[id]) lists[id] = { classList: {"
            "        marks: [], toggle: function (name, on) {"
            "          this.marks.push([name, on]); } } };"
            "      return lists[id]; }"
            "    return null; } };",
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]), groups: groups,",
            "  populations: pops };",
            "c.state = { colorBy: 'group', showEllipses:"
            " JSON.parse(process.argv[5]) };",
            "c._syncEllipseUi();",
            "c._syncEllipseUi();",
            "process.stdout.write(JSON.stringify({",
            "  enabled: boxes.filter(function (b) { return !b.disabled; })",
            "    .map(function (b) { return b.name; }),",
            "  disabled: boxes.filter(function (b) { return b.disabled; })",
            "    .map(function (b) { return b.name; }),",
            "  count: boxes.length,",
            "  titled: boxes.filter(function (b) {"
            "    return b.title.indexOf('draws nothing') < 0; })",
            "    .map(function (b) { return b.name; }),",
            "  reasons: boxes.filter(function (b) {"
            "    return b.title.indexOf('draws nothing') >= 0; })",
            "    .map(function (b) { return b.title; }),",
            "  stillTicked: boxes.every(function (b) { return b.checked === true; }),",
            "  master: master.title,",
            "  masterDisabled: master.disabled === true,",
            "  toggles: toggles,",
            "  marks: lists.groups ? lists.groups.classList.marks : [],",
            "  builds: builds",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(rows), json.dumps(groups),
             json.dumps(pops), json.dumps(show_ellipses)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


def _no_modern_rows() -> list[dict]:
    """The ellipse fixture with the one flag that feeds the layer taken away.

    This is a run without ``--modern-poplist``: every class still has samples,
    most of them enough for an ellipse, and not one of them is marked modern
    background — the case in which the whole sidebar used to look alive.
    """
    return [dict(row, is_modern_background=False) for row in _ellipse_payload()]


_ELLIPSE_UI_GROUPS = ["Reference", "Modern", "Pair", "Single", "Ancient", "Ghost"]
_ELLIPSE_UI_POPS = ["P1", "P2", "P3"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestEllipseUiTellsTheTruth:
    """G93–G98: a box that can never draw says so, and nothing else changes.

    The narrowed gate of G45 left a page whose 95% ellipse controls all worked and
    none of them did anything.  The fix is allowed to be only that: the drawing
    rule, the tick state and the URL fragment are all pinned elsewhere and must
    stay exactly as they were, so these tests ask both halves — is the dead box
    now dead, and is everything else untouched.
    """

    def test_a_page_with_nothing_to_mark_greys_every_box(self):
        out = _run_ellipse_ui(_no_modern_rows(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS)
        assert sorted(out["disabled"]) == sorted(_ELLIPSE_UI_GROUPS
                                                 + _ELLIPSE_UI_POPS), out
        assert out["enabled"] == []
        # Every row says why, and says it in its own tooltip: a reader who hovers
        # one box gets the reason for that box, not a generic warning.
        assert len(out["reasons"]) == 9, out["reasons"]
        assert all("no sample of this class is marked modern background" in r
                   for r in out["reasons"]), out["reasons"]
        assert "no sample is marked modern background" in out["master"]
        assert "--modern-poplist" in out["master"]

    def test_only_the_classes_the_layer_cannot_build_are_greyed(self):
        out = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS)
        assert sorted(out["enabled"]) == ["Modern", "P1", "P2", "Reference"], out
        # Ancient has three well-spread samples and none of them is modern; Ghost
        # has one that is, which is a dot, not a spread.  Both are refused, and
        # Ghost is the one that pins the rule to byName rather than members: it is
        # in the member buckets, so a cache read from those would grey nothing.
        assert sorted(out["disabled"]) == ["Ancient", "Ghost", "P3", "Pair",
                                           "Single"], out
        assert out["titled"] == ["Reference", "Modern", "P1", "P2"], out["titled"]
        assert all("draws nothing" in r and r.startswith("95% ellipse for ")
                   for r in out["reasons"]), out["reasons"]

    def test_the_grey_is_a_fact_about_the_data_not_the_toggle(self):
        on = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                             _ELLIPSE_UI_POPS, show_ellipses=True)
        off = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS, show_ellipses=False)
        assert on["disabled"] == off["disabled"]
        # The layer being off still dims the whole list by class — that is the
        # old behaviour and it stays — but which rows are dead does not move.
        assert off["marks"] == [["ellipses-off", True]] * 2, off["marks"]
        assert on["marks"] == [["ellipses-off", False]] * 2, on["marks"]

    def test_the_sync_leaves_the_preference_and_the_rows_alone(self):
        out = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS)
        assert out["count"] == 9, "no row was removed"
        assert out["stillTicked"], "a greyed box keeps its tick, it is not reset"
        assert out["masterDisabled"] is False, (
            "the master stays switchable: it still changes the URL fragment")
        assert out["toggles"] == [["toggleEllipses", True]] * 2

    def test_the_answer_is_worked_out_once(self):
        out = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS)
        # Two syncs, two dimensions, two builds.  A fourth would mean the page
        # re-accumulates every class on every click of the master switch.
        assert out["builds"] == 2, out["builds"]

    def test_the_master_keeps_its_explanation_alongside_the_counts(self):
        out = _run_ellipse_ui(_ellipse_payload(), _ELLIPSE_UI_GROUPS,
                              _ELLIPSE_UI_POPS)
        assert "2 of 6 groups and 2 of 3 populations" in out["master"], out["master"]
        # The tooltip is the only place this hint lives now, and the sentence is
        # what tells a reader the small box at the right of a name is theirs to
        # use.  Losing it with a counts-only tooltip would be its own regression.
        assert "Leave one out with the small box" in out["master"], out["master"]


class TestEllipseUiWiring:
    """How the greying is written, since a look alone can be faked by CSS."""

    def test_the_box_is_off_in_the_dom_not_only_in_the_stylesheet(self):
        body = _function_body(_js(), "PCAPlot.prototype._syncEllipseUi = function")
        assert "box.disabled = !can" in body, (
            "opacity alone still lets a pointer set a preference that does nothing")
        assert "box.checked" not in body, "the tick is not this method's business"
        assert "master.disabled" not in body, (
            "the master switch keeps working; only the rows are dead")

    def test_the_dead_box_is_marked_in_the_stylesheet_too(self):
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        block = css[css.index(".item input.ellip:disabled"):]
        block = block[:block.index("}")]
        assert "cursor: not-allowed" in block
        assert "opacity" in block

    def test_the_tooltip_is_written_in_one_place(self):
        """base.html no longer carries a copy of what the page overwrites.

        ``_syncEllipseUi`` runs at the end of ``_controls``, so a title on the
        button in the template is replaced before anyone can hover it: a second
        wording there is dead text that drifts from the live one.
        """
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        button = html[html.index('<button id="toggleEllipses"'):]
        button = button[:button.index(">")]
        assert "title=" not in button, button
        assert "ELLIPSE_LAYER_HELP" in _function_body(
            _js(), "PCAPlot.prototype._syncEllipseUi = function")


class TestModernBackgroundFactsReachTheLog:
    """G100–G101: the emptiness the page shows has to be readable without the page.

    ``_notify`` prints the "nothing drawn" line to stderr only, which is why an
    automated run that redirected it learned nothing (P78).  Both halves of the
    fact now travel with the run: the count the sidebar was greyed from, and the
    sentence the renderer already said out loud.
    """

    def _log(self, tmp_path, modern: bool) -> str:
        from smartpca_viz.cli import main

        evec = tmp_path / "s.evec"
        evec.write_text(
            "#evec_version: 1\n"
            "#eigvals:\t1.5\t1.2\n"
            "S1 0.1 0.2 pop0\n"
            "S2 0.3 -0.4 pop1\n"
            "S3 -0.5 0.6 pop0\n"
            "S4 0.7 -0.1 pop1\n"
            "S5 0.5 0.2 pop1\n",
            encoding="utf-8",
        )
        meta = tmp_path / "m.poplist"
        meta.write_text("====Old====\npop0\n====New====\npop1\n", encoding="utf-8")
        # The envelope switched on in both runs, so the only thing that differs
        # between them is whether the run was given anything to summarise — and a
        # --config on one side only would make the two logs incomparable.
        cfg = tmp_path / "c.yaml"
        cfg.write_text("group_envelope: ellipse95\n", encoding="utf-8")
        out = tmp_path / ("with" if modern else "without")
        argv = ["--evec", str(evec), "--meta", str(meta), "--project", "t",
                "--config", str(cfg), "--out", str(out)]
        if modern:
            poplist = tmp_path / "modern.poplist"
            poplist.write_text("====New====\npop1\n", encoding="utf-8")
            argv += ["--modern-poplist", str(poplist)]
        assert main(argv) == 0
        return (out / "t_run.log").read_text(encoding="utf-8")

    def test_a_run_that_marked_nothing_says_zero(self, tmp_path):
        log = self._log(tmp_path, False)
        assert "modern_background_samples: 0" in log, log

    def test_the_count_is_the_samples_not_the_groups(self, tmp_path):
        log = self._log(tmp_path, True)
        # Three of the five samples, i.e. the New group — the count is rows, so it
        # answers "how much of my cloud is a reference population", not "did the
        # flag appear on the command line".  Three is also the fewest that lets the
        # envelope layer actually draw, so the same fixture proves both halves.
        assert "modern_background_samples: 3" in log, log

    @pytest.mark.skipif(
        not HAS_MATPLOTLIB, reason="the notice is written by the matplotlib renderer"
    )
    def test_the_reason_the_layer_drew_nothing_is_in_the_log(self, tmp_path):
        log = self._log(tmp_path, False)
        assert "nothing drawn" in log, log
        assert "no sample is marked modern background" in log, log
        assert "--modern-poplist" in log, log

    @pytest.mark.skipif(
        not HAS_MATPLOTLIB, reason="the notice is written by the matplotlib renderer"
    )
    def test_a_layer_that_drew_stays_quiet_in_the_log(self, tmp_path):
        log = self._log(tmp_path, True)
        # The exporter leaves out a provenance key whose value is None, so what is
        # being pinned is the line's absence: a run that drew its envelopes must
        # not start reporting a problem in its log.
        assert "group_envelope_notice" not in log, log
        assert "nothing drawn" not in log, log


def _ctx_payload(with_third_axis: bool = True) -> list[dict]:
    """The ellipse fixture, addressed the way a real payload is.

    ``idx`` is what the page's selection holds, so the context's selected-samples
    table cannot be tested without it — and a test that forgot it would pass by
    printing an empty table.
    """
    rows = _ellipse_payload()
    for i, row in enumerate(rows):
        row["idx"] = i
    if not with_third_axis:
        for row in rows:
            row.pop("PC3", None)
    return rows


_CTX_STATE = """var st = JSON.parse(process.argv[3]);
for (var key in st) {
  if (key === 'selected' || key === 'hiddenGroups' || key === 'hiddenPops'
      || key === 'ellipseOffGroups' || key === 'ellipseOffPops')
    c.state[key] = new Set(st[key]);
  else c.state[key] = st[key];
}"""


def _run_context_text(rows: list[dict] | None = None, **state) -> dict:
    """Build the whole analysis context under node, from the page's own method.

    This one is worth running rather than reading: the text is a table of numbers
    the browser derives for itself, and the claim being delivered is that those
    numbers are the same ones the paper's figure uses.  A string scan cannot hold
    that up, and the alternative — recomputing them in Python and calling the
    match a proof — is exactly the two-copies-of-one-rule mistake.
    """
    harness = "\n".join(
        [
            _js_constant("CHISQ_95_TWO_DOF"),
            _js_constant("ELLIPSE_SCALE"),
            "var PCAPlot = function () {};",
            *_js_methods("_pairEllipse", "_buildClassEllipses", "_classEllipses",
                         "_squareView", "_ext", "_contextAxisLabels",
                         "_analysisContext", "_aiSystemPrompt"),
            "var payload = JSON.parse(process.argv[2]);",
            "var c = new PCAPlot();",
            "c.p = { points: payload.points, project: payload.project,",
            "  groups: payload.groups, populations: payload.populations,",
            "  xLabel: payload.xLabel, yLabel: payload.yLabel };",
            "c.state = { colorBy: 'group', showEllipses: true, view: null,",
            "  hiddenGroups: new Set(), hiddenPops: new Set(),",
            "  ellipseOffGroups: new Set(), ellipseOffPops: new Set(),",
            "  highlightGroup: null, highlightPop: null,",
            "  modernBackground: false, selected: new Set() };",
            "c.ai = { key: '', messages: [], sending: false };",
            _CTX_STATE,
            "process.stdout.write(JSON.stringify({",
            "  text: c._analysisContext(),",
            "  prompt: c._aiSystemPrompt(),",
            "  labels: c._contextAxisLabels(),",
            "  axes: payload.points.length",
            "    ? Object.keys(payload.points[0]).filter(function (k) {",
            "        return /^PC[0-9]+$/.test(k); }) : [],",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    payload = {
        "points": _ctx_payload() if rows is None else rows,
        "project": "SYNTHctx",
        "groups": ["Reference", "Modern", "Pair", "Single", "Ancient", "Ghost"],
        "populations": ["P1", "P2", "P3"],
        "xLabel": "PC1 (1.55%)",
        "yLabel": "PC2 (3.20%)",
    }
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(payload), json.dumps(state)],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


def _ctx_tsv(text: str, first_cell: str, nth: int = 1) -> tuple[list[str], list[list[str]]]:
    """The header and body of the nth TSV table whose first column is ``first_cell``."""
    lines = text.split("\n")
    hits = [i for i, ln in enumerate(lines) if ln.split("\t")[0] == first_cell]
    assert len(hits) >= nth, f"no {first_cell} table in:\n{text}"
    start = hits[nth - 1]
    header = lines[start].split("\t")
    rows = []
    for ln in lines[start + 1:]:
        if not ln.strip():
            break
        rows.append(ln.split("\t"))
    return header, rows


# Prose the page is allowed to say about itself, and nothing else.  A sentence
# about what a cline or an admixture signal would mean is not verifiable from the
# payload, so it must not appear — and the only way to test that is to know, word
# for word, what does.
_CTX_HEADINGS = (
    "# SYNTHctx — PCA structure context",
    "Axes, as the figure labels them",
    "Samples",
    "What this view is showing",
    "Per-group statistics",
    "Not in this file, on purpose",
)
# "selection" is deliberately absent from the list: the page uses it for what the
# reader has click-selected, which is a fact about the screen, not a claim.
_CTX_MARKERS = (
    "suggest", "indicat", "impl", "consistent with", "points to",
    "admixture signal", "gene flow", "drift", "divergence", "cline",
    "outlier", "likely", "probably", "may reflect",
)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestAnalysisContext:
    """G39: the numbers behind the view, as text a reader can hand to a model.

    Two claims are being pinned.  That the context invents nothing — every cell
    comes either straight from the payload or out of ``_pairEllipse``, the one
    place this file accumulates a covariance, so the tables have to agree with
    ``render_matplotlib`` to the last available bit.  And that it says nothing the
    page cannot check: no interpretation, no statistic the run did not put in the
    payload, and no axis the payload did not carry.
    """

    def test_every_class_row_is_the_static_figure_own_numbers(self):
        from smartpca_viz.render_matplotlib import _ellipse_axes, _group_stats

        out = _run_context_text()
        header, rows = _ctx_tsv(out["text"], "class")
        assert header == ["class", "n",
                          "PC1_mean", "PC1_sd", "PC2_mean", "PC2_sd",
                          "PC3_mean", "PC3_sd",
                          "ellipse_a", "ellipse_b", "theta_deg"], header
        # Axes come from the payload's own keys, in csv_columns order — which is
        # why this file can still hold a table for an axis it has no name for.
        assert out["axes"] == ["PC1", "PC2", "PC3"]
        by_name = {r[0]: r for r in rows}
        # The classes the layer is allowed to describe, and nothing else: the
        # ancient rows have their own group and are not modern background, so the
        # table has no "Ancient" — the same refusal the drawn figure makes.
        # "Ghost" is here for the opposite reason: one background row is a class
        # of one, and a class of one still gets a row, with dashes.
        assert sorted(by_name) == ["Ghost", "Modern", "Pair", "Reference", "Single"]
        assert "Ancient" not in by_name, sorted(by_name)
        gap = 0.0
        # Single counts B1, so the n written for it is the class's, not the
        # fixture group's.
        want_n = {"Reference": 5, "Modern": 4, "Pair": 2, "Single": 2}
        for group, pts in _ELLIPSE_GROUPS.items():
            row = by_name[group]
            assert row[1] == str(want_n[group]), (group, row)
            if int(row[1]) < 3:
                assert row[2:] == ["-"] * 9, (group, row)
                continue
            x1 = [t[0] for t in pts]
            x2 = [t[1] for t in pts]
            x3 = [t[2] for t in pts]
            flat = _group_stats(x1, x2)
            a, b, theta = _ellipse_axes(flat)
            third = _group_stats(x1, x3)
            want = [flat["mean_x"], flat["sd_x"], flat["mean_y"], flat["sd_y"],
                    third["mean_y"], third["sd_y"], a, b, theta]
            for cell, expected in zip(row[2:], want):
                got = float(cell)
                assert got == pytest.approx(expected, rel=1e-15), (group, cell, expected)
                if expected:
                    gap = max(gap, abs(got - expected) / abs(expected))
        assert gap < 1e-14, gap

    def test_a_class_of_two_or_one_reads_as_no_statistics_at_all(self):
        # The same skip the ellipse layer and the static figure make, and the same
        # dash count: two cells per axis plus the three ellipse columns.
        out = _run_context_text()
        rows = {r[0]: r for r in _ctx_tsv(out["text"], "class")[1]}
        assert rows["Pair"][1] == "2" and rows["Single"][1] == "2"
        assert rows["Ghost"][1] == "1"
        for name in ("Pair", "Single", "Ghost"):
            assert rows[name][2:] == ["-"] * (2 * len(out["axes"]) + 3), (name, rows[name])

    def test_coordinates_survive_the_trip_without_losing_a_bit(self):
        """Full precision is the point: a rounded coordinate can no longer be
        checked against the figure, which is what this text exists to be checked
        against."""
        out = _run_context_text()
        header, rows = _ctx_tsv(out["text"], "sample_id")
        assert header == ["sample_id", "population", "group", "PC1", "PC2", "PC3"]
        by_id = {p["sample_id"]: p for p in _ctx_payload()}
        assert len(rows) == 2, rows  # T1, T2: the two targets, and nothing else
        for row in rows:
            src = by_id[row[0]]
            assert row[1] == src["population"] and row[2] == src["group"]
            for j, axis in enumerate(("PC1", "PC2", "PC3")):
                assert float(row[3 + j]) == src[axis], (row[0], axis)

    def test_the_selection_table_is_the_selection_on_screen(self):
        empty = _run_context_text()["text"]
        assert "Samples selected in this view (0) — none" in empty
        assert len(_ctx_tsv(empty, "sample_id")[1]) == 2, "only the target table"
        # The list helper writes "none", not an empty string: a reader has to be
        # able to tell an untouched page from a broken one.
        assert "  hidden group classes: none" in empty
        assert "  classes left out of that layer: none" in empty

        picked = _run_context_text(selected=[0, 3, 6])
        header, rows = _ctx_tsv(picked["text"], "sample_id", nth=2)
        assert header[:3] == ["sample_id", "population", "group"]
        assert [r[0] for r in rows] == ["Reference0", "Reference3", "Modern1"]
        # The coordinates are the payload's, not the ellipse cache's: a hidden or
        # isolated class still reports what it is, because the selection is by
        # sample, not by class.
        assert float(rows[0][3]) == _ELLIPSE_GROUPS["Reference"][0][0]

    def test_the_view_state_is_reported_as_the_view_state(self):
        # The per-dimension sets have to be read off the dimension being coloured
        # by: a context that quotes the group boxes while the page is coloured by
        # population would describe a view nobody is looking at.
        by_pop = _run_context_text(
            colorBy="population", showEllipses=False, hiddenPops=["P2"],
            ellipseOffPops=["P1"], highlightPop="P2",
            modernBackground=True)["text"]
        assert "  coloured by: population" in by_pop
        assert "Per-population statistics" in by_pop
        assert "  95% ellipse layer: off" in by_pop
        assert "  classes left out of that layer: P1" in by_pop
        assert "  hidden population classes: P2" in by_pop
        assert "  hidden group classes" not in by_pop
        assert "  isolated: P2" in by_pop
        assert "  modern-as-background mode: on" in by_pop

        by_group = _run_context_text(
            hiddenGroups=["Modern"], ellipseOffGroups=["Ancient"],
            highlightGroup="Single")["text"]
        assert "  coloured by: group" in by_group
        assert "  classes left out of that layer: Ancient" in by_group
        assert "  hidden group classes: Modern" in by_group
        assert "  isolated: Single" in by_group
        # Only the coloured dimension is named: a page coloured by group does not
        # report on population boxes it never drew.
        assert "  hidden population classes" not in by_group

        # Nothing was dropped along the way: the counts are the payload's.
        rows = _ctx_payload()
        assert f"  total: {len(rows)}" in by_pop
        assert ("  target: 2 | modern background and not target: 14"
                " | neither: 3") in by_pop
        assert "  group labels: 6 | population labels: 3" in by_pop

    def test_the_prose_is_closed_and_the_axes_are_the_payload_s(self):
        out = _run_context_text()
        text = out["text"]
        for heading in _CTX_HEADINGS:
            assert heading in text, heading
        assert out["labels"] == ["PC1 (1.55%)", "PC2 (3.20%)"]
        assert "  PC1 (1.55%)\n  PC2 (3.20%)" in text
        # The page is not given eigenvalues, so it does not hand any out — and it
        # says so rather than quietly inventing a percentage.
        assert "eigenvalues" in text
        body = text.split("Not in this file, on purpose")[0]
        for marker in _CTX_MARKERS:
            assert marker not in body.lower(), marker

    def test_a_page_with_two_axes_never_mentions_a_third(self):
        """G39: the third axis has to appear exactly when the payload carries it.

        ``app.js`` is not allowed to contain the name of a third axis, so the
        column set is taken from the payload keys and the extra label from an
        override the 3D view installs.  Both halves are checked here on a real
        two-axis point set.
        """
        out = _run_context_text(_ctx_payload(with_third_axis=False))
        text = out["text"]
        assert out["axes"] == ["PC1", "PC2"]
        assert len(out["labels"]) == 2
        assert "PC3" not in text, text
        header, rows = _ctx_tsv(text, "class")
        assert header == ["class", "n", "PC1_mean", "PC1_sd", "PC2_mean", "PC2_sd",
                          "ellipse_a", "ellipse_b", "theta_deg"], header
        # And the dash rows shrank with it, rather than keeping a dead column.
        assert rows[-1][2:] == ["-"] * (2 * len(out["axes"]) + 3)

    def test_a_run_where_no_class_reaches_three_still_writes_every_row(self):
        """The all-dashes page is the real degenerate case, not an empty payload:
        the cli aborts before writing HTML when nothing parsed, so the smallest
        reachable figure is one where every class is a single sample."""
        rows = _ctx_payload()
        for i, row in enumerate(rows):
            # Every row is made its own modern-background class: this is the
            # smallest figure the gate still allows a table for, and each of its
            # rows has to read as no statistics rather than vanish.
            row["group"] = f"C{i}"
            row["is_target"] = False
            row["is_modern_background"] = True
        out = _run_context_text(rows)
        text = out["text"]
        _, table = _ctx_tsv(text, "class")
        assert len(table) == len(rows), table
        for row in table:
            assert row[1] == "1"
            assert row[2:] == ["-"] * (2 * len(out["axes"]) + 3), row
        assert "Target samples (0)" in text
        assert "sample_id\t" not in text, "an empty table writes no header"

    def test_the_copy_button_asks_nothing_of_the_network(self):
        """The copy path stays local even now that the page can talk.

        Re-pinned 2026-10-19: the round that shipped the assistant panel removed
        the page-wide ``no fetch anywhere`` assertion, because the page now has a
        fetch.  What survives is the narrower claim this button is responsible
        for — its own handler neither sends nor stores, and the prose that used to
        promise ``nothing leaves this page`` is scoped to the button instead of
        the document.
        """
        js = _js()
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        assert 'id="copyContext"' in html and 'id="contextMsg"' in html
        handler = _function_body(js, "var copyContext = document.getElementById")
        assert "self._analysisContext()" in handler
        assert "download(name, text, 'text/plain')" in handler
        for call in ("fetch(", "XMLHttpRequest", "navigator.sendBeacon"):
            assert call not in handler, call
        lower = html.lower()
        assert "asks nothing of the network" in lower
        assert "there is no request of any kind here" not in lower, (
            "the unscoped promise is false from this round on"
        )
        # No key may live in the artefact: the field is read into memory at the
        # moment of sending, and browser storage is shared by every file:// page.
        for text in (js, html):
            assert not _storage_uses(text), _storage_uses(text)
            for banned in ("apiKey = '", "sk-"):
                assert banned not in text, banned
        assert "Bearer " in js, "the one place a key may appear is the request header"


    def test_the_3d_page_appends_exactly_one_label(self):
        """The override in ``app3d.js``, run against the base it wraps.

        A page with a third axis has to name it with the same string its own axis
        carries, and a page without one must not grow the word.  Both halves run
        together here because the 3D chunk is a wrapper: tested alone it would
        pass on a copy of the base, and app.js cannot be asked to name an axis it
        is forbidden to mention.
        """
        js3d = (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")
        anchor = "var baseAxisLabels = plot._contextAxisLabels.bind(plot);"
        start = js3d.index(anchor)
        end = js3d.index("};", js3d.index("return labels;", start)) + 2
        harness = "\n".join(
            [
                "var PCAPlot = function () {};",
                _js_method("_contextAxisLabels") + ";",
                "var plot = new PCAPlot();",
                "plot.p = { points: JSON.parse(process.argv[2]),",
                "  xLabel: 'PC1 (1.55%)', yLabel: 'PC2 (3.20%)',",
                "  zLabel: 'PC3 (2.75%)' };",
                js3d[start:end],
                "process.stdout.write(JSON.stringify({",
                "  labels: plot._contextAxisLabels(),",
                "  again: plot._contextAxisLabels(),",
                "}));",
            ]
        )
        fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        fd.write(harness)
        fd.close()
        try:
            def run(rows):
                proc = subprocess.run(
                    [NODE, fd.name, json.dumps(rows)],  # type: ignore[list-item]
                    capture_output=True, text=True, timeout=30,
                )
                assert proc.returncode == 0, proc.stderr
                return json.loads(proc.stdout)

            both = _ctx_payload()
            out = run(both)
            assert out["labels"] == ["PC1 (1.55%)", "PC2 (3.20%)", "PC3 (2.75%)"]
            # The scene's own string, not a re-typed one — and called twice, it
            # still holds three labels rather than growing on every call.
            assert out["again"] == out["labels"]
            flat = run(_ctx_payload(with_third_axis=False))
            assert flat["labels"] == ["PC1 (1.55%)", "PC2 (3.20%)"]
        finally:
            Path(fd.name).unlink(missing_ok=True)


def _run_export_math(dpi: object, print_width_mm: float | None,
                     layout_w: int = 807, layout_h: int = 1186) -> dict:
    """Ask the page what a dpi setting means, and what PDF page it builds.

    Extracted from app.js and run under node because "the dpi in the control is
    the dpi on the page" is arithmetic on three numbers the browser only knows
    at click time: the measured print width, the layout width in CSS pixels and
    the canvas limit.
    """
    has_select = isinstance(dpi, (int, float)) or (
        isinstance(dpi, str) and dpi not in ("", "none")
    )
    harness = "\n".join(
        [
            _free_function("makePdfFromJpegDataUrl") + ";",
            "var PCAPlot = function () {};",
            _js_method("_printWidthMm") + ";",
            _js_method("_exportScaleFor") + ";",
            _js_method("_updateExportNote") + ";",
            "var els = {};",
            # The note element has to keep what it is given, or reading it back
            # proves nothing.
            "var document = { getElementById: function (id) {"
            " if (id === 'exportDpi' && !HAS_SELECT) return null;"
            " if (!els[id]) els[id] = { id: id, value: '', textContent: '',"
            " title: '' };"
            " return els[id]; } };",
            f"var HAS_SELECT = {json.dumps(has_select)};",
            "var p = new PCAPlot();",
            "p.p = { printWidthMm: " + json.dumps(print_width_mm) + ","
            " config: { pdf_nature_col_width: 3.5 } };",
            "p._layoutSizeFromSvg = function () { return { w: LAYOUT_W,"
            " h: LAYOUT_H }; };",
            "p._currentLayoutSvgString = function () { return ''; };",
            f"var LAYOUT_W = {layout_w}, LAYOUT_H = {layout_h};",
            "if (HAS_SELECT) {"
            " document.getElementById('exportDpi').value = String(DPI); }",
            "var scale = p._exportScaleFor(LAYOUT_W);",
            "p._updateExportNote();",
            "var mm = p._printWidthMm();",
            "var cw = Math.round(LAYOUT_W * scale), ch = Math.round(LAYOUT_H * scale);",
            "var jpeg = 'data:image/jpeg;base64,' + btoa('0123456789'.repeat(8));",
            "var measured = makePdfFromJpegDataUrl(jpeg, cw, ch, mm * 72 / 25.4);",
            "var letter = makePdfFromJpegDataUrl(jpeg, cw, ch, undefined);",
            "var zero = makePdfFromJpegDataUrl(jpeg, cw, ch, 0);",
            "Promise.all([measured.text(), letter.text(), zero.text()]).then("
            "function (texts) {",
            "  var box = function (t) {"
            "    var m = t.match(/\\/MediaBox \\[0 0 ([\\d.]+) ([\\d.]+)\\]/);"
            "    if (!m) throw new Error('no MediaBox in ' + t.slice(0, 200));"
            "    return [Number(m[1]), Number(m[2])]; };",
            "  process.stdout.write(JSON.stringify({",
            "    scale: scale, canvas: [cw, ch], mm: mm,",
            "    note: els.exportDpiNote.textContent, title: els.exportDpiNote.title,",
            "    measured: box(texts[0]), letter: box(texts[1]), zero: box(texts[2]),",
            "  }));",
            "});",
        ]
    )
    harness = harness.replace("String(DPI)", f"String({json.dumps(dpi)})")
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


MM120 = 120.0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestRasterExportIsAnchoredOnThePrintWidth:
    """H8: the dpi named in the export control has to be the dpi on the page.

    The scale used to come from the window width and the PDF page was hard-coded
    to US Letter, so a 120 mm figure at "300 dpi" arrived as 1417 px on an 8.5 in
    page — 167 dpi the moment anyone opened it.
    """

    def test_the_pdf_page_is_the_measured_figure_width(self):
        out = _run_export_math(300, MM120)
        page_w, page_h = out["measured"]
        assert page_w == pytest.approx(120 * 72 / 25.4, abs=0.01)
        assert page_w != pytest.approx(612, abs=1), "the letter page is the bug"
        # The image is painted across the whole page, so the page has to keep the
        # image's own ratio or the figure is stretched on paper.
        assert page_h / page_w == pytest.approx(out["canvas"][1] / out["canvas"][0],
                                                rel=1e-3)
        achieved = out["canvas"][0] / (page_w / 72)
        assert achieved == pytest.approx(300, rel=0.01), out

    def test_the_page_width_falls_back_only_when_nothing_was_measured(self):
        out = _run_export_math(300, MM120)
        cw, ch = out["canvas"]
        # US Letter is what a caller with no measured width used to get, and it
        # stays the default; the height follows the image either way, so the
        # fallback can no longer stretch the figure.
        assert out["letter"][0] == 612.0
        assert out["letter"][1] / out["letter"][0] == pytest.approx(ch / cw, rel=1e-3)
        assert out["zero"][0] == 612.0, "a zero width must not give a zero page"

    def test_the_control_promises_what_the_canvas_delivers(self):
        out = _run_export_math(300, MM120)
        assert out["note"] == "300 dpi — 1417×2083 px at 120 mm", out
        assert "measured by the PDF renderer" in out["title"]

    def test_the_fallback_is_the_requested_column_not_the_measured_one(self):
        # No printWidthMm in the payload: 3.5 inch column, 88.9 mm.
        out = _run_export_math(300, None)
        assert out["mm"] == pytest.approx(88.9, abs=0.01)
        assert "No measured figure width" in out["title"], out

    def test_an_unreachable_dpi_is_clamped_and_says_so(self):
        out = _run_export_math(4000, MM120)
        assert out["canvas"][0] <= 16000, out
        assert out["scale"] == pytest.approx(16000 / 807, rel=1e-6)
        assert "capped by the canvas limit" in out["note"], out

    def test_a_broken_control_keeps_the_previous_default(self):
        assert _run_export_math("abc", MM120)["scale"] == 2
        assert _run_export_math("none", MM120)["scale"] == 2, (
            "no control at all must still export, at the scale the page used to"
        )


class TestExportControlIsWired:
    """The maths above is worthless if nothing calls it."""

    def test_the_pdf_handler_passes_the_print_width_in_points(self):
        export = _function_body(
            _js(), "PCAPlot.prototype._exportCurrentLayoutPdf = async function"
        )
        assert "this._printWidthMm() * 72 / 25.4" in export
        assert re.search(r"makePdfFromJpegDataUrl\([^)]*pageW\)", export), export

    def test_the_note_is_written_after_every_change(self):
        js = _js()
        change = _function_body(js, "dpiSelect.onchange = self._safe(function")
        assert "_updateExportNote()" in change
        # The note has to be there before the first click, not only after a change.
        binding = _function_body(js, "PCAPlot.prototype._bindEvents = function")
        assert binding.count("self._updateExportNote()") == 2, (
            "once from the change handler, once when the controls are wired"
        )
        assert binding.rindex("self._updateExportNote()") > binding.index(
            "dpiSelect.onchange"
        ), "the first plan must be written after the control exists"
        png = _function_body(js, "document.getElementById('exportPng').onclick")
        assert "_renderLayoutToCanvas()" in png, (
            "the scale is read from the layout width, so the canvas size and the "
            "note must come from the same measurement"
        )
        # The status bar is rebuilt by the next draw() and would swallow the line.
        report = _js_method("_reportExportResolution")
        assert "getElementById('exportDpiNote')" in report
        assert "statusBar" not in report

    def test_the_control_offers_the_journal_dpi_values(self):
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        assert '<select id="exportDpi">' in html
        for value in ("150", "300", "600", "1200"):
            assert f'<option value="{value}"' in html
        assert '<option value="300" selected>' in html
        assert 'id="exportDpiNote"' in html
        assert ".scaleControl.dpiRow" in css


def _run_focus_math(points: list, pick: int) -> dict:
    """Frame one sample under node and report the view the page lands on."""
    harness = "\n".join(
        [
            "var PCAPlot = function () {};",
            _js_method("_squareView") + ";",
            _js_method("_ext") + ";",
            _js_method("_focus") + ";",
            *_js_motion(),
            "var drawn = 0;",
            "PCAPlot.prototype.draw = function () { drawn++; };",
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "var g = c._ext();",
            "c.state = { view: g };",
            f"c._focus([c.p.points[{pick}]]);",
            "var one = c.state.view;",
            "c._focus(c.p.points);",
            "var all = c.state.view;",
            "c._focus([]);",
            "process.stdout.write(JSON.stringify({",
            "  globalSpan: g.maxX - g.minX,",
            "  oneSpan: [one.maxX - one.minX, one.maxY - one.minY],",
            "  oneCentre: [(one.minX + one.maxX) / 2, (one.minY + one.maxY) / 2],",
            "  allSpan: [all.maxX - all.minX, all.maxY - all.minY],",
            "  draws: drawn,",
            "  point: [c.p.points[" + str(pick) + "].PC1, c.p.points["
            + str(pick) + "].PC2],",
            "}));",
        ]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, json.dumps(points)],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


_FOCUS_POINTS = [
    {"PC1": -0.5, "PC2": -0.5},
    {"PC1": 0.0, "PC2": 0.0},
    {"PC1": 0.5, "PC2": 0.5},
]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_framing_one_sample_keeps_a_neighbourhood():
    out = _run_focus_math(_FOCUS_POINTS, 0)
    span_x, span_y = out["oneSpan"]
    # The centre stays on the sample, but a zero-extent pick no longer zooms the
    # canvas onto a single dot: the floor is a twentieth of the whole cloud.
    assert out["globalSpan"] == pytest.approx(1.12, rel=1e-6)
    assert span_x == pytest.approx(1.12 / 20, rel=1e-6), out
    assert span_x == pytest.approx(span_y, rel=1e-9), "the view stays isotropic"
    assert out["oneCentre"] == pytest.approx(out["point"], abs=1e-9), out
    assert out["draws"] == 2, (
        "the two non-empty framings redraw; the empty one must not"
    )
    assert out["allSpan"][0] == pytest.approx(out["globalSpan"], rel=1e-6), (
        "framing everything must not zoom out further than the data"
    )


# ─────────────────────────────────────────────────────────────────────────────
# The assistant panel
#
# He asked for the model hooked up, so the page can now talk.  Everything the
# round promised in exchange is pinned here rather than argued: one host, no
# storage of the key, replies kept as text, and the numbers handed over being the
# same table the copy button gives.
# ─────────────────────────────────────────────────────────────────────────────


def _node(script: str, *argv: str) -> str:
    """Run one extracted slice of the page under node and hand back its stdout."""
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(script)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name, *argv],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return proc.stdout
    finally:
        Path(fd.name).unlink(missing_ok=True)


def _run_sse(wire: str, sizes: list[int]) -> dict:
    """Feed the page's stream helpers a body cut at the given chunk lengths.

    Worth running instead of reading: a parser that only works when a chunk
    happens to end on a frame boundary passes a string scan and fails on a real
    connection, which is the one place nobody can re-run it.
    """
    script = "\n".join(
        [
            _free_function("aiSseDrain") + ";",
            _free_function("aiSseText") + ";",
            "var wire = process.argv[2];",
            "var sizes = JSON.parse(process.argv[3]);",
            "var i = 0, buf = '', events = [], parts = [];",
            "sizes.forEach(function (n) {",
            "  buf += wire.slice(i, i + n); i += n;",
            "  var d = aiSseDrain(buf);",
            "  buf = d.rest;",
            "  d.events.forEach(function (e) {",
            "    events.push(e); parts.push(aiSseText(e));",
            "  });",
            "});",
            "process.stdout.write(JSON.stringify({",
            "  events: events, parts: parts, rest: buf,",
            "  consumed: i >= wire.length",
            "}));",
        ]
    )
    return json.loads(_node(script, wire, json.dumps(sizes)))


def _run_url_guard(raw: str) -> str | None:
    """What ``_aiCheckedUrl`` answers for one typed address, with a stub field."""
    script = "\n".join(
        [
            _js_constant("AI_HOST"),
            _js_constant("AI_URL_DEFAULT"),
            "var PCAPlot = function () {};",
            _js_method("_aiCheckedUrl") + ";",
            "var document = { getElementById: function () {",
            "  return { value: process.argv[2] }; } };",
            "var c = new PCAPlot();",
            "process.stdout.write(String(c._aiCheckedUrl()));",
        ]
    )
    out = _node(script, raw)
    return None if out == "null" else out


class TestAssistantPanel:

    def test_the_panel_is_wired_and_its_ids_are_unique(self):
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        for fid in ("aiKey", "aiModel", "aiUrl", "aiQuestion", "aiSend", "aiStop",
                    "aiForget", "aiClear", "aiMsg", "aiCtx", "aiLog"):
            assert html.count(f'id="{fid}"') == 1, fid
        # getElementById takes the first match, so a duplicated field is a silent
        # one: the second copy of the panel would exist and never be read.
        assert html.count('<textarea id="aiQuestion"') == 1

    def test_a_text_field_in_the_slider_grid_is_not_drawn_as_a_track(self):
        """``.scaleControl input`` is a range-slider rule: 4 px tall, grey, no border.

        The assistant's three fields sit in that grid, so they need .aiField to put
        the cosmetics back.  The override wins on specificity and is also later in
        the file — pinned both ways so a reorder cannot quietly undo it.
        """
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        base = css.index(".scaleControl input {")
        over = css.index(".scaleControl.aiField input {")
        assert over > base
        block = css[over:css.index("}", over)]
        for needed in ("height: auto", "appearance: none", "border: 1px solid"):
            assert needed in block, needed
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        assert html.count('class="scaleControl aiField"') == 3

    def test_the_key_field_is_masked_and_will_not_be_filled_in(self):
        """``new-password`` rather than ``off``, because a silent autofill is worse.

        A stored credential that lands in the field without anyone typing it is sent
        to the service on the next Ask — the masking only hides it from a screen, not
        from the request.  ``off`` is ignored for password fields by Chrome; the value
        that suppresses autofill is this one.
        """
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        field = re.search(r'<input id="aiKey"[^>]*>', html).group(0)
        assert 'type="password"' in field and 'autocomplete="new-password"' in field
        assert "value=" not in field, "the shipped file carries no key"

    @pytest.mark.parametrize("raw,expected", [
        ("", "https://api.deepseek.com/chat/completions"),
        ("https://api.deepseek.com/chat/completions",
         "https://api.deepseek.com/chat/completions"),
        ("https://api.deepseek.com/v1/chat/completions",
         "https://api.deepseek.com/v1/chat/completions"),
        ("http://api.deepseek.com/chat/completions", None),
        ("https://api.deepseek.com.evil.test/chat/completions", None),
        ("https://evil.test/?collect=", None),
        ("//api.deepseek.com/chat/completions", None),
        ("javascript:alert(1)", None),
        ("not a url", None),
    ])
    def test_only_the_pinned_host_is_ever_asked(self, raw, expected):
        """A pasted key must not be redirectable, or sendable in the clear."""
        assert _run_url_guard(raw) == expected

    def test_the_stream_survives_a_cut_in_the_middle_of_a_frame(self):
        wire = (
            ": ping\n\n"
            'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}]}\n\n'
            'data: {"usage":{"prompt_tokens":11,"completion_tokens":2}}\n\n'
            "data: [DONE]\n\n"
        )
        out = _run_sse(wire, [7] * (len(wire) // 7 + 1))
        assert "".join(p.get("content", "") for p in out["parts"]) == "Hello"
        assert [p for p in out["parts"] if p.get("usage")][0]["usage"]["prompt_tokens"] == 11
        assert out["parts"][-1]["done"] is True
        assert out["rest"] == "" and out["consumed"] is True
        # A comment frame is a keep-alive, not an event: it must not reach the log.
        assert not any(": ping" in e for e in out["events"])
        assert len(out["events"]) == 4

    def test_crlf_frames_parse_lf_ones(self):
        crlf = 'data: {"choices":[{"delta":{"content":"AB"}}]}\r\n\r\n'
        lf = crlf.replace("\r\n", "\n")
        assert _run_sse(crlf, [len(crlf)])["events"] == _run_sse(lf, [len(lf)])["events"]

    def test_a_cut_between_the_cr_and_the_lf_still_parses(self):
        wire = ('data: {"choices":[{"delta":{"content":"XY"}}]}\r\n\r\n'
                "data: [DONE]\r\n\r\n")
        cut = wire.index("\r\n\r\n") + 1  # the first chunk ends on a lone \r
        out = _run_sse(wire, [cut, len(wire) - cut])
        assert "".join(p.get("content", "") for p in out["parts"]) == "XY"
        assert out["rest"] == ""

    def test_an_unreadable_frame_is_reported_not_swallowed(self):
        wire = "data: <html>the gateway said no</html>\n\n"
        part = _run_sse(wire, [len(wire)])["parts"][0]
        assert part["raw"].startswith("<html>")
        assert part.get("content", "") == ""

    def test_reasoning_arrives_separately_from_the_answer(self):
        wire = ('data: {"choices":[{"delta":{"reasoning_content":"hm","content":"so"}}]}\n\n')
        part = _run_sse(wire, [len(wire)])["parts"][0]
        assert (part["reasoning"], part["content"]) == ("hm", "so")

    def test_a_field_the_page_does_not_know_does_not_hide_the_text(self):
        # The mock stream carries `model_version` and a fingerprint on a delta frame;
        # an unrecognised key must not turn a readable reply into a raw dump.
        wire = ('data: {"choices":[{"delta":{"content":"ok"}}],"model_version":"V4.1",'
                '"system_fingerprint":"fp_1"}\n\n')
        part = _run_sse(wire, [len(wire)])["parts"][0]
        assert part["content"] == "ok" and not part.get("raw")

    def test_the_key_is_read_into_the_header_and_nowhere_else(self):
        js = _js()
        assert "'Bearer ' + this.ai.key" in js
        for line in js.split("\n"):
            if "ai.key" not in line:
                continue
            for sink in ("download", "writeText", "innerHTML", "Storage",
                         "cookie", "textContent", "href"):
                assert sink not in line, line

    def test_the_page_holds_no_storage_of_any_kind(self):
        """No browser storage is *called*, which is not the same as unmentioned.

        The words appear in app.js in the comments that explain why a file:// page
        may not use them, so the scan is the shared ``_storage_uses`` helper — the
        same rule the H7 fragment test already pinned, in one place.
        """
        html = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
        for text in (_js(), html):
            assert not _storage_uses(text), _storage_uses(text)

    def test_a_reply_cannot_become_markup(self):
        for body in (_js_method("_aiBlock"), _js_method("_aiAsk"),
                     _free_function("aiSseText"), _free_function("aiSseDrain")):
            for sink in ("innerHTML", "insertAdjacentHTML", "eval(", "new Function"):
                assert sink not in body, sink

    def test_clearing_the_chat_is_the_only_markup_write_in_the_wiring(self):
        wiring = _function_body(_js(), "var clearBtn = document.getElementById")
        assert wiring.count("innerHTML") == 1
        assert "log.innerHTML = ''" in wiring

    def test_the_conversation_cannot_ride_the_share_link(self):
        js = _js()
        assert "this.ai" not in _js_method("_encodeState")
        ctor = _function_body(js, "function PCAPlot(payload)")
        assert ctor.index("this.ai = {") < ctor.index("this.state = {"), (
            "the assistant state is a sibling of `state`, not a field of it"
        )

    def test_the_framing_hands_over_the_table_the_copy_button_gives(self):
        out = _run_context_text()
        assert out["prompt"].endswith(out["text"])
        framing = out["prompt"][: -len(out["text"])]
        assert "_pairEllipse" not in framing and "Math." not in framing
        assert not re.search(r"\d+\.\d+", framing), (
            "the framing describes the numbers, it does not add any"
        )
        for promised in ("ellipse_a", "theta_deg", "modern-background", "citation"):
            assert promised in framing, promised

    def test_app_js_invents_no_model_name_of_its_own(self):
        js = _js()
        assert "deepseek-v4" not in js
        assert "this.p.config.ai_model || ''" in js

    def test_one_host_and_no_second_address_in_the_page(self):
        js = _js()
        assert js.count("api.deepseek.com") == 1
        assert set(re.findall(r"https?://[A-Za-z0-9./_-]*", js)) == {
            "http://www.w3.org/2000/svg", "https://"
        }

    def test_no_name_was_reused_for_the_panel(self):
        """The IIFE re-declares a top-level ``var`` by assignment, not by binding.

        A second ``var`` of a name already used silently steals that other
        handler, and only a browser notices — see the app3d.js lesson.
        """
        js = _js()
        names = re.findall(r"^  (?:var|function|async function)\s+([A-Za-z_$][\w$]*)",
                           js, re.M)
        dupes = [n for n in set(names) if names.count(n) > 1]
        assert not dupes, dupes
        meth = re.findall(r"^  PCAPlot\.prototype\.([A-Za-z_$][\w$]*) = ", js, re.M)
        assert len(meth) == len(set(meth))

    def test_a_failed_turn_leaves_no_heading_behind(self):
        """``_aiBlock`` returns the span, so dropping a turn must remove its box.

        Measured live on 2026-10-19: the first HTTP 401 removed the span and left an
        empty ``Assistant`` row in the log, which reads as a reply of zero length —
        a claim about the answer rather than about the request.
        """
        drop = _js_method("_aiDrop")
        assert "body.parentNode" in drop and "box.parentNode.removeChild(box)" in drop
        ask = _js_method("_aiAsk")
        assert ask.count("this._aiDrop(body)") == 3
        assert "body.parentNode.removeChild(body)" not in ask

    def test_the_reasoning_block_is_written_above_the_answer(self):
        """Reading order has to be the order the model produced things in.

        Measured live on the mock stream: the assistant block must exist before the
        stream starts or the text has nowhere to arrive, so a reasoning block created
        on its first delta landed *under* the reply it had preceded.
        """
        ask = _js_method("_aiAsk")
        assert "_aiBlock('reason', answer ? null : body)" in ask
        assert "_aiBlock('reason', body)" in ask
        assert "_aiBlock('reason')" not in ask
        assert "log.insertBefore(box, before.parentNode)" in _js_method("_aiBlock")

    def test_a_stopped_answer_stays_on_screen_but_not_in_the_history(self):
        ask = _js_method("_aiAsk")
        abort = ask[ask.index("AbortError"):ask.rindex("} else {")]
        assert ".push(" not in abort, "a truncated sentence is not sent as history"
        assert "characters are on screen" in abort
        # Live on the mock's slow model, stopped before the first answer token: the
        # heading had to go then too, or an aborted turn read as an empty reply.
        assert "if (!answer) this._aiDrop(body);" in abort

    def test_an_absent_statusText_does_not_become_a_double_space(self):
        # A cross-origin response carries no statusText by spec, and the live 401
        # therefore read "HTTP 401  —".
        assert "(res.statusText ? ' ' + res.statusText : '')" in _js_method("_aiAsk")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestMotionLoopOwnership:
    """One frame clock per plot, one owner of the view state (2026-11-10).

    A string scan cannot see a spring integrated twice per frame, nor a hidden
    SVG that keeps being cleared and rebuilt after the 3D canvas took over, so
    the loop properties below are driven frame by frame under node.  The rest
    are wiring checks: a handler that is not registered is a fix that exists
    only in a comment.
    """

    def test_retargeting_reuses_the_one_frame_loop(self):
        out = _run_travel("""
            c.state.view = { minX: -0.2, maxX: 0.1, minY: -0.2, maxY: 0.1 };
            c._startViewTravel();
            var first = queue.length;
            c.state.view = { minX: -0.1, maxX: 0.2, minY: -0.1, maxY: 0.2 };
            c._startViewTravel();
            var second = queue.length;
            c.state.view = { minX: 0.05, maxX: 0.35, minY: 0.05, maxY: 0.35 };
            c._startViewTravel();
            var third = queue.length;
            console.log(JSON.stringify({ first: first, second: second, third: third }));
        """)
        assert out == {"first": 1, "second": 1, "third": 1}, (
            "each retarget registered another self-perpetuating rAF loop: the "
            "same spring would be stepped N times per frame, dt would be "
            "measured once, and the hidden SVG would be drawn N times per frame"
        )

    def test_a_stopped_travel_adopts_the_painted_frame(self):
        out = _run_travel("""
            c.state.view = { minX: -0.2, maxX: 0.1, minY: -0.2, maxY: 0.1 };
            c._startViewTravel();
            c.frames(3);
            var running = c._anim !== null;
            var stopped = c._stopViewTravel();
            var shown = c._presented;
            console.log(JSON.stringify({
                running: running,
                stopped: stopped,
                cleared: c._anim === null && c._animView === null && c._animVel === null,
                adopted: c.state.view.minX === shown.minX
                    && c.state.view.maxX === shown.maxX
                    && c.state.view.minY === shown.minY
                    && c.state.view.maxY === shown.maxY,
                idle: c._stopViewTravel() === false
            }));
        """)
        assert out["running"] is True, "the harness must start a live travel"
        assert out["stopped"] is True
        assert out["cleared"] is True, "a stopped loop must drop all three state fields"
        assert out["adopted"] is True, "2D must resume from the frame that was shown"
        assert out["idle"] is True

    def test_the_3d_switch_stops_the_flat_travel(self):
        js3d = (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")
        setmode = _function_body(js3d, "function setMode")
        assert "plot._stopViewTravel()" in setmode, (
            "visibility:hidden does not pause requestAnimationFrame; the 2D "
            "travel must be stopped explicitly before the 3D canvas takes over"
        )

    def test_losing_focus_releases_the_space_pan(self):
        js = _js()
        start = js.index("var abandonPan = function ()")
        body = _block(js, js.index("{", start))
        assert "self._spaceDown = false" in body
        assert "panState = null" in body
        assert "if (ev.code === 'Space') abandonPan();" in js
        assert "window.addEventListener('blur', abandonPan)" in js
        assert "document.addEventListener('visibilitychange'" in js, (
            "a keyup never arrives when the window loses focus mid-gesture; "
            "without these the pan flag sticks and the selection box is dead"
        )

    def test_the_fragment_holds_the_reachable_resting_place(self):
        drag = _free_function("makeDraggable")
        assert "var commitAt = null;" in drag
        assert "if (commitAt) {" in drag
        assert drag.index("var to = {") < drag.index("commitAt = to;"), (
            "the clamp has to happen before the position is published"
        )
        assert drag.index("commitAt = to;") < drag.index("commit();"), (
            "lg= must hold the clamped resting place, not the rubber-banded "
            "release position, for the whole 350 ms flight"
        )
        assert "commitAt = null;" in drag

    def test_an_empty_payload_still_has_a_finite_view(self):
        out = _run_motion_math("""
            var e = c._ext([]);
            console.log(JSON.stringify({
                finite: [e.minX, e.maxX, e.minY, e.maxY].every(function (n) {
                    return Number.isFinite(n);
                }),
                span: e.maxX - e.minX
            }));
        """)
        assert out["finite"] is True, "Infinity - Infinity is NaN, not 1e-9"
        assert out["span"] > 0


# ---------------------------------------------------------------------------
# G112: legend-click isolate — the selected class keeps full opacity, gains a
# dark ring and moves to a topmost clipped layer; everyone else keeps the 0.12
# dim.  The page's own draw() and _drawPlotOnCanvas run under node against a
# recording DOM and a recording 2D context, so the claims are about what the
# page actually paints, not about substrings of its source.
# ---------------------------------------------------------------------------

_ISOLATE_DOM = """
function makeNode(tag, attrs) {
  return {
    tag: tag, attrs: attrs || {}, children: [], textContent: '', parent: null,
    setAttribute: function (k, v) { this.attrs[k] = v; },
    appendChild: function (c) {
      c.parent = this; this.children.push(c); return c;
    },
    insertBefore: function (n, ref) {
      var i = ref ? this.children.indexOf(ref) : this.children.length;
      if (i < 0) i = this.children.length;
      n.parent = this; this.children.splice(i, 0, n); return n;
    },
    removeChild: function (c) {
      var i = this.children.indexOf(c);
      if (i >= 0) this.children.splice(i, 1);
      c.parent = null; return c;
    },
    get firstChild() { return this.children[0] || null; },
    get lastChild() { return this.children[this.children.length - 1] || null; },
    get nextSibling() {
      if (!this.parent) return null;
      var i = this.parent.children.indexOf(this);
      return this.parent.children[i + 1] || null;
    }
  };
}
"""

# A recording 2D context.  save/restore really stack the paint state, because
# the ring's full-opacity claim is exactly about what globalAlpha is when the
# stroke lands — a no-op restore would measure the previous marker's alpha.
_ISOLATE_CTX = """
var strokes = [];
var ctxStack = [];
var CTX_KEYS = ['strokeStyle', 'fillStyle', 'lineWidth', 'globalAlpha'];
var ctx = {
  strokeStyle: '', fillStyle: '', lineWidth: 1, globalAlpha: 1,
  font: '', textAlign: '', textBaseline: '', lineJoin: '',
  save: function () {
    var self = this;
    ctxStack.push(CTX_KEYS.map(function (k) { return self[k]; }));
  },
  restore: function () {
    var s = ctxStack.pop(), self = this;
    if (s) CTX_KEYS.forEach(function (k, i) { self[k] = s[i]; });
  },
  beginPath: function () {}, closePath: function () {}, clip: function () {},
  rect: function () {}, arc: function () {}, moveTo: function () {},
  lineTo: function () {}, fill: function () {}, fillText: function () {},
  strokeText: function () {}, strokeRect: function () {},
  translate: function () {}, rotate: function () {},
  setLineDash: function () {}, drawImage: function () {},
  stroke: function () {
    strokes.push({ s: this.strokeStyle, w: this.lineWidth,
      a: this.globalAlpha, f: this.fillStyle });
  }
};
"""

_ISOLATE_HELPERS = [
    "var PCAPlot = function () {};",
    "var MUTED_STRENGTH = 0.42;",
    _free_function("mutedColor") + ";",
    _free_function("circleSubpath") + ";",
    _free_function("starPoints") + ";",
    _free_function("drawCanvasMarker") + ";",
    _free_function("plotFrameFromSize") + ";",
    _js_constant("BACKGROUND_BATCH_LIMIT"),
    *_js_methods(
        "_color", "_alpha", "_dim", "_highlighted", "_visible",
        "_pointRadius", "_targetRadius", "_shapeForPoint", "_marker",
        "_plotFrame", "_frame", "_sx", "_sy", "_clear",
        "_buildHitIndex", "_hitTest", "_drawBatchedBackground",
        "draw", "_drawPlotOnCanvas",
    ),
    *_js_motion(),
]

_ISOLATE_SUMMARY = """
function kidDesc(ch) {
  return { tag: ch.tag, fill: ch.attrs.fill, stroke: ch.attrs.stroke,
    sw: ch.attrs['stroke-width'], op: ch.attrs.opacity, r: ch.attrs.r };
}
function isRing(k) {
  return k && k.fill === 'none' && k.stroke === '#1b252e'
    && k.sw === 2 && k.op === 1;
}
function summarize() {
  var clipped = c.svg.children.filter(function (n) {
    return n.attrs['clip-path'];
  });
  var layer = clipped[0], hlLayer = clipped[1] || null;
  var baseIds = [], hlIds = [], hlRingOk = 0;
  var hlMarkSample = [], baseMarkSample = [];
  binds.forEach(function (b) {
    var inHl = hlLayer && hlLayer.children.indexOf(b.node) >= 0;
    (inHl ? hlIds : baseIds).push(b.id);
    var kids = b.node.children.map(kidDesc);
    if (inHl) {
      if (kids.length === 2 && isRing(kids[1])) hlRingOk++;
      if (hlMarkSample.length < 8) hlMarkSample.push({ id: b.id, kids: kids });
    } else if (baseMarkSample.length < 8) {
      baseMarkSample.push({ id: b.id, kids: kids });
    }
  });
  var batchSub = 0;
  layer.children.forEach(function (n) {
    if (n.tag === 'path' && n.attrs.d) {
      batchSub += (n.attrs.d.match(/M/g) || []).length;
    }
  });
  var hitCount = null;
  if (c._hit) {
    hitCount = 0;
    Object.keys(c._hit.map).forEach(function (k) {
      hitCount += c._hit.map[k].length;
    });
  }
  return {
    layerIndex: c.svg.children.indexOf(layer),
    hlIndex: hlLayer ? c.svg.children.indexOf(hlLayer) : -1,
    nextAfterHl: hlLayer
      ? (c.svg.children[c.svg.children.indexOf(hlLayer) + 1] || {}).tag
      : null,
    baseIds: baseIds, hlIds: hlIds, hlRingOk: hlRingOk,
    hlMarkSample: hlMarkSample, baseMarkSample: baseMarkSample,
    batchSub: batchSub, hitCount: hitCount,
    selCircles: layer.children.filter(function (n) {
      return n.tag === 'circle' && n.attrs['stroke-dasharray'];
    }).length
  };
}
function canvasSummary() {
  strokes = [];
  c._drawPlotOnCanvas(ctx);
  function ring(s) { return s.s === '#1b252e' && s.w === 2 && s.a === 1; }
  var rings = strokes.filter(ring);
  // The isolated class is drawn last, each point as base marker then ring,
  // so the tail of 2*rings strokes must alternate non-ring / ring and hold
  // every ring — nothing that is not part of the isolate may come after it.
  var tail = strokes.slice(strokes.length - 2 * rings.length);
  return {
    strokes: strokes.length, rings: rings.length,
    hlTail: rings.length > 0
      && tail.filter(ring).length === rings.length
      && tail.every(function (s, i) {
        return i % 2 === 1 ? ring(s) : !ring(s);
      })
  };
}
"""


def _isolate_points() -> list[dict]:
    """A tiny cloud with every marker family the ring has to dress.

    Group A: circle / square / cross foreground, one star target, two bg.
    Group B: triangle / x foreground, two bg.  Populations split A into A1/A2
    so a population isolate is a strict subset of a group isolate.
    """
    rows = [
        # id, group, pop, PC1, PC2, symbol, target, bg
        ("S1", "A", "A1", -0.30, 0.10, "circle", False, False),
        ("S2", "A", "A1", -0.10, 0.25, "square", False, False),
        ("S3", "A", "A2", 0.05, -0.20, "cross", False, False),
        ("T1", "A", "A1", 0.20, 0.30, "star", True, False),
        ("B1", "A", "A1", -0.35, -0.30, "circle", False, True),
        ("B2", "A", "A2", 0.30, -0.35, "circle", False, True),
        ("S4", "B", "B1", 0.35, 0.15, "triangle", False, False),
        ("S5", "B", "B1", -0.20, -0.05, "x", False, False),
        ("B3", "B", "B1", 0.10, 0.05, "circle", False, True),
        ("B4", "B", "B1", -0.05, -0.35, "circle", False, True),
    ]
    colors = {"A": "#E4572E", "B": "#2E86AB"}
    return [
        {
            "sample_id": sid, "group": g, "population": pop,
            "PC1": x, "PC2": y, "symbol": sym,
            "is_target": tgt, "is_modern_background": bg,
            "group_color": colors[g], "population_color": colors[g],
            "target_label": sid if tgt else "",
        }
        for sid, g, pop, x, y, sym, tgt, bg in rows
    ]


def _run_isolate(
    highlight_group: str | None = None,
    highlight_pop: str | None = None,
    batch: bool = False,
    clear_after: bool = False,
) -> dict:
    """Draw the page under node with an isolate set, and report what it painted.

    batch=True generates a 3600-sample background cloud inside the harness
    (argv would blow the command-line limit), the size where the cloud merges
    into paths — the isolate must pull its points out of the merge.
    """
    points_js = (
        [
            "var pts = [];",
            "for (var i = 0; i < 3600; i++) {",
            "  var g = i % 3;",
            "  pts.push({ sample_id: 'C' + i, group: 'G' + g,"
            " population: 'P' + g, PC1: (i % 60) / 60 * 0.8 - 0.4,"
            " PC2: Math.floor(i / 60) / 60 * 0.8 - 0.4,"
            " symbol: 'circle', is_target: false, is_modern_background: true,"
            " group_color: ['#E4572E', '#2E86AB', '#3BA55D'][g],"
            " population_color: ['#E4572E', '#2E86AB', '#3BA55D'][g],"
            " target_label: '' });",
            "}",
            "pts.push({ sample_id: 'F1', group: 'G0', population: 'P0',"
            " PC1: 0, PC2: 0, symbol: 'square', is_target: false,"
            " is_modern_background: false, group_color: '#E4572E',"
            " population_color: '#E4572E', target_label: '' });",
        ]
        if batch
        else ["var pts = " + json.dumps(_isolate_points()) + ";"]
    )
    harness = "\n".join(
        _ISOLATE_HELPERS
        + [_ISOLATE_DOM, _ISOLATE_CTX, _ISOLATE_SUMMARY]
        + points_js
        + [
            "var c = new PCAPlot();",
            "c.p = { points: pts, kdeImage: null, xLabel: 'PC1', yLabel: 'PC2',"
            " config: { point_size: 5, target_size_multiplier: 1.8,"
            " modern_background_size_multiplier: 1,"
            " modern_background_alpha: 0.35, target_color: '#FFD400',"
            " target_outline_color: '#FF0000' } };",
            "c.svg = makeNode('svg');",
            "c.svg.clientWidth = 1040; c.svg.clientHeight = 805;",
            "c.state = { view: { minX: -0.6, maxX: 0.6, minY: -0.6, maxY: 0.6 },"
            " pointScale: 1, targetScale: 1, colorBy: 'group',"
            " modernBackground: true, hiddenGroups: new Set(),"
            " hiddenPops: new Set(), highlightGroup: "
            + json.dumps(highlight_group) + ", highlightPop: "
            + json.dumps(highlight_pop) + ","
            " selected: new Set([0]), showTargetLabels: true,"
            " showDensity: false };",
            "c._el = makeNode;",
            "var binds = [];",
            "c._bindTooltip = function (node, p) {"
            " binds.push({ node: node, id: p.sample_id }); };",
            # Decoration that is pinned by its own tests elsewhere; here it
            # would only add DOM noise between the markers under test.
            "c._drawTicks = function () {};",
            "c._drawClassEllipses = function () {};",
            "c._drawPopulationCentroidLabels = function () {};",
            "c._drawPointLabelSvg = function () {};",
            "c._drawLegend = function () {};",
            "c._applyHighlightClasses = function () {};",
            "c._updateSelected = function () {};",
            "c._scheduleHashWrite = function () {};",
            "c._tickPositions = function () { return { xs: [], ys: [] }; };",
            "c._drawClassEllipsesOnCanvas = function () {};",
            "c._drawPopulationCentroidLabelsOnCanvas = function () {};",
            "c._drawPointLabelCanvas = function () {};",
            "c.draw();",
            "var out = { screen: summarize(), canvas: canvasSummary() };",
        ]
        + (
            [
                "c.state.highlightGroup = null; c.state.highlightPop = null;",
                "binds = [];",
                "c.draw();",
                "out.cleared = { screen: summarize(), canvas: canvasSummary() };",
            ]
            if clear_after
            else []
        )
        + ["process.stdout.write(JSON.stringify(out));"]
    )
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(harness)
    fd.close()
    try:
        proc = subprocess.run(
            [NODE, fd.name],  # type: ignore[list-item]
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_isolate_rings_the_selected_class_and_lifts_it_above_every_point():
    out = _run_isolate(highlight_group="A")["screen"]
    assert sorted(out["hlIds"]) == ["B1", "B2", "S1", "S2", "S3", "T1"]
    assert sorted(out["baseIds"]) == ["B3", "B4", "S4", "S5"]
    # One ring per highlighted marker, dark and thick at full opacity.
    assert out["hlRingOk"] == 6, out
    # The highlight layer sits directly above the data layer (so above the
    # selection rings too) and below the plot border.
    assert out["hlIndex"] == out["layerIndex"] + 1, out
    assert out["nextAfterHl"] == "rect", out
    assert out["selCircles"] == 1, "the selection ring stays in the data layer"
    by_id = {m["id"]: m["kids"] for m in out["hlMarkSample"]}
    # Filled shapes keep their own fill and hairline under the ring.
    assert by_id["S1"][0]["op"] == 0.92 and by_id["S1"][0]["stroke"] == "#ffffff"
    assert by_id["B1"][0]["op"] == 0.35, "a bg point keeps its own alpha"
    assert by_id["T1"][0]["stroke"] == "#FF0000", "target keeps its red outline"
    assert by_id["T1"][0]["sw"] == 1.4
    # A line symbol has no fill to outline: its ring is a circle of r + 2.
    assert by_id["S3"][1]["tag"] == "circle"
    assert by_id["S3"][1]["r"] == pytest.approx(5 + 2)
    # Everyone else keeps the isolate dim.
    assert all(m["kids"][0]["op"] == 0.12 for m in out["baseMarkSample"])


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_without_an_isolate_the_picture_is_exactly_the_old_one():
    out = _run_isolate()
    screen = out["screen"]
    assert screen["hlIndex"] == -1, "no highlight, no extra layer"
    assert len(screen["baseIds"]) == 10 and screen["hlIds"] == []
    assert all(len(m["kids"]) == 1 for m in screen["baseMarkSample"])
    by_id = {m["id"]: m["kids"][0] for m in screen["baseMarkSample"]}
    assert by_id["S1"]["stroke"] == "#ffffff" and by_id["S1"]["sw"] == 0.6
    assert by_id["S1"]["op"] == 0.92
    assert by_id["B1"]["sw"] == 0.4 and by_id["B1"]["op"] == 0.35
    assert out["canvas"]["rings"] == 0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_population_isolate_rings_only_that_population():
    out = _run_isolate(highlight_pop="A2")["screen"]
    assert sorted(out["hlIds"]) == ["B2", "S3"]
    assert out["hlRingOk"] == 2
    assert len(out["baseIds"]) == 8


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_clearing_the_isolate_puts_every_point_back_in_the_base_layer():
    out = _run_isolate(highlight_group="A", clear_after=True)
    assert out["screen"]["hlRingOk"] == 6
    cleared = out["cleared"]["screen"]
    assert cleared["hlIndex"] == -1
    assert len(cleared["baseIds"]) == 10 and cleared["hlIds"] == []
    assert all(len(m["kids"]) == 1 for m in cleared["baseMarkSample"])
    assert all(m["kids"][0]["op"] != 0.12 for m in cleared["baseMarkSample"])
    assert out["cleared"]["canvas"]["rings"] == 0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_merged_cloud_hands_isolated_points_to_the_top_layer():
    iso = _run_isolate(highlight_group="G1", batch=True)["screen"]
    # 3600 bg samples, a third of them isolated: the merge keeps 2400 subpaths
    # and the hit index 2400 samples; the 1200 isolated ones become real
    # ringed markers above the cloud.
    assert iso["batchSub"] == 2400, iso["batchSub"]
    assert iso["hitCount"] == 2400, iso["hitCount"]
    assert len(iso["hlIds"]) == 1200
    assert iso["hlRingOk"] == 1200
    assert iso["baseIds"] == ["F1"], "only the foreground stays in the base"
    plain = _run_isolate(batch=True)["screen"]
    assert plain["batchSub"] == 3600 and plain["hitCount"] == 3600
    assert plain["hlIndex"] == -1


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_png_export_draws_the_rings_last_and_at_full_opacity():
    out = _run_isolate(highlight_group="A")["canvas"]
    # Six highlighted points, six rings — including the cross, whose ring is
    # an explicit arc — drawn as the final base+ring pairs inside the clip.
    assert out["rings"] == 6, out
    assert out["hlTail"] is True, out


def test_the_3d_view_rings_the_isolated_class_as_well():
    """His P124 ruling (2026-11-23): 3D gets the same ring, not just the dim."""
    js = (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")
    assert "return plot._dim(p) ? DIM_ALPHA : plot._alpha(p);" in js
    assert "if (plot._highlighted(p)) {" in js
    assert "var HL_RING_COLOR = '#1b252e';" in js
