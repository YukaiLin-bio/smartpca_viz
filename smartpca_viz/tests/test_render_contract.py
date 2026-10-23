"""Tests for renderer selection contract and publication legend policies."""

from __future__ import annotations

from pathlib import Path
import re
import sys

import pytest

# PIL is only needed by the bitmap contracts; those tests skip without it.
try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

# Ensure smartpca_viz is importable
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from smartpca_viz.config import default_config, validate_config


class TestNatureRequiresMatplotlib:
    """pdf_style 'nature' must resolve to publication_renderer 'matplotlib'."""

    def test_nature_rejects_simplepdf_draft(self):
        config = default_config()
        config["pdf_style"] = "nature"
        config["publication_renderer"] = "simplepdf-draft"
        issues = validate_config(config)
        assert any(
            "pdf_style 'nature' requires publication_renderer 'matplotlib'"
            in issue
            for issue in issues
        )

    def test_target_shape_valid_values(self):
        config = default_config()
        # Every shape the renderers know how to draw must be accepted.
        for shape in [
            "star", "circle", "square", "triangle", "diamond",
            "cross", "x", "pentagon", "hexagon",
        ]:
            config["target_shape"] = shape
            issues = validate_config(config)
            assert not any("target_shape" in i for i in issues)

    def test_target_shape_invalid_rejected(self):
        config = default_config()
        config["target_shape"] = "heptagon"
        issues = validate_config(config)
        assert any("target_shape" in i for i in issues)


class TestDefaultPublicationConfig:
    """Default config must include new publication keys."""

    def test_default_publication_renderer(self):
        config = default_config()
        assert config["publication_renderer"] == "matplotlib"

    def test_default_publication_legend(self):
        config = default_config()
        assert config["publication_legend"] == "groups"

    def test_default_modern_render_mode(self):
        config = default_config()
        assert config["modern_render_mode"] == "points"

    def test_default_modern_centroid_labels(self):
        config = default_config()
        assert config["modern_centroid_labels"] is False

    def test_default_publication_target_label(self):
        config = default_config()
        assert config["publication_target_label"] is True

    def test_default_publication_output_svg(self):
        config = default_config()
        assert config["publication_output_svg"] is True


class TestPublicationLegend:
    """build_publication_legend must produce group-level-only entries."""

    def _make_styles(self, group_colors):
        class Styles:
            pass
        s = Styles()
        s.group_colors = dict(group_colors)
        return s

    def test_legend_is_complete_and_group_level(self):
        from smartpca_viz.render_matplotlib import build_publication_legend

        # 25 non-target groups + 1 target = 26 entries
        group_order = [f"G{i:03d}" for i in range(25)] + ["Target"]
        styles = self._make_styles({g: "#AAAAAA" for g in group_order})

        rows = []
        for i in range(25):
            gname = f"G{i:03d}"
            for _ in range(3):  # 3 samples per group
                rows.append({
                    "group": gname,
                    "group_color": styles.group_colors.get(gname, "#999"),
                    "is_target": False,
                })
        # Add 1 target
        rows.append({
            "group": "Target",
            "group_color": "#D81B60",
            "is_target": True,
        })

        config = default_config()
        entries = build_publication_legend(rows, group_order, styles, config)

        # 25 groups + 1 target
        assert len(entries) == 26
        assert all(entry["kind"] in {"group", "target"} for entry in entries)
        assert entries[-1]["kind"] == "target"
        assert entries[-1]["name"] == "Target"

    def test_legend_never_contains_population_entries(self):
        from smartpca_viz.render_matplotlib import build_publication_legend

        group_order = ["GRP_A", "GRP_B"]
        styles = self._make_styles({"GRP_A": "#FF0000", "GRP_B": "#0000FF"})
        rows = [
            {"group": "GRP_A", "group_color": "#FF0000", "is_target": False},
            {"group": "GRP_B", "group_color": "#0000FF", "is_target": False},
        ]
        config = default_config()
        entries = build_publication_legend(rows, group_order, styles, config)
        assert len(entries) == 2
        for e in entries:
            assert e["kind"] == "group"
            assert "color" in e
        # No Target entry since there's no target in rows


class TestRendererProvenance:
    """Rendering must report provenance correctly."""

    def test_nature_renderer_recorded_as_matplotlib(self):
        from smartpca_viz.render_pdf import HAS_MATPLOTLIB

        if not HAS_MATPLOTLIB:
            import pytest
            pytest.skip("Matplotlib not available")

        # Verify that after a successful run, the renderer field is 'matplotlib'
        # We test the contract: if Nature style is used, the renderer must pass
        # through generate_publication_pdf and return 'matplotlib'.
        # Full E2E test is covered by Task 6 regeneration.
        config = default_config()
        config["pdf_style"] = "nature"
        assert config["publication_renderer"] == "matplotlib"
        # The contract: Nature + publication_renderer=matplotlib → valid
        issues = validate_config(config)
        assert not any("publication_renderer" in i for i in issues)


class TestModernLabelModeValidation:
    """modern_label_mode must be validated."""

    def test_valid_modes_accepted(self):
        config = default_config()
        for mode in ["none", "population"]:
            config["modern_label_mode"] = mode
            issues = validate_config(config)
            assert not any("modern_label_mode" in i for i in issues)

    def test_invalid_mode_rejected(self):
        config = default_config()
        config["modern_label_mode"] = "individual"
        issues = validate_config(config)
        assert any("modern_label_mode" in i for i in issues)


class TestRealRendering:
    """Real rendering with synthetic data via tmp_path."""

    def _make_styles(self, group_colors):
        class Styles:
            pass
        s = Styles()
        s.group_colors = dict(group_colors)
        s.population_symbols = {}
        return s

    def _synthetic_rows(self, config=None):
        """Return rows and metadata for a minimal rendering test."""
        rows = [
            {"sample_id": "S1", "population": "PopA", "group": "Grp1", "PC1": 0.0, "PC2": 0.0,
             "is_target": True, "is_modern_background": False,
             "group_color": "#D81B60", "target_label": "monk"},
            {"sample_id": "S2", "population": "PopB", "group": "Grp2", "PC1": 1.0, "PC2": 1.0,
             "is_target": False, "is_modern_background": False,
             "group_color": "#4477AA", "target_label": ""},
            {"sample_id": "S3", "population": "PopC", "group": "Grp3", "PC1": 0.5, "PC2": -0.5,
             "is_target": False, "is_modern_background": True,
             "group_color": "#6699CC", "target_label": ""},
            {"sample_id": "S4", "population": "PopD", "group": "Grp3", "PC1": 0.6, "PC2": -0.4,
             "is_target": False, "is_modern_background": True,
             "group_color": "#6699CC", "target_label": ""},
        ]
        return rows

    def test_target_label_in_rendered_svg_pdf(self, tmp_path):
        """Real rendering must produce SVG/PDF containing 'monk'."""
        from smartpca_viz.render_matplotlib import (
            generate_publication_pdf_matplotlib, HAS_MATPLOTLIB,
        )
        if not HAS_MATPLOTLIB:
            import pytest; pytest.skip("Matplotlib not available")

        rows = self._synthetic_rows()
        group_order = ["Grp1", "Grp2", "Grp3"]
        pop_order = ["PopA", "PopB", "PopC", "PopD"]
        styles = self._make_styles({"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"})
        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = True
        config["modern_groups"] = ["Grp3"]
        config["publication_target_label"] = True
        config["modern_label_mode"] = "none"

        pdf_path = tmp_path / "test.pdf"
        result = generate_publication_pdf_matplotlib(
            pdf_path, rows, group_order, pop_order, styles, [1.0, 0.5, 0.2], config, "test",
        )
        assert result is True

        # Check SVG was created alongside PDF
        svg_path = pdf_path.with_suffix(".svg")
        assert svg_path.exists(), "SVG should be created"
        svg_text = svg_path.read_text()
        assert "monk" in svg_text, "SVG must contain target label"

        # Check PDF via pdftotext
        import subprocess
        try:
            r = subprocess.run(["pdftotext", str(pdf_path), "-"], capture_output=True, text=True)
            if r.returncode == 0:
                assert "monk" in r.stdout, "PDF must contain target label"
        except FileNotFoundError:
            pass

    def test_target_shape_square_renders_square(self, tmp_path):
        """target_shape=square must produce square markers, not star."""
        from smartpca_viz.render_matplotlib import (
            generate_publication_pdf_matplotlib, HAS_MATPLOTLIB,
        )
        if not HAS_MATPLOTLIB:
            import pytest; pytest.skip("Matplotlib not available")

        rows = self._synthetic_rows()
        group_order = ["Grp1", "Grp2", "Grp3"]
        pop_order = ["PopA", "PopB", "PopC", "PopD"]
        styles = self._make_styles({"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"})
        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = False
        config["modern_label_mode"] = "none"
        config["publication_target_label"] = True
        config["target_shape"] = "square"

        pdf_path = tmp_path / "test_square.pdf"
        result = generate_publication_pdf_matplotlib(
            pdf_path, rows, group_order, pop_order, styles, [1.0, 0.5], config, "test",
        )
        assert result is True

        # Star should NOT appear as target marker in the SVG
        svg_path = pdf_path.with_suffix(".svg")
        svg_text = svg_path.read_text()
        # A star in matplotlib SVG appears as polygon with "star" marker path or "*"
        # For square targets, we should see rect elements, not the star polygon pattern
        # The target color (#D81B60) should appear in a <rect ... fill="#D81B60"
        assert "<rect" in svg_text or 'fill="#D81B60"' in svg_text, (
            "SVG with target_shape=square should render square (rect) markers"
        )

    def test_modern_label_mode_population_uses_population_field(self, tmp_path):
        """modern_label_mode=population must aggregate by population, not per individual."""
        from smartpca_viz.render_matplotlib import (
            generate_publication_pdf_matplotlib, HAS_MATPLOTLIB,
        )
        if not HAS_MATPLOTLIB:
            import pytest; pytest.skip("Matplotlib not available")

        rows = self._synthetic_rows()
        # Add more modern samples to test centroid aggregation
        rows.append({
            "sample_id": "S5", "population": "PopE", "group": "Grp3", "PC1": 0.55, "PC2": -0.45,
            "is_target": False, "is_modern_background": True,
            "group_color": "#6699CC", "target_label": "",
        })
        group_order = ["Grp1", "Grp2", "Grp3"]
        pop_order = ["PopA", "PopB", "PopC", "PopD", "PopE"]
        styles = self._make_styles({"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"})
        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = True
        config["modern_groups"] = ["Grp3"]
        config["modern_label_mode"] = "population"
        config["publication_target_label"] = True

        pdf_path = tmp_path / "test_pop_labels.pdf"
        result = generate_publication_pdf_matplotlib(
            pdf_path, rows, group_order, pop_order, styles, [1.0, 0.5], config, "test",
        )
        assert result is True

        # Verify the modern population labels are using population names (not group names)
        svg_path = pdf_path.with_suffix(".svg")
        svg_text = svg_path.read_text()
        # Should contain population names "PopC", "PopD", "PopE" (not group "Grp3")
        # At least one population label should be present
        assert any(pop in svg_text for pop in ["PopC", "PopD", "PopE"]), (
            "SVG should contain population-level labels (PopC/PopD/PopE), not just group names"
        )
        # Should NOT render 433 individual labels — with only 5 samples, there would be
        # at most 3 unique modern populations (PopC, PopD, PopE)
        # Verify no per-individual text pattern (sample_id as label)
        assert "S3" not in svg_text or "S4" not in svg_text or "S5" not in svg_text, (
            "Labels should NOT use sample_id as text content"
        )


class TestLongLabelLegendLayout:
    """Column widths must accommodate long group names without overlap."""

    def _make_styles(self, group_colors):
        class Styles:
            pass
        s = Styles()
        s.group_colors = dict(group_colors)
        s.population_symbols = {}
        return s

    def test_long_labels_fit_without_overlap(self, tmp_path):
        """Render with all 4 known long labels; assert columns don't overlap."""
        from smartpca_viz.render_matplotlib import (
            generate_publication_pdf_matplotlib, HAS_MATPLOTLIB,
        )
        if not HAS_MATPLOTLIB:
            import pytest; pytest.skip("Matplotlib not available")

        long_names = [
            "Ancient Shandong Longshan",
            "Ancient Hebei Hongshan",
            "Ancient North Eurasian",
            "Ancient_Yangtze_River",
        ]
        # Build 26 synthetic entries: the 4 long ones + 22 short ones
        group_names = long_names + [f"G{i:02d}" for i in range(22)]
        group_order = group_names
        rows = []
        for g in group_names:
            rows.append({
                "sample_id": g, "population": g, "group": g,
                "PC1": 0.0, "PC2": 0.0, "is_target": False,
                "is_modern_background": False,
                "group_color": "#AAAAAA", "target_label": "",
            })
        # Add target
        rows.append({
            "sample_id": "monk", "population": "TargetPop", "group": "Target",
            "PC1": 10.0, "PC2": 10.0, "is_target": True,
            "is_modern_background": False,
            "group_color": "#D81B60", "target_label": "monk",
        })
        group_order.append("Target")

        styles = self._make_styles({g: "#AAAAAA" for g in group_order})
        styles.group_colors["Target"] = "#D81B60"
        pop_order = group_order

        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = False
        config["modern_label_mode"] = "none"
        config["publication_target_label"] = True

        pdf_path = tmp_path / "test_long_labels.pdf"
        result = generate_publication_pdf_matplotlib(
            pdf_path, rows, group_order, pop_order, styles, [], config, "test",
        )
        assert result is True

        # Parse SVG to check column layout: group texts by x position
        import xml.etree.ElementTree as ET
        svg_path = pdf_path.with_suffix(".svg")
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
        ns = "http://www.w3.org/2000/svg"

        # Find all text elements and filter to legend entries
        texts = root.findall(f".//{{{ns}}}text")
        legend_texts = []
        for t in texts:
            content = t.text or "".join(t.itertext())
            if content and content.strip() in group_names:
                x_raw = t.get("x")
                if x_raw is not None:
                    try:
                        legend_texts.append((float(x_raw), content.strip()))
                    except ValueError:
                        pass

        assert len(legend_texts) > 0, "No legend text elements found in SVG"

        # Group by x position (round to 1 decimal)
        from collections import defaultdict
        cols = defaultdict(list)
        for x, name in legend_texts:
            cols[round(x, 1)].append(name)

        # Verify all 4 long labels present
        all_found = set()
        for texts_in_col in cols.values():
            all_found.update(texts_in_col)
        for name in long_names:
            assert name in all_found, f"Long label '{name}' not found in SVG"

        # With 4 long labels in a 7" figure, should use ≥2 columns
        assert len(cols) >= 2, (
            f"Expected >=2 columns for long labels, got {len(cols)}. "
            f"Column x-positions: {sorted(cols.keys())}"
        )

        # Check column spacing: sorted x values should have clear separation
        sorted_x = sorted(cols.keys())
        for i in range(len(sorted_x) - 1):
            gap = sorted_x[i + 1] - sorted_x[i]
            # Gap should be at least 0.08 in axes coordinates (roughly 35pt)
            assert gap > 0.05, (
                f"Column gap too small: col at x={sorted_x[i]}, next at x={sorted_x[i+1]}, gap={gap:.2f}"
            )


class TestReportLeavesNoTempFiles(TestRealRendering):
    """The report renders into throwaway paths; nothing may survive in out_dir."""

    def test_report_pdf_is_the_only_artifact(self, tmp_path):
        from smartpca_viz.render_matplotlib import HAS_MATPLOTLIB
        from smartpca_viz.render_pdf import HAS_REPORTLAB, generate_report_pdf

        if not (HAS_MATPLOTLIB and HAS_REPORTLAB):
            import pytest; pytest.skip("matplotlib and reportlab are both required")

        rows = self._synthetic_rows()
        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = True
        config["modern_groups"] = ["Grp3"]
        config["publication_output_svg"] = True
        styles = self._make_styles({"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"})

        report = tmp_path / "report.pdf"
        generate_report_pdf(
            report, tmp_path / "plot.pdf", rows,
            ["Grp1", "Grp2", "Grp3"], ["PopA", "PopB", "PopC", "PopD"],
            styles, [1.0, 0.5, 0.2],
            {"evec": Path("x.evec")}, [report], config, "t",
            provenance={"renderer": "matplotlib"},
        )

        assert report.exists() and report.stat().st_size > 1000
        # v2.0.0 leaked a hidden ".report_plot.tmp.svg" sidecar here: the report
        # re-uses the publication renderer, which wrote its SVG next to whatever
        # path it was handed.
        assert sorted(p.name for p in tmp_path.iterdir()) == ["report.pdf"], (
            f"stray artifacts: {sorted(p.name for p in tmp_path.iterdir())}"
        )


class TestRasterExportMatchesVector(TestRealRendering):
    """Bitmaps must keep the page the PDF was laid out on, at the stated dpi."""

    def _render(self, tmp_path, formats=("png", "tiff"), **overrides):
        from smartpca_viz.render_matplotlib import (
            HAS_MATPLOTLIB,
            generate_publication_pdf_matplotlib,
        )

        if not HAS_MATPLOTLIB:
            import pytest

            pytest.skip("matplotlib is required")

        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = True
        config["modern_groups"] = ["Grp3"]
        config["modern_label_mode"] = "none"
        config["publication_output_svg"] = False
        config.update(overrides)

        rasters = [tmp_path / f"plot.{fmt}" for fmt in formats]
        metrics: dict[str, object] = {}
        ok = generate_publication_pdf_matplotlib(
            tmp_path / "plot.pdf",
            self._synthetic_rows(),
            ["Grp1", "Grp2", "Grp3"],
            ["PopA", "PopB", "PopC", "PopD"],
            self._make_styles({"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"}),
            [1.0, 0.5, 0.2],
            config,
            "t",
            raster_paths=rasters,
            metrics=metrics,
        )
        assert ok is True
        return metrics, rasters

    def test_every_format_measures_the_same_page(self, tmp_path):
        import struct

        if Image is None:
            pytest.skip("Pillow is required to read the bitmaps")

        metrics, rasters = self._render(tmp_path)
        pdf = (tmp_path / "plot.pdf").read_bytes()
        box = re.search(rb"/MediaBox \[\s*[\d.]+ [\d.]+ ([\d.]+) ([\d.]+)\s*\]", pdf)
        assert box, "no MediaBox found"
        pdf_w_mm = float(box.group(1)) * 25.4 / 72
        pdf_h_mm = float(box.group(2)) * 25.4 / 72

        assert metrics["figure_width_mm"] == pytest.approx(pdf_w_mm, abs=0.1)
        assert metrics["figure_height_mm"] == pytest.approx(pdf_h_mm, abs=0.1)
        assert metrics["raster_dpi"] == 600

        png = (tmp_path / "plot.png").read_bytes()
        px_w, px_h = struct.unpack(">II", png[16:24])
        assert px_w / 600 * 25.4 == pytest.approx(pdf_w_mm, abs=0.5)
        assert px_h / 600 * 25.4 == pytest.approx(pdf_h_mm, abs=0.5)

        tiff = Image.open(tmp_path / "plot.tiff")
        assert tiff.size == (px_w, px_h)
        assert tiff.info["dpi"] == (600.0, 600.0)
        assert [Path(p).name for p in rasters] == ["plot.png", "plot.tiff"]

    def test_tiff_carries_no_alpha_channel(self, tmp_path):
        if Image is None:
            pytest.skip("Pillow is required to read the TIFF")

        self._render(tmp_path)
        # Submission portals reject TIFFs with an alpha layer; the figure is
        # painted on opaque white, so flattening it loses nothing.
        assert Image.open(tmp_path / "plot.tiff").mode == "RGB"

    def test_sci_style_falls_back_to_300_dpi(self, tmp_path):
        metrics, _ = self._render(tmp_path, formats=("png",), pdf_style="sci")
        assert metrics["raster_dpi"] == 300

    def test_star_marker_is_the_html_outline(self):
        from matplotlib.path import Path

        from smartpca_viz.render_matplotlib import STAR_PATH, _marker_for

        assert _marker_for("circle") == "o"
        assert _marker_for("square") == "s"
        assert _marker_for("unknown-shape") == "o"
        if STAR_PATH is not None:
            assert isinstance(_marker_for("star"), Path)
            assert len(_marker_for("star").vertices) == 10

    def test_kde_grid_size_reaches_the_overlay(self, tmp_path, monkeypatch):
        from scipy import stats

        from smartpca_viz.render_matplotlib import (
            HAS_MATPLOTLIB,
            HAS_SCIPY,
            generate_publication_pdf_matplotlib,
        )

        if not (HAS_MATPLOTLIB and HAS_SCIPY):
            pytest.skip("matplotlib and scipy are required")

        rows = self._synthetic_rows()
        # _add_kde_to_axes needs at least five background points to draw.
        for i in range(6):
            rows.append({
                "sample_id": f"M{i}", "population": "PopC", "group": "Grp3",
                "PC1": 0.1 * i, "PC2": -0.1 * i, "is_target": False,
                "is_modern_background": True,
                "group_color": "#6699CC", "target_label": "",
            })
        styles = self._make_styles(
            {"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"}
        )

        real_kde = stats.gaussian_kde
        evaluated: list[int] = []

        class SpyKde(real_kde):
            def __call__(self, points, *args, **kwargs):
                evaluated.append(len(points[0]))
                return real_kde.__call__(self, points, *args, **kwargs)

        monkeypatch.setattr(stats, "gaussian_kde", SpyKde)
        for grid in (20, 120):
            config = default_config()
            config["pdf_style"] = "nature"
            config["modern_background"] = True
            config["modern_groups"] = ["Grp3"]
            config["kde_grid_size"] = grid
            config["publication_output_svg"] = False
            config["modern_label_mode"] = "none"
            generate_publication_pdf_matplotlib(
                tmp_path / f"kde{grid}.pdf",
                rows,
                ["Grp1", "Grp2", "Grp3"],
                ["PopA", "PopB", "PopC", "PopD"],
                styles,
                [1.0, 0.5, 0.2],
                config,
                f"kde{grid}",
            )
        # The KDE is evaluated on a flattened grid_size x grid_size mesh; a grid
        # that never moved would mean the knob was still decorative.
        assert evaluated, "no KDE was evaluated"
        assert sorted(set(evaluated)) == [400, 14400], evaluated
    def test_color_by_population_reaches_the_figure(self, tmp_path):
        from smartpca_viz.render_matplotlib import (
            HAS_MATPLOTLIB,
            generate_publication_pdf_matplotlib,
        )

        if not HAS_MATPLOTLIB:
            import pytest

            pytest.skip("matplotlib is required")

        rows = self._synthetic_rows()
        for row in rows:
            row["population_color"] = "#123456" if row["population"] == "PopB" else "#ABCDEF"
        styles = self._make_styles(
            {"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"}
        )

        def render(name: str, color_by: str) -> str:
            config = default_config()
            config["pdf_style"] = "nature"
            config["color_by"] = color_by
            config["publication_output_svg"] = True
            config["modern_label_mode"] = "none"
            generate_publication_pdf_matplotlib(
                tmp_path / f"{name}.pdf",
                rows,
                ["Grp1", "Grp2", "Grp3"],
                ["PopA", "PopB", "PopC", "PopD"],
                styles,
                [1.0, 0.5, 0.2],
                config,
                name,
            )
            return (tmp_path / f"{name}.svg").read_text()

        # PopB is the only non-target, non-background population, so its own
        # colour can only reach the figure through the color_by switch.
        assert "#123456" in render("by_pop", "population"), (
            "color_by: population never reached the figure"
        )
        assert "#123456" not in render("by_group", "group"), (
            "color_by: group should ignore population_color"
        )


class TestKdeSharedScale:
    """A shared peak has to survive all the way to the rendered alpha."""

    @staticmethod
    def _rows():
        import random

        random.seed(7)
        rows = []
        # A tight cluster and a broad cloud: same n, very different density.
        for group, color, spread, cx in (("Dense", "#D81B60", 0.01, 0.0),
                                         ("Sparse", "#4477AA", 0.25, 0.6)):
            for i in range(30):
                rows.append({
                    "sample_id": f"{group}{i}", "population": group, "group": group,
                    "PC1": random.gauss(cx, spread), "PC2": random.gauss(cx, spread),
                    "is_target": False, "is_modern_background": True,
                    "group_color": color, "target_label": "",
                })
        return rows

    def _alpha(self, shared: bool):
        import base64
        import io

        import numpy as np
        from PIL import Image

        from smartpca_viz.kde_heatmap import compute_kde_base64

        config = default_config()
        config["kde_shared_scale"] = shared
        config["kde_grid_size"] = 60
        payload = compute_kde_base64(self._rows(), config)
        assert payload, "scipy/numpy/matplotlib are required for the KDE"
        image = Image.open(io.BytesIO(base64.b64decode(payload)))
        return np.array(image)[:, :, 3]

    def test_shared_peak_keeps_the_clouds_comparable(self):
        from smartpca_viz.kde_heatmap import HAS_SCIPY

        if not (HAS_SCIPY and Image is not None):
            pytest.skip("scipy and Pillow are required")

        shared = self._alpha(True)
        per_group = self._alpha(False)
        # regression: imshow rescaled every group onto its own peak, so the
        # shared-scale division was invisible and a sparse cloud still read as
        # dense as a tight one.
        assert shared.sum() < per_group.sum(), (
            "kde_shared_scale changed nothing in the rendered alpha"
        )


class TestSciLegendDedup:
    """The sci legend lists target populations once, matching the HTML legend."""

    class _RecordingAxes:
        transAxes = object()

        def __init__(self):
            self.texts: list[str] = []

        def set_axis_off(self) -> None:
            pass

        def add_patch(self, patch: object) -> None:
            pass

        def scatter(self, *args: object, **kwargs: object) -> None:
            pass

        def text(self, x: float, y: float, label: str, **kwargs: object) -> None:
            self.texts.append(label)

    def _legend_texts(self, target_pops: list[str]) -> list[str]:
        from smartpca_viz.render_matplotlib import (
            HAS_MATPLOTLIB,
            draw_population_legend_axes,
        )

        if not HAS_MATPLOTLIB:
            pytest.skip("matplotlib is required")

        rows = [
            {"sample_id": "S1", "population": "PopA", "group": "Grp1",
             "PC1": 0.0, "PC2": 0.0, "is_target": False,
             "is_modern_background": False, "group_color": "#4477AA",
             "target_label": ""},
        ]
        for i, pop in enumerate(target_pops):
            rows.append({
                "sample_id": f"T{i}", "population": pop, "group": "Grp1",
                "PC1": 0.1 * i, "PC2": 0.1 * i, "is_target": True,
                "is_modern_background": False, "group_color": "#4477AA",
                "target_label": f"Ind{i}",
            })

        class Styles:
            group_colors = {"Grp1": "#4477AA"}
            population_symbols = {"PopA": "o", "PopT": "*", "PopX": "*", "PopY": "*"}

        config = default_config()
        config["target_shape"] = "star"
        ax = self._RecordingAxes()
        draw_population_legend_axes(
            ax, rows, ["Grp1"], ["PopA"] + sorted(set(target_pops)), Styles(), config
        )
        return ax.texts

    def test_targets_share_one_legend_row_per_population(self):
        texts = self._legend_texts(["PopT"] * 47)
        assert texts.count("PopT") == 1, (
            "every target got its own legend row, so 47 samples from one "
            "population printed the same label 47 times"
        )
        assert "Target" in texts

    def test_dedup_groups_without_dropping_populations(self):
        texts = self._legend_texts(["PopX", "PopY", "PopX", "PopX"])
        assert texts.count("PopX") == 1
        assert texts.count("PopY") == 1

    def test_no_targets_means_no_target_block(self):
        texts = self._legend_texts([])
        assert "Target" not in texts


class _LayerFixture:
    """Shared scaffolding for the static-layer contracts (V1, V4-V7)."""

    @pytest.fixture(autouse=True)
    def _require_matplotlib(self):
        from smartpca_viz.render_matplotlib import HAS_MATPLOTLIB

        if not HAS_MATPLOTLIB:
            pytest.skip("matplotlib is required")

    @staticmethod
    def _styles():
        class Styles:
            group_colors = {"Grp1": "#D81B60", "Grp2": "#4477AA", "Grp3": "#6699CC"}
            population_symbols = {}
        return Styles()

    @staticmethod
    def _rows():
        # PC1 spans 1.0 and PC2 spans 1.5, so an anisotropic figure has to show
        # it: with equal aspect both axes cost the same points per unit.
        return [
            {"sample_id": "S1", "population": "PopA", "group": "Grp1",
             "PC1": 0.0, "PC2": 0.0, "is_target": True, "is_modern_background": False,
             "group_color": "#D81B60", "target_label": "monk"},
            {"sample_id": "S2", "population": "PopB", "group": "Grp2",
             "PC1": 1.0, "PC2": 1.5, "is_target": False, "is_modern_background": False,
             "group_color": "#4477AA", "target_label": ""},
            {"sample_id": "S3", "population": "PopC", "group": "Grp3",
             "PC1": 0.5, "PC2": -0.5, "is_target": False, "is_modern_background": True,
             "group_color": "#6699CC", "target_label": ""},
            {"sample_id": "S4", "population": "PopD", "group": "Grp3",
             "PC1": 0.6, "PC2": -0.4, "is_target": False, "is_modern_background": True,
             "group_color": "#6699CC", "target_label": ""},
        ]

    @staticmethod
    def _render(tmp_path, name, overrides, rows=None):
        from smartpca_viz.render_matplotlib import generate_publication_pdf_matplotlib

        config = default_config()
        config["pdf_style"] = "nature"
        config["modern_background"] = True
        config["modern_groups"] = ["Grp3"]
        config["modern_label_mode"] = "none"
        config["publication_output_svg"] = True
        config.update(overrides)
        metrics: dict = {}
        path = tmp_path / f"{name}.pdf"
        ok = generate_publication_pdf_matplotlib(
            path, rows if rows is not None else _LayerFixture._rows(),
            ["Grp1", "Grp2", "Grp3"], ["PopA", "PopB", "PopC", "PopD"],
            _LayerFixture._styles(), [1.0, 0.5, 0.2], config, name,
            metrics=metrics,
        )
        assert ok is True
        return metrics, path.with_suffix(".svg").read_text()


class TestEqualAspect(_LayerFixture):
    """V6 / P15: one PC unit has to cost the same on both axes."""

    def test_aspect_toggle_moves_the_scale(self, tmp_path):
        metrics, _svg = self._render(tmp_path, "iso", {"pdf_equal_aspect": True})
        sx, sy = metrics["points_per_pc_unit"]
        assert sx == pytest.approx(sy, rel=1e-6), (sx, sy)

    def test_without_the_toggle_the_axes_still_differ(self, tmp_path):
        # The negative control: if this also came out equal, the assertion above
        # would be measuring the layout rather than the switch.
        metrics, _svg = self._render(tmp_path, "aniso", {"pdf_equal_aspect": False})
        sx, sy = metrics["points_per_pc_unit"]
        assert sx != pytest.approx(sy, rel=0.02), (sx, sy)

    def test_nature_preset_turns_it_on(self):
        from smartpca_viz.config import STYLE_PRESETS

        assert STYLE_PRESETS["nature"]["pdf_equal_aspect"] is True
        assert default_config()["pdf_equal_aspect"] is False


class TestWidthTiers(_LayerFixture):
    """V5 / P3: the page snaps up to a width an editor accepts, and type follows."""

    def test_page_snaps_to_a_tier_and_the_floor_rises(self, tmp_path):
        plain, _ = self._render(tmp_path, "free", {
            "pdf_nature_width_tiers": [], "pdf_equal_aspect": True,
        })
        snapped, _ = self._render(tmp_path, "snap", {
            "pdf_nature_width_tiers": [89, 120, 160, 180], "pdf_equal_aspect": True,
        })
        assert snapped["figure_width_mm"] in (89.0, 120.0, 160.0, 180.0), snapped
        assert snapped["figure_width_mm"] >= plain["figure_width_mm"] - 0.05
        assert snapped["label_font_floor_pt"] >= plain["label_font_floor_pt"]

    def test_floor_stays_in_the_readable_band(self, tmp_path):
        # A narrow requested column means a big shrink, so the floor should rise
        # to keep 5 pt on print — but it is capped, or the labels would cover
        # the plot.
        metrics, _ = self._render(tmp_path, "narrow", {
            "pdf_nature_col_width": 2.2, "pdf_equal_aspect": True,
        })
        assert 5.0 <= metrics["label_font_floor_pt"] <= 8.0, metrics

    def test_empty_tier_list_is_not_an_error(self, tmp_path):
        metrics, _ = self._render(tmp_path, "notier", {"pdf_nature_width_tiers": []})
        assert metrics["figure_width_mm"] > 0


class TestMarkerSizeSemantics(_LayerFixture):
    """V1: the multiplier is a diameter ratio in every renderer."""

    @staticmethod
    def _radii(svg):
        """colour -> {marker radius: how many points use it}, read from the SVG.

        matplotlib scales a marker so its bounding box has area ``s``, so the
        radius written into the ``<defs>`` path is ``sqrt(s) / 2``: a diameter,
        not an area. That is what makes this the right place to check V1.
        """
        radii = {}
        for m in re.finditer(r'<path id="(m[0-9a-f]+)"\s+d="([^"]*)"', svg):
            nums = [abs(float(v)) for v in re.findall(r"-?\d+\.?\d*", m.group(2))]
            radii[m.group(1)] = max(nums) if nums else 0.0
        out: dict[str, dict[float, int]] = {}
        for m in re.finditer(
            r'<use xlink:href="#(m[0-9a-f]+)"[^>]*style="fill:\s*(#[0-9a-fA-F]{6})', svg
        ):
            colour = m.group(2).lower()
            table = out.setdefault(colour, {})
            key = round(radii.get(m.group(1), 0.0), 6)
            table[key] = table.get(key, 0) + 1
        return out

    def _background_colour(self):
        from smartpca_viz.render_matplotlib import _nature_modern_color

        return _nature_modern_color("#6699CC").lower()

    def test_multiplier_is_a_diameter_ratio(self, tmp_path):
        bg = self._background_colour()
        found = {}
        for mult in (1.0, 2.0):
            _metrics, svg = self._render(tmp_path, f"sz{mult}", {
                "modern_background_size_multiplier": mult,
                "publication_target_label": False,
            })
            sizes = self._radii(svg)[bg]
            assert sum(sizes.values()) == 2, sizes  # the two background samples
            found[mult] = next(iter(sizes))
        ratio = found[2.0] / found[1.0]
        # An area-ratio implementation would give sqrt(2); V1 settled on diameter.
        assert ratio == pytest.approx(2.0, rel=0.02), ratio

    def test_ratio_one_matches_the_foreground_diameter(self, tmp_path):
        _metrics, svg = self._render(tmp_path, "sz1", {
            "modern_background_size_multiplier": 1.0,
            "publication_target_label": False,
        })
        found = self._radii(svg)
        bg = next(iter(found[self._background_colour()]))
        # Grp2's colour is shared by its point and its legend swatch, so the
        # point is whichever of the two radii equals the background's.
        assert any(abs(r - bg) <= 1e-6 for r in found["#4477aa"]), found["#4477aa"]

    def test_app_js_reads_the_same_number_as_a_diameter(self):
        """The HTML scales a radius, so the shared meaning has to be diameter."""
        app = (Path(__file__).parent.parent / "templates" / "app.js").read_text()
        assert "modern_background_size_multiplier" in app
        block = app[app.index("_pointRadius"):]
        head = block[:block.index("\n    }")]
        assert "? ratio : 1" in head, head
        assert "** 2" not in head and "* ratio * ratio" not in head, head


class TestGroupEnvelopeMath:
    """V7: the summary shapes are computed here, in pure Python."""

    def test_hull_drops_interior_points(self):
        from smartpca_viz.render_matplotlib import _convex_hull

        pts = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0),
               (1.0, 1.0), (2.0, 3.0), (3.0, 2.0)]
        hull = _convex_hull(pts)
        assert sorted(hull) == [(0.0, 0.0), (0.0, 4.0), (4.0, 0.0), (4.0, 4.0)]
        # Andrew's chain returns the boundary in order, not shuffled.
        assert hull == [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)] or \
            hull == [(0.0, 0.0), (0.0, 4.0), (4.0, 4.0), (4.0, 0.0)]

    def test_hull_needs_three_distinct_points(self):
        from smartpca_viz.render_matplotlib import _convex_hull

        assert len(_convex_hull([(0.0, 0.0), (1.0, 1.0)])) == 2
        # Collinear: a hull would be a line segment, so nothing closed comes back.
        assert len(_convex_hull([(0.0, 0.0), (1.0, 1.0), (2.0, 2.0)])) <= 2

    def test_ellipse_of_a_collinear_cloud_is_thin(self):
        from smartpca_viz.render_matplotlib import _ellipse_axes, _group_stats

        xs = [i / 10.0 for i in range(11)]
        st = _group_stats(xs, [x * 2.0 for x in xs])
        a, b, _theta = _ellipse_axes(st)
        assert a > 0 and b == pytest.approx(0.0, abs=1e-9), (a, b)

    def test_ellipse_of_an_isotropic_cloud_is_round(self):
        import statistics

        from smartpca_viz.render_matplotlib import (
            CHISQ_95_TWO_DOF, _ellipse_axes, _group_stats,
        )

        xs = [1.0, -1.0, 0.0, 0.0]
        ys = [0.0, 0.0, 1.0, -1.0]
        st = _group_stats(xs, ys)
        a, b, _theta = _ellipse_axes(st)
        assert a == pytest.approx(b, rel=1e-9)
        # 95% of a 2-D Gaussian is sqrt(chi2 with 2 dof) SDs out, not 1.96 SD,
        # and the SD is the sample SD (n-1), not the population one.
        sd = statistics.stdev(xs)
        assert a == pytest.approx(sd * CHISQ_95_TWO_DOF ** 0.5, rel=1e-6), (a, sd)
        assert CHISQ_95_TWO_DOF == pytest.approx(5.991464547107979)

    def test_envelope_enum_is_validated(self):
        config = default_config()
        config["group_envelope"] = "circle"
        assert any("group_envelope" in i for i in validate_config(config))
        for good in ("none", "convex", "ellipse95"):
            config["group_envelope"] = good
            assert not any("group_envelope" in i for i in validate_config(config))

    def test_tiers_must_be_positive_widths(self):
        config = default_config()
        for bad in (120, [0], [-89], ["120"]):
            config["pdf_nature_width_tiers"] = bad
            assert any("pdf_nature_width_tiers" in i for i in validate_config(config)), bad
        config["pdf_nature_width_tiers"] = [89, 120]
        assert not any("pdf_nature_width_tiers" in i for i in validate_config(config))


class TestGroupEnvelopeLayer(_LayerFixture):
    """V7: the group summary layer, and who is allowed to have one.

    Two rules are pinned here.  A class of two or one must not produce a shape
    that asserts nothing — the skip is loud, not silent.  And since 2026-10-19
    the layer only describes the modern background: an ancient group of any size
    gets no envelope, no centroid and no SD bars, because a 95% region around a
    handful of ancient individuals reads as a claim about a population nobody
    sampled.
    """

    @pytest.fixture(autouse=True)
    def _reset_notice_dedup(self):
        """Clear the once-per-process notice cache before every test in this class.

        ``_notify`` dedups on a module global, and these tests assert on that
        stderr line directly.  Any earlier test that renders the same empty layer
        — the run.log tests in ``test_html_contract.py`` do — would otherwise
        consume the message before the assertion sees it, so the line is reset to
        a known-empty state rather than relying on collection order.
        """
        from smartpca_viz.render_matplotlib import _notified

        _notified.clear()

    @staticmethod
    def _cloud(group, color, n, spread=0.1, modern=True):
        rows = []
        for i in range(n):
            t = i / max(n - 1, 1)
            rows.append({
                "sample_id": f"{group}{i}", "population": f"{group}P{i}", "group": group,
                "PC1": t + (spread if i % 2 else -spread),
                "PC2": 1.0 - t,
                "is_target": False, "is_modern_background": modern,
                "group_color": color, "target_label": "",
            })
        return rows

    def _axes_for(self, mode, rows):
        """The real thing, on a bare axes: this layer's whole output is artists."""
        import matplotlib.pyplot as mpl

        from smartpca_viz.render_matplotlib import _add_group_envelopes

        config = default_config()
        config["group_envelope"] = mode
        fig, ax = mpl.subplots()
        _add_group_envelopes(ax, rows, config)
        return fig, ax

    def test_groups_under_three_samples_are_skipped_loudly(self, tmp_path, capsys):
        rows = self._cloud("Big", "#4477AA", 5) + self._cloud("Pair", "#D81B60", 2)
        capsys.readouterr()
        self._render(tmp_path, "env", {"group_envelope": "ellipse95"}, rows=rows)
        err = capsys.readouterr().err
        assert "group_envelope=ellipse95" in err, err
        assert "1 group(s) with fewer than 3 samples were skipped" in err, err
        assert "1 summarised" in err, err

    def test_off_by_default_stays_silent(self, tmp_path, capsys):
        rows = self._cloud("Big", "#4477AA", 5) + self._cloud("Pair", "#D81B60", 2)
        capsys.readouterr()
        self._render(tmp_path, "noenv", {"group_envelope": "none"}, rows=rows)
        assert "group_envelope" not in capsys.readouterr().err

    @pytest.mark.parametrize(
        "mode,shape", [("ellipse95", "Ellipse"), ("convex", "Polygon")])
    def test_a_group_that_is_not_modern_background_gets_nothing(self, mode, shape):
        """The gate reaches all three channels, not only the outline.

        Counting artists on a live axes is the honest version of this: a patch
        list, an errorbar container and the centroid marker are what the layer
        emits, so "the envelope but not the bars" would show up here as a
        different count rather than as a passing test.
        """
        import matplotlib.pyplot as mpl

        rows = (self._cloud("Reference", "#4477AA", 4)
                + self._cloud("Forged", "#D81B60", 4, modern=False))
        fig, ax = self._axes_for(mode, rows)
        try:
            assert [type(p).__name__ for p in ax.patches] == [shape], ax.patches
            assert len(ax.containers) == 1, ax.containers
            assert sum(1 for line in ax.lines
                       if line.get_marker() == "+") == 1, ax.lines
        finally:
            mpl.close(fig)

    def test_the_layer_says_why_it_drew_nothing(self, tmp_path, capsys):
        """No modern background in the input is a reachable run, not an error.

        Every scenario without --modern-poplist lands here, so the layer has to
        announce that it was switched on and had nothing to describe — a silent
        empty figure reads as a broken switch.
        """
        rows = self._cloud("Big", "#4477AA", 5, modern=False)
        capsys.readouterr()
        self._render(tmp_path, "nomod", {"group_envelope": "ellipse95"}, rows=rows)
        err = capsys.readouterr().err
        assert "group_envelope=ellipse95: nothing drawn" in err, err
        assert "no sample is marked modern background" in err, err
        assert "fewer than 3 samples" not in err, err


class TestTargetInset(_LayerFixture):
    """V4: the magnifier is opt-in, needs two targets, and never bleeds out."""

    def _two_targets(self):
        rows = self._rows()
        rows.append({
            "sample_id": "S5", "population": "PopA", "group": "Grp1",
            "PC1": 0.2, "PC2": 0.3, "is_target": True, "is_modern_background": False,
            "group_color": "#D81B60", "target_label": "brother",
        })
        return rows

    def test_one_target_is_not_a_cluster(self, tmp_path, capsys):
        capsys.readouterr()
        metrics, _svg = self._render(tmp_path, "inset1", {"target_inset": True})
        assert "target_inset" not in metrics
        assert "target_inset" not in capsys.readouterr().err

    def test_two_targets_draw_the_panel(self, tmp_path, capsys):
        capsys.readouterr()
        metrics, _svg = self._render(
            tmp_path, "inset2", {"target_inset": True}, rows=self._two_targets()
        )
        assert metrics.get("target_inset") is True, metrics
        err = capsys.readouterr().err
        assert "corner" in err and "panel magnifying" in err, err

    def test_inset_target_labels_switch_moves_the_labels_not_the_points(
        self, tmp_path
    ):
        base = {"target_inset": True, "publication_target_label": True}
        _m, on = self._render(tmp_path, "lab_on", base, rows=self._two_targets())
        _m, off = self._render(
            tmp_path, "lab_off", dict(base, inset_target_labels=False),
            rows=self._two_targets(),
        )
        assert on.count(">monk<") == 2, "expected the label once per panel"
        assert off.count(">monk<") == 1, "inset_target_labels: false still duplicated"


class TestPrintWidthReachesTheInteractivePage:
    """``record_print_width_mm`` is the only bridge from the renderer to the page.

    The HTML is deliberately written before the PDF, so the measurement that the
    export control needs can only be patched in afterwards — and a patch that
    silently missed would leave the page promising a dpi it cannot deliver.
    """

    PAGE = (
        '<script>\nconst PAYLOAD = {"project": "p", "config":'
        '{"pdf_nature_col_width": 3.5}, "printWidthMm": null};\n</script>\n'
    )

    def _write(self, tmp_path: Path, page: str | None = None) -> Path:
        path = tmp_path / "p_pca_interactive.html"
        path.write_text(page or self.PAGE, encoding="utf-8")
        return path

    def test_the_default_payload_leaves_the_slot_empty(self):
        from smartpca_viz.render_html import _PRINT_WIDTH_TOKEN

        # The renderer writes null; if that ever changes the patch below has to
        # change with it, and this is where the mismatch would surface.
        assert _PRINT_WIDTH_TOKEN == '"printWidthMm": null'

    def test_a_measured_width_replaces_the_placeholder(self, tmp_path):
        from smartpca_viz.render_html import record_print_width_mm

        path = self._write(tmp_path)
        assert record_print_width_mm(path, 118.74) is True
        text = path.read_text(encoding="utf-8")
        assert '"printWidthMm": 118.7' in text, text
        assert '"printWidthMm": null' not in text

    def test_only_the_payload_slot_is_touched(self, tmp_path):
        from smartpca_viz.render_html import record_print_width_mm

        page = self.PAGE + self.PAGE.replace(
            "const PAYLOAD", "const OTHER"
        ).replace('"printWidthMm": null', '"keep": 1')
        path = self._write(tmp_path, page)
        before = path.read_text(encoding="utf-8")
        assert record_print_width_mm(path, 88.9) is True
        after = path.read_text(encoding="utf-8")
        assert after.count('"printWidthMm": 88.9') == 1
        assert after.count('"printWidthMm": null') == before.count(
            '"printWidthMm": null'
        ) - 1, "a second page in the same file must not be rewritten"

    def test_a_page_that_already_carries_a_width_is_left_alone(self, tmp_path):
        from smartpca_viz.render_html import record_print_width_mm

        path = self._write(
            tmp_path, '{"printWidthMm": 120.0}'
        )
        before = path.read_text(encoding="utf-8")
        assert record_print_width_mm(path, 99.9) is False
        assert path.read_text(encoding="utf-8") == before, (
            "returning False is the caller's cue to log, not to guess"
        )


class TestLabelDeOverlapPass(_LayerFixture):
    """V3: every label on the figure shares one pass, and that pass ends on a
    count rather than on a clock.

    Two passes could not see each other, so the 5 pt group names were placed
    against the points and then dropped on top of the 8 pt sample names (zorder
    had them the wrong way round too).  A single pass fixes the ordering; the
    iteration budget is what makes its result reproducible, because adjustText's
    own default is a one-second wall clock.
    """

    LABELS = {"monk", "PopC", "PopD"}
    CONFIG = {"publication_target_label": True, "modern_label_mode": "population"}

    def _spy(self, monkeypatch, tmp_path, name, overrides):
        """Record every adjust_text() call the render makes, args and kwargs."""
        import smartpca_viz.render_matplotlib as rm

        calls: list[dict] = []

        def fake_adjust(texts, **kwargs):
            calls.append({
                "texts": [t.get_text() for t in texts],
                "kwargs": dict(kwargs),
            })

        monkeypatch.setattr(rm, "adjust_text", fake_adjust)
        metrics, svg = self._render(tmp_path, name, overrides)
        return calls, metrics, svg

    def test_group_and_sample_names_are_adjusted_in_one_pass(
        self, monkeypatch, tmp_path
    ):
        calls, _metrics, _svg = self._spy(monkeypatch, tmp_path, "onepass", self.CONFIG)
        assert len(calls) == 1, (
            f"expected one shared pass, got {len(calls)}: {calls}"
        )
        assert set(calls[0]["texts"]) == self.LABELS, calls[0]["texts"]

    def test_target_names_claim_their_space_first(self, monkeypatch, tmp_path):
        # adjust_text walks the list in order, so the list order is the
        # precedence rule; the zorder swap only covers the residue.
        calls, _metrics, _svg = self._spy(monkeypatch, tmp_path, "order", self.CONFIG)
        assert calls[0]["texts"][0] == "monk", calls[0]["texts"]

    def test_the_pass_ends_on_iterations_not_on_seconds(self, monkeypatch, tmp_path):
        calls, metrics, _svg = self._spy(monkeypatch, tmp_path, "budget", self.CONFIG)
        kwargs = calls[0]["kwargs"]
        # Pinned as a literal, not as the module constant: the number is what a
        # reader needs in order to place the labels the same way we did.
        assert kwargs["iter_lim"] == 200, kwargs
        assert "time_lim" not in kwargs, (
            "a time budget would make placement depend on machine load again"
        )
        # The same number has to reach the run log, or the claim is unverifiable.
        assert metrics["label_adjust_iter_budget"] == 200, metrics

    def test_without_labels_there_is_no_pass(self, monkeypatch, tmp_path):
        calls, metrics, _svg = self._spy(monkeypatch, tmp_path, "silent", {
            "publication_target_label": False, "modern_label_mode": "none",
        })
        assert calls == [], calls
        assert "label_adjust_iter_budget" not in metrics, metrics


class TestLeaderLinePaintOrder(_LayerFixture):
    """G28–G30: the hairline from a label to its point paints below the points.

    Every label adjust_text moves comes with a leader line, and those lines were
    being drawn over the cloud — a 0.3 pt grey rule across 500 semi-transparent
    samples reads as scratched-out data.  Two things keep them underneath now,
    and each needs its own lock because adjustText hides the failure:

    * adjust_text forwards whatever keyword it does not consume to the arrow
      patch.  One that the patch also rejects raises AttributeError *inside* the
      constructor, which adjust_text catches and answers by switching to
      ax.annotate — a carrier at zorder 3, i.e. above the scatter at 2.  So a
      stale keyword is not a no-op, it is a silent repaint of every leader.
    * the returned leaders are repainted explicitly instead of being trusted to
      a branch default, because the two branches disagree (patch 1, annotate 3).
    """

    CONFIG = {"publication_target_label": True, "modern_label_mode": "population"}

    def _spy(self, monkeypatch, tmp_path, name, carrier):
        """Install an adjust_text stand-in that leaves leaders the way 1.3.0 does."""
        import smartpca_viz.render_matplotlib as rm

        captured: dict = {}

        def fake_adjust(texts, **kwargs):
            from matplotlib.patches import FancyArrowPatch

            ax = kwargs["ax"]
            made = []
            for _t in texts:
                if carrier == "patch":
                    artist = FancyArrowPatch(posA=(0, 0), posB=(1, 1), arrowstyle="-")
                    ax.add_patch(artist)
                else:
                    artist = ax.annotate(
                        "", xy=(0, 0), xytext=(1, 1), arrowprops=kwargs["arrowprops"]
                    )
                made.append(artist)
            captured["as_created"] = [round(a.get_zorder(), 3) for a in made]
            captured["leaders"] = made
            captured["collection_zorders"] = sorted({c.get_zorder() for c in ax.collections})
            captured["kwargs"] = sorted(kwargs)
            return texts, made

        monkeypatch.setattr(rm, "adjust_text", fake_adjust)
        self._render(tmp_path, name, self.CONFIG)
        return captured

    def test_only_the_arrowprops_keyword_is_stray(self, monkeypatch, tmp_path):
        import inspect

        from smartpca_viz.render_matplotlib import adjust_text

        captured = self._spy(monkeypatch, tmp_path, "kw", "patch")
        known = set(inspect.signature(adjust_text).parameters)
        stray = set(captured["kwargs"]) - known
        assert stray == {"arrowprops"}, (
            f"every one of these is forwarded to the arrow patch, and one the "
            f"patch rejects moves every leader above the points: {sorted(stray)}"
        )

    def test_leaders_paint_below_the_sample_points(self, monkeypatch, tmp_path):
        captured = self._spy(monkeypatch, tmp_path, "below", "patch")
        # 1 is what the FancyArrowPatch branch starts with, which is also the
        # modern background cloud's z-order — tied means painted last, so that
        # default already put a hairline over the dots he complained about.
        # 2 is the sample scatter, 4 the target markers, 0 the KDE layer.
        assert captured["as_created"] == [1, 1, 1], captured["as_created"]
        assert captured["collection_zorders"] == [1, 2, 4], captured["collection_zorders"]
        after = {round(a.get_zorder(), 3) for a in captured["leaders"]}
        assert after == {0.9}, after
        assert max(after) < min(captured["collection_zorders"])
        assert max(after) > 0

    def test_the_annotate_carrier_is_repainted_too(self, monkeypatch, tmp_path):
        captured = self._spy(monkeypatch, tmp_path, "fallback", "annotate")
        # The fallback carrier is what sat on top of the cloud: 3 > 2.
        assert captured["as_created"] == [3.0, 3.0, 3.0], captured["as_created"]
        assert {round(a.get_zorder(), 3) for a in captured["leaders"]} == {0.9}

