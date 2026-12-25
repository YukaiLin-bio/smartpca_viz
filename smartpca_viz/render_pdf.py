"""Minimal PDF rendering for PCA plots and reports."""

from __future__ import annotations

import html
import math
import sys
import os
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from smartpca_viz.palette import hex_to_rgb, normalize_hex_color
from smartpca_viz.parser import (
    bounds,
    explained_variance_labels,
    build_grouped_population_legend,
)
from smartpca_viz.render_matplotlib import (
    generate_pc_pairset_png,
    generate_publication_pdf_matplotlib,
    PC_PAIRSET_SIZE_IN,
    HAS_MATPLOTLIB,
)


# ─── Simple PDF (minimal, no deps) ──────────────────────────────


class SimplePDF:
    """Minimal PDF writer with no external dependencies."""

    def __init__(self) -> None:
        self.pages: list[tuple[float, float, list[str]]] = []
        self.current: list[str] = []
        self.width = 612.0
        self.height = 792.0
        self._warned_non_latin1 = False

    def new_page(self, width: float = 612.0, height: float = 792.0) -> None:
        if self.current:
            self.pages.append((self.width, self.height, self.current))
        self.width = width
        self.height = height
        self.current = []

    def finish(self) -> None:
        if self.current:
            self.pages.append((self.width, self.height, self.current))
            self.current = []

    def raw(self, cmd: str) -> None:
        self.current.append(cmd)

    def color(self, hex_color: str) -> None:
        r, g, b = hex_to_rgb(hex_color)
        self.raw(f"{r:.3f} {g:.3f} {b:.3f} rg {r:.3f} {g:.3f} {b:.3f} RG")

    def alpha_note(self, _alpha: float) -> None:
        return

    def text(self, x: float, y: float, value: str, size: float = 10, bold: bool = False) -> None:
        font = "/F2" if bold else "/F1"
        escaped = pdf_escape(value)
        self.raw(f"BT {font} {size:.1f} Tf {x:.2f} {y:.2f} Td ({escaped}) Tj ET")

    def rotated_text(
        self, x: float, y: float, value: str, size: float = 10, bold: bool = False
    ) -> None:
        font = "/F2" if bold else "/F1"
        escaped = pdf_escape(value)
        self.raw(f"BT {font} {size:.1f} Tf 0 1 -1 0 {x:.2f} {y:.2f} Tm ({escaped}) Tj ET")

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.8) -> None:
        self.raw(f"{width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    def circle(self, x: float, y: float, r: float, fill: bool = True) -> None:
        c = 0.5522847498 * r
        self.raw(
            f"{x+r:.2f} {y:.2f} m {x+r:.2f} {y+c:.2f} {x+c:.2f} {y+r:.2f} {x:.2f} {y+r:.2f} c "
            f"{x-c:.2f} {y+r:.2f} {x-r:.2f} {y+c:.2f} {x-r:.2f} {y:.2f} c "
            f"{x-r:.2f} {y-c:.2f} {x-c:.2f} {y-r:.2f} {x:.2f} {y-r:.2f} c "
            f"{x+c:.2f} {y-r:.2f} {x+r:.2f} {y-c:.2f} {x+r:.2f} {y:.2f} c {'f' if fill else 'S'}"
        )

    def rect(self, x: float, y: float, w: float, h: float, fill: bool = True) -> None:
        self.raw(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re {'f' if fill else 'S'}")

    def polygon(self, pts: list[tuple[float, float]], fill: bool = True) -> None:
        if not pts:
            return
        cmds = [f"{pts[0][0]:.2f} {pts[0][1]:.2f} m"]
        cmds.extend(f"{x:.2f} {y:.2f} l" for x, y in pts[1:])
        cmds.append("h")
        cmds.append("f" if fill else "S")
        self.raw(" ".join(cmds))

    def save(self, path: Path) -> None:
        self.finish()
        objects: list[bytes] = []
        catalog_id = 1
        pages_id = 2
        font1_id = 3
        font2_id = 4
        next_id = 5
        page_ids = []
        content_ids = []
        for _page in self.pages:
            page_ids.append(next_id)
            content_ids.append(next_id + 1)
            next_id += 2
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
        for (width, height, commands), page_id, content_id in zip(self.pages, page_ids, content_ids):
            resources = "<< /Font << /F1 3 0 R /F2 4 0 R >> >>"
            page_obj = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.2f} {height:.2f}] "
                f"/Resources {resources} /Contents {content_id} 0 R >>"
            )
            joined = "\n".join(commands)
            try:
                stream = joined.encode("latin-1")
            except UnicodeEncodeError:
                if not self._warned_non_latin1:
                    print(
                        "WARNING: SimplePDF supports Latin-1 only; non-Latin-1 "
                        "characters were replaced with '?'",
                        file=sys.stderr,
                    )
                    self._warned_non_latin1 = True
                stream = joined.encode("latin-1", "replace")
            content_obj = b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
            objects.append(page_obj.encode())
            objects.append(content_obj)
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for idx, obj in enumerate(objects, 1):
            offsets.append(len(out))
            out.extend(f"{idx} 0 obj\n".encode())
            out.extend(obj)
            out.extend(b"\nendobj\n")
        xref = len(out)
        out.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
        for offset in offsets[1:]:
            out.extend(f"{offset:010d} 00000 n \n".encode())
        out.extend(
            f"trailer\n<< /Size {len(objects)+1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        )
        path.write_bytes(out)


# ─── PDF helpers ─────────────────────────────────────────────────


def pdf_escape(value: str) -> str:
    cleaned = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def plot_transform(
    rows: list[dict[str, Any]], x0: float, y0: float, w: float, h: float
) -> tuple:
    min_x, max_x, min_y, max_y = bounds(rows)
    w = max(w, 10.0)
    h = max(h, 10.0)
    dx = max_x - min_x
    dy = max_y - min_y

    def tx(x: float) -> float:
        return x0 + (w / 2.0 if dx == 0 else (x - min_x) / dx * w)

    def ty(y: float) -> float:
        return y0 + (h / 2.0 if dy == 0 else (y - min_y) / dy * h)

    return tx, ty


def _regular_polygon(x: float, y: float, r: float, sides: int) -> list[tuple[float, float]]:
    return [
        (
            x + math.cos(math.pi / 2 + i * 2 * math.pi / sides) * r,
            y + math.sin(math.pi / 2 + i * 2 * math.pi / sides) * r,
        )
        for i in range(sides)
    ]


def _cross_polygon(x: float, y: float, r: float, rotate_45: bool = False) -> list[tuple[float, float]]:
    t = r * 0.36
    base = [
        (-t, r), (t, r), (t, t), (r, t),
        (r, -t), (t, -t), (t, -r), (-t, -r),
        (-t, -t), (-r, -t), (-r, t), (-t, t),
    ]
    if not rotate_45:
        return [(x + px, y + py) for px, py in base]
    inv = 1.0 / math.sqrt(2.0)
    return [(x + (px - py) * inv, y + (px + py) * inv) for px, py in base]


def draw_marker_pdf(
    pdf: SimplePDF,
    row: dict[str, Any],
    x: float,
    y: float,
    r: float,
    color: str,
    target: bool = False,
    symbol_override: str | None = None,
    outline_color: str = "#000000",
) -> None:
    fill_color = normalize_hex_color(color, "#999999")
    pdf.color(fill_color)
    symbol = symbol_override if symbol_override is not None else ("star" if target else row.get("symbol", "circle"))
    outline = normalize_hex_color(outline_color, "#000000")

    def finish_outline(draw_fn: Any) -> None:
        if target:
            pdf.color(outline)
            pdf.raw("0.80 w")
            draw_fn(False)

    if symbol == "square":
        pdf.rect(x - r, y - r, 2 * r, 2 * r, True)
        finish_outline(lambda fill: pdf.rect(x - r, y - r, 2 * r, 2 * r, fill))
    elif symbol == "triangle":
        pts = [(x, y + r), (x - r, y - r), (x + r, y - r)]
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "diamond":
        pts = [(x, y + r), (x - r, y), (x, y - r), (x + r, y)]
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "cross":
        pts = _cross_polygon(x, y, r, rotate_45=False)
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "x":
        pts = _cross_polygon(x, y, r, rotate_45=True)
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "pentagon":
        pts = _regular_polygon(x, y, r, 5)
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "hexagon":
        pts = _regular_polygon(x, y, r, 6)
        pdf.polygon(pts, True)
        finish_outline(lambda fill: pdf.polygon(pts, fill))
    elif symbol == "star":
        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            rr = r * 1.35 if i % 2 == 0 else r * 0.55
            pts.append((x + math.cos(angle) * rr, y + math.sin(angle) * rr))
        pdf.polygon(pts, True)
        pdf.color(outline)
        pdf.raw("0.80 w")
        pdf.polygon(pts, False)
    else:
        pdf.circle(x, y, r, True)
        finish_outline(lambda fill: pdf.circle(x, y, r, fill))


# ─── Publication PDF ─────────────────────────────────────────────


def generate_publication_pdf(
    path: Path,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    eigvals: list[float],
    config: dict[str, Any],
    project: str,
    raster_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Generate publication-quality PDF.

    Returns a provenance dict with keys: renderer, fallback_reason, and the
    layout metrics of the figure that was drawn.
    For Nature style, only Matplotlib is accepted.
    """
    style = str(config.get("pdf_style", "sci"))
    metrics: dict[str, Any] = {}

    # Nature style: Matplotlib only
    if style == "nature":
        if not HAS_MATPLOTLIB or not generate_publication_pdf_matplotlib(
            path, rows, group_order, pop_order, styles, eigvals, config, project,
            raster_paths=raster_paths, metrics=metrics,
        ):
            raise RuntimeError(
                "Nature publication output requires Matplotlib; no PDF was written"
            )
        return {"renderer": "matplotlib", "fallback_reason": None, **metrics}

    # Non-Nature: try Matplotlib, fall back to SimplePDF draft
    if not HAS_MATPLOTLIB:
        fallback_reason = "matplotlib unavailable"
    elif generate_publication_pdf_matplotlib(
        path, rows, group_order, pop_order, styles, eigvals, config, project,
        raster_paths=raster_paths, metrics=metrics,
    ):
        return {"renderer": "matplotlib", "fallback_reason": None, **metrics}
    else:
        fallback_reason = "matplotlib renderer returned False"

    # Draft-only fallback: SimplePDF (only when publication_renderer == "simplepdf-draft")
    if config.get("publication_renderer") != "simplepdf-draft":
        raise RuntimeError(
            "Matplotlib unavailable and publication_renderer is not 'simplepdf-draft'; "
            "no PDF was written"
        )

    # SimplePDF draft
    pdf = SimplePDF()
    width = float(config.get("pdf_width_in", 8.0)) * 72
    height = float(config.get("pdf_height_in", 6.5)) * 72
    pdf.new_page(width, height)
    pdf.color("#FFFFFF")
    pdf.rect(0, 0, width, height, True)
    pdf.color("#111111")
    pdf.text(36, height - 32, "DRAFT -- SimplePDF renderer", 10, True)
    pdf.text(36, height - 48, f"{project}: PCA (PC1 vs PC2)", 12, True)
    x0, y0 = 58.0, 58.0
    w = max(width - 210.0, 10.0)
    h = max(height - 118.0, 10.0)
    pdf.color("#111111")
    pdf.line(x0, y0, x0 + w, y0, 0.8)
    pdf.line(x0, y0, x0, y0 + h, 0.8)
    tx, ty = plot_transform(rows, x0, y0, w, h)
    point_size = float(config.get("point_size", 5.0))
    color_by_pop = str(config.get("color_by", "group")).lower() == "population"
    target_shape = str(config.get("target_shape", "star"))
    target_color = normalize_hex_color(config.get("target_color"), "#D81B60")
    target_outline = normalize_hex_color(config.get("target_outline_color"), "#222222")
    bg_color = normalize_hex_color(config.get("modern_background_color"), "#B8B8B8")

    normal = [row for row in rows if not row["is_target"]]
    targets = [row for row in rows if row["is_target"]]
    normal.sort(key=lambda row: 0 if row["is_modern_background"] else 1)

    for row in normal:
        if row["is_modern_background"]:
            c = bg_color
            r = point_size * float(config.get("modern_background_size_multiplier", 1.0))
        elif color_by_pop:
            c = normalize_hex_color(row.get("population_color") or row.get("group_color"), "#999999")
            r = point_size
        else:
            c = normalize_hex_color(row.get("group_color"), "#999999")
            r = point_size
        draw_marker_pdf(pdf, row, tx(row["PC1"]), ty(row["PC2"]), r, c)

    for row in targets:
        draw_marker_pdf(
            pdf,
            row,
            tx(row["PC1"]),
            ty(row["PC2"]),
            point_size * float(config.get("target_size_multiplier", 1.8)),
            target_color,
            target=True,
            symbol_override=target_shape,
            outline_color=target_outline,
        )
        if config.get("label_targets", True):
            pdf.color("#111111")
            pdf.text(
                tx(row["PC1"]) + 7,
                ty(row["PC2"]) + 7,
                row["target_label"] or row["sample_id"],
                7,
                True,
            )

    x_label, y_label = explained_variance_labels(eigvals)
    pdf.color("#111111")
    pdf.text(x0 + w / 2 - 32, 24, x_label, 9)
    pdf.rotated_text(18, max(y0, y0 + h / 2 - len(y_label) * 2.2), y_label, 9)

    legend_x = x0 + w + 22
    legend_y = height - 70
    observed_groups = {row["group"] for row in rows}
    observed_pops = {row["population"] for row in rows}
    y = legend_y
    if color_by_pop:
        pop_colors_attr = getattr(styles, "population_colors", {}) or {}
        row_pop_colors: dict[str, str] = {}
        for row in rows:
            p = row["population"]
            if p not in row_pop_colors:
                row_pop_colors[p] = row.get("population_color") or row.get("group_color") or "#999999"
        pdf.text(legend_x, y, "Population colors", 9, True)
        y -= 15
        shown_pops = [p for p in pop_order if p in observed_pops]
        drawn = 0
        for pop in shown_pops[:22]:
            if y < 38:
                break
            pc = normalize_hex_color(pop_colors_attr.get(pop) or row_pop_colors.get(pop), "#999999")
            draw_marker_pdf(
                pdf,
                {"symbol": getattr(styles, "population_symbols", {}).get(pop, "circle")},
                legend_x + 4,
                y + 3,
                3,
                pc,
            )
            pdf.color("#111111")
            pdf.text(legend_x + 12, y, pop[:24], 6.3)
            y -= 10
            drawn += 1
        remaining = len(shown_pops) - drawn
        if remaining > 0 and y >= 24:
            pdf.color("#555555")
            pdf.text(legend_x + 12, y, f"... (+{remaining} more)", 6.0)
    else:
        pdf.text(legend_x, y, "Group colors", 9, True)
        y -= 15
        shown_groups = [g for g in group_order if g in observed_groups]
        drawn_groups = 0
        for group in shown_groups[:22]:
            if y < 120:
                break
            pdf.color(normalize_hex_color(styles.group_colors.get(group), "#999999"))
            pdf.circle(legend_x + 4, y + 3, 3, True)
            pdf.color("#111111")
            pdf.text(legend_x + 12, y, group[:24], 6.5)
            y -= 10
            drawn_groups += 1
        remaining_groups = len(shown_groups) - drawn_groups
        if remaining_groups > 0 and y >= 48:
            pdf.color("#555555")
            pdf.text(legend_x + 12, y, f"... (+{remaining_groups} more)", 6.0)
            y -= 10
        y -= 8
        if y >= 50:
            pdf.color("#111111")
            pdf.text(legend_x, y, "Population shapes", 9, True)
            y -= 14
            shown_pops = [p for p in pop_order if p in observed_pops]
            drawn_pops = 0
            for pop in shown_pops[:22]:
                if y < 38:
                    break
                draw_marker_pdf(
                    pdf,
                    {"symbol": getattr(styles, "population_symbols", {}).get(pop, "circle")},
                    legend_x + 4,
                    y + 3,
                    3,
                    "#555555",
                )
                pdf.color("#111111")
                pdf.text(legend_x + 12, y, pop[:24], 6.3)
                y -= 9
                drawn_pops += 1
            remaining_pops = len(shown_pops) - drawn_pops
            if remaining_pops > 0 and y >= 24:
                pdf.color("#555555")
                pdf.text(legend_x + 12, y, f"... (+{remaining_pops} more)", 6.0)
    pdf.save(path)
    return {
        "renderer": "simplepdf-draft",
        "fallback_reason": fallback_reason,
        "figure_width_mm": round(width * 25.4 / 72.0, 1),
        "figure_height_mm": round(height * 25.4 / 72.0, 1),
    }


# ─── Report PDF ──────────────────────────────────────────────────


def generate_report_pdf(
    path: Path,
    plot_pdf_path: Path,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    eigvals: list[float],
    input_paths: dict[str, Any],
    output_files: list[Path],
    config: dict[str, Any],
    project: str,
    provenance: dict[str, Any] | None = None,
    warning_sink: list[str] | None = None,
) -> None:
    """Generate report PDF. Tries reportlab first, falls back to SimplePDF.

    ``warning_sink`` lets the caller put a fallback into the run log.  A batch
    run that redirected stderr used to receive a two-page draft with no record
    anywhere of why the nine-page report was missing.
    """
    if generate_report_pdf_reportlab(
        path, rows, group_order, pop_order, styles, eigvals,
        input_paths, output_files, config, project,
        provenance=provenance, warning_sink=warning_sink,
    ):
        return

    pdf = SimplePDF()
    pdf.new_page(612, 792)
    pdf.color("#FFFFFF")
    pdf.rect(0, 0, 612, 792, True)
    pdf.color("#111111")
    pdf.text(42, 748, f"{project} smartpca visualization report", 16, True)
    pdf.text(42, 724, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", 9)
    y = 694
    pdf.text(42, y, "Input files", 12, True)
    y -= 18
    input_items = [(key, value) for key, value in input_paths.items() if value]
    drawn_inputs = 0
    for key, value in input_items:
        if y < 62:
            pdf.text(54, y, f"... (+{len(input_items) - drawn_inputs} more)", 7.5)
            y -= 12
            break
        pdf.text(54, y, f"{key}: {value}", 8)
        y -= 12
        drawn_inputs += 1
    y -= 8
    stats = [
        ("Samples", len(rows)),
        ("Populations", len(set(row["population"] for row in rows))),
        ("Groups", len(set(row["group"] for row in rows))),
        ("Targets", sum(1 for row in rows if row["is_target"])),
        ("Unknown group samples", sum(1 for row in rows if row["group"] == "Unknown")),
        ("Modern background samples", sum(1 for row in rows if row["is_modern_background"])),
    ]
    if y >= 80:
        pdf.text(42, y, "Summary", 12, True)
        y -= 18
        for label, value in stats:
            if y < 50:
                break
            pdf.text(54, y, f"{label}: {value}", 9)
            y -= 13
        y -= 8
    if y >= 80:
        pdf.text(42, y, "Configuration", 12, True)
        y -= 18
        for key in ["color_by", "modern_background", "label_targets", "target_shape", "pdf_style"]:
            if y < 50:
                break
            pdf.text(54, y, f"{key}: {config.get(key)}", 8)
            y -= 12
        y -= 8
    if y >= 70:
        pdf.text(42, y, "Output files", 12, True)
        y -= 18
        drawn_outputs = 0
        for out in output_files:
            if y < 60:
                pdf.text(54, y, f"... (+{len(output_files) - drawn_outputs} more)", 7)
                break
            pdf.text(54, y, str(out), 7)
            y -= 10
            drawn_outputs += 1
    pdf.text(42, 40, f"Publication plot PDF: {plot_pdf_path.name}", 8)

    pdf.new_page(612, 792)
    pdf.color("#FFFFFF")
    pdf.rect(0, 0, 612, 792, True)
    pdf.color("#111111")
    pdf.text(42, 748, "Group sample counts", 13, True)
    y = 724
    group_counts = Counter(row["group"] for row in rows)
    shown_group_counts = [g for g in group_order if g in group_counts]
    drawn_gc = 0
    for group in shown_group_counts:
        if y < 60:
            pdf.text(54, y, f"... (+{len(shown_group_counts) - drawn_gc} more)", 7.5)
            break
        pdf.text(54, y, f"{group}: {group_counts[group]}", 8)
        y -= 11
        drawn_gc += 1
    pdf.text(320, 748, "Population sample counts", 13, True)
    y = 724
    pop_counts = Counter(row["population"] for row in rows)
    shown_pop_counts = [p for p in pop_order if p in pop_counts]
    drawn_pc = 0
    for pop in shown_pop_counts:
        if y < 60:
            pdf.text(332, y, f"... (+{len(shown_pop_counts) - drawn_pc} more)", 7)
            break
        pdf.text(332, y, f"{pop}: {pop_counts[pop]}", 7)
        y -= 9
        drawn_pc += 1
    pdf.save(path)


# ─── Report PDF (reportlab) ──────────────────────────────────────


HAS_REPORTLAB = False
try:
    from reportlab.lib import colors  # noqa: F401
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Image,
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    HAS_REPORTLAB = True
except ImportError:
    pass


def generate_report_pdf_reportlab(
    path: Path,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    eigvals: list[float],
    input_paths: dict[str, Any],
    output_files: list[Path],
    config: dict[str, Any],
    project: str,
    provenance: dict[str, Any] | None = None,
    warning_sink: list[str] | None = None,
) -> bool:
    """Generate report PDF using reportlab. Returns True if successful."""

    def note(message: str) -> None:
        # stderr alone is not a record: write_log() only sees warning_sink.
        print(f"WARNING: {message}", file=sys.stderr)
        if warning_sink is not None:
            warning_sink.append(message)

    global HAS_REPORTLAB  # noqa: PLW0602
    if not HAS_REPORTLAB:
        note("[report] reportlab is unavailable; the report fell back to the two-page SimplePDF draft")
        return False

    direct_imports: Any = None
    try:
        import importlib

        direct_imports = importlib.import_module("reportlab.lib.colors")
    except Exception:
        HAS_REPORTLAB = False
        note("[report] reportlab.lib.colors could not be imported; the report fell back to the two-page SimplePDF draft")
        return False

    tmp_png = None
    tmp_pairset = None
    tmp_pdf = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            tmp_png = Path(handle.name)
        with tempfile.NamedTemporaryFile(
            dir=path.parent, suffix=".pdf", delete=False
        ) as handle:
            tmp_pdf = Path(handle.name)

        # The report embeds the same figure as the publication PDF, so it must
        # reuse the real Styles object and eigenvalues. v2.0.0 passed a plain dict
        # here, which raised AttributeError inside the renderer and was swallowed,
        # so every report degraded to the draft plot with bare "PC1"/"PC2" axes.
        plot_metrics: dict[str, Any] = {}
        plot_ok = generate_publication_pdf_matplotlib(
            tmp_pdf,
            rows,
            group_order,
            pop_order,
            styles,
            eigvals,
            config,
            project,
            png_path=tmp_png,
            emit_svg=False,
            metrics=plot_metrics,
        )
        if not plot_ok:
            note(
                "[report] matplotlib plot generation returned False; "
                "the report fell back to the two-page SimplePDF draft"
            )
            return False

        doc = SimpleDocTemplate(
            str(path), pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36
        )
        pdf_styles = getSampleStyleSheet()
        table_cell_style = ParagraphStyle(
            "ReportTableCell",
            parent=pdf_styles["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=8.5,
            splitLongWords=1,
        )
        table_header_style = ParagraphStyle(
            "ReportTableHeader",
            parent=table_cell_style,
            fontName="Helvetica-Bold",
        )
        is_nature = str(config.get("pdf_style", "sci")) == "nature"
        story = []
        story.append(
            Paragraph(
                f"{html.escape(str(project))} smartpca visualization report",
                pdf_styles["Title"],
            )
        )
        story.append(
            Paragraph(
                f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", pdf_styles["Normal"]
            )
        )
        story.append(Spacer(1, 0.18 * inch))

        summary = [
            ["Metric", "Value"],
            ["Samples", str(len(rows))],
            ["Populations", str(len(set(row["population"] for row in rows)))],
            ["Groups", str(len(set(row["group"] for row in rows)))],
            ["Targets", str(sum(1 for row in rows if row["is_target"]))],
            ["Unknown group samples", str(sum(1 for row in rows if row["group"] == "Unknown"))],
            [
                "Modern background samples",
                str(sum(1 for row in rows if row["is_modern_background"])),
            ],
        ]
        story.append(Paragraph("Summary", pdf_styles["Heading2"]))
        story.append(
            _reportlab_table(
                summary,
                direct_imports,
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )
        story.append(Spacer(1, 0.14 * inch))

        input_table = [["Input", "Path"]]
        for key, value in input_paths.items():
            if value:
                input_table.append([key, str(value)])
        story.append(Paragraph("Input files", pdf_styles["Heading2"]))
        story.append(
            _reportlab_table(
                input_table,
                direct_imports,
                col_widths=[1.2 * inch, 5.2 * inch],
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )
        story.append(Spacer(1, 0.14 * inch))

        if tmp_png and tmp_png.exists() and tmp_png.stat().st_size > 0:
            # Fit the figure to the page at its own aspect ratio, reserving
            # SimpleDocTemplate's 6 pt frame padding on each side plus generous
            # room for the heading and caption inside KeepTogether.
            avail_w = A4[0] - 72 - 12
            avail_h = A4[1] - 72 - 12 - 1.5 * inch
            w_mm = plot_metrics.get("figure_width_mm")
            h_mm = plot_metrics.get("figure_height_mm")
            if w_mm and h_mm:
                fit = min(avail_w / w_mm, avail_h / h_mm)
                box_w, box_h = w_mm * fit, h_mm * fit
            else:
                box_w, box_h = avail_w, avail_h
            caption = (
                f"Publication figure, rendered at {html.escape(str(w_mm))} x "
                f"{html.escape(str(h_mm))} mm "
                f"({html.escape(str(round(float(plot_metrics.get('raster_dpi', 300)))))} dpi "
                "in the bitmaps); the PDF copy in this run's output keeps the vector text."
                if w_mm and h_mm and is_nature
                else "Publication figure."
            )
            story.append(
                KeepTogether(
                    [
                        Paragraph("PC1 vs PC2 plot", pdf_styles["Heading2"]),
                        Spacer(1, 0.06 * inch),
                        Image(str(tmp_png), width=box_w, height=box_h, kind="proportional"),
                        Spacer(1, 0.06 * inch),
                        Paragraph(caption, pdf_styles["Normal"]),
                    ]
                )
            )

        if rows and all("PC3" in row for row in rows):
            # view_3d put a third axis in the data, so the report answers the
            # question a flat figure cannot: does the separation survive PC3?
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
                tmp_pairset = Path(handle.name)
            pairset_ok = False
            try:
                pairset_ok = generate_pc_pairset_png(
                    tmp_pairset, rows, pop_order, eigvals, config
                )
            except Exception as exc:  # a failed side page must not cost the report
                note(f"three-view PC page could not be drawn, skipped: {exc}")
            if pairset_ok and tmp_pairset.exists() and tmp_pairset.stat().st_size > 0:
                story.append(PageBreak())
                story.append(
                    Paragraph("PC1 / PC2 / PC3 in three views", pdf_styles["Heading2"])
                )
                story.append(Spacer(1, 0.06 * inch))
                pw = A4[0] - 72 - 12
                ph = A4[1] - 72 - 12 - 1.2 * inch
                box_w = PC_PAIRSET_SIZE_IN[0] * inch
                box_h = PC_PAIRSET_SIZE_IN[1] * inch
                fit = min(1.0, pw / box_w, ph / box_h)
                story.append(
                    Image(
                        str(tmp_pairset),
                        width=box_w * fit,
                        height=box_h * fit,
                        kind="proportional",
                    )
                )
                story.append(Spacer(1, 0.06 * inch))
                story.append(
                    Paragraph(
                        "Each panel keeps its own axes equal, so the panels are "
                        "comparable to one another. The target samples are marked "
                        "but not labelled here; the figure on the previous page "
                        "carries the labels. Layers defined only in a plane (KDE "
                        "density, group envelope, 95% ellipse) are not drawn.",
                        pdf_styles["Normal"],
                    )
                )

        story.append(PageBreak())
        story.append(Paragraph("Group sample counts", pdf_styles["Heading2"]))
        group_counts = Counter(row["group"] for row in rows)
        group_table = [["Group", "N"]] + [
            [group, str(group_counts[group])] for group in group_order if group in group_counts
        ]
        story.append(
            _reportlab_table(
                group_table,
                direct_imports,
                col_widths=[4.5 * inch, 1.0 * inch],
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )
        story.append(Spacer(1, 0.18 * inch))

        story.append(Paragraph("Population sample counts", pdf_styles["Heading2"]))
        pop_counts = Counter(row["population"] for row in rows)
        pop_table = [["Population", "N"]] + [
            [pop, str(pop_counts[pop])] for pop in pop_order if pop in pop_counts
        ]
        story.append(
            _reportlab_table(
                pop_table,
                direct_imports,
                col_widths=[4.5 * inch, 1.0 * inch],
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )

        story.append(PageBreak())
        story.append(Paragraph("Parameters", pdf_styles["Heading2"]))
        config_table = [["Parameter", "Value"]] + [[key, str(value)] for key, value in config.items()]
        story.append(
            _reportlab_table(
                config_table,
                direct_imports,
                col_widths=[2.5 * inch, 3.8 * inch],
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )
        story.append(Spacer(1, 0.18 * inch))
        story.append(Paragraph("Rendering", pdf_styles["Heading2"]))
        if provenance:
            prov_table = [["Key", "Value"]]
            prov_table += [
                [key, str(value)]
                for key, value in provenance.items()
                if value is not None
            ]
            story.append(
                _reportlab_table(
                    prov_table,
                    direct_imports,
                    col_widths=[2.5 * inch, 3.8 * inch],
                    cell_style=table_cell_style,
                    header_style=table_header_style,
                )
            )
        else:
            story.append(Paragraph("(no provenance recorded)", pdf_styles["BodyText"]))
        story.append(Spacer(1, 0.18 * inch))
        story.append(Paragraph("Output files", pdf_styles["Heading2"]))
        output_table = [["File"]] + [[str(out)] for out in output_files]
        story.append(
            _reportlab_table(
                output_table,
                direct_imports,
                col_widths=[6.4 * inch],
                cell_style=table_cell_style,
                header_style=table_header_style,
            )
        )
        story.append(Spacer(1, 0.18 * inch))
        story.append(Paragraph("Legend notes", pdf_styles["Heading2"]))
        color_note = (
            "Colors encode populations."
            if str(config.get("color_by", "group")).lower() == "population"
            else "Colors encode groups; marker shapes distinguish populations within a group."
        )
        modern_note = (
            " Modern groups rendered as a background layer: "
            + ", ".join(html.escape(str(g)) for g in config.get("modern_groups", []))
            if config.get("modern_background")
            else ""
        )
        labels_on = (
            bool(config.get("publication_target_label", True))
            if is_nature
            else bool(config.get("label_targets", True))
        )
        story.append(
            Paragraph(
                f"{color_note} Target samples are drawn as large "
                f"{html.escape(str(config.get('target_shape', 'star')))} markers in "
                f"{html.escape(str(config.get('target_color', '#D81B60')))} with "
                f"{html.escape(str(config.get('target_outline_color', '#222222')))} outlines"
                f"{'. ' if labels_on else '; labels are off. '}"
                f"{modern_note}".strip(),
                pdf_styles["BodyText"],
            )
        )

        doc.build(story)
        return True
    except Exception as exc:
        note(
            f"[report] reportlab report generation failed, falling back to the "
            f"two-page SimplePDF draft: {exc}"
        )
        return False
    finally:
        if tmp_png and tmp_png.exists():
            try:
                tmp_png.unlink()
            except OSError:
                pass
        if tmp_pairset and tmp_pairset.exists():
            try:
                tmp_pairset.unlink()
            except OSError:
                pass
        if tmp_pdf and tmp_pdf.exists():
            try:
                tmp_pdf.unlink()
            except OSError:
                pass


def _reportlab_table(
    data: list[list[str]],
    colors_module: Any,
    col_widths: list[float] | None = None,
    cell_style: Any = None,
    header_style: Any = None,
) -> Any:
    """Create a reportlab Table with default styling and wrapped cell text."""
    if cell_style is not None:
        h_style = header_style or cell_style
        wrapped_data = [
            [
                Paragraph(html.escape(str(cell)), h_style if r_idx == 0 else cell_style)
                for cell in row
            ]
            for r_idx, row in enumerate(data)
        ]
    else:
        wrapped_data = data
    table = Table(wrapped_data, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors_module.HexColor("#E9EEF3")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors_module.HexColor("#111111")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.25, colors_module.HexColor("#D5DDE5")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors_module.white, colors_module.HexColor("#FAFBFC")],
                ),
            ]
        )
    )
    return table
