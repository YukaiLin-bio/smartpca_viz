"""Contracts for the optional third axis (``view_3d``).

The switch is the whole point of this file: a run that does not ask for 3D must
produce what it produced before the option existed — same eight CSV columns, same
payload keys, same report page count. So most of these tests assert absence, and
only a few assert presence.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from smartpca_viz.config import default_config, load_config, write_yaml
from smartpca_viz.exporter import CSV_COLUMNS, csv_columns, write_merged_data
from smartpca_viz.parser import (
    explained_variance_label,
    explained_variance_labels,
    merge_data,
    parse_evec,
)
from smartpca_viz.render_matplotlib import HAS_MATPLOTLIB


def _rows(*pcs_per_line):
    """Rows in the shape parse_evec returns: id, population, then PC1..PCn."""
    out = []
    for idx, pcs in enumerate(pcs_per_line, 1):
        row = {"sample_id": f"S{idx}", "population": f"pop{idx % 2}"}
        for axis, value in enumerate(pcs, 1):
            row[f"PC{axis}"] = value
        out.append(row)
    return out


def _merged(config, pca_rows):
    metadata = {"pop0": "Ancient", "pop1": "Modern"}
    merged, warnings = merge_data(pca_rows, metadata, None, config)
    return merged, warnings


class TestSwitchDefaultsOff:
    def test_key_exists_and_is_false(self):
        assert default_config()["view_3d"] is False

    def test_round_trips_through_yaml(self, tmp_path):
        config = default_config()
        config["view_3d"] = True
        path = tmp_path / "c.yaml"
        write_yaml(path, config)
        reloaded, warns = load_config(path, default_config())
        assert warns == []
        assert reloaded["view_3d"] is True

    def test_cli_flag_reaches_config(self):
        from smartpca_viz.cli import parse_args

        args = parse_args(["--view-3d"])
        assert args.view_3d is True
        assert parse_args([]).view_3d is False


class TestMergeDataCarriesPC3:
    def test_default_run_has_no_pc3(self):
        merged, warns = _merged(default_config(), _rows((0.1, 0.2, 0.3)))
        assert warns == []
        assert set(merged[0]) == set(CSV_COLUMNS)
        assert "PC3" not in merged[0]

    def test_on_run_adds_the_third_coordinate(self):
        config = default_config()
        config["view_3d"] = True
        merged, warns = _merged(config, _rows((0.1, 0.2, 0.3), (-0.4, 0.5, -0.6)))
        assert warns == []
        assert [row["PC3"] for row in merged] == [0.3, -0.6]
        # PC3 sits with the other coordinates, not appended after the flags.
        assert list(merged[0])[:6] == ["sample_id", "population", "group", "PC1", "PC2", "PC3"]

    def test_two_axis_evec_degrades_and_says_so(self):
        config = default_config()
        config["view_3d"] = True
        merged, warns = _merged(config, _rows((0.1, 0.2)))
        assert "PC3" not in merged[0]
        assert len(warns) == 1
        assert "[3d]" in warns[0]
        assert "2 PC column(s)" in warns[0]
        assert "stays 2D" in warns[0]

    def test_non_finite_pc3_degrades_rather_than_plotting_nan(self):
        config = default_config()
        config["view_3d"] = True
        merged, warns = _merged(config, _rows((0.1, 0.2, float("nan")), (0.3, 0.4, 0.5)))
        assert "PC3" not in merged[0]
        assert len(warns) == 1
        assert "non-finite PC3" in warns[0]
        assert "1 sample(s)" in warns[0]

    def test_pc3_survives_a_real_evec_parse(self, tmp_path):
        evec = tmp_path / "s.evec"
        evec.write_text(
            "#eigvals:\t1.5\t1.2\t0.9\n"
            "S1 0.1 0.2 0.7 pop0\n"
            "S2 0.3 0.4 0.8 pop1\n",
            encoding="utf-8",
        )
        rows, _, warns = parse_evec(evec)
        assert warns == []
        config = default_config()
        config["view_3d"] = True
        merged, merge_warns = _merged(config, rows)
        assert merge_warns == []
        assert [row["PC3"] for row in merged] == [0.7, 0.8]


class TestCsvColumns:
    def test_header_without_pc3(self):
        merged, _ = _merged(default_config(), _rows((0.1, 0.2, 0.3)))
        assert csv_columns(merged) == CSV_COLUMNS

    def test_header_with_pc3_inserted_after_pc2(self):
        config = default_config()
        config["view_3d"] = True
        merged, _ = _merged(config, _rows((0.1, 0.2, 0.3)))
        columns = csv_columns(merged)
        assert columns.index("PC3") == columns.index("PC2") + 1

    def test_empty_rows_do_not_grow_the_header(self):
        assert csv_columns([]) == CSV_COLUMNS

    def test_written_file_matches_the_columns(self, tmp_path):
        config = default_config()
        config["view_3d"] = True
        merged, _ = _merged(config, _rows((0.1, 0.2, 0.3)))
        path = tmp_path / "m.csv"
        write_merged_data(path, merged)
        assert path.read_text(encoding="utf-8").splitlines()[0] == (
            "sample_id,population,group,PC1,PC2,PC3,is_target,target_label,"
            "is_modern_background"
        )


class TestAxisLabelsShareADenominator:
    def test_pc3_label_divides_by_the_same_total(self):
        eigvals = [8.0, 2.0, 1.0]
        assert explained_variance_label(eigvals, 2) == "PC3 (9.09%)"
        assert explained_variance_label(eigvals, 0) == "PC1 (72.73%)"

    def test_missing_axis_labelled_without_a_percentage(self):
        assert explained_variance_label([8.0, 2.0], 2) == "PC3"

    def test_pair_helper_unchanged_for_one_eigenvalue(self):
        # The old helper refused to print a percentage below two eigenvalues;
        # the three-view page must not change what the main figure labels.
        assert explained_variance_labels([5.0]) == ("PC1", "PC2")
        assert explained_variance_labels([]) == ("PC1", "PC2")
        assert explained_variance_labels([0.0, 0.0]) == ("PC1", "PC2")


@pytest.mark.skipif(not HAS_MATPLOTLIB, reason="the three-view page needs matplotlib")
class TestThreeViewPage:
    def _styles_and_rows(self, config):
        from smartpca_viz.parser import assign_styles, build_orders

        rows = _rows((0.1, 0.2, 0.7), (0.3, -0.4, 0.8), (-0.5, 0.6, -0.2))
        merged, _ = _merged(config, rows)
        groups, pops = build_orders(merged, ["pop0", "pop1"], ["Ancient", "Modern"])
        styles, _ = assign_styles(merged, groups, pops, config)
        return merged, pops, styles

    def test_png_is_drawn_and_has_ink(self, tmp_path):
        from smartpca_viz.render_matplotlib import generate_pc_pairset_png

        config = default_config()
        config["view_3d"] = True
        merged, pops, _ = self._styles_and_rows(config)
        out = tmp_path / "pairset.png"
        assert generate_pc_pairset_png(out, merged, pops, [8.0, 2.0, 1.0], config) is True
        assert out.stat().st_size > 1000
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover
            return
        image = Image.open(out).convert("RGB")
        # Three panels must fit an A4 report page: landscape, and not a blank box.
        assert image.size[0] > image.size[1]
        assert min(image.convert("L").getextrema()) < 200

    def test_report_gains_exactly_one_page(self, tmp_path):
        from smartpca_viz.parser import assign_styles, build_orders
        from smartpca_viz.render_pdf import generate_report_pdf_reportlab

        config = default_config()
        path = tmp_path / "report.pdf"
        rows = _rows((0.1, 0.2, 0.7), (0.3, -0.4, 0.8))

        def prepared():
            """merge_data + assign_styles, which is what the renderers expect."""
            merged, _ = _merged(config, rows)
            groups, pops = build_orders(merged, ["pop0", "pop1"], ["Ancient", "Modern"])
            styles, _ = assign_styles(merged, groups, pops, config)
            return merged, groups, pops, styles

        merged, groups, pops, styles = prepared()
        args = (
            path,
            merged,
            groups,
            pops,
            styles,
            [8.0, 2.0, 1.0],
            {"evec": "s.evec"},
            [path],
            config,
            "t",
        )
        if not generate_report_pdf_reportlab(*args):
            pytest.skip("reportlab is not installed")

        def pages() -> int:
            # /Type /Page and /Type /Pages both occur; only the former counts.
            return len(re.findall(rb"/Type\s*/Page[^s]", path.read_bytes()))

        off = pages()
        config["view_3d"] = True
        merged_on, groups, pops, styles = prepared()
        generate_report_pdf_reportlab(
            path, merged_on, groups, pops, styles, [8.0, 2.0, 1.0],
            {"evec": "s.evec"}, [path], config, "t",
        )
        assert pages() - off == 1
        # The triptych is embedded, never left behind as a side file.
        assert list(tmp_path.iterdir()) == [path]


class TestHtmlPayloadCarriesTheThirdAxis:
    def _page(self, tmp_path, name: str, want_3d: bool, axes: int = 3) -> str:
        from smartpca_viz.parser import assign_styles, build_orders
        from smartpca_viz.render_html import generate_interactive_html

        config = default_config()
        config["view_3d"] = want_3d
        sample = [(0.1, 0.2, 0.7), (0.3, -0.4, 0.8)]
        rows = [tuple(line[:axes]) for line in sample]
        merged, _ = _merged(config, _rows(*rows))
        groups, pops = build_orders(merged, ["pop0", "pop1"], ["Ancient", "Modern"])
        styles, _ = assign_styles(merged, groups, pops, config)
        out = tmp_path / name
        generate_interactive_html(
            out, merged, groups, pops, styles, [8.0, 2.0, 1.0], config, "t"
        )
        return next(
            line
            for line in out.read_text(encoding="utf-8").splitlines()
            if line.startswith("const PAYLOAD = ")
        )

    def test_point_keys(self, tmp_path):
        assert '"PC3":' not in self._page(tmp_path, "off.html", False)
        assert '"PC3":' in self._page(tmp_path, "on.html", True)

    def test_the_switch_itself_reaches_the_page(self, tmp_path):
        # config records what was asked for; the data records what was delivered.
        # A degraded run therefore says view_3d: true and carries no PC3, which is
        # why app.js must gate the 3D scene on the points, not on the config.
        line = self._page(tmp_path, "degraded.html", True, axes=2)
        assert '"view_3d": true' in line
        assert '"PC3":' not in line


@pytest.mark.skipif(not HAS_MATPLOTLIB, reason="the CLI run draws the publication PDF")
class TestEndToEnd:
    """One run through ``main()`` is the only place the three carriers meet:
    the CSV column, the payload key, and the provenance line that says which of
    the two the figures actually got."""

    def _run(self, tmp_path, want_3d: bool) -> Path:
        from smartpca_viz.cli import main

        evec = tmp_path / "s.evec"
        evec.write_text(
            "#evec_version: 1\n"
            "#eigvals:\t1.5\t1.2\t0.9\n"
            "S1 0.1 0.2 0.7 pop0\n"
            "S2 0.3 -0.4 0.8 pop1\n"
            "S3 -0.5 0.6 -0.2 pop0\n",
            encoding="utf-8",
        )
        meta = tmp_path / "m.poplist"
        meta.write_text("====Ancient====\npop0\n====Modern====\npop1\n", encoding="utf-8")
        out = tmp_path / ("on" if want_3d else "off")
        argv = ["--evec", str(evec), "--meta", str(meta), "--project", "t", "--out", str(out)]
        if want_3d:
            argv.append("--view-3d")
        assert main(argv) == 0
        return out

    def test_off_run_is_the_old_eight_columns(self, tmp_path):
        out = self._run(tmp_path, False)
        csv_text = (out / "t_pca_merged_data.csv").read_text(encoding="utf-8")
        assert csv_text.splitlines()[0] == (
            "sample_id,population,group,PC1,PC2,is_target,target_label,"
            "is_modern_background"
        )
        log = (out / "t_run.log").read_text(encoding="utf-8")
        assert "pc_axes_plotted: 2" in log
        assert "view_3d: false" in (out / "t_config.yaml").read_text(encoding="utf-8")

    def test_on_run_carries_pc3_everywhere(self, tmp_path):
        out = self._run(tmp_path, True)
        csv_text = (out / "t_pca_merged_data.csv").read_text(encoding="utf-8")
        assert csv_text.splitlines()[0].split(",")[3:6] == ["PC1", "PC2", "PC3"]
        assert "0.7" in csv_text and "-0.2" in csv_text
        log = (out / "t_run.log").read_text(encoding="utf-8")
        assert "pc_axes_plotted: 3" in log
        page = next(
            line
            for line in (out / "t_pca_interactive.html").read_text(encoding="utf-8").splitlines()
            if line.startswith("const PAYLOAD = ")
        )
        assert '"PC3": 0.7' in page
