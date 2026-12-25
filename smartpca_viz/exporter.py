"""Output file writing: CSV, README, and run log."""

from __future__ import annotations

import csv
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from smartpca_viz.model import Sample


CSV_COLUMNS = [
    "sample_id",
    "population",
    "group",
    "PC1",
    "PC2",
    "is_target",
    "target_label",
    "is_modern_background",
]

RASTER_FORMATS = ("png", "tiff")


def csv_columns(rows: list[dict[str, Any]]) -> list[str]:
    """The merged-CSV columns for these rows: PC3 appears only when it travels.

    ``*_merged_data.csv`` is a byte-for-byte determinism checkpoint for the
    project, so the default eight columns must not grow unless ``view_3d`` put a
    third axis in the rows (see ``parser._resolve_view_3d``).
    """
    if rows and "PC3" in rows[0]:
        columns = list(CSV_COLUMNS)
        columns.insert(columns.index("PC2") + 1, "PC3")
        return columns
    return list(CSV_COLUMNS)


def raster_plot_paths(
    out_dir: Path, project: str, config: dict[str, Any]
) -> tuple[list[Path], list[str]]:
    """Resolve ``output_formats`` into the bitmaps to write plus warnings.

    The PDF is always written and the SVG is a nature-only sidecar, so the
    formats left to act on are the rasters. Formats outside the documented
    set are already reported by ``validate_config``, which both entry points
    run first; the svg/style mismatch is not, so it comes back here. Both the
    CLI and :class:`PCAVisualizer` call this so a config cannot mean one thing
    on the command line and another through the API.
    """
    raw_formats = config.get("output_formats")
    if raw_formats is None or not isinstance(raw_formats, list):
        raw_formats = ["pdf"]
    formats = [str(f).lower() for f in raw_formats]
    paths = [out_dir / f"{project}_pca_plot.{fmt}" for fmt in formats if fmt in RASTER_FORMATS]
    notes: list[str] = []
    if "svg" in formats and config.get("pdf_style") != "nature":
        notes.append(
            "[formats] output_formats requests svg, but the vector sidecar is only "
            "written for pdf_style: nature"
        )
    return paths, notes


_CSV_TEXT_COLUMNS = frozenset({"sample_id", "population", "group", "target_label"})
_CSV_FORMULA_PREFIXES = ("=", "@", "\t", "\r")


def _escape_csv_cell(key: str, value: Any) -> Any:
    """Neutralize spreadsheet formula prefixes in exported text columns."""
    if key not in _CSV_TEXT_COLUMNS or not isinstance(value, str) or not value:
        return value
    if value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    if value[0] in ("+", "-"):
        try:
            parsed = float(value)
        except ValueError:
            return "'" + value
        if not math.isfinite(parsed):
            return "'" + value
    return value


def write_merged_data(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write merged PCA data as CSV."""
    columns = csv_columns(rows)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {key: _escape_csv_cell(key, row.get(key, "")) for key in columns}
            )


def write_readme(
    path: Path,
    project: str,
    command: str,
    config: dict[str, Any],
    output_files: list[Path],
    third_axis: bool = False,
) -> None:
    """Write README text file documenting the run."""
    lines = [
        "smartpca_viz",
        "============",
        "",
        "A command-line tool for visualizing smartpca .evec PC1/PC2 results.",
        "",
        "Example command:",
        command,
        "",
        "Input files:",
        "- .evec: first column sample_id, middle columns PC values, last column population.",
        "- metadata CSV: population,group.",
        "- metadata poplist: ====Group==== headers followed by population names.",
        "- targets CSV: sample_id,label. Target matching is by sample_id.",
        "",
        "Output files:",
    ]
    lines.extend(f"- {out.name}" for out in output_files)
    lines.extend(
        [
            "",
            "Configuration summary:",
        ]
    )
    lines.extend(f"- {key}: {value}" for key, value in config.items())
    # Modern population label note
    if config.get("modern_label_mode") == "population":
        lines.extend([
            "",
            "Modern population label notes:",
            "- The static figures (PDF/SVG) place one centroid-based label per modern",
            "  population. Dense PCA regions may have local label overlap — this is",
            "  an accepted visual design for broad population identification.",
            "- For precise per-population lookup, use the interactive HTML: hover over",
            "  points for tooltips, search by population name, or filter by population",
            "  in the sidebar.",
            "- Population label overlap in dense regions is a natural consequence of",
            "  PCA projection; it does not indicate a data or analysis problem.",
        ])
    lines.extend(
        [
            "",
            "Common warnings:",
            "- Missing metadata: population is assigned to Unknown.",
            "- Duplicate sample_id: reported but processing continues.",
            "- Target not found: target sample_id was absent from the .evec file.",
            "- Conflicting metadata: first population/group mapping is retained.",
            "",
            "Dependencies:",
            "Required: PyYAML (reads *.yaml configs) and matplotlib + numpy (the",
            "publication PDF, SVG, PNG and TIFF).",
            "Optional: scipy draws the KDE density overlay, adjustText declutters",
            "overlapping labels, reportlab builds the multi-page report PDF, and",
            "Pillow writes TIFF.",
            "Install them with:",
            "  pip install PyYAML matplotlib numpy scipy adjustText reportlab Pillow",
            "Everything still runs without the optional packages: the interactive",
            "HTML, the merged CSV and a draft PDF are always written, and a missing",
            "package is reported on stderr at the moment it would have been used.",
        ]
    )
    if third_axis:
        # The bundle's identity lives in render_html, which imports this module —
        # a top-level import here would be a cycle.
        from smartpca_viz.render_html import THREE_SHA256

        lines.extend(
            [
                "",
                "Third-party code in this run's interactive HTML:",
                "- The PC1/PC2/PC3 view is drawn with three.js r147, vendored into the page",
                "  as templates/three.min.js (607,784 bytes).",
                "- Its own header, kept verbatim at the top of the bundle:",
                "    Copyright 2010-2022 Three.js Authors",
                "    SPDX-License-Identifier: MIT",
                "- sha256 of that bundle:",
                f"  {THREE_SHA256}",
                "- Only the 3D layer reads it. The figures, the merged CSV and the 2D view",
                "  of the same page do not depend on three.js.",
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_log(
    path: Path,
    input_paths: dict[str, Any],
    out_dir: Path,
    rows: list[dict[str, Any]],
    warnings: list[str],
    output_files: list[Path],
    provenance: dict[str, Any] | None = None,
) -> None:
    """Write run log with summary statistics and rendering provenance."""
    group_count = len(set(row["group"] for row in rows))
    pop_count = len(set(row["population"] for row in rows))
    target_count = sum(1 for row in rows if row["is_target"])
    unknown_count = sum(1 for row in rows if row["group"] == "Unknown")

    lines = [
        f"Run time: {datetime.now().isoformat(timespec='seconds')}",
        "Input files:",
    ]
    lines.extend(f"  {key}: {value}" for key, value in input_paths.items())
    lines.extend(
        [
            f"Output directory: {out_dir}",
            f"Sample total: {len(rows)}",
            f"Population count: {pop_count}",
            f"Group count: {group_count}",
            f"Target count: {target_count}",
            f"Unknown group sample count: {unknown_count}",
        ]
    )
    # Rendering provenance
    if provenance:
        lines.append("Rendering:")
        # Dump every key: a fixed allow-list silently dropped new provenance
        # fields (e.g. which eigenvalue set labelled the axes).
        for key, val in provenance.items():
            if val is not None:
                lines.append(f"  {key}: {val}")
        # Note about adjustText
        if provenance.get("modern_label_mode") == "population":
            if not provenance.get("adjusttext_available"):
                lines.append("  [note] adjustText not installed; modern population labels are")
                lines.append("         rendered as direct centroids. Dense PCA regions may have")
                lines.append("         local label overlap — this is an accepted visual design.")
    lines.extend([
        "Warnings:",
    ])
    if warnings:
        lines.extend(f"  WARNING: {message}" for message in warnings)
    else:
        lines.append("  None")
    lines.append("Output files:")
    lines.extend(f"  {out}" for out in output_files)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
