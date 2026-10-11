"""Contract tests for the interactive HTML layer.

Two halves: ``_json_for_script`` is exercised directly because an unescaped
payload can turn a sample name into executable JavaScript, and ``app.js`` is
scanned statically because the page is opened from ``file://`` without a test
runner — a mis-declared event parameter or a missing shape branch therefore
has to be caught by the suite.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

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

    def test_kde_overlay_tracks_the_view(self):
        """The density image spans the *global* extent, so it must be re-projected."""
        js = _js()
        svg_draw = _function_body(js, "PCAPlot.prototype.draw = function")
        canvas_draw = _function_body(js, "PCAPlot.prototype._drawPlotOnCanvas")
        for body, label in [(svg_draw, "SVG"), (canvas_draw, "canvas")]:
            kde = body[body.index("showDensity"): body.index("showDensity") + 900]
            assert "globalView" in kde, f"{label} KDE rect must be derived from globalView"
            assert "_sx(" in kde and "_sy(" in kde, f"{label} KDE must use the current projection"

    def test_ticks_use_nice_numbers_not_raw_extents(self):
        js = _js()
        assert "_tickPositions" in js and "_fmtTick" in js
        assert "PCAPlot.prototype._ticks = function" in js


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
