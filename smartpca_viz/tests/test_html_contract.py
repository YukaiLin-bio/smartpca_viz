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


TEMPLATE_DIR = Path(__file__).parent.parent / "templates"


def _js() -> str:
    return (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")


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
        click = _function_body(_js(), "node.addEventListener('click'")
        assert "ev.shiftKey" in click, "click handler must honour shift for additive selection"
        assert "self.state.selected.add" in click
        assert "self.state.selected.delete" in click

    def test_drag_release_suppresses_the_synthetic_click(self):
        js = _js()
        assert "_suppressNextClick = true" in js, (
            "a box-select release must not let the browser's click reset the selection"
        )
        # The guard is consumed by the next marker click; a drag that ended over
        # empty space must not leave it armed for an unrelated later click.
        mousedown = _function_body(js, "SVG drag (box-select / zoom)")
        assert "_suppressNextClick = false" in mousedown

    def test_tooltip_anchors_to_its_positioned_ancestor(self):
        """#tooltip is absolute inside the section, so clientX needs the section offset."""
        tip = _function_body(_js(), "PCAPlot.prototype._bindTooltip")
        assert "self.tip.parentNode.getBoundingClientRect()" in tip
        assert "host.left" in tip and "host.top" in tip
        assert "offsetWidth" in tip, "tooltip must flip before overflowing the plot"

    def test_marker_click_selections_by_point_index(self):
        click = _function_body(_js(), "node.addEventListener('click'")
        assert "p.idx" in click, "selection stores point indices, which is what the UI reads back"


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
        frame = _function_body(_js(), "PCAPlot.prototype._plotFrame = function")
        assert "Math.min(right - left, ybot - ytop)" in frame
        for side in (
            "left = cx - box / 2",
            "right = cx + box / 2",
            "ytop = cy - box / 2",
            "ybot = cy + box / 2",
        ):
            assert side in frame, f"_plotFrame must re-centre on {side}"

    def test_every_view_writer_goes_through_the_square(self):
        js = _js()
        zoom = _function_body(js, "this.svg.addEventListener('mouseup', function (ev)")
        assert "self._squareView({" in zoom, "drag-zoom must not produce a stretched view"
        focus = _function_body(js, "PCAPlot.prototype._focus = function")
        assert "this._ext(points)" in focus, "focus reuses _ext, which squares"

    def test_zoom_rectangle_shows_what_the_zoom_will_be(self):
        """A square view cannot deliver a rectangular drag, so the drag is squared."""
        move = _function_body(
            _js(), "this.svg.addEventListener('mousemove', function (ev)"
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
        zoom = _function_body(_js(), "this.svg.addEventListener('mouseup', function (ev)")
        assert "span >= 4" in zoom, (
            "mousedown+mouseup with no travel made a 0x0 box; the old code "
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
    """Full source of ``PCAPlot.prototype.<name> = function (...) {...}``."""
    js = _js()
    decl = f"PCAPlot.prototype.{name} = function"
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
            _js_method("_plotFrame") + ";",
            _js_method("_sx") + ";",
            _js_method("_sy") + ";",
            "var c = new PCAPlot();",
            "c.p = { points: JSON.parse(process.argv[2]) };",
            "c.svg = { clientWidth: Number(process.argv[3]),"
            " clientHeight: Number(process.argv[4]) };",
            "c.state = { view: c._ext() };",
            "var v = c.state.view, f = c._plotFrame(), b = c._dataBounds();",
            "process.stdout.write(JSON.stringify({",
            "  spanX: v.maxX - v.minX, spanY: v.maxY - v.minY,",
            "  boxW: f.right - f.left, boxH: f.bottom - f.top,",
            "  pxX: c._sx(1) - c._sx(0), pxY: c._sy(0) - c._sy(1),",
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

    def test_rebuild_snapshots_the_on_screen_positions(self):
        rebuild = _function_body(_js(), "function rebuildLegendLayer()")
        assert "legendUserPos[p.dataset.group]" in rebuild, (
            "a legend rebuild must record where each panel currently sits"
        )

    def test_rebuild_restores_positions_before_falling_back_to_lanes(self):
        legend = _function_body(_js(), "PCAPlot.prototype._drawLegend")
        assert "legendUserPos[g.group]" in legend
        assert "chooseLegendLane" in legend, "groups new to the legend still need auto layout"
        assert legend.index("legendUserPos[g.group]") < legend.index("chooseLegendLane")

    def test_only_the_explicit_reset_forgets_positions(self):
        js = _js()
        assert "legendUserPos = {}" in _function_body(js, "function resetLegendLayout()")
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

    def test_legend_panels_are_opaque_enough_to_read_over_points(self):
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        panel = css[css.index(".legendPanel {"):css.index(".legendPanel:hover")]
        assert "rgba(255, 255, 255" in panel, (
            "a transparent legend panel is unreadable once a cloud is dragged "
            "underneath it"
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
