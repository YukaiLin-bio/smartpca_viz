"""Tests for the config module.

Each test that pins a fixed behaviour says so in its name: the ones marked
"regression" were broken in v2.0.0, where the config file was parsed by a
hand-rolled line reader.
"""

from __future__ import annotations

from pathlib import Path
import re

from smartpca_viz.config import (
    STYLE_PRESETS,
    apply_style_preset,
    default_config,
    is_hex_color,
    load_config,
    validate_config,
    write_yaml,
)


def _write(tmp_path: Path, text: str, name: str = "cfg.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestDefaultConfig:
    def test_returns_dict(self):
        assert isinstance(default_config(), dict)

    def test_has_required_keys(self):
        cfg = default_config()
        assert cfg["point_size"] == 5.0
        assert cfg["color_by"] == "group"
        assert "modern_background" in cfg

    def test_defaults_themselves_validate(self):
        assert validate_config(default_config()) == []

    def test_every_key_is_a_string(self):
        assert all(isinstance(k, str) for k in default_config())


class TestLoadConfig:
    def test_none_path(self):
        cfg, warns = load_config(None)
        assert warns == []
        assert cfg["color_by"] == "group"

    def test_missing_file(self, tmp_path):
        cfg, warns = load_config(tmp_path / "nonexistent.yaml")
        assert len(warns) == 1
        assert "not found" in warns[0]

    def test_reads_values(self, tmp_path):
        cfg, warns = load_config(_write(tmp_path, "color_by: population\npoint_size: 2.5\n"))
        assert warns == []
        assert cfg["color_by"] == "population"
        assert cfg["point_size"] == 2.5

    def test_unlisted_keys_keep_their_defaults(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "point_size: 1.0\n"))
        assert cfg["color_by"] == default_config()["color_by"]

    # ── regression: v2.0.0 line parser ────────────────────────────

    def test_inline_comment_is_not_part_of_a_number(self, tmp_path):
        """regression: '4.5 # larger' used to become the string '4.5 # larger'."""
        cfg, _ = load_config(_write(tmp_path, "point_size: 4.5 # larger\n"))
        assert cfg["point_size"] == 4.5

    def test_inline_comment_is_not_part_of_a_color(self, tmp_path):
        """regression: target_color picked up the trailing comment text."""
        cfg, _ = load_config(_write(tmp_path, 'target_color: "#D81B60" # pink\n'))
        assert cfg["target_color"] == "#D81B60"

    def test_negative_boolean_words(self, tmp_path):
        """regression: 'no' stayed the truthy string 'no' and enabled the option."""
        for word in ("no", "off", "false", "False"):
            cfg, _ = load_config(_write(tmp_path, f"modern_background: {word}\n"))
            assert cfg["modern_background"] is False, word

    def test_positive_boolean_words(self, tmp_path):
        for word in ("yes", "on", "true", "True"):
            cfg, _ = load_config(_write(tmp_path, f"label_targets: {word}\n"))
            assert cfg["label_targets"] is True, word

    def test_block_list(self, tmp_path):
        cfg, _ = load_config(
            _write(tmp_path, "modern_groups:\n  - Han\n  - Tungusic\n")
        )
        assert cfg["modern_groups"] == ["Han", "Tungusic"]

    def test_flow_list(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "target_groups: [Target, SZY]\n"))
        assert cfg["target_groups"] == ["Target", "SZY"]

    def test_empty_list_becomes_list_not_none(self, tmp_path):
        """regression: 'modern_groups:' yielded None and crashed iteration."""
        cfg, _ = load_config(_write(tmp_path, "modern_groups:\n"))
        assert cfg["modern_groups"] == []

    def test_unknown_key_is_reported_with_suggestion(self, tmp_path):
        """regression: typos were swallowed silently."""
        _, warns = load_config(_write(tmp_path, "coler_by: group\n"))
        assert any("coler_by" in w for w in warns)
        assert any("color_by" in w for w in warns)

    def test_empty_file_is_reported(self, tmp_path):
        """regression: an empty file yielded no warning, so the caller thought a
        config had been supplied and skipped its own defaults."""
        _, warns = load_config(_write(tmp_path, ""))
        assert any("empty" in w for w in warns)

    def test_nested_mapping_is_reported(self, tmp_path):
        """regression: nesting was flattened into bogus top-level keys."""
        cfg, warns = load_config(_write(tmp_path, "output:\n  pdf: true\n"))
        assert any("nested" in w for w in warns)
        assert "pdf" not in cfg

    def test_syntax_error_reports_position(self, tmp_path):
        _, warns = load_config(_write(tmp_path, "a: [1,2\n  b: ]\n"))
        assert any("invalid YAML" in w and "line" in w for w in warns)

    def test_bom_is_tolerated(self, tmp_path):
        """regression: a BOM'd file was parsed as a key named '\\ufeffcolor_by'."""
        path = tmp_path / "bom.yaml"
        path.write_bytes("\ufeffcolor_by: population\n".encode("utf-8"))
        cfg, warns = load_config(path)
        assert cfg["color_by"] == "population"
        assert warns == []

    def test_crlf_is_tolerated(self, tmp_path):
        path = tmp_path / "crlf.yaml"
        path.write_bytes(b"point_size: 3.0\r\ncolor_by: population\r\n")
        cfg, _ = load_config(path)
        assert cfg["point_size"] == 3.0
        assert cfg["color_by"] == "population"


class TestStylePreset:
    """regression: `pdf_style: nature` in a file styled nothing but the axes."""

    def test_nature_style_brings_the_palette(self, tmp_path):
        cfg, warns = load_config(_write(tmp_path, "pdf_style: nature\n"))
        assert warns == []
        assert cfg["target_color"] == "#D81B60"
        assert cfg["target_outline_color"] == "#222222"
        assert cfg["target_label_fontsize"] == 8
        assert cfg["modern_background_color"] == "#B0B8C4"
        assert validate_config(cfg) == []

    def test_sci_style_keeps_the_sci_defaults(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "pdf_style: sci\n"))
        assert cfg["target_color"] == default_config()["target_color"]
        assert cfg["point_size"] == default_config()["point_size"]

    def test_explicit_key_beats_the_preset(self, tmp_path):
        cfg, _ = load_config(
            _write(tmp_path, "pdf_style: nature\ntarget_color: '#0000ff'\npoint_size: 9\n")
        )
        assert cfg["target_color"] == "#0000ff"
        assert cfg["point_size"] == 9
        # untouched keys still come from the preset
        assert cfg["target_outline_color"] == "#222222"

    def test_a_key_the_preset_does_not_own_is_untouched(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "pdf_style: nature\ncolor_by: population\n"))
        assert cfg["color_by"] == "population"

    def test_preset_only_uses_known_options(self):
        known = set(default_config())
        for style, preset in STYLE_PRESETS.items():
            unknown = set(preset) - known
            assert not unknown, f"{style}: {sorted(unknown)}"

    def test_misspelled_style_gets_no_preset_and_is_reported(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "pdf_style: Nature\n"))
        assert cfg["target_color"] == default_config()["target_color"]
        assert any("pdf_style" in i for i in validate_config(cfg))

    def test_preset_survives_the_written_config_round_trip(self, tmp_path):
        cfg, _ = load_config(_write(tmp_path, "pdf_style: nature\n"))
        written = tmp_path / "written.yaml"
        write_yaml(written, cfg)
        again, warns = load_config(written)
        assert warns == []
        assert again == cfg

    def test_apply_style_preset_is_in_place(self):
        cfg = default_config()
        cfg["pdf_style"] = "nature"
        apply_style_preset(cfg, set())
        assert cfg["target_color"] == "#D81B60"
        # an explicitly supplied key is left alone
        cfg2 = default_config()
        cfg2["pdf_style"] = "nature"
        apply_style_preset(cfg2, {"target_color"})
        assert cfg2["target_color"] == default_config()["target_color"]


class TestWriteYaml:
    def test_round_trips_every_default(self, tmp_path):
        """regression: v2.0.0 wrote 'target_color: #D81B60', which a YAML parser
        reads as a comment, and a leading '---' that its own reader rejected."""
        cfg = default_config()
        out = tmp_path / "emitted.yaml"
        write_yaml(out, cfg)
        reloaded, warns = load_config(out, default_config())
        assert warns == []
        assert reloaded == cfg

    def test_round_trips_awkward_values(self, tmp_path):
        cfg = default_config()
        cfg.update(
            target_color="#D81B60",
            modern_groups=["Han", "Tungusic"],
            pdf_nature_col_width=3.5,
            modern_label_mode="population",
            label_targets=False,
            ancient_groups=[],
        )
        out = tmp_path / "emitted.yaml"
        write_yaml(out, cfg)
        assert load_config(out, default_config())[0] == cfg

    def test_empty_list_writes_flow_style(self, tmp_path):
        cfg = default_config()
        cfg["ancient_groups"] = []
        out = tmp_path / "emitted.yaml"
        write_yaml(out, cfg)
        assert "ancient_groups: []" in out.read_text(encoding="utf-8")


class TestValidateConfig:
    def test_valid_config(self):
        assert validate_config(default_config()) == []

    def test_invalid_point_size(self):
        cfg = default_config()
        cfg["point_size"] = -1
        assert any("point_size" in i for i in validate_config(cfg))

    def test_non_numeric_point_size(self):
        cfg = default_config()
        cfg["point_size"] = "big"
        assert any("point_size" in i for i in validate_config(cfg))

    def test_boolean_rejected_where_number_expected(self):
        cfg = default_config()
        cfg["point_size"] = True
        assert any("point_size" in i for i in validate_config(cfg))

    def test_alpha_out_of_range(self):
        cfg = default_config()
        cfg["modern_background_alpha"] = 1.5
        assert any("modern_background_alpha" in i for i in validate_config(cfg))

    def test_bad_enum(self):
        cfg = default_config()
        cfg["pdf_style"] = "nuture"
        issues = validate_config(cfg)
        assert any("pdf_style" in i and "nature" in i for i in issues)

    def test_bad_color(self):
        cfg = default_config()
        cfg["target_color"] = "red"
        assert any("target_color" in i for i in validate_config(cfg))

    def test_groups_must_be_lists(self):
        cfg = default_config()
        cfg["target_groups"] = "Target"
        assert any("target_groups" in i for i in validate_config(cfg))

    def test_nature_requires_matplotlib(self):
        cfg = default_config()
        cfg["pdf_style"] = "nature"
        cfg["publication_renderer"] = "simplepdf-draft"
        assert any("nature" in i for i in validate_config(cfg))

    def test_unknown_output_format(self):
        cfg = default_config()
        cfg["output_formats"] = ["pdf", "eps"]
        assert any("output_formats" in i for i in validate_config(cfg))

    def test_extended_target_shapes_accepted(self):
        for shape in ("cross", "x", "pentagon", "hexagon"):
            cfg = default_config()
            cfg["target_shape"] = shape
            assert validate_config(cfg) == [], shape


class TestIsHexColor:
    def test_accepted(self):
        assert is_hex_color("#D81B60")
        assert is_hex_color("#abc")
        assert is_hex_color("abc")

    def test_rejected(self):
        assert not is_hex_color("red")
        assert not is_hex_color("#GGHHII")
        assert not is_hex_color("#AB")
        assert not is_hex_color(None)
        assert not is_hex_color(4)


class TestAiModelSetting:
    """The assistant panel's model name: the only AI value this tool ships.

    The API key is deliberately not a config key — it is pasted into the page at
    the moment of use, so a config file, a run log and a share link can never carry
    one.  These pin both halves: the shipped name reaches the page, and no
    credential can be configured into a run.
    """

    def test_default_names_the_shipped_model(self):
        assert default_config()["ai_model"] == "deepseek-v4-flash"

    def test_round_trips_through_yaml(self, tmp_path):
        config = default_config()
        config["ai_model"] = "some-other-name"
        path = tmp_path / "c.yaml"
        write_yaml(path, config)
        reloaded, warns = load_config(path, default_config())
        assert warns == []
        assert reloaded["ai_model"] == "some-other-name"

    def test_cli_flag_reaches_config(self):
        from smartpca_viz.cli import parse_args

        assert parse_args(["--ai-model", "some-other-name"]).ai_model == "some-other-name"

    def test_an_untouched_flag_leaves_the_default_in_place(self):
        """``main`` applies this override only ``if args.ai_model``.

        A default of ``""`` instead of ``None`` would blank the field in every page
        built without the flag, so the panel opens with nothing pre-filled.
        """
        from smartpca_viz.cli import parse_args

        assert parse_args([]).ai_model is None

    def test_no_credential_is_configurable(self):
        for key in default_config():
            assert not re.search(r"(?i)key|token|secret|passw|api", key), key
        from smartpca_viz.cli import parse_args

        dests = " ".join(parse_args([]).__dict__)
        assert not re.search(r"(?i)key|token|secret|passw|api", dests), dests
