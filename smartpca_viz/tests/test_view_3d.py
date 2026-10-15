"""Contracts for the optional third axis (``view_3d``).

The switch is the whole point of this file: a run that does not ask for 3D must
produce what it produced before the option existed — same eight CSV columns, same
payload keys, same report page count. So most of these tests assert absence, and
only a few assert presence.

The 3D view ships as two extra chunks (a vendored three.js and ``app3d.js``)
appended to the page's script, so "absence" has a second meaning here: a page with
no third axis must not carry the 3D code either. Its geometry — one scale across
all three axes, alpha baked into the colour, the hit test under a perspective
projection — is arithmetic, so it is extracted and run under node rather than
scanned for strings.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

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
from smartpca_viz.render_html import THREE_SHA256
from smartpca_viz.render_matplotlib import HAS_MATPLOTLIB

NODE = shutil.which("node")
TEMPLATE_DIR = Path(__file__).parent.parent / "templates"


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


def _interactive_page(tmp_path, name: str, want_3d: bool, axes: int = 3) -> str:
    """The generated page for two samples with ``axes`` PCs each, as one string.

    Returns the whole document, not just the payload: the claims worth making
    about the 3D feature are about which chunks got inlined next to the data.
    """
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
    return out.read_text(encoding="utf-8")


def _payload_line(doc: str) -> str:
    return next(line for line in doc.splitlines() if line.startswith("const PAYLOAD = "))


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
        return _payload_line(_interactive_page(tmp_path, name, want_3d, axes))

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
        # Nothing was vendored into this run's page, so nothing is attributed.
        assert "Third-party code" not in (out / "t_README.txt").read_text(encoding="utf-8")

    def test_on_run_carries_pc3_everywhere(self, tmp_path):
        out = self._run(tmp_path, True)
        csv_text = (out / "t_pca_merged_data.csv").read_text(encoding="utf-8")
        assert csv_text.splitlines()[0].split(",")[3:6] == ["PC1", "PC2", "PC3"]
        assert "0.7" in csv_text and "-0.2" in csv_text
        log = (out / "t_run.log").read_text(encoding="utf-8")
        assert "pc_axes_plotted: 3" in log
        page = _payload_line((out / "t_pca_interactive.html").read_text(encoding="utf-8"))
        assert '"PC3": 0.7' in page
        # 0.9 / (1.5 + 1.2 + 0.9) from the evec header.
        assert '"zLabel": "PC3 (25.00%)"' in page
        readme = (out / "t_README.txt").read_text(encoding="utf-8")
        assert "Third-party code in this run's interactive HTML:" in readme
        assert "three.js r147" in readme
        assert "Copyright 2010-2022 Three.js Authors" in readme
        assert "SPDX-License-Identifier: MIT" in readme
        assert THREE_SHA256 in readme


def _app3d_js() -> str:
    return (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")


class TestThreeChunksShipOnlyWithPC3:
    """Which chunks land in the page is decided by the delivered data.

    A default run is byte-identical to the one from before this feature because
    ``_script_body(False)`` is app.js and nothing else — that is what the
    worktree comparison in the audit table claims, and this is the version of it
    that runs on every commit.
    """

    def test_default_page_ships_no_3d_code(self, tmp_path):
        doc = _interactive_page(tmp_path, "off.html", False)
        for marker in ("THREE", "plot3d", "WebGLRenderer", "toggle3d", "zLabel"):
            assert marker not in doc, f"{marker} reached a page that never asked for 3D"

    def test_the_default_script_body_is_app_js_exactly(self):
        from smartpca_viz.render_html import _script_body

        assert _script_body(False) == (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")

    def test_the_3d_page_inlines_both_chunks_after_app_js(self, tmp_path):
        from smartpca_viz.render_html import THREE_SHA256, _script_body

        body = _script_body(True)
        app_js = (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")
        three = (TEMPLATE_DIR / "three.min.js").read_text(encoding="utf-8")
        app3d = _app3d_js()

        assert body.startswith(app_js)  # the 3D scene reads rules off PCAPlot
        assert three in body and app3d in body
        # app3d gates on globalThis.THREE, so the library has to precede it.
        assert body.index(three) < body.index(app3d)
        assert body.endswith(app3d)
        assert "/* Vendored three.js r147 (MIT). sha256 " + THREE_SHA256 + " */" in body
        doc = _interactive_page(tmp_path, "on.html", True)
        assert "WebGLRenderer" in doc and "plot3d" in doc

    def test_a_page_without_the_axis_ships_the_page_without_the_code(self, tmp_path):
        # Asked for 3D, got two PCs: blanking out the recorded request has to
        # leave the document that never asked, byte for byte.  The gate is
        # csv_columns, not config.view_3d, and this is the only place that claim
        # is checked end to end.
        off = _interactive_page(tmp_path, "off.html", False)
        degraded = _interactive_page(tmp_path, "degraded.html", True, axes=2)
        assert degraded == off.replace('"view_3d": false', '"view_3d": true')

    def test_the_third_axis_label_shares_the_denominator(self, tmp_path):
        line = _payload_line(_interactive_page(tmp_path, "on.html", True))
        # 1 / (8 + 2 + 1): the same total the other two axes divide by.
        assert '"xLabel": "PC1 (72.73%)"' in line
        assert '"yLabel": "PC2 (18.18%)"' in line
        assert '"zLabel": "PC3 (9.09%)"' in line


class TestVendoredThreeBuild:
    """The inlined library is a pinned, inert file, not whatever is in templates/."""

    def test_the_build_on_disk_is_the_pinned_one(self):
        from smartpca_viz.render_html import THREE_SHA256

        raw = (TEMPLATE_DIR / "three.min.js").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == THREE_SHA256
        assert len(raw) == 607_784
        # The licence travels with the copy; a build without it is not the one
        # that was vendored.
        assert b"SPDX-License-Identifier: MIT" in raw[:400]

    def test_it_is_safe_to_inline_in_a_script_element(self):
        for name in ("three.min.js", "app3d.js"):
            text = (TEMPLATE_DIR / name).read_text(encoding="utf-8")
            assert "</script" not in text.lower(), name
            assert "<!--" not in text, name
            # U+2028/U+2029 terminate a string literal but not a JSON string, so
            # one of them in a minified build would corrupt the page silently.
            assert "\N{LINE SEPARATOR}" not in text, name
            assert "\N{PARAGRAPH SEPARATOR}" not in text, name

    @pytest.mark.skipif(NODE is None, reason="node is not installed")
    def test_the_three_chunks_stay_one_valid_script(self):
        from smartpca_viz.render_html import _script_body

        fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        fd.write(_script_body(True))
        fd.close()
        try:
            proc = subprocess.run(  # type: ignore[unused-variable]
                [NODE, "--check", fd.name], capture_output=True, text=True, timeout=60
            )
            assert proc.returncode == 0, proc.stderr
        finally:
            Path(fd.name).unlink(missing_ok=True)


class TestThirdAxisOutletsAgree:
    """A reader who asked for the third axis must not lose it at the page's exits.

    The hover chip, the sidebar's selected list and the *selected* CSV export are
    app.js's, written before a PC3 existed, so all three stopped at PC2. They are
    re-aimed from ``app3d.js`` — never by editing ``app.js`` — because app.js is
    inlined verbatim into every page, third axis or not: a change there would move
    the bytes of the default document for everyone.
    """

    def test_the_flat_chip_appends_a_pc3_row(self):
        js = _app3d_js()
        assert "plot._showTooltip = function (p, clientX, clientY)" in js
        assert 'tipRow"><span>PC3</span>' in js
        # The chip is placed for app.js's own height, so the extra row needs the
        # bottom clamp.
        assert "host.height - 4 - h" in js

    def test_the_sidebar_list_gains_the_sixth_field(self):
        js = _app3d_js()
        assert "plot._updateSelected = function ()" in js
        assert "+ p.PC1 + '\\t' + p.PC2 + '\\t' + p.PC3" in js
        assert "getElementById('selected').textContent = lines.join" in js

    def test_the_selected_export_carries_pc3(self):
        js = _app3d_js()
        assert "var csv = 'sample_id,population,group,PC1,PC2,PC3\\n'" in js
        assert "csvBtn.onclick = plot._safe(function ()" in js

    def test_all_three_outlets_are_gated_on_the_data_not_the_switch(self):
        js = _app3d_js()
        assert "if (p.PC3 === undefined) return;" in js
        assert "plot.p.points[0].PC3 !== undefined" in js
        assert js.count("plot.p.points[0].PC3 === undefined") == 1

    def test_app_js_still_knows_nothing_about_pc3(self):
        app = (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")
        assert "PC3" not in app
        assert "var csv = 'sample_id,population,group,PC1,PC2\\n'" in app

    def test_no_two_top_level_vars_share_a_name(self):
        """``app3d.js`` is one IIFE, so a repeated ``var`` is not a new binding.

        The first draft of the CSV outlet reused ``exportBtn``, which already
        named the 3D PNG button: the re-assignment silently hijacked that
        button's handler and its enable/disable wiring, and only the browser
        probe noticed.  Indentation is two spaces at IIFE top level and deeper
        everywhere else, so this catches that class without a parser.
        """
        import collections

        js = _app3d_js()
        names = re.findall(r"^  var ([A-Za-z0-9_$]+)\b", js, re.M)
        dupes = [n for n, c in collections.Counter(names).items() if c > 1]
        assert not dupes, dupes


# The corners measured on the real monk run: there PC3 (0.3859) is the widest
# axis, so PC1 fills 47.8% of the cube.  Kept as a fixture because the narrow
# case is the one an isotropy bug would hide in.
_MONK_LIKE = [
    {"PC1": -0.0785, "PC2": -0.0768, "PC3": -0.2731},
    {"PC1": 0.106, "PC2": 0.1501, "PC3": 0.1128},
    {"PC1": 0.0, "PC2": 0.05, "PC3": -0.1},
]
_PC1_WIDEST = [
    {"PC1": -2.0, "PC2": 0.0, "PC3": 0.0},
    {"PC1": 2.0, "PC2": 1.0, "PC3": -0.25},
]


def _pure_3d_chunk() -> str:
    """The arithmetic part of app3d.js: ``AXES`` plus dataBox … pickPoint.

    Sliced between two declarations instead of matched by braces: what lies
    between them is one ``var`` and five ``function``s that touch neither the DOM
    nor a renderer, so it runs headless as it stands.  Everything after
    isBackgroundPoint reads the live PCAPlot instance and cannot.
    """
    js = _app3d_js()
    axes = js.index("var AXES = [")
    return (
        js[axes: js.index(";", axes) + 1]
        + "\n"
        + js[js.index("function dataBox"): js.index("function isBackgroundPoint")]
    )


def _run_node(source: str, *argv: str) -> dict:
    fd = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
    fd.write(source)
    fd.close()
    try:
        proc = subprocess.run(  # type: ignore[list-item]
            [NODE, fd.name, *argv], capture_output=True, text=True, timeout=30
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    finally:
        Path(fd.name).unlink(missing_ok=True)


_BOX_HARNESS = "\n".join(
    [
        _pure_3d_chunk(),
        "var points = JSON.parse(process.argv[2]);",
        "var b = dataBox(points);",
        "var wlo = worldOf({PC1: b.lo[0], PC2: b.lo[1], PC3: b.lo[2]}, b, [0, 0, 0]);",
        "var whi = worldOf({PC1: b.hi[0], PC2: b.hi[1], PC3: b.hi[2]}, b, [0, 0, 0]);",
        "var wmid = worldOf({PC1: b.mid[0], PC2: b.mid[1], PC3: b.mid[2]}, b, [0, 0, 0]);",
        "process.stdout.write(JSON.stringify({",
        "  box: b,",
        "  wlo: wlo, whi: whi, wmid: wmid,",
        "  extent: [whi[0] - wlo[0], whi[1] - wlo[1], whi[2] - wlo[2]],",
        "  dataExtent: [b.hi[0] - b.lo[0], b.hi[1] - b.lo[1], b.hi[2] - b.lo[2]],",
        "  mix: [mixToWhite('#000000', 1), mixToWhite('#000000', 0),",
        "        mixToWhite('#000000', 0.5), mixToWhite('#3b4652', 0.12),",
        "        mixToWhite('#ffffff', 0.4), mixToWhite('#2f7bb6', 0.92),",
        "        mixToWhite('#000000', 3), mixToWhite('#000000', -2),",
        "        mixToWhite('rgb(1,2,3)', 0.5)]",
        "}));",
    ]
)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestThreeViewGeometryUnderNode:
    """One scale for all three axes, and alpha baked into the colour.

    ``span = max(range)`` is the 1:1 rule of the flat figure extended into the
    third axis; a per-axis normalisation would look plausible in every screenshot
    and would be a lie about the data, so it is checked as arithmetic.
    """

    def _box(self, points):
        return _run_node(_BOX_HARNESS, json.dumps(points))

    @pytest.mark.parametrize("points", [_MONK_LIKE, _PC1_WIDEST], ids=["PC3 widest", "PC1 widest"])
    def test_the_widest_axis_fills_the_cube(self, points):
        out = self._box(points)
        span = max(out["dataExtent"])
        assert out["box"]["span"] == pytest.approx(span, abs=1e-12)
        assert max(out["extent"]) == pytest.approx(2.0, abs=1e-12)

    @pytest.mark.parametrize("points", [_MONK_LIKE, _PC1_WIDEST], ids=["PC3 widest", "PC1 widest"])
    def test_a_unit_of_pc3_is_as_long_as_a_unit_of_pc1(self, points):
        out = self._box(points)
        span = max(out["dataExtent"])
        # The same k = 2 / span on every axis, so the world ratio is the data
        # ratio and nothing was normalised away.
        assert out["extent"] == pytest.approx(
            [d * 2 / span for d in out["dataExtent"]], abs=1e-12
        )
        assert out["wlo"] == pytest.approx([-w for w in out["whi"]], abs=1e-12)
        assert out["wmid"] == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)

    def test_a_cloud_with_no_extent_still_has_a_scale(self):
        # Every sample at one point: span would be 0 and k would be Infinity,
        # which is why dataBox substitutes 1.
        out = self._box([_MONK_LIKE[0], _MONK_LIKE[0]])
        assert out["box"]["span"] == 1
        assert out["extent"] == [0.0, 0.0, 0.0]
        assert out["wmid"] == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)

    def test_alpha_is_baked_into_the_colour(self):
        """Composited against the white page, not set as material opacity.

        The values are what a browser paints for ``rgba(c, alpha)`` over white;
        the background points get the same colour they have in the 2D figure, and
        the cloud can stay in the opaque depth queue.
        """
        assert self._box(_MONK_LIKE)["mix"] == [
            "#000000",  # alpha 1 keeps the colour
            "#ffffff",  # alpha 0 is the page
            "#808080",  # half of black against white
            "#e7e9ea",  # the label grey, dimmed as an isolated point
            "#ffffff",  # white stays white at any alpha
            "#4086bc",  # a group colour at the background alpha
            "#000000",  # alpha clamped from 3
            "#ffffff",  # alpha clamped from -2
            "#999999",  # not a hex triple: a visible placeholder, not a crash
        ]


# three r147 Vector3, element-for-element: the matrix is column-major and the
# perspective divide happens inside applyMatrix4, which is the whole reason the
# hit test reads clip.x/clip.y with no w left over.
_THREE_STUB = "\n".join(
    [
        "var THREE = { Vector3: function (x, y, z) {",
        "  this.x = x || 0; this.y = y || 0; this.z = z || 0;",
        "} };",
        "THREE.Vector3.prototype.set = function (x, y, z) {",
        "  this.x = x; this.y = y; this.z = z; return this;",
        "};",
        "THREE.Vector3.prototype.copy = function (v) {",
        "  this.x = v.x; this.y = v.y; this.z = v.z; return this;",
        "};",
        "THREE.Vector3.prototype.applyMatrix4 = function (m) {",
        "  var x = this.x, y = this.y, z = this.z, e = m.elements;",
        "  var w = e[3] * x + e[7] * y + e[11] * z + e[15];",
        "  this.x = (e[0] * x + e[4] * y + e[8] * z + e[12]) / w;",
        "  this.y = (e[1] * x + e[5] * y + e[9] * z + e[13]) / w;",
        "  this.z = (e[2] * x + e[6] * y + e[10] * z + e[14]) / w;",
        "  return this;",
        "};",
    ]
)

# The scene's camera, restated: fov 50, near 0.02, far 50, dist 3.4 — and a host
# that is not square, so a hard-coded aspect = 1 could not pass.
_PICK_HARNESS = "\n".join(
    [
        _THREE_STUB,
        _pure_3d_chunk(),
        "var DIST = 3.4, FOV = 50, NEAR = 0.02, FAR = 50, W = 1000, H = 800;",
        "function persp(fovDeg, aspect, near, far) {",
        "  var f = 1 / Math.tan(fovDeg * Math.PI / 360), ni = 1 / (near - far);",
        "  return [f / aspect, 0, 0, 0, 0, f, 0, 0,",
        "          0, 0, (far + near) * ni, -1, 0, 0, 2 * far * near * ni, 0];",
        "}",
        "var viewM = { elements: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0,",
        "                           0, 0, -DIST, 1] };",
        "var projM = { elements: persp(FOV, W / H, NEAR, FAR) };",
        "function project(p) {",
        "  var clip = new THREE.Vector3(p.x, p.y, p.z)",
        "    .applyMatrix4(viewM).applyMatrix4(projM);",
        "  return [(clip.x * 0.5 + 0.5) * W, (0.5 - clip.y * 0.5) * H];",
        "}",
        # A at the cube centre, B one unit along PC1, C behind the camera plane.
        "var A = { idx: 0, x: 0, y: 0, z: 0, r: 6 };",
        "var B = { idx: 1, x: 1, y: 0, z: 0, r: 6 };",
        "var C = { idx: 2, x: 0, y: 0, z: DIST + 0.5, r: 6 };",
        # Two points on the same ray from the eye: identical screen position,
        # different depth. The near one is at z = 1.4, the far one at -0.6.
        "var NEAR_T = { idx: 3, x: 0.4, y: 0, z: 1.4, r: 6 };",
        "var FAR_T = { idx: 4, x: 0.8, y: 0, z: -0.6, r: 6 };",
        "var bs = project(B), ts = project(NEAR_T);",
        "process.stdout.write(JSON.stringify({",
        "  centre: project(A), b: bs, tie: ts, farTie: project(FAR_T),",
        "  hitCentre: pickPoint([A, B, C], viewM, projM, 500, 400, W, H),",
        "  hitB: pickPoint([A, B, C], viewM, projM, bs[0], bs[1], W, H),",
        "  hitBPlus8: pickPoint([A, B, C], viewM, projM, bs[0] + 8, bs[1], W, H),",
        "  hitBPlus11: pickPoint([A, B, C], viewM, projM, bs[0] + 11, bs[1], W, H),",
        "  hitEmpty: pickPoint([], viewM, projM, 500, 400, W, H),",
        "  hitNowhere: pickPoint([A, B, C], viewM, projM, 5, 5, W, H),",
        "  tieNearFirst: pickPoint([NEAR_T, FAR_T], viewM, projM, ts[0], ts[1], W, H),",
        "  tieFarFirst: pickPoint([FAR_T, NEAR_T], viewM, projM, ts[0], ts[1], W, H)",
        "}));",
    ]
)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestThreeHitTestUnderNode:
    """The hover/click hit test, run against a projection checked by hand.

    Done by projecting the drawn points instead of raycasting, so there is no
    threshold to tune against the marker size — and, unlike a screenshot, this
    fails on the bug it was written for: dividing by clip a second time makes
    every screen position NaN and the cloud stops answering hovers.
    """

    def _pick(self):
        return _run_node(_PICK_HARNESS)

    def test_the_projection_matches_the_closed_form(self):
        import math

        out = self._pick()
        # f = 1 / tan(fov / 2): a point one unit along PC1 sits at
        # ndc.x = f / (aspect * dist), so its screen x is W * (0.5 + ndc.x / 2).
        f = 1 / math.tan(math.radians(25))
        expected = 1000 * (0.5 + 0.5 * f / (1.25 * 3.4))
        assert out["b"][0] == pytest.approx(expected, abs=1e-9)
        assert out["b"][1] == pytest.approx(400, abs=1e-12)
        # The centre of the cube is dead centre on any camera looking at it.
        assert out["centre"] == [500, 400]

    def test_a_query_at_a_projected_point_hits_it(self):
        out = self._pick()
        assert out["hitCentre"] == 0
        assert out["hitB"] == 1
        assert out["hitNowhere"] == -1
        assert out["hitEmpty"] == -1

    def test_a_point_behind_the_camera_cannot_be_hit(self):
        # C projects to the exact centre too (its divide flips), so without the
        # depth guard it would tie with A and win on being nearer the eye.
        assert self._pick()["hitCentre"] == 0

    def test_the_tolerance_is_the_marker_radius_plus_three(self):
        out = self._pick()
        assert out["hitBPlus8"] == 1  # r = 6, so 9 px of slop
        assert out["hitBPlus11"] == -1

    def test_the_near_point_wins_a_tie_whatever_the_draw_order(self):
        out = self._pick()
        assert out["tie"] == pytest.approx(out["farTie"], abs=1e-12)
        assert out["tieNearFirst"] == 0  # NEAR_T, listed first
        assert out["tieFarFirst"] == 1  # the same point, listed second

    def test_neither_projection_path_divides_by_w_twice(self):
        js = _app3d_js()
        # screenOf needs a live camera, so the arithmetic above cannot reach it;
        # pickPoint is guarded by that arithmetic, and this scan covers its twin.
        start = js.index("function screenOf(")
        body = js[start: js.index("function hover(", start)]
        assert "applyMatrix4(camera.projectionMatrix)" in body
        assert "clip.w" not in js


class TestMarkerShapeComesFromTheFlatFigure:
    """A 3D point must draw its population's symbol, not a disc.

    The legend and the flat figure already spend one channel on shape, so the
    scene asks ``PCAPlot`` which symbol a point has and what that symbol looks
    like, and rasterises the node the page draws.  Nothing here re-derives a
    polygon: a second copy of the geometry would drift the first time the flat
    figure's marker changed.
    """

    def test_the_symbol_and_its_geometry_are_both_read_from_the_plot(self):
        js = _app3d_js()
        assert "if (plot._shapeForPoint(points[i]) === symbol) return points[i];" in js
        assert "paintMarker(ctx, plot._marker(p, 0, 0, r));" in js
        # A marker is rasterised white: the colour is the vertex attribute, so one
        # texture per symbol serves every population.
        assert "ctx.fillStyle = '#ffffff';" in js
        assert "ctx.strokeStyle = '#ffffff';" in js

    def test_the_extent_table_agrees_with_app_js_geometry(self):
        """``EXTENT`` is read off app.js, so pin it to app.js's own literals."""
        js = _app3d_js()
        app = (TEMPLATE_DIR / "app.js").read_text(encoding="utf-8")
        assert "starPoints(x, y, r * 1.35, r * 0.55)" in app
        assert "Math.cos(ang) * r * 1.15" in app
        for sym, factor in [("star", "1.35"), ("pentagon", "1.15"), ("hexagon", "1.15")]:
            assert factor in js.split("var EXTENT = {")[1].split("};")[0]
        # x's corners sit at (r, r), so its reach is r*sqrt(2); the table rounds up.
        assert "x: 1.42" in js

    def test_one_points_object_per_class_and_symbol(self):
        """A Points material has one map and one size, so a symbol needs its own."""
        js = _app3d_js()
        assert "clouds[key] = { meshes: {}, hits: [] };" in js
        assert "dotMaterial(key === 'sel' ? ringTex : symbolTexture(symbol))" in js
        # An empty symbol stays allocated and merely hides, so refiltering a
        # population does not rebuild the scene.
        assert "mesh.visible = list.length > 0;" in js
        assert "if (!buckets[key][sym]) clouds[key].meshes[sym].visible = false;" in js

    def test_an_unsampled_symbol_falls_back_to_the_disc(self):
        js = _app3d_js()
        start = js.index("function symbolTexture(symbol)")
        body = js[start: js.index("function dotMaterial(", start)]
        assert "symbolTex[symbol] = dotTex;" in body
        assert "return dotTex;" in body


class TestEveryBucketIsCreatedBeforeItIsFilled:
    """Turning the four arrays of ``rebuild()`` into a dict per class left one
    write path reading the old shape.

    ``buckets.sel`` became a dict, but the selection ring still pushed onto it as
    if it were an array, so selecting any point threw ``TypeError: Cannot read
    properties of undefined (reading 'push')`` — from a ``requestAnimationFrame``
    callback, where the page's own error reporting does not surface it, so the 3D
    view simply stopped updating.  Reproduced in the browser on the 20k page
    (修改对照表 §1.10, 2026-10-15) and again fixed by these strings.
    """

    def _rebuild_body(self, js: str) -> str:
        start = js.index("function rebuild()")
        return js[start: js.index("function eachCloud(", start)]

    def test_every_bucket_that_is_filled_is_also_created(self):
        js = _app3d_js()
        body = self._rebuild_body(js)
        filled = re.findall(r"(buckets\S*?)\.push\(", body)
        created = re.findall(r"(buckets\S*?) = \[\];", body)
        # ``order`` is a sibling list, not a bucket; only the four class dicts are.
        assert "order[key].push(sym)" in body and "order" not in "".join(filled)
        assert sorted(filled) == sorted(created), (filled, created)
        assert len(created) == 2, created

    def test_the_ring_bucket_is_created_by_the_same_guard_that_opens_it(self):
        js = _app3d_js()
        assert ("if (!buckets.sel.ring) { buckets.sel.ring = []; "
                "order.sel.push('ring'); }") in js
        # The half-converted line that produced the TypeError.
        assert "if (!buckets.sel.ring) order.sel.push('ring');" not in js

    def test_the_selection_count_comes_from_the_ring_bucket(self):
        """``totals.sel`` is what the sidebar and the readout report."""
        js = _app3d_js()
        body = self._rebuild_body(js)
        assert "totals.sel++;" in body
        assert "counts = totals;" in body


class TestMarkerSizeIsTheFlatFigureSize:
    """``PointsMaterial.size`` is in CSS pixels; three scales it by the pixel ratio.

    ``WebGLMaterials.refreshMaterialUniforms`` sets the shader uniform to
    ``material.size * renderer.getPixelRatio()``, so the first version here —
    which multiplied by the pixel ratio itself as well — drew every marker twice
    the flat figure's size at DPR 2.  The browser measurements behind that claim
    are recorded in 修改对照表 §1.10 (2026-10-15): a foreground square measured 18
    device pixels across after the fix, which is exactly its 9 CSS-pixel diameter
    at DPR 2, and 36 before it.
    """

    def test_the_pixel_ratio_is_only_applied_once(self):
        js = _app3d_js()
        assert "pixelRatio" not in js
        # The renderer still needs it for the drawing buffer; that is the one and
        # only place it belongs.
        assert "renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))" in js

    def test_one_reach_constant_drives_every_texture(self):
        js = _app3d_js()
        assert "var REACH = 27;" in js
        assert "ctx.arc(32, 32, REACH, 0, Math.PI * 2);" in js
        assert "ctx.arc(32, 32, REACH - 3.5, 0, Math.PI * 2);" in js
        assert "var s = REACH / (r * (EXTENT[symbol] || 1.42));" in js
        assert "var pad = 32 / REACH;" in js
        # The literals the constant replaced: an ink radius of 29 or 26 texels
        # would put the marker at a different fraction of its quad than the
        # symbol textures use, and the size formula would be wrong for it.
        assert "ctx.arc(32, 32, 29" not in js
        assert "ctx.arc(32, 32, 26" not in js

    def test_the_quad_widens_for_symbols_that_reach_past_their_radius(self):
        js = _app3d_js()
        start = js.index("function updateSizes()")
        body = js[start: js.index("/* ─", start)]
        assert "mesh.material.size = diameter[key] * reach * pad;" in body
        # The selection ring already stores its own outer radius.
        assert "var reach = key === 'sel' ? 1 : (EXTENT[sym] || 1.42);" in body
        assert "sel: selRadius * 2" in body


class TestFramesCoalesceUnderDrag:
    """One draw per animation frame, whatever the mouse does.

    A 1000 Hz pointer fires about sixteen moves per frame, and every one of them
    used to resize, rebuild-if-dirty and draw synchronously inside the event.  The
    defect is structural, and it is what these strings pin: a queued frame can be
    dropped by the compositor, a draw inside an event handler cannot.  How much a
    synchronous draw costs is machine- and load-dependent, so it is not part of the
    contract; measured here at 5.03 megapixels the frame itself was 0.10 ms median.
    """

    def _handler(self, js: str, opener: str, closer: str) -> str:
        start = js.index(opener)
        return js[start: js.index(closer, start)]

    def test_the_input_paths_queue_instead_of_drawing(self):
        js = _app3d_js()
        cases = [
            ("canvas.addEventListener('pointermove'", "function endDrag("),
            ("canvas.addEventListener('wheel'", "canvas.addEventListener('dblclick'"),
            ("canvas.addEventListener('keydown'", "function hitUnder("),
        ]
        for opener, closer in cases:
            body = self._handler(js, opener, closer)
            assert "scheduleRender();" in body, opener
            bare = re.findall(r"(?<!schedule)(?<!flush)(?<!\.)\brender\(\)", body)
            assert not bare, (opener, bare)
        assert "window.addEventListener('resize', scheduleRender)" in js

    def test_the_queue_collapses_to_one_draw(self):
        js = _app3d_js()
        start = js.index("function scheduleRender()")
        body = js[start: js.index("function flushRender(", start)]
        assert "if (pendingFrame) return;" in body
        assert "pendingFrame = requestAnimationFrame" in body
        # rAF never runs in a background tab, and a hidden tab must not end up
        # with a stale picture either.
        assert "if (document.hidden) { render(); return; }" in body

    def test_the_export_draws_before_reading_the_buffer(self):
        js = _app3d_js()
        start = js.index("exportBtn.onclick = function ()")
        body = js[start: js.index("window.addEventListener('resize'", start)]
        assert "flushRender();" in body
        assert body.index("flushRender();") < body.index("canvas.toDataURL")

    def test_an_external_view_change_still_paints_immediately(self):
        """``pca3d.setView`` is what tests and the hash restore drive."""
        js = _app3d_js()
        start = js.index("setView: function (y, p, d)")
        body = js[start: js.index("setMode: setMode", start)]
        assert "render();" in body
