"""Tests for the parser module."""

from __future__ import annotations

from pathlib import Path
from smartpca_viz.config import default_config
from smartpca_viz.palette import GROUP_PALETTE, POP_PALETTE, SYMBOLS, sanitize_prefix
from smartpca_viz.parser import (
    parse_evec,
    parse_eigvals_line,
    parse_eval,
    parse_metadata,
    parse_metadata_csv,
    parse_metadata_poplist,
    parse_targets,
    merge_data,
    build_orders,
    assign_styles,
    bounds,
    explained_variance_labels,
    resolve_eigenvalues,
    resolve_project_prefix,
    check_file_exists,
)


class TestCheckFileExists:
    def test_existing_file(self):
        path = Path(__file__)
        warns = check_file_exists(path, "test")
        assert len(warns) == 0

    def test_missing_file(self, tmp_path):
        missing = tmp_path / "nope.txt"
        warns = check_file_exists(missing, "test")
        assert len(warns) == 1
        assert "not found" in warns[0]


class TestParseEvec:
    def test_real_evec(self):
        evec = Path(__file__).parent.parent.parent / "smartpca.evec"
        rows, eigvals, warns = parse_evec(evec)
        assert len(rows) > 0
        assert len(eigvals) > 0
        assert "sample_id" in rows[0]
        assert "population" in rows[0]
        assert "PC1" in rows[0]

    def test_empty_file(self, tmp_path):
        empty = tmp_path / "empty.evec"
        empty.write_text("")
        rows, eigvals, warns = parse_evec(empty)
        assert len(rows) == 0

    def test_missing_file(self, tmp_path):
        missing = tmp_path / "missing.evec"
        rows, eigvals, warns = parse_evec(missing)
        assert len(rows) == 0
        assert any("not found" in w for w in warns)


class TestParseEigvalsLine:
    def test_basic(self):
        assert parse_eigvals_line("#eigvals: 1.0 2.0 3.0") == [1.0, 2.0, 3.0]

    def test_no_colon(self):
        vals = parse_eigvals_line("#eigvals 0.5 1.5")
        assert len(vals) == 2

    def test_mixed_validity(self):
        vals = parse_eigvals_line("#eigvals: 1.0 abc 3.0")
        assert vals == [1.0, 3.0]


class TestParseEval:
    EVAL = Path(__file__).parent.parent.parent / "smartpca.eval"
    EVEC = Path(__file__).parent.parent.parent / "smartpca.evec"

    def test_real_eval(self):
        vals, source, warns = parse_eval(self.EVAL, self.EVEC)
        assert len(vals) > 0
        assert source == self.EVAL

    def test_sibling_used_when_nothing_requested(self):
        vals, source, warns = parse_eval(None, self.EVEC)
        assert len(vals) > 0
        assert source == self.EVAL

    def test_requested_missing_file_is_not_replaced(self):
        """regression: a missing --eval used to fall back to any *.eval nearby."""
        missing = self.EVAL.parent / "definitely_absent.eval"
        vals, source, warns = parse_eval(missing, self.EVEC)
        assert vals == []
        assert source is None
        assert any("not found" in w for w in warns)

    def test_unrelated_eval_is_not_globbed(self, tmp_path):
        """regression: a leftover .eval from another run relabelled the axes."""
        evec = tmp_path / "run2.evec"
        evec.write_text("#eigvals: 1.0 0.5\nsample1 PopA 0.1 0.2\n")
        (tmp_path / "leftover_from_run1.eval").write_text("99.0\n88.0\n")
        vals, source, warns = parse_eval(None, evec)
        assert vals == []
        assert source is None

    def test_non_numeric_lines_warn(self, tmp_path):
        path = tmp_path / "odd.eval"
        path.write_text("# comment\n10.0\nnot-a-number\n5.0\n")
        vals, source, warns = parse_eval(path, tmp_path / "x.evec")
        assert vals == [10.0, 5.0]
        assert any("non-numeric" in w for w in warns)


class TestResolveEigenvalues:
    def test_prefers_eval(self):
        vals, prov, warns = resolve_eigenvalues([10.0, 5.0], None, [10.0], default_config())
        assert vals == [10.0, 5.0]
        assert prov["eigenvalue_count"] == 2
        assert prov["eigenvalue_source"] == "eval"

    def test_disagreement_is_reported(self):
        vals, prov, warns = resolve_eigenvalues(
            [10.0, 5.0, 1.0], Path("smartpca.eval"), [10.0, 5.0], default_config()
        )
        assert any("Eigenvalue count differs" in w for w in warns)
        assert prov["eigenvalue_source"] == "eval:smartpca.eval"

    def test_evec_preference(self):
        vals, prov, warns = resolve_eigenvalues(
            [10.0, 5.0], Path("a.eval"), [10.0], {"eigenvalue_source": "evec"}
        )
        assert vals == [10.0]
        assert prov["eigenvalue_source"] == "evec:#eigvals"

    def test_evec_preference_without_evec_falls_back_with_warning(self):
        vals, prov, warns = resolve_eigenvalues(
            [10.0], Path("a.eval"), [], {"eigenvalue_source": "evec"}
        )
        assert vals == [10.0]
        assert any("no #eigvals line" in w for w in warns)

    def test_eval_preference_without_eval_falls_back_with_warning(self):
        vals, prov, warns = resolve_eigenvalues(
            [], None, [7.0], {"eigenvalue_source": "eval"}
        )
        assert vals == [7.0]
        assert any("falling back" in w for w in warns)

    def test_evec_only_percentages_are_caveated(self):
        vals, prov, warns = resolve_eigenvalues([], None, [4.0, 1.0], default_config())
        assert vals == [4.0, 1.0]
        assert any("overstates explained variance" in w for w in warns)

    def test_nothing_available(self):
        vals, prov, warns = resolve_eigenvalues([], None, [], default_config())
        assert vals == []
        assert any("No eigenvalues available" in w for w in warns)

    def test_bad_preference_rejected(self):
        vals, prov, warns = resolve_eigenvalues(
            [1.0], None, [], {"eigenvalue_source": "both"}
        )
        assert vals == [1.0]
        assert any("eigenvalue_source='both'" in w for w in warns)


class TestParseMetadata:
    def test_real_poplist(self):
        path = Path(__file__).parent.parent.parent / "metadata.poplist"
        mapping, pop_order, group_order, warns = parse_metadata(path)
        assert len(mapping) > 0
        assert len(group_order) > 0
        assert len(pop_order) > 0

    def test_missing_file(self, tmp_path):
        missing = tmp_path / "missing.txt"
        mapping, pop_order, group_order, warns = parse_metadata(missing)
        assert len(mapping) == 0
        assert any("not found" in w for w in warns)


class TestMetaPoplist:
    def test_basic_structure(self, tmp_path):
        f = tmp_path / "test.poplist"
        f.write_text("====Group1====\nPopA\nPopB\n\n====Group2====\nPopC\n")
        mapping, pop_order, group_order, warns = parse_metadata_poplist(f)
        assert mapping == {"PopA": "Group1", "PopB": "Group1", "PopC": "Group2"}
        assert group_order == ["Group1", "Group2"]

    def test_duplicate_population(self, tmp_path):
        f = tmp_path / "dup.poplist"
        f.write_text("====G1====\nPopA\n====G2====\nPopA\n")
        mapping, pop_order, group_order, warns = parse_metadata_poplist(f)
        assert "PopA" in mapping
        assert len([w for w in warns if "appears in" in w]) == 1

    def test_no_headers(self, tmp_path):
        f = tmp_path / "noheader.poplist"
        f.write_text("PopA\nPopB\n")
        mapping, pop_order, group_order, warns = parse_metadata_poplist(f)
        assert mapping == {"PopA": "Unknown", "PopB": "Unknown"}
        assert any("headers" in w for w in warns)

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.poplist"
        f.write_text("")
        mapping, pop_order, group_order, warns = parse_metadata_poplist(f)
        assert len(mapping) == 0


class TestMetaCsv:
    def test_basic_csv(self, tmp_path):
        f = tmp_path / "test.csv"
        f.write_text("population,group\nPopA,Group1\nPopB,Group2\n")
        mapping, pop_order, group_order, warns = parse_metadata_csv(f)
        assert mapping == {"PopA": "Group1", "PopB": "Group2"}

    def test_missing_column(self, tmp_path):
        f = tmp_path / "bad.csv"
        f.write_text("name,value\nx,1\n")
        import pytest
        with pytest.raises(ValueError, match="must contain"):
            parse_metadata_csv(f)


class TestParseTargets:
    def test_basic(self, tmp_path):
        f = tmp_path / "targets.csv"
        f.write_text("sample_id,label\nS1,Target1\nS2,Target2\n")
        targets, warns = parse_targets(f)
        assert len(targets) == 2
        assert targets[0]["sample_id"] == "S1"
        assert targets[0]["target_label"] == "Target1"

    def test_missing_file(self, tmp_path):
        targets, warns = parse_targets(tmp_path / "missing.csv")
        assert len(targets) == 0
        assert any("not found" in w for w in warns)

    def test_none_path(self):
        targets, warns = parse_targets(None)
        assert len(targets) == 0
        assert len(warns) == 0

    def test_missing_id_uses_self(self, tmp_path):
        f = tmp_path / "targets.csv"
        f.write_text("sample_id\nS1\n")
        targets, warns = parse_targets(f)
        assert targets[0]["target_label"] == "S1"


class TestMergeData:
    def test_basic_merge(self):
        rows = [{"sample_id": "S1", "population": "PopA", "PC1": 0.1, "PC2": -0.2}]
        metadata = {"PopA": "Group1"}
        config = {"target_groups": ["Target"], "modern_groups": [], "modern_background": False}
        merged, warns = merge_data(rows, metadata, [], config)
        assert len(merged) == 1
        assert merged[0]["group"] == "Group1"
        assert merged[0]["is_target"] is False

    def test_target_group(self):
        rows = [{"sample_id": "S1", "population": "PopA", "PC1": 0.1, "PC2": -0.2}]
        metadata = {"PopA": "Target"}
        config = {"target_groups": ["Target"], "modern_groups": [], "modern_background": False}
        merged, warns = merge_data(rows, metadata, [], config)
        assert merged[0]["is_target"] is True

    def test_missing_population(self):
        rows = [{"sample_id": "S1", "population": "MissingPop", "PC1": 0.1, "PC2": -0.2}]
        metadata = {"PopA": "Group1"}
        config = {"target_groups": ["Target"], "modern_groups": [], "modern_background": False}
        merged, warns = merge_data(rows, metadata, [], config)
        assert merged[0]["group"] == "Unknown"
        assert any("missing from metadata" in w for w in warns)

    def test_targets_none_accepted(self):
        """regression: the public API allows omitting targets, which used to raise."""
        rows = [{"sample_id": "S1", "population": "PopA", "PC1": 0.1, "PC2": -0.2}]
        config = {"target_groups": ["Target"], "modern_groups": [], "modern_background": False}
        merged, warns = merge_data(rows, {"PopA": "Group1"}, None, config)
        assert merged[0]["is_target"] is False
        merged, warns = merge_data(rows, None, None, config)
        assert merged[0]["group"] == "Unknown"


class TestAssignStyles:
    def _rows(self, n_groups, n_pops_per_group):
        rows = []
        for g in range(n_groups):
            for p in range(n_pops_per_group):
                rows.append(
                    {
                        "sample_id": f"S{g}_{p}",
                        "population": f"Pop{g}_{p}",
                        "group": f"G{g}",
                        "PC1": 0.0,
                        "PC2": 0.0,
                    }
                )
        return rows

    def _cfg(self, color_by="group"):
        cfg = default_config()
        cfg["color_by"] = color_by
        return cfg

    def test_returns_styles_and_warnings(self):
        rows = self._rows(1, 1)
        styles, warns = assign_styles(rows, ["G0"], ["Pop0_0"], self._cfg())
        assert styles.group_colors["G0"] == GROUP_PALETTE[0]
        assert rows[0]["group_color"] == GROUP_PALETTE[0]
        assert rows[0]["population_color"] == POP_PALETTE[0]
        assert warns == []

    def test_group_palette_exhaustion_warns_only_when_used(self):
        rows = self._rows(len(GROUP_PALETTE) + 3, 1)
        groups = [f"G{i}" for i in range(len(GROUP_PALETTE) + 3)]
        pops = [f"Pop{i}_0" for i in range(len(GROUP_PALETTE) + 3)]
        _styles, warns = assign_styles(rows, groups, pops, self._cfg("group"))
        assert any("group-palette" in w for w in warns)
        assert not any("population-palette" in w for w in warns)

        _styles, warns = assign_styles(rows, groups, pops, self._cfg("population"))
        assert not any("group-palette" in w for w in warns)

    def test_population_palette_exhaustion_warns_when_coloring_by_population(self):
        rows = self._rows(1, len(POP_PALETTE) + 2)
        pops = [f"Pop0_{p}" for p in range(len(POP_PALETTE) + 2)]
        _styles, warns = assign_styles(rows, ["G0"], pops, self._cfg("population"))
        assert any("population-palette" in w for w in warns)

    def test_symbol_collision_warns(self):
        """regression: 110 populations silently shared 8 symbols."""
        rows = self._rows(1, len(SYMBOLS) + 2)
        pops = [f"Pop0_{p}" for p in range(len(SYMBOLS) + 2)]
        _styles, warns = assign_styles(rows, ["G0"], pops, self._cfg("group"))
        assert any("collide" in w for w in warns)

    def test_target_group_color_override(self):
        rows = self._rows(1, 1)
        rows[0]["group"] = "Target"
        cfg = self._cfg()
        cfg["target_groups"] = ["Target"]
        cfg["target_color"] = "#D81B60"
        styles, _warns = assign_styles(rows, ["Target"], ["Pop0_0"], cfg)
        assert styles.group_colors["Target"] == "#D81B60"
        assert rows[0]["group_color"] == "#D81B60"

    def test_unknown_group_gets_grey(self):
        rows = self._rows(1, 1)
        styles, _warns = assign_styles(rows, ["G0"], ["Pop0_0"], self._cfg())
        assert styles.group_colors["Unknown"] == "#999999"


class TestSanitizePrefix:
    def test_cjk_survives(self):
        """regression: an ASCII-only blacklist turned Chinese names into '_'."""
        assert sanitize_prefix("僧人") == "僧人"
        assert sanitize_prefix("monk 明朝") == "monk_明朝"

    def test_path_separators_removed(self):
        assert "/" not in sanitize_prefix("a/b:c")
        assert sanitize_prefix("../../etc/passwd") == "etc_passwd"

    def test_empty_falls_back(self):
        assert sanitize_prefix("   ") == "smartpca_viz"
        assert sanitize_prefix("###") == "smartpca_viz"


class TestBounds:
    def test_basic(self):
        rows = [{"PC1": 0.0, "PC2": 0.0}, {"PC1": 1.0, "PC2": 1.0}]
        min_x, max_x, min_y, max_y = bounds(rows)
        assert min_x < 0  # padding
        assert max_x > 1

    def test_single_point(self):
        rows = [{"PC1": 0.5, "PC2": 0.5}]
        min_x, max_x, min_y, max_y = bounds(rows)
        assert max_x > min_x


class TestExplainedVariance:
    def test_with_eigvals(self):
        x_l, y_l = explained_variance_labels([30.0, 20.0, 10.0])
        assert "50.00%" in x_l  # 30/60
        assert "33.33%" in y_l  # 20/60

    def test_empty(self):
        x_l, y_l = explained_variance_labels([])
        assert x_l == "PC1"

    def test_single(self):
        x_l, y_l = explained_variance_labels([10.0])
        assert x_l == "PC1"


class TestResolveProject:
    def test_cli_arg(self):
        assert resolve_project_prefix("MyProject", []) == "MyProject"

    def test_from_target(self):
        targets = [{"target_label": "Sample1"}]
        assert "Sample1" in resolve_project_prefix(None, targets)

    def test_fallback(self):
        assert resolve_project_prefix(None, []) == "smartpca_viz"
