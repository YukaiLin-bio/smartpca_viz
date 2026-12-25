"""Tests for interactive HTML enhancements (axes, scree, kNN, metadata, 3D upgrades)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from smartpca_viz.config import default_config
from smartpca_viz.model import Styles
from smartpca_viz.parser import parse_extra_pcs, parse_sample_metadata
from smartpca_viz.render_html import generate_interactive_html

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = REPO_ROOT / "smartpca_viz" / "templates"


def _extract_payload(html_text: str) -> dict:
    line = next(ln for ln in html_text.splitlines() if ln.startswith("const PAYLOAD = "))
    raw = line[len("const PAYLOAD = "):].rstrip(";")
    return json.loads(raw)


class TestExtraPCsAndSampleMetadata:
    def test_parse_extra_pcs_respects_max_pcs_and_missing(self, tmp_path):
        evec = tmp_path / "m.evec"
        evec.write_text(
            "#eigvals: 10 5 3 2 1\n"
            "S1 0.1 0.2 0.3 0.4 0.5 PopA\n"
            "S2 0.2 0.1 -0.1 0.0 -0.2 PopB\n",
            encoding="utf-8",
        )
        res = parse_extra_pcs(evec, max_pcs=4)
        assert res is not None
        assert res["names"] == ["PC1", "PC2", "PC3", "PC4"]
        assert len(res["rows"]) == 2
        assert res["rows"][0] == [0.1, 0.2, 0.3, 0.4]

    def test_parse_sample_metadata_typing_and_duplicates(self, tmp_path):
        meta = tmp_path / "smeta.tsv"
        meta.write_text(
            "# optional sample info\n"
            "sample_id\tdate_bp\tcoverage\tsite\n"
            "S1\t2500\t1.5\tSiteA\n"
            "S2\tNA\t0.8\tSiteB\n"
            "S1\t9999\t9.9\tDupSite\n",
            encoding="utf-8",
        )
        parsed, warns = parse_sample_metadata(meta)
        assert parsed is not None
        col_types = {c["name"]: c["type"] for c in parsed["columns"]}
        assert col_types == {"date_bp": "numeric", "coverage": "numeric", "site": "categorical"}
        assert parsed["bySample"]["S1"]["date_bp"] == 2500.0
        assert parsed["bySample"]["S2"]["date_bp"] is None
        assert any("duplicate" in w.lower() for w in warns)

    def test_html_payload_carries_extra_pcs_eigvals_and_sample_meta(self, tmp_path):
        rows = [
            {"sample_id": "S1", "population": "P1", "group": "G1", "PC1": 0.1, "PC2": 0.2,
             "is_target": True, "target_label": "T1", "is_modern_background": False,
             "group_color": "#D81B60", "population_color": "#D81B60", "symbol": "star"},
            {"sample_id": "S2", "population": "P2", "group": "G2", "PC1": 0.3, "PC2": -0.1,
             "is_target": False, "target_label": "", "is_modern_background": True,
             "group_color": "#1F6FB2", "population_color": "#0072B2", "symbol": "circle"},
        ]
        cfg = default_config()
        cfg["html_extra_pcs"] = True
        out = tmp_path / "enh.html"
        generate_interactive_html(
            out, rows, ["G1", "G2"], ["P1", "P2"],
            Styles({"G1": "#D81B60", "G2": "#1F6FB2"}, {"P1": "#D81B60", "P2": "#0072B2"}, {"P1": "star", "P2": "circle"}),
            [10.0, 5.0, 2.0, 1.0],
            cfg,
            "proj",
            extra_pcs={"names": ["PC1", "PC2", "PC3", "PC4"], "rows": [[0.1, 0.2, 0.3, 0.4], [0.3, -0.1, 0.0, 0.2]]},
            sample_meta={"columns": [{"name": "date_bp", "type": "numeric", "values": None, "min": 1000, "max": 2500}],
                         "bySample": {"S1": {"date_bp": 2500}, "OTHER": {"date_bp": 1000}}},
        )
        doc = out.read_text(encoding="utf-8")
        assert len(re.findall(r"</script>", doc, re.I)) == 1
        payload = _extract_payload(doc)
        assert payload["extraPCs"]["names"] == ["PC1", "PC2", "PC3", "PC4"]
        assert payload["eigvals"] == [10.0, 5.0, 2.0, 1.0]
        assert payload["eigvalTotal"] == 18.0
        assert list(payload["sampleMeta"]["bySample"].keys()) == ["S1"]
        assert list(payload.keys())[-1] == "printWidthMm"


class TestEnhancementsScriptContracts:
    def test_enhancements_and_3d_js_syntax_and_safety(self):
        for name in ("app.js", "app3d.js", "enhancements.js"):
            proc = subprocess.run(["node", "--check", str(TEMPLATE_DIR / name)], capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr

        enh = (TEMPLATE_DIR / "enhancements.js").read_text(encoding="utf-8")
        for forbidden in ("THREE", "plot3d", "WebGLRenderer", "toggle3d", "zLabel",
                          "localStorage", "sessionStorage", "indexedDB", "cookie", "</script"):
            assert forbidden.lower() not in enh.lower(), f"Forbidden marker {forbidden!r} in enhancements.js"

        app3d = (TEMPLATE_DIR / "app3d.js").read_text(encoding="utf-8")
        for marker in ("OrthographicCamera", "toggleOrtho3d", "toggleCentroids3d", "orbitTarget", "MutationObserver"):
            assert marker in app3d, f"Expected 3D feature marker {marker!r} in app3d.js"

    def test_css_backdrop_pairs_and_theme_rules(self):
        css = (TEMPLATE_DIR / "styles.css").read_text(encoding="utf-8")
        assert '[data-theme="dark"]' in css
        assert "sidebar-collapsed" in css
        assert "plot3d" not in css
        bf = len(re.findall(r"(?<!-webkit-)backdrop-filter\s*:", css))
        wbf = len(re.findall(r"-webkit-backdrop-filter\s*:", css))
        assert bf == wbf, f"backdrop-filter ({bf}) != -webkit-backdrop-filter ({wbf})"

    def test_fast_wheel_zoom_and_legend_forwarding(self):
        enh = (TEMPLATE_DIR / "enhancements.js").read_text(encoding="utf-8")
        assert "section.addEventListener('wheel'" in enh
        assert "tgt.closest('.legendPane')" in enh
        assert "function applyFastWheelZoom(" in enh
        assert "knnDirtyKey()" in enh
        assert "canvasClip" in enh

