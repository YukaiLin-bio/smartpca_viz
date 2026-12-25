"""smartpca_viz — Interactive PCA visualization for smartpca results.

Provides:
- Command-line tool: smartpca-viz --evec ... --meta ... (or python -m smartpca_viz)
- Python API: PCAVisualizer for programmatic use
"""

from __future__ import annotations

__version__ = "2.0.0"
__all__ = ["PCAVisualizer"]

import shlex
from pathlib import Path
from typing import Any

from smartpca_viz.config import (
    apply_style_preset,
    default_config,
    load_config,
    write_yaml,
    validate_config,
)
from smartpca_viz.parser import (
    parse_evec,
    parse_eval,
    parse_extra_pcs,
    parse_metadata,
    parse_sample_metadata,
    parse_targets,
    merge_data,
    build_orders,
    assign_styles,
    resolve_eigenvalues,
    resolve_project_prefix,
)
from smartpca_viz.exporter import (
    csv_columns,
    raster_plot_paths,
    write_merged_data,
    write_readme,
    write_log,
)
from smartpca_viz.render_html import generate_interactive_html, record_print_width_mm
from smartpca_viz.render_pdf import generate_publication_pdf, generate_report_pdf
from smartpca_viz.kde_heatmap import compute_kde_base64
from smartpca_viz.model import ParsedData, Styles


class PCAVisualizer:
    """Programmatic API for smartpca visualization.

    Usage:
        viz = PCAVisualizer(evec="./smartpca.evec", meta="./poplist.txt")
        viz.run(output_dir="./output", project="MyProject")
    """

    def __init__(
        self,
        evec: str | Path,
        meta: str | Path,
        targets: str | Path | None = None,
        config: str | Path | dict[str, Any] | None = None,
        eval_path: str | Path | None = None,
        meta_format: str = "auto",
        num_pc: int | None = None,
        sample_meta: str | Path | None = None,
    ) -> None:
        self.evec_path = Path(evec)
        self.meta_path = Path(meta)
        self.targets_path = Path(targets) if targets else None
        self.eval_path = Path(eval_path) if eval_path else None
        self.sample_meta_path = Path(sample_meta) if sample_meta else None
        self.meta_format = meta_format
        self.num_pc = num_pc
        self.config_path: Path | None = None
        self._init_warnings: list[str] = []

        if isinstance(config, dict):
            self._config = dict(default_config())
            self._config.update(config)
            # A dict config bypasses load_config, so without this a Nature
            # figure requested through the API stayed un-styled.
            apply_style_preset(self._config, set(config))
        elif config is not None:
            self.config_path = Path(config)
            base = default_config()
            loaded, config_warnings = load_config(self.config_path, base)
            self._config = loaded
            self._init_warnings = list(config_warnings)
        else:
            self._config = default_config()

    @property
    def config(self) -> dict[str, Any]:
        return self._config

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        prev_style = self._config.get("pdf_style")
        self._config.update(value)
        if "pdf_style" in value and value["pdf_style"] != prev_style:
            apply_style_preset(self._config, set(value))

    def _parse_and_merge(self) -> tuple[dict[str, Any], list[str]]:
        """Run the parse/merge stage once, returning intermediates and warnings.

        v2.0.0 discarded every parser warning here, so the programmatic API could
        report success while quietly having dropped rows or mis-detected formats.
        """
        warnings: list[str] = list(self._init_warnings)

        config_issues = validate_config(self._config)
        warnings.extend(config_issues)

        pca_rows, evec_eigvals, evec_warnings = parse_evec(
            self.evec_path, num_pc=self.num_pc
        )
        warnings.extend(evec_warnings)
        if not pca_rows:
            raise ValueError(f"No valid samples parsed from evec file: {self.evec_path}")

        eval_eigvals, eval_source, eval_warnings = parse_eval(self.eval_path, self.evec_path)
        warnings.extend(eval_warnings)
        eigvals, eigenvalue_provenance, resolve_warnings = resolve_eigenvalues(
            eval_eigvals, eval_source, evec_eigvals, self._config
        )
        warnings.extend(resolve_warnings)

        metadata, pop_order, group_order, meta_warnings = parse_metadata(
            self.meta_path, self.meta_format
        )
        warnings.extend(meta_warnings)

        targets, target_warnings = parse_targets(self.targets_path)
        warnings.extend(target_warnings)

        sample_meta, sample_meta_warnings = parse_sample_metadata(self.sample_meta_path)
        warnings.extend(sample_meta_warnings)

        extra_pcs = None
        if self._config.get("view_3d") or self._config.get("html_extra_pcs"):
            extra_pcs = parse_extra_pcs(
                self.evec_path,
                num_pc=self.num_pc,
                max_pcs=self._config.get("html_max_pcs", 10),
            )

        merged, merge_warnings = merge_data(pca_rows, metadata, targets, self._config)
        warnings.extend(merge_warnings)
        group_order, pop_order = build_orders(merged, pop_order, group_order)
        styles, style_warnings = assign_styles(
            merged, group_order, pop_order, self._config
        )
        warnings.extend(style_warnings)

        return (
            {
                "merged": merged,
                "group_order": group_order,
                "pop_order": pop_order,
                "styles": styles,
                "eigvals": eigvals,
                "targets": targets,
                "eval_source": eval_source,
                "eigenvalue_provenance": eigenvalue_provenance,
                "extra_pcs": extra_pcs,
                "sample_meta": sample_meta,
            },
            warnings,
        )

    def run(
        self,
        output_dir: str | Path = Path("output"),
        project: str | None = None,
    ) -> ParsedData:
        """Run the full pipeline: parse, process, generate all outputs."""
        # The CLI preflights Nature's renderer before writing anything; the API
        # used to discover the missing matplotlib halfway through, after CSV
        # and HTML had already been left on disk. Fail at the same boundary.
        if self._config.get("pdf_style") == "nature":
            from smartpca_viz.render_pdf import HAS_MATPLOTLIB

            if not HAS_MATPLOTLIB:
                raise RuntimeError(
                    "Nature publication output requires Matplotlib; no PDF was written"
                )
            if self._config.get("publication_renderer") != "matplotlib":
                raise RuntimeError(
                    "Nature publication output requires Matplotlib; "
                    f"publication_renderer is {self._config.get('publication_renderer')!r}"
                )

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        data, warnings = self._parse_and_merge()
        merged = data["merged"]
        group_order = data["group_order"]
        pop_order = data["pop_order"]
        styles = data["styles"]
        eigvals = data["eigvals"]
        project_prefix = resolve_project_prefix(project, data["targets"])

        # Output paths
        output_files = [
            out_dir / f"{project_prefix}_pca_interactive.html",
            out_dir / f"{project_prefix}_pca_plot.pdf",
            out_dir / f"{project_prefix}_pca_report.pdf",
            out_dir / f"{project_prefix}_pca_merged_data.csv",
            out_dir / f"{project_prefix}_config.yaml",
            out_dir / f"{project_prefix}_README.txt",
            out_dir / f"{project_prefix}_run.log",
        ]

        try:
            write_merged_data(output_files[3], merged)

            kde_image = compute_kde_base64(merged, self._config)
            generate_interactive_html(
                output_files[0], merged, group_order, pop_order, styles, eigvals,
                self._config, project_prefix, kde_image=kde_image,
                extra_pcs=data["extra_pcs"],
                sample_meta=data["sample_meta"],
            )
            raster_paths, format_notes = raster_plot_paths(out_dir, project_prefix, self._config)
            warnings.extend(format_notes)
            render_result = generate_publication_pdf(
                output_files[1], merged, group_order, pop_order, styles, eigvals,
                self._config, project_prefix, raster_paths=raster_paths,
            )
            for raster in raster_paths:
                if raster.exists():
                    output_files.append(raster)
            # Same hand-off as the CLI: the page's export control needs the width the
            # figure was actually measured at, which only exists after the render.
            if render_result.get("figure_width_mm"):
                if not record_print_width_mm(
                    output_files[0], render_result["figure_width_mm"]
                ):
                    warnings.append(
                        "[html] Could not record measured figure width "
                        f"({render_result['figure_width_mm']} mm) in {output_files[0].name}"
                    )
            input_paths = {
                "evec": self.evec_path,
                "meta": self.meta_path,
                "targets": self.targets_path,
                "eval": data["eval_source"],
            }
            # The CLI's README, report and run log all carry the render provenance
            # and the third-axis declaration.  The API used to omit both, so its
            # outputs could not be reproduced from the files it wrote.  The
            # eigenvalue source is part of that record, and _parse_and_merge used
            # to throw it away.
            provenance = {
                "renderer": render_result.get("renderer", "unknown"),
                "fallback_reason": render_result.get("fallback_reason"),
                "figure_width_mm": render_result.get("figure_width_mm"),
                "figure_height_mm": render_result.get("figure_height_mm"),
                "pc_axes_plotted": 3 if merged and "PC3" in merged[0] else 2,
                **data["eigenvalue_provenance"],
            }
            generate_report_pdf(
                output_files[2], output_files[1], merged, group_order, pop_order,
                styles, eigvals, input_paths, output_files, self._config, project_prefix,
                provenance=provenance, warning_sink=warnings,
            )
            write_yaml(output_files[4], self._config)
            cmd_parts = [
                "python", "-m", "smartpca_viz",
                "--evec", str(self.evec_path),
                "--meta", str(self.meta_path),
            ]
            if self.targets_path is not None:
                cmd_parts.extend(["--targets", str(self.targets_path)])
            if self.eval_path is not None:
                cmd_parts.extend(["--eval", str(self.eval_path)])
            if self.config_path is not None:
                cmd_parts.extend(["--config", str(self.config_path)])
            if self.num_pc is not None:
                cmd_parts.extend(["--num-pc", str(self.num_pc)])
            if self.sample_meta_path is not None:
                cmd_parts.extend(["--sample-meta", str(self.sample_meta_path)])
            if self._config.get("html_extra_pcs"):
                cmd_parts.append("--html-extra-pcs")
            if project:
                cmd_parts.extend(["--project", project])
            cmd_parts.extend(["--out", str(out_dir)])
            command = shlex.join(cmd_parts)
            write_readme(
                output_files[5], project_prefix, command, self._config, output_files,
                third_axis="PC3" in csv_columns(merged),
            )
            write_log(
                output_files[6], input_paths, out_dir, merged, warnings, output_files,
                provenance=provenance,
            )

        except Exception as exc:
            # Same boundary as the CLI: a renderer failure used to leave a
            # half-written output directory and a deep traceback with no log.
            message = f"Rendering failed: {type(exc).__name__}: {exc}"
            try:
                (out_dir / f"{project_prefix}_run.log").write_text(
                    f"STATUS: FAILED\n{message}\nPartial outputs may remain in {out_dir}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass
            raise RuntimeError(message) from exc
        return ParsedData(
            samples=merged,
            group_order=group_order,
            pop_order=pop_order,
            styles=styles,
            eigvals=eigvals,
            config=self._config,
            project=project_prefix,
            warnings=warnings,
        )

    def parse_only(self) -> ParsedData:
        """Parse and merge data without generating outputs."""
        data, warnings = self._parse_and_merge()
        return ParsedData(
            samples=data["merged"],
            group_order=data["group_order"],
            pop_order=data["pop_order"],
            styles=data["styles"],
            eigvals=data["eigvals"],
            config=self._config,
            project=resolve_project_prefix(None, data["targets"]),
            warnings=warnings,
        )
