"""Contracts for the PCAVisualizer API: it must honour the same config as the CLI.

The CLI and the API are two independent orchestrations of the same pipeline, and
each had drifted: ``output_formats`` was read by the CLI only, so a Python caller
asking for PNG and TIFF got a PDF and no complaint, and a dict config skipped
``load_config`` and therefore the Nature style preset.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT))

from smartpca_viz import PCAVisualizer
from smartpca_viz.exporter import raster_plot_paths
from smartpca_viz.render_pdf import HAS_MATPLOTLIB

requires_matplotlib = pytest.mark.skipif(
    not HAS_MATPLOTLIB, reason="Matplotlib not available"
)

# A full pipeline run is the slowest thing in the suite, so the output
# assertions below share one run instead of paying for it five times.
API_CONFIG = {
    "pdf_style": "nature",
    "modern_background": True,
    "output_formats": ["pdf", "png", "tiff"],
}


@pytest.fixture(scope="module")
def api_run(tmp_path_factory):
    stage = tmp_path_factory.mktemp("api")
    targets = stage / "targets.csv"
    targets.write_text("sample_id,label\nSZY-311dong,Monk\n", encoding="utf-8")
    out = stage / "out"
    viz = PCAVisualizer(
        evec=ROOT / "smartpca.evec",
        meta=ROOT / "metadata.poplist",
        targets=targets,
        config=dict(API_CONFIG),
    )
    viz.run(output_dir=out, project="api")
    return viz, out


def _viz(config: dict) -> PCAVisualizer:
    return PCAVisualizer(
        evec=ROOT / "smartpca.evec", meta=ROOT / "metadata.poplist", config=config
    )


@requires_matplotlib
class TestApiOutputs:
    def test_requested_bitmaps_are_written(self, api_run):
        _, out = api_run
        for name in ("api_pca_plot.pdf", "api_pca_plot.png", "api_pca_plot.tiff"):
            assert (out / name).is_file(), f"{name} was requested but not written"

    def test_bitmaps_are_listed_in_the_readme(self, api_run):
        _, out = api_run
        readme = (out / "api_README.txt").read_text(encoding="utf-8")
        assert "- api_pca_plot.png" in readme
        assert "- api_pca_plot.tiff" in readme

    def test_always_available_outputs(self, api_run):
        _, out = api_run
        for name in ("api_pca_interactive.html", "api_pca_merged_data.csv", "api_run.log"):
            assert (out / name).is_file()

    def test_the_page_carries_the_width_the_pdf_came_out_at(self, api_run):
        """The export control has to promise a dpi on the page the PDF really is.

        The API is the slower of the two entry points to wire the measurement in,
        and it was the one left out: the page then anchored its raster on the
        *requested* column width, which the Nature renderer snaps to a tier.
        """
        import re

        _, out = api_run
        html = (out / "api_pca_interactive.html").read_text(encoding="utf-8")
        recorded = re.search(r'"printWidthMm": ([\d.]+)', html)
        assert recorded, "the run never handed a measured width to the page"
        pdf = (out / "api_pca_plot.pdf").read_bytes()
        box = re.search(rb"/MediaBox \[\s*[\d.]+ [\d.]+ ([\d.]+) [\d.]+\s*\]", pdf)
        assert box, "no MediaBox found in the PDF"
        page_width_mm = float(box.group(1)) * 25.4 / 72
        assert float(recorded.group(1)) == pytest.approx(page_width_mm, abs=0.1), (
            f"the page says {recorded.group(1)} mm, the PDF is {page_width_mm} mm"
        )


@requires_matplotlib
class TestApiConfig:
    def test_nature_preset_reaches_a_dict_config(self, api_run):
        # The preset lives in load_config, which a dict config never calls.
        viz, _ = api_run
        assert viz.config["point_size"] == 4.5
        assert viz.config["target_color"] == "#D81B60"

    def test_written_config_records_the_styles_in_use(self, api_run):
        _, out = api_run
        written = (out / "api_config.yaml").read_text(encoding="utf-8")
        assert "pdf_style: nature" in written
        assert "point_size: 4.5" in written

    def test_explicit_dict_key_beats_the_preset(self):
        assert _viz({"pdf_style": "nature", "point_size": 7}).config["point_size"] == 7

    def test_sci_dict_config_is_left_alone(self):
        viz = _viz({"pdf_style": "sci", "point_size": 7})
        assert viz.config["point_size"] == 7


class TestRasterPlotPaths:
    def test_only_bitmaps_become_paths(self):
        config = {
            "pdf_style": "nature",
            "output_formats": ["pdf", "svg", "png", "tiff"],
        }
        paths, notes = raster_plot_paths(Path("out"), "proj", config)
        assert [p.name for p in paths] == ["proj_pca_plot.png", "proj_pca_plot.tiff"]
        assert notes == []

    def test_missing_formats_default_to_pdf(self):
        paths, notes = raster_plot_paths(Path("out"), "proj", {"pdf_style": "nature"})
        assert paths == []
        assert notes == []

    def test_svg_without_nature_is_reported(self):
        paths, notes = raster_plot_paths(
            Path("out"), "proj", {"pdf_style": "sci", "output_formats": ["pdf", "svg"]}
        )
        assert paths == []
        assert len(notes) == 1
        assert "pdf_style: nature" in notes[0]

    def test_formats_are_matched_case_insensitively(self):
        # Shared helper, so the rule now holds on both entry points.
        paths, _ = raster_plot_paths(
            Path("out"), "proj", {"pdf_style": "nature", "output_formats": ["TIFF"]}
        )
        assert [p.name for p in paths] == ["proj_pca_plot.tiff"]
