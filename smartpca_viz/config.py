"""Configuration loading, validation, and defaults.

Config files are YAML, parsed with PyYAML so that comments, quoting, nesting and
boolean spellings behave the way a user expects of a `.yaml` file. The emitted
`*_config.yaml` provenance artifact is written by this module (not
`yaml.safe_dump`) so that it stays human-readable and always round-trips.
"""

from __future__ import annotations

import difflib
import math
import re
from pathlib import Path
from typing import Any

try:
    import yaml

    HAS_YAML = True
except ImportError:  # pragma: no cover - exercised only without PyYAML
    HAS_YAML = False


def default_config() -> dict[str, Any]:
    return {
        "color_by": "group",
        "label_targets": True,
        "target_shape": "star",
        "target_color": "#FFD400",
        "target_size_multiplier": 1.8,
        "target_outline_color": "#FF0000",
        "legend_order": "metadata",
        "html_default_view": "global",
        # Third axis. Off means no PC3 anywhere: the merged CSV keeps its eight
        # columns and the report keeps its page count, so a run that does not ask
        # for 3D stays byte-for-byte what it was before this option existed.
        "view_3d": False,
        # The model name the page's assistant panel pre-fills.  This tool does not
        # check it: DeepSeek's documentation is behind a key (an unauthenticated
        # read of api.deepseek.com comes back 401), so the only honest answer about
        # which strings it accepts is its own 400 response, which the page shows
        # verbatim.  It lives in the config so a run records the name it shipped,
        # and the field stays editable in the page before anything is sent.
        "ai_model": "deepseek-v4-flash",
        "focus_targets_button": True,
        "enable_lasso": True,
        "enable_export_selected_csv": True,
        "enable_search": True,
        "enable_population_highlight": True,
        "enable_group_highlight": True,
        "pdf_style": "sci",
        "pdf_language": "english",
        "target_groups": ["Target"],
        "modern_background": False,
        "modern_groups": [
            "Han",
            "Austronesian",
            "Austroasiatic",
            "Hmong-Mien",
            "Japanese-Korean",
            "Mongolian",
            "Tai-Kadai",
            "Tibetan-Burman",
        ],
        "ancient_groups": [],
        "modern_background_color": "#6699CC",
        "modern_background_alpha": 0.55,
        # Diameter ratio against the foreground points, in every renderer.
        # It used to be a radius ratio in HTML and the SimplePDF draft but an
        # area ratio in matplotlib, so the same number drew the background
        # 1.73x wider in one file and 1.0x wider in another.
        "modern_background_size_multiplier": 1.0,
        "modern_background_show_legend": False,
        "modern_background_labels": False,
        "html_use_webgl_threshold": 2000,
        # Optional HTML-only payload extensions (never alter the merged CSV).
        "html_extra_pcs": False,
        "html_max_pcs": 10,
        "point_size": 5.0,
        "target_label_fontsize": 12,
        "pdf_width_in": 8.0,
        "pdf_height_in": 6.5,
        "pdf_combine_plot_and_legend": True,
        "pdf_combined_width_in": 12.0,
        "pdf_combined_height_in": 14.2,
        "pdf_dpi": 600,
        "output_formats": ["pdf"],
        # Publication renderer contract
        "publication_renderer": "matplotlib",
        "publication_legend": "groups",
        "modern_render_mode": "points",
        "modern_centroid_labels": False,
        "modern_label_mode": "none",
        "publication_target_label": True,
        "publication_output_svg": True,
        # Nature style geometry. pdf_nature_col_width is the *page* width
        # (89 mm single column); the square plot fills what the legend leaves.
        "pdf_nature_col_width": 3.5,
        "pdf_nature_max_width": 7.09,
        "pdf_nature_legend_max_rows": 8,
        # Print one PC unit the same number of points on both axes. The
        # interactive figure has done this since E14; off here means the static
        # figure stretches whichever axis is shorter.
        "pdf_equal_aspect": False,
        # Page widths (mm) the figure snaps up to, so it can only ever be an
        # accepted journal width. [] disables snapping.
        "pdf_nature_width_tiers": [],
        # Group summary layer: convex hull or 95% confidence ellipse per
        # modern-background group, each with a centroid marker and +-1 SD bars.
        # Ancient and target groups are left out on purpose — the layer
        # characterises the reference clouds the other samples sit among.
        "group_envelope": "none",
        # Second panel magnifying the target cluster and its nearest samples.
        "target_inset": False,
        # Whether that panel also carries the target labels. They are never
        # dropped from the figure, only moved: the main view keeps its own
        # switch (publication_target_label), so with both on every label is
        # drawn twice.
        "inset_target_labels": True,
        # Density overlay
        "kde_shared_scale": True,
        "kde_grid_size": 400,
        # Which eigenvalue set the axis "explained variance" percentages use
        "eigenvalue_source": "auto",
    }


# ─── Loading ───────────────────────────────────────────────────────

# Applied whenever pdf_style resolves to this style, for every key the user did
# not set explicitly. Without it, `pdf_style: nature` in a config file kept the
# sci palette (yellow targets with red outlines) and the 12 pt label size, so
# the style only looked Nature-like.
STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "nature": {
        "pdf_nature_col_width": 3.5,
        "point_size": 4.5,
        "target_color": "#D81B60",
        "target_outline_color": "#222222",
        "target_size_multiplier": 1.2,
        "target_label_fontsize": 8,
        "label_targets": False,
        "modern_background_color": "#B0B8C4",
        "modern_background_alpha": 0.45,
        # The background cloud is meant to be read as context, not as the
        # subject. 2.5 drew it 2.9x the area of the ancient points, so the
        # layer that was deliberately faded was also the layer that caught the
        # eye first. 0.9 puts the background just under the foreground diameter
        # and leaves the separation to alpha and tint.
        "modern_background_size_multiplier": 0.9,
        "modern_label_mode": "population",
        "publication_target_label": True,
        # An isotropic page matches the interactive figure, and the width may
        # only ever be one an editor accepts.
        "pdf_equal_aspect": True,
        "pdf_nature_width_tiers": [89, 120, 160, 180],
    },
    "sci": {},
}


def apply_style_preset(config: dict[str, Any], explicit_keys: set[str]) -> None:
    """Fill in the pdf_style preset for keys the user did not set, in place.

    The lookup is exact, like every other ``pdf_style == "nature"`` comparison in
    the tool, so a misspelled style cannot style the figure while
    ``validate_config`` still reports it as unknown.
    """
    preset = STYLE_PRESETS.get(str(config.get("pdf_style", "sci")))
    if not preset:
        return
    for key, value in preset.items():
        if key not in explicit_keys:
            config[key] = value


# Keys whose default is a list, so `key:` (null) becomes [] instead of crashing
# every downstream `for ... in config[key]`.
_LIST_KEYS = frozenset(
    key for key, value in default_config().items() if isinstance(value, list)
)


def _yaml_error_message(exc: Exception) -> str:
    """Turn a PyYAML exception into a single line with a position."""
    problem = getattr(exc, "problem", None) or str(exc)
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    if mark is not None:
        return f"line {mark.line + 1}, column {mark.column + 1}: {problem}"
    return str(problem)


def load_config(
    path: Path | None,
    base_config: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Load config from a YAML file. Returns (config, warnings).

    Unknown keys are kept (so a newer file still works with an older build) but
    reported, because a typo'd key otherwise silently changes the figure with no
    trace.

    After the file is overlaid, the `pdf_style` preset fills every preset key the
    file did not set, so a Nature config is Nature-styled without repeating the
    palette in the file.
    """
    config = dict(base_config) if base_config is not None else default_config()
    warnings: list[str] = []

    if path is None:
        return config, warnings
    if not path.exists():
        warnings.append(f"[config] Config file not found: {path}")
        return config, warnings
    if not path.is_file():
        warnings.append(f"[config] Config path is not a file: {path}")
        return config, warnings
    if not HAS_YAML:
        warnings.append(
            f"[config] PyYAML is not installed, so {path.name} was NOT read and "
            "built-in defaults are in use. Install with: pip install PyYAML"
        )
        return config, warnings

    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(f"[config] Could not read {path}: {exc}")
        return config, warnings

    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        warnings.append(
            f"[config] {path.name}: invalid YAML ({_yaml_error_message(exc)}); "
            "built-in defaults are in use"
        )
        return config, warnings

    if loaded is None:
        warnings.append(
            f"[config] {path.name} is empty; built-in defaults are in use"
        )
        return config, warnings
    if not isinstance(loaded, dict):
        warnings.append(
            f"[config] {path.name} must hold a key/value mapping, found "
            f"{type(loaded).__name__}; built-in defaults are in use"
        )
        return config, warnings

    known = set(default_config())
    applied: set[str] = set()
    for key, value in loaded.items():
        if not isinstance(key, str):
            warnings.append(f"[config] {path.name}: ignoring non-string key {key!r}")
            continue
        if isinstance(value, dict):
            warnings.append(
                f"[config] {key}: nested mappings are not supported "
                f"(found {value!r}); ignoring this key"
            )
            continue
        if value is None:
            if key in _LIST_KEYS:
                value = []
            else:
                warnings.append(
                    f"[config] {key}: value is empty; keeping the default "
                    f"{config.get(key)!r}"
                )
                applied.add(key)
                continue
        if key not in known:
            hint = difflib.get_close_matches(key, sorted(known), n=1, cutoff=0.6)
            suggestion = f" — did you mean {hint[0]!r}?" if hint else ""
            warnings.append(
                f"[config] {key}: not a known option (value {value!r}); it is "
                f"applied verbatim{suggestion}"
            )
        config[key] = value
        applied.add(key)

    apply_style_preset(config, applied)
    return config, warnings


# ─── Writing ───────────────────────────────────────────────────────

# A scalar that a YAML parser would misread if written bare: '#...' is a comment,
# 'no'/'on'/'y'/'~' are booleans/null, '1.2'/'0x10'/'12:30'/'2026-01-01' become
# non-strings, and control/line-break characters must be double-quoted escaped.
# Written without re.VERBOSE so '#' and spaces are never parsed as regex comments.
_YAML_AMBIGUOUS = re.compile(
    r"^\s|\s$|^\s*$"
    r"""|^[-?:,\[\]{}#&*!|>'"%@`]"""
    r"|:\s|:$|\s#"
    r"|[\x00-\x1f\x7f\u0085\u2028\u2029]"
    r"|^(?:---|\.\.\.)$"
    r"|^(?:~|null|true|false|yes|no|on|off|y|n)$"
    r"|^[+-]?(?:\.(?:inf|nan)|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9_]+)?)$"
    r"|^[+-]?0[xXoObB][0-9a-fA-F_]+$"
    r"|^[+-]?[0-9]+(?::[0-5]?[0-9])+(?:\.[0-9]*)?$"
    r"|^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[Tt\s][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:?[0-9]{2})?)?$",
    re.IGNORECASE,
)


def _escape_yaml_double_quoted(text: str) -> str:
    """Escape a string as a double-quoted YAML scalar that round-trips losslessly."""
    parts: list[str] = ['"']
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            parts.append("\\\\")
        elif ch == '"':
            parts.append('\\"')
        elif ch == "\n":
            parts.append("\\n")
        elif ch == "\r":
            parts.append("\\r")
        elif ch == "\t":
            parts.append("\\t")
        elif code < 0x20 or code == 0x7F:
            parts.append(f"\\x{code:02x}")
        elif ch == "\u0085":
            parts.append("\\N")
        elif ch == "\u2028":
            parts.append("\\L")
        elif ch == "\u2029":
            parts.append("\\P")
        else:
            parts.append(ch)
    parts.append('"')
    return "".join(parts)


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, float):
        if math.isnan(value):
            return ".nan"
        if math.isinf(value):
            return ".inf" if value > 0 else "-.inf"
        return str(value)
    if isinstance(value, int):
        return str(value)
    text = str(value)
    if _YAML_AMBIGUOUS.search(text):
        return _escape_yaml_double_quoted(text)
    return text


def write_yaml(path: Path, config: dict[str, Any]) -> None:
    """Write configuration to a YAML file that `load_config` reads back unchanged."""
    with path.open("w", encoding="utf-8") as handle:
        for key, value in config.items():
            if isinstance(value, list):
                if not value:
                    handle.write(f"{key}: []\n")
                    continue
                handle.write(f"{key}:\n")
                for item in value:
                    handle.write(f"  - {_yaml_scalar(item)}\n")
            else:
                handle.write(f"{key}: {_yaml_scalar(value)}\n")


# ─── Validation ────────────────────────────────────────────────────

ENUMS: dict[str, set[Any]] = {
    "color_by": {"group", "population"},
    "pdf_style": {"sci", "nature"},
    "publication_renderer": {"matplotlib", "simplepdf-draft"},
    "target_shape": {"star", "circle", "square", "triangle", "diamond", "cross", "x",
                     "pentagon", "hexagon"},
    "modern_label_mode": {"none", "population"},
    "modern_render_mode": {"points", "density"},
    "legend_order": {"metadata", "alphabetical", "abundance"},
    "pdf_language": {"english", "chinese"},
    "html_default_view": {"global", "targets"},
    "eigenvalue_source": {"auto", "eval", "evec"},
    "publication_legend": {"groups", "populations", "none"},
    "group_envelope": {"none", "convex", "ellipse95"},
}

POSITIVE_NUMBERS = (
    "point_size",
    "target_size_multiplier",
    "modern_background_size_multiplier",
    "target_label_fontsize",
    "pdf_width_in",
    "pdf_height_in",
    "pdf_combined_width_in",
    "pdf_combined_height_in",
    "pdf_nature_col_width",
    "pdf_nature_max_width",
    "pdf_nature_legend_max_rows",
    "pdf_dpi",
    "html_use_webgl_threshold",
    "html_max_pcs",
    "kde_grid_size",
)

ALPHA_0_1 = ("modern_background_alpha",)

COLOR_KEYS = (
    "target_color",
    "target_outline_color",
    "modern_background_color",
)

OUTPUT_FORMATS = {"pdf", "svg", "png", "tiff"}


def is_hex_color(value: Any) -> bool:
    """Accept #RGB and #RRGGBB, with or without the leading '#'."""
    if not isinstance(value, str):
        return False
    body = value.strip().lstrip("#")
    return len(body) in (3, 6) and all(c in "0123456789abcdefABCDEF" for c in body)


def validate_config(config: dict[str, Any]) -> list[str]:
    """Validate config values and return a list of warnings."""
    warnings: list[str] = []

    for key, allowed in ENUMS.items():
        value = config.get(key)
        if value is not None and value not in allowed:
            warnings.append(
                f"[config] {key}={value!r} is not one of {sorted(allowed)}"
            )

    for key in POSITIVE_NUMBERS:
        value = config.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            warnings.append(f"[config] {key} must be a number, got {value!r}")
        elif not math.isfinite(value) or value <= 0:
            warnings.append(
                f"[config] {key} must be a finite positive number, got {value!r}"
            )

    tiers = config.get("pdf_nature_width_tiers")
    if tiers is not None:
        if not isinstance(tiers, list):
            warnings.append(
                "[config] pdf_nature_width_tiers should be a list of widths in mm, "
                f"got {type(tiers).__name__}"
            )
        else:
            for value in tiers:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value <= 0
                ):
                    warnings.append(
                        f"[config] pdf_nature_width_tiers: {value!r} is not a "
                        "positive width in mm"
                    )

    for key in ALPHA_0_1:
        value = config.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            warnings.append(f"[config] {key} must be a number, got {value!r}")
        elif not math.isfinite(value) or not 0 <= value <= 1:
            warnings.append(f"[config] {key} must be between 0 and 1, got {value!r}")

    for key in COLOR_KEYS:
        value = config.get(key)
        if value is not None and not is_hex_color(value):
            warnings.append(
                f"[config] {key}={value!r} is not a hex color such as \"#D81B60\""
            )

    for key in ("target_groups", "modern_groups", "ancient_groups"):
        value = config.get(key)
        if value is not None and not isinstance(value, list):
            warnings.append(f"[config] {key} should be a list, got {type(value).__name__}")

    formats = config.get("output_formats")
    if isinstance(formats, list):
        unknown = [f for f in formats if str(f).lower() not in OUTPUT_FORMATS]
        if unknown:
            warnings.append(
                f"[config] output_formats {unknown} not in {sorted(OUTPUT_FORMATS)}"
            )
    elif formats is not None:
        warnings.append(
            f"[config] output_formats should be a list, got {type(formats).__name__}"
        )

    if config.get("pdf_style") == "nature" and config.get("publication_renderer") != "matplotlib":
        warnings.append(
            "[config] pdf_style 'nature' requires publication_renderer 'matplotlib'"
        )

    return warnings
