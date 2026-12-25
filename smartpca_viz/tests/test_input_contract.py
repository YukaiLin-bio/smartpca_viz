"""Regression contracts for the 2026-11-10 input / CLI fixes.

Every case here reproduced on the delivered code before the fix: an explicitly
requested group list was silently overwritten, an impossible --num-pc quietly
became a different request, extra CSV columns vanished without a word, the
modern-background layer stayed off with no explanation, and a failed report
left no trace anywhere but stderr.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from smartpca_viz.cli import main  # noqa: E402
from smartpca_viz.parser import merge_data, parse_evec, parse_metadata_csv  # noqa: E402
from smartpca_viz.render_pdf import HAS_MATPLOTLIB  # noqa: E402

ROOT = Path(__file__).parent.parent.parent


def _tiny_inputs(tmp_path: Path) -> tuple[str, str, str]:
    evec = tmp_path / "s.evec"
    evec.write_text(
        "#eigvals:\t1.5\t1.2\n"
        "S1 0.1 0.2 PopA\n"
        "S2 0.3 -0.4 PopB\n",
        encoding="utf-8",
    )
    modern = tmp_path / "modern.poplist"
    modern.write_text("====Modern====\nPopA\n", encoding="utf-8")
    ancient = tmp_path / "ancient.poplist"
    ancient.write_text("====Ancient====\nPopB\n", encoding="utf-8")
    return str(evec), str(modern), str(ancient)


class TestInputBoundaries:
    def test_an_impossible_num_pc_is_rejected_at_the_boundary(self, capsys):
        assert main(["--num-pc", "0", "--out", "/tmp/unused_pca_fix"]) == 1
        assert "--num-pc must be at least 2" in capsys.readouterr().err

    def test_parse_evec_reports_a_bad_explicit_num_pc(self, tmp_path):
        evec = tmp_path / "s.evec"
        evec.write_text("#eigvals:\t1.5\t1.2\nS1 0.1 0.2 PopA\n", encoding="utf-8")
        rows, _, warnings = parse_evec(evec, num_pc=0)
        assert len(rows) == 1, "the file's own columns must still be read"
        assert any("--num-pc 0" in w for w in warnings)

    def test_metadata_csv_extra_columns_are_reported(self, tmp_path):
        path = tmp_path / "m.csv"
        path.write_text(
            "population,group,coverage,age_calBP\nPopA,Grp1,0.3,3200\n",
            encoding="utf-8",
        )
        mapping, _, _, warnings = parse_metadata_csv(path)
        assert mapping == {"PopA": "Grp1"}
        assert any("coverage, age_calBP" in w for w in warnings)

    def test_the_modern_background_switch_is_explained_when_off(self):
        rows = [
            {"sample_id": "S1", "population": "PopA", "PC1": 0.1, "PC2": 0.2},
            {"sample_id": "S2", "population": "PopB", "PC1": 0.3, "PC2": 0.4},
        ]
        config = {
            "target_groups": ["Target"],
            "modern_groups": ["Han"],
            "modern_background": False,
        }
        merged, warnings = merge_data(
            rows, {"PopA": "Han", "PopB": "Other"}, [], config
        )
        assert all(not row["is_modern_background"] for row in merged)
        assert any("modern_background is False" in w for w in warnings)

    def test_meta_format_csv_with_auto_merge_fails_cleanly(self, tmp_path, capsys):
        evec, modern, ancient = _tiny_inputs(tmp_path)
        rc = main([
            "--evec", evec, "--modern-poplist", modern,
            "--ancient-poplist", ancient, "--meta-format", "csv",
            "--project", "t", "--out", str(tmp_path / "out"),
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "--meta-format csv conflicts" in err
        # The old failure named the tool's own temporary file as the user's bad CSV.
        assert "Metadata CSV" not in err

    def test_a_failed_report_is_recorded_in_the_warning_sink(self, tmp_path, capsys):
        import smartpca_viz.render_pdf as report

        sink: list[str] = []
        saved = report.HAS_REPORTLAB
        report.HAS_REPORTLAB = False
        try:
            ok = report.generate_report_pdf_reportlab(
                tmp_path / "r.pdf", [], [], [], {}, [], {}, [], {}, "t",
                warning_sink=sink,
            )
        finally:
            report.HAS_REPORTLAB = saved
        assert ok is False
        assert sink and "reportlab is unavailable" in sink[0]
        assert "WARNING:" in capsys.readouterr().err

    def test_the_edge_matrix_cds_to_the_tree_it_measures(self):
        text = (ROOT / "edge_matrix.sh").read_text(encoding="utf-8")
        assert 'cd "$ROOT" || exit 1' in text, (
            "python -m puts cwd ahead of PYTHONPATH; without the cd a baseline "
            "pass can silently run a different copy of the package"
        )

    def test_the_auto_merged_poplist_is_registered_for_cleanup(self):
        text = (ROOT / "smartpca_viz" / "cli.py").read_text(encoding="utf-8")
        assert "atexit.register(meta_path.unlink, missing_ok=True)" in text

    def test_a_missing_poplist_in_the_auto_merge_fails_cleanly(self, tmp_path, capsys):
        # parse_poplist_groups only warns; the merge used to be the first code
        # to open the file, outside every try, so a missing name gave a bare
        # FileNotFoundError traceback.
        from smartpca_viz.parser import parse_poplist_groups

        evec, modern, _ = _tiny_inputs(tmp_path)
        missing = tmp_path / "absent.poplist"
        groups, warnings = parse_poplist_groups(missing)
        assert groups == [] and any("not found" in w for w in warnings)

        out = tmp_path / "out"
        rc = main([
            "--evec", evec, "--modern-poplist", modern,
            "--ancient-poplist", str(missing), "--project", "t", "--out", str(out),
        ])
        err = capsys.readouterr().err
        assert rc == 1
        assert "--ancient-poplist not found" in err
        assert "Traceback" not in err
        assert not out.exists(), "a rejected run must not create an output directory"

    def test_a_tab_separated_metadata_file_is_parsed(self, tmp_path):
        # detect_meta_format() calls .tsv "csv", but DictReader used a comma,
        # so the header was read as one field and the run died with ValueError.
        from smartpca_viz.parser import parse_metadata

        path = tmp_path / "meta.tsv"
        path.write_text(
            "population\tgroup\nPopA\tGrp1\nPopB\tGrp2\n", encoding="utf-8"
        )
        mapping, pop_order, group_order, warnings = parse_metadata(path, "auto")
        assert mapping == {"PopA": "Grp1", "PopB": "Grp2"}
        assert pop_order == ["PopA", "PopB"]
        assert group_order == ["Grp1", "Grp2"]
        assert not warnings

    def test_an_explicit_num_pc_is_not_overwritten_by_eigvals(self, tmp_path):
        # #eigvals used to overwrite --num-pc unconditionally, so "read two
        # PCs" silently became "read three" whenever the header listed three.
        path = tmp_path / "s.evec"
        path.write_text(
            "#eigvals: 5.0 3.0 2.0\n"
            "S1 0.1 0.2 PopA\n"
            "S2 0.3 -0.4 PopB\n",
            encoding="utf-8",
        )
        rows, eigvals, warnings = parse_evec(path, num_pc=2)
        assert len(rows) == 2
        assert all("PC3" not in row for row in rows)
        assert eigvals == [5.0, 3.0, 2.0]
        assert any("keeping --num-pc" in w for w in warnings)

    def test_a_renderer_failure_is_a_clean_cli_error(self, tmp_path, monkeypatch, capsys):
        import smartpca_viz.cli as cli

        evec, _, _ = _tiny_inputs(tmp_path)
        meta = tmp_path / "meta.poplist"
        meta.write_text("====Ancient====\nPopA\nPopB\n", encoding="utf-8")
        cfg = tmp_path / "sci.yaml"
        cfg.write_text("pdf_style: sci\n", encoding="utf-8")

        def boom(*_args, **_kwargs):
            raise RuntimeError("deliberate renderer failure")

        monkeypatch.setattr(cli, "generate_interactive_html", boom)
        out = tmp_path / "out"
        rc = main([
            "--evec", evec, "--meta", str(meta), "--config", str(cfg),
            "--project", "t", "--out", str(out),
        ])
        err = capsys.readouterr().err
        assert rc == 1
        assert "Rendering failed" in err and "deliberate renderer failure" in err
        assert "Traceback" not in err
        log = (out / "t_run.log").read_text(encoding="utf-8")
        assert "STATUS: FAILED" in log
        assert "deliberate renderer failure" in log

    def test_a_renderer_failure_is_a_clean_api_error(self, tmp_path, monkeypatch):
        from smartpca_viz import PCAVisualizer
        import smartpca_viz as package

        evec, _, _ = _tiny_inputs(tmp_path)
        meta = tmp_path / "meta.poplist"
        meta.write_text("====Ancient====\nPopA\nPopB\n", encoding="utf-8")
        viz = PCAVisualizer(evec=evec, meta=meta, config={"pdf_style": "sci"})

        def boom(*_args, **_kwargs):
            raise RuntimeError("deliberate renderer failure")

        monkeypatch.setattr(package, "generate_interactive_html", boom)
        out = tmp_path / "out"
        with pytest.raises(RuntimeError, match="Rendering failed"):
            viz.run(output_dir=out, project="t")
        log = (out / "t_run.log").read_text(encoding="utf-8")
        assert "STATUS: FAILED" in log

    def test_the_api_preflights_natures_renderer_like_the_cli(self, tmp_path, monkeypatch):
        # The API used to write CSV + HTML before discovering matplotlib was
        # missing, while the CLI refused at the boundary.
        from smartpca_viz import PCAVisualizer
        import smartpca_viz.render_pdf as report

        evec, _, _ = _tiny_inputs(tmp_path)
        meta = tmp_path / "meta.poplist"
        meta.write_text("====Ancient====\nPopA\nPopB\n", encoding="utf-8")
        viz = PCAVisualizer(evec=evec, meta=meta, config={"pdf_style": "nature"})
        monkeypatch.setattr(report, "HAS_MATPLOTLIB", False)

        out = tmp_path / "out"
        with pytest.raises(RuntimeError, match="requires Matplotlib"):
            viz.run(output_dir=out, project="t")
        assert not out.exists(), "the preflight runs before any file is written"


@pytest.mark.skipif(not HAS_MATPLOTLIB, reason="the CLI run draws the publication PDF")
class TestCLIEndToEnd:
    def test_explicit_modern_groups_survive_the_poplist(self, tmp_path, capsys):
        evec, modern, ancient = _tiny_inputs(tmp_path)
        out = tmp_path / "out"
        assert main([
            "--evec", evec, "--modern-poplist", modern,
            "--ancient-poplist", ancient, "--modern-groups", "ExtraGroup,Modern",
            "--project", "t", "--out", str(out),
        ]) == 0
        cfg = (out / "t_config.yaml").read_text(encoding="utf-8")
        assert "Modern" in cfg and "ExtraGroup" in cfg, (
            "--modern-poplist must not silently drop the names --modern-groups asked for"
        )
        err = capsys.readouterr().err
        assert "will never match a sample" not in err

    def test_the_api_writes_provenance_into_the_run_log(self, tmp_path):
        from smartpca_viz import PCAVisualizer

        evec, _, _ = _tiny_inputs(tmp_path)
        meta = tmp_path / "meta.poplist"
        meta.write_text("====Ancient====\nPopA\nPopB\n", encoding="utf-8")
        viz = PCAVisualizer(evec=evec, meta=meta)
        out = tmp_path / "api"
        viz.run(output_dir=out, project="api")
        log = (out / "api_run.log").read_text(encoding="utf-8")
        assert "renderer:" in log
        assert "pc_axes_plotted: 2" in log
