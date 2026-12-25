"""CLI argument parsing and pipeline orchestration."""

from __future__ import annotations

import argparse
import atexit
import shlex
import sys
import tempfile
from pathlib import Path

from smartpca_viz import __version__
from smartpca_viz.config import (
    apply_style_preset,
    default_config,
    load_config,
    validate_config,
    write_yaml,
)
from smartpca_viz.parser import (
    parse_evec,
    parse_eval,
    parse_extra_pcs,
    parse_metadata,
    parse_poplist_groups,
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
from smartpca_viz.warnings import WarningCollector


def info(message: str) -> None:
    """Print informational message."""
    print(f"✓ {message}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Visualize smartpca PCA results as publication-grade PDF and interactive HTML.",
        epilog="""
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
EXAMPLES

  # Minimal (auto-detects evec/eval in current dir):
  cd /your/data/dir
  python3 -m smartpca_viz --modern-poplist modern.poplist \\
      --ancient-poplist ancient.poplist --project my_pca

  # Full control:
  python3 -m smartpca_viz --evec smartpca.evec --eval smartpca.eval \\
      --modern-poplist modern.poplist --ancient-poplist ancient.poplist \\
      --project my_pca --out output

  # Modern as text labels:
  echo 'modern_background_labels: true' > /tmp/nature.yaml
  python3 -m smartpca_viz --modern-poplist modern.poplist \\
      --ancient-poplist ancient.poplist --project my_pca \\
      --config /tmp/nature.yaml

  # Third axis: PC3 joins the merged CSV and the interactive payload, and the
  # report PDF gains a PC1/PC2 + PC1/PC3 + PC2/PC3 page:
  python3 -m smartpca_viz --evec smartpca.evec --meta poplist.txt \\
      --project my_pca --view-3d

  # Name the model the interactive page's assistant panel pre-fills.  This only
  # writes a string into the page: no key is taken on the command line, because a
  # key there would land in the shell history and in *_config.yaml.
  python3 -m smartpca_viz --evec smartpca.evec --meta poplist.txt \\
      --project my_pca --ai-model deepseek-v4-flash

OUTPUT
  *_pca_plot.pdf          Publication-grade PCA figure (Nature style)
  *_pca_interactive.html  Interactive SVG plot (zoom, hover, export)
  *_pca_report.pdf        Report with sample/population statistics

AUTO-DETECTION
  --evec    Defaults to smartpca.evec in the current directory
  --eval    Defaults to the .eval sharing the --evec name, when it exists;
            axis percentages otherwise come from the evec's own #eigvals line
  --meta    Auto-merged from modern+ancient poplists if omitted
  --config  Publication-ready Nature defaults if omitted
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"smartpca_viz {__version__}")
    parser.add_argument("--evec", type=Path, default=Path("smartpca.evec"), help="Path to smartpca .evec file (default: smartpca.evec in current dir)")
    parser.add_argument("--meta", type=Path, help="Path to metadata file (CSV or poplist). If omitted and both --modern-poplist and --ancient-poplist are given, they are merged automatically.")
    parser.add_argument("--targets", type=Path, help="Path to targets CSV (sample_id,label)")
    parser.add_argument("--project", help="Project name for output filenames")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory")
    parser.add_argument("--config", type=Path, help="Path to YAML config file")
    parser.add_argument("--eval", type=Path, dest="eval_path", help="Path to .eval file (eigenvalues). If omitted, the .eval next to the .evec with the same name is used when it exists")
    parser.add_argument(
        "--meta-format",
        choices=["auto", "csv", "poplist"],
        default="auto",
        help="Metadata format (auto-detect by default)",
    )
    parser.add_argument("--modern-background", action="store_true", help="Enable modern background mode")
    parser.add_argument(
        "--modern-groups",
        help="Comma-separated group names to render as background",
    )
    parser.add_argument(
        "--modern-poplist",
        type=Path,
        help="Poplist file (====Group==== format) listing modern groups; auto-enables --modern-background",
    )
    parser.add_argument(
        "--ancient-poplist",
        type=Path,
        help="Poplist file (====Group==== format) listing ancient groups (informational / cross-validation)",
    )
    parser.add_argument(
        "--target-groups",
        help="Comma-separated metadata group names to treat as target samples; default: Target",
    )
    parser.add_argument(
        "--num-pc",
        type=int,
        help="Number of PC columns in evec (auto-detected from eigvals line if available)",
    )
    parser.add_argument(
        "--view-3d",
        action="store_true",
        help="Add the third axis: PC3 joins the merged CSV and the interactive payload, "
        "and the report PDF gains a PC1/PC2 + PC1/PC3 + PC2/PC3 page. Needs an evec "
        "with at least 3 PC columns",
    )
    parser.add_argument(
        "--sample-meta",
        type=Path,
        help="Optional sample-level metadata CSV/TSV with a 'sample_id' column and "
        "arbitrary extra columns (such as date_bp, coverage, snps, site, sex) for "
        "interactive HTML filtering, coloring, and tooltips without changing the merged CSV",
    )
    parser.add_argument(
        "--html-extra-pcs",
        action="store_true",
        help="Include up to html_max_pcs PCs and eigenvalues in the interactive HTML "
        "for axis switching and scree plot without changing the merged CSV",
    )
    parser.add_argument(
        "--ai-model",
        help="Model name the interactive page's assistant panel pre-fills, in place "
        "of the shipped default deepseek-v4-flash. Only the name is carried here: "
        "the API key is never written into the page, it is pasted in at the moment "
        "of use",
        default=None,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the full smartpca visualization pipeline."""
    args = parse_args(argv)
    warnings = WarningCollector()

    # `num_pc or None` inside parse_evec() turns an explicit 0 into "infer it
    # from the file" with no complaint at all, and a negative value only shows
    # up as every row being skipped.  An impossible request should say so at
    # the boundary rather than silently becoming a different request.
    if args.num_pc is not None and args.num_pc < 2:
        print(
            f"ERROR: --num-pc must be at least 2 (got {args.num_pc}). "
            "Omit the flag to take the PC count from the evec header or its "
            "first data row.",
            file=sys.stderr,
        )
        return 1

    # ── Load config ──────────────────────────────────────────
    base_config = default_config()
    config, config_warnings = load_config(args.config, base_config)
    warnings.extend(config_warnings)

    # Auto-set nature defaults if no config file provided
    if args.config is None:
        config["pdf_style"] = "nature"
        apply_style_preset(config, set())
        info("No config file given; using publication-ready Nature defaults")

    # CLI overrides
    if args.modern_background:
        config["modern_background"] = True
    if args.view_3d:
        config["view_3d"] = True
    if args.html_extra_pcs:
        config["html_extra_pcs"] = True
    if args.ai_model:
        config["ai_model"] = args.ai_model
    if args.modern_groups:
        config["modern_groups"] = [
            item.strip() for item in args.modern_groups.split(",") if item.strip()
        ]
    if args.target_groups:
        config["target_groups"] = [
            item.strip() for item in args.target_groups.split(",") if item.strip()
        ]

    # Auto-classify from modern/ancient poplists
    if args.modern_poplist:
        modern_groups, poplist_warnings = parse_poplist_groups(args.modern_poplist)
        warnings.extend(poplist_warnings)
        if modern_groups:
            cli_groups = (
                [g.strip() for g in args.modern_groups.split(",") if g.strip()]
                if args.modern_groups else []
            )
            # The poplist is an additional *source* of modern group names, not
            # a replacement for the ones the caller named explicitly.  The old
            # assignment silently dropped --modern-groups (and the config.yaml
            # then claimed the caller had never asked for them), while the
            # warning below still talked as if those names were in play.
            config["modern_groups"] = list(dict.fromkeys([*modern_groups, *cli_groups]))
            config["modern_background"] = True
            info(f"Auto-classified {len(modern_groups)} modern groups from {args.modern_poplist.name}")
            # Cross-validate against modern-groups CLI arg
            missing = set(cli_groups) - set(modern_groups)
            if missing:
                warnings.add(
                    f"[cli] --modern-groups {sorted(missing)} not declared by "
                    f"--modern-poplist {args.modern_poplist.name}; the names are "
                    "kept in modern_groups and will only match samples if the "
                    "metadata uses those exact group names"
                )
    if args.ancient_poplist:
        ancient_groups, poplist_warnings = parse_poplist_groups(args.ancient_poplist)
        warnings.extend(poplist_warnings)
        if ancient_groups:
            config["ancient_groups"] = ancient_groups
            info(f"Parsed {len(ancient_groups)} ancient groups from {args.ancient_poplist.name}")

    # Auto-merge modern + ancient poplists if no --meta given
    meta_path = args.meta
    auto_merged_meta_path: Path | None = None
    if meta_path is None:
        if args.modern_poplist and args.ancient_poplist:
            # The merge writes a ====Group==== poplist.  Feeding that to the CSV
            # parser used to fail with an error that named *our own temporary
            # file* as the user's malformed metadata; reject the combination at
            # the boundary instead.
            if args.meta_format == "csv":
                print(
                    "ERROR: --meta-format csv conflicts with the automatic "
                    "modern+ancient poplist merge (the merged file is a "
                    "====Group==== poplist, not a CSV). Pass --meta with your "
                    "CSV, or omit --meta-format csv.",
                    file=sys.stderr,
                )
                return 1
            # parse_poplist_groups() only warns about a missing poplist, so the
            # merge below was the first code to actually open them — outside
            # every try, which turned one missing file into a traceback.
            for label, poplist in (
                ("--modern-poplist", args.modern_poplist),
                ("--ancient-poplist", args.ancient_poplist),
            ):
                if not poplist.is_file():
                    print(
                        f"ERROR: {label} not found: {poplist}; the automatic "
                        "modern+ancient poplist merge needs both files.",
                        file=sys.stderr,
                    )
                    return 1
            try:
                modern_text = args.modern_poplist.read_text(encoding="utf-8-sig")
                ancient_text = args.ancient_poplist.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                print(
                    f"ERROR: Could not read poplist for auto-merge: {exc}",
                    file=sys.stderr,
                )
                return 1
            merged_text = modern_text.rstrip("\r\n") + "\n" + ancient_text
            tmp = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".poplist", delete=False
            )
            try:
                tmp.write(merged_text)
            finally:
                tmp.close()
            meta_path = Path(tmp.name)
            auto_merged_meta_path = meta_path
            # Keep the process-exit fallback hook for unexpected termination;
            # the try/finally below also deletes the temp file immediately on
            # return from main() so in-process callers do not accumulate files.
            atexit.register(meta_path.unlink, missing_ok=True)
            warnings.add(f"[cli] Auto-merged modern+ancient poplists to {meta_path.name}")
        else:
            print("ERROR: --meta is required when neither --modern-poplist nor --ancient-poplist is given.", file=sys.stderr)
            return 1

    try:
        # Validate config
        config_issues = validate_config(config)
        warnings.extend(config_issues)

        # ── Parse inputs ─────────────────────────────────────────
        # A malformed metadata or targets file is a mistake in the user's input, so
        # it ends the run with a one-line error; the parsers raise ValueError for
        # it, and without this boundary that became a Python traceback.
        try:
            pca_rows, evec_eigvals, evec_warnings = parse_evec(args.evec, num_pc=args.num_pc)
            warnings.extend(evec_warnings)
            if not pca_rows:
                print("ERROR: No valid samples parsed from evec file. Aborting.", file=sys.stderr)
                return 1
            info("Read evec file")

            eval_eigvals, eval_source, eval_warnings = parse_eval(args.eval_path, args.evec)
            warnings.extend(eval_warnings)

            eigvals, eigenvalue_provenance, resolve_warnings = resolve_eigenvalues(
                eval_eigvals, eval_source, evec_eigvals, config
            )
            warnings.extend(resolve_warnings)

            metadata, pop_order, group_order, meta_warnings = parse_metadata(meta_path, args.meta_format)
            warnings.extend(meta_warnings)
            info("Read metadata")

            targets, target_warnings = parse_targets(args.targets)
            warnings.extend(target_warnings)
            info("Read target samples")

            sample_meta, sample_meta_warnings = parse_sample_metadata(args.sample_meta)
            warnings.extend(sample_meta_warnings)
            if sample_meta is not None:
                info(f"Read sample metadata ({len(sample_meta['columns'])} columns)")

            extra_pcs = None
            if config.get("view_3d") or config.get("html_extra_pcs"):
                extra_pcs = parse_extra_pcs(
                    args.evec,
                    num_pc=args.num_pc,
                    max_pcs=config.get("html_max_pcs", 10),
                )
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        # ── Preflight renderer availability ──────────────────────
        if config.get("pdf_style") == "nature":
            from smartpca_viz.render_pdf import HAS_MATPLOTLIB
            if not HAS_MATPLOTLIB:
                print(
                    "ERROR: Nature publication output requires Matplotlib; no PDF was written",
                    file=sys.stderr,
                )
                return 1
            if config.get("publication_renderer") != "matplotlib":
                print(
                    "ERROR: Nature publication output requires Matplotlib; "
                    f"publication_renderer is {config.get('publication_renderer')!r}",
                    file=sys.stderr,
                )
                return 1

        # ── Process data ──────────────────────────────────────────
        project = resolve_project_prefix(args.project, targets)
        out_dir = args.out

        try:
            merged, merge_warnings = merge_data(pca_rows, metadata, targets, config)
            warnings.extend(merge_warnings)
            info("Merged PCA data")

            group_order, pop_order = build_orders(merged, pop_order, group_order)
            styles, style_warnings = assign_styles(merged, group_order, pop_order, config)
            warnings.extend(style_warnings)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        out_dir.mkdir(parents=True, exist_ok=True)

        try:
            # ── Generate outputs ──────────────────────────────────────
            output_files = [
                out_dir / f"{project}_pca_interactive.html",
                out_dir / f"{project}_pca_plot.pdf",
                out_dir / f"{project}_pca_report.pdf",
                out_dir / f"{project}_pca_merged_data.csv",
                out_dir / f"{project}_config.yaml",
                out_dir / f"{project}_README.txt",
                out_dir / f"{project}_run.log",
            ]

            write_merged_data(output_files[3], merged)
            info("Wrote merged data")

            kde_image = compute_kde_base64(merged, config)
            if kde_image:
                info("Computed KDE heatmap")

            generate_interactive_html(
                output_files[0], merged, group_order, pop_order, styles, eigvals, config, project,
                kde_image=kde_image,
                extra_pcs=extra_pcs,
                sample_meta=sample_meta,
            )
            info("Generated interactive HTML")

            # The PDF is always written and the SVG is the Nature sidecar, so only the
            # bitmaps requested through output_formats need acting on here.
            raster_paths, format_notes = raster_plot_paths(out_dir, project, config)
            warnings.extend(format_notes)

            render_result = generate_publication_pdf(
                output_files[1], merged, group_order, pop_order, styles, eigvals, config, project,
                raster_paths=raster_paths,
            )
            info(f"Generated publication PDF (renderer: {render_result.get('renderer', 'unknown')})")
            for raster in raster_paths:
                if raster.exists():
                    output_files.append(raster)
                    info(f"Wrote {raster.name}")
            if render_result.get("figure_width_mm"):
                info(
                    f"Figure measures {render_result['figure_width_mm']} x "
                    f"{render_result['figure_height_mm']} mm"
                )
                # Hand the measured width to the page that was already written, so its
                # export control can promise a dpi that the raster actually delivers.
                if record_print_width_mm(
                    output_files[0], render_result["figure_width_mm"]
                ):
                    info("Recorded the measured figure width in the interactive HTML")
                else:
                    warnings.add(
                        "[html] Could not record measured figure width "
                        f"({render_result['figure_width_mm']} mm) in {output_files[0].name}"
                    )

            # Build provenance dict
            from smartpca_viz.render_pdf import HAS_MATPLOTLIB
            from smartpca_viz.render_matplotlib import HAS_SCIPY, HAS_ADJUSTTEXT
            import sys as _sys
            try:
                import matplotlib as _mpl
                _mpl_version = _mpl.__version__
            except ImportError:
                _mpl_version = None

            provenance = {
                "renderer": render_result.get("renderer", "unknown"),
                "fallback_reason": render_result.get("fallback_reason"),
                "matplotlib_version": _mpl_version,
                "scipy_available": HAS_SCIPY,
                "adjusttext_available": HAS_ADJUSTTEXT,
                "python_version": _sys.version.split()[0],
                "publication_svg_path": str(output_files[1].with_suffix(".svg"))
                    if config.get("pdf_style") == "nature" and config.get("publication_output_svg", True)
                    else None,
                "modern_label_mode": config.get("modern_label_mode", "none"),
                # The 95% envelope layer and this count are gated on the same flag, so a
                # figure that drew no envelope can be explained from the log alone: zero
                # here means the run was given no --modern-poplist to mark with.
                "modern_background_samples": sum(
                    1 for row in merged if row.get("is_modern_background")
                ),
                # The same sentence the layer printed to stderr, but only for the runs
                # where it drew nothing: a batch run that redirected stderr used to read an
                # empty figure and a silent log and had no way to tell that apart from a
                # broken switch.  The exporter drops a None key, so a run that drew its
                # envelopes gets no extra line at all.
                "group_envelope_notice": render_result.get("group_envelope_notice"),
                "modern_population_label_count": len(set(
                    row["population"] for row in merged if row.get("is_modern_background")
                )),
                "figure_width_mm": render_result.get("figure_width_mm"),
                "figure_height_mm": render_result.get("figure_height_mm"),
                "publication_legend_columns": render_result.get("legend_columns"),
                "raster_dpi": render_result.get("raster_dpi"),
                # The equal-aspect claim (pdf_equal_aspect): what one PC unit costs on
                # each axis, in points.  Two numbers, not a boolean, so a reader can
                # check the figure is isotropic without opening it.
                "points_per_pc_unit": render_result.get("points_per_pc_unit"),
                # V3's reproducibility claim: adjustText's own default is a one-second
                # clock, which places labels differently on a busy machine.  A number
                # here means the pass was bounded by iterations instead.
                "label_adjust_iter_budget": render_result.get("label_adjust_iter_budget"),
                # What the figures actually got. *_config.yaml records what was asked
                # for, so a view_3d run on a two-axis evec would read back as "true"
                # while every figure stayed flat; this line is the one that says
                # whether PC3 travelled.
                "pc_axes_plotted": 3 if merged and "PC3" in merged[0] else 2,
                **eigenvalue_provenance,
            }

            input_paths = {
                "evec": args.evec,
                "meta": meta_path,
                "targets": args.targets,
                "eval": eval_source,
                "config": args.config,
            }

            generate_report_pdf(
                output_files[2], output_files[1], merged, group_order, pop_order,
                styles, eigvals, input_paths, output_files, config, project,
                provenance=provenance, warning_sink=warnings.messages,
            )
            info("Generated report PDF")

            write_yaml(output_files[4], config)
            info("Wrote config")

            # parse_args() receives the arguments without a program name, so slicing
            # argv[1:] here dropped the first flag from the command recorded in README.
            raw_argv = sys.argv[1:] if argv is None else argv
            command = "python -m smartpca_viz" + (
                " " + shlex.join(raw_argv) if raw_argv else ""
            )
            write_readme(
                output_files[5],
                project,
                command,
                config,
                output_files,
                third_axis="PC3" in csv_columns(merged),
            )
            info("Wrote README")

            write_log(output_files[6], input_paths, out_dir, merged, warnings.messages, output_files,
                      provenance=provenance)
            info("Wrote log")

        except Exception as exc:
            # Any renderer/template failure used to escape as a traceback and
            # leave a directory of unexplained, half-finished outputs.  A batch
            # run redirects stderr, so record the failure in the run log too.
            message = f"Rendering failed: {type(exc).__name__}: {exc}"
            print(f"ERROR: {message}", file=sys.stderr)
            try:
                (out_dir / f"{project}_run.log").write_text(
                    f"STATUS: FAILED\n{message}\nPartial outputs may remain in {out_dir}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass
            return 1
        return 0
    finally:
        if auto_merged_meta_path is not None:
            auto_merged_meta_path.unlink(missing_ok=True)
