"""HTML rendering for interactive PCA visualization.

Uses Jinja2 templates from templates/ directory when available,
with a fallback that reads template files directly (string.Template).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from smartpca_viz.parser import (
    build_shape_legend,
    build_grouped_population_legend,
    explained_variance_labels,
)
from smartpca_viz.exporter import csv_columns

# ─── Template path resolution ────────────────────────────────────

TEMPLATE_DIR = Path(__file__).parent / "templates"

# ─── Try Jinja2 template engine ──────────────────────────────────

HAS_JINJA2 = False
_jinja_env = None

try:
    import jinja2

    HAS_JINJA2 = True
except ImportError:
    pass


def _read_template(name: str) -> str:
    """Read a template file from the templates directory."""
    path = TEMPLATE_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Template not found: {path}")
    return path.read_text(encoding="utf-8")


def _render_with_jinja2(
    payload_json: str,
    css_content: str,
    js_content: str,
) -> str:
    """Render HTML using Jinja2 template engine."""
    global _jinja_env
    if _jinja_env is None:
        _jinja_env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
            autoescape=False,
        )
    template = _jinja_env.get_template("base.html")
    return template.render(
        payload_json=payload_json,
        css_content=css_content,
        js_content=js_content,
    )


def _render_with_string_template(payload_json: str) -> str:
    """Render HTML using string.Template (stdlib fallback)."""
    css = _read_template("styles.css")
    js = _read_template("app.js")
    html = _read_template("base.html")
    html = html.replace("{{ payload_json }}", payload_json)
    html = html.replace("{{ css_content }}", css)
    html = html.replace("{{ js_content }}", js)
    return html


def _render_html_template(payload_json: str) -> str:
    """Render the complete HTML document from templates/.

    Priority: Jinja2 when installed, otherwise the stdlib placeholder swap. Both
    read the same template files. A missing template is a hard error: the page is
    unusable without app.js, and writing a broken file that looks like a success
    is worse than failing the run.
    """
    try:
        if HAS_JINJA2:
            css = _read_template("styles.css")
            js = _read_template("app.js")
            return _render_with_jinja2(payload_json, css, js)
        return _render_with_string_template(payload_json)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"{exc}. The interactive HTML requires smartpca_viz/templates/"
            " (base.html, app.js, styles.css); reinstall the package or point"
            " TEMPLATE_DIR at a complete copy."
        ) from exc


def _json_for_script(payload: Any) -> str:
    """Serialize the payload for embedding inside an inline <script> element.

    A sample_id or population containing ``</script`` would otherwise close the
    element early and the rest of the document would execute as JavaScript.
    ``<``, ``>`` and ``&`` are escaped to their JSON unicode forms, which parse
    back to the identical string; U+2028/U+2029 are line terminators in
    JavaScript but legal in JSON, so they must not appear raw either.
    """
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )



def generate_interactive_html(
    path: Path,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,  # Styles object
    eigvals: list[float],
    config: dict[str, Any],
    project: str,
    kde_image: str | None = None,
    print_width_mm: float | None = None,
) -> None:
    """Generate interactive HTML PCA visualization."""
    x_label, y_label = explained_variance_labels(eigvals)

    data = []
    columns = csv_columns(rows)
    for idx, row in enumerate(rows):
        item = {key: row[key] for key in columns}
        item.update(
            {
                "idx": idx,
                "group_color": row["group_color"],
                "population_color": row["population_color"],
                "symbol": row["symbol"],
            }
        )
        data.append(item)

    payload = {
        "project": project,
        "points": data,
        "groups": group_order,
        "populations": pop_order,
        "groupColors": styles.group_colors,
        "populationColors": styles.population_colors,
        "populationSymbols": styles.population_symbols,
        "shapeLegend": build_shape_legend(styles.population_symbols, pop_order, rows),
        "groupedPopulationLegend": build_grouped_population_legend(
            rows, group_order, pop_order, styles.population_symbols
        ),
        "config": config,
        "xLabel": x_label,
        "yLabel": y_label,
        "kdeImage": kde_image,
        # What the exported raster is meant to be printed at.  The Nature
        # renderer snaps the figure to a width tier, so this is almost never the
        # requested column width; the CLI fills it in from the measurement once
        # the PDF has been drawn (see record_print_width_mm).
        "printWidthMm": print_width_mm,
    }

    payload_json = _json_for_script(payload)
    doc = _render_html_template(payload_json)
    path.write_text(doc, encoding="utf-8")


# What json.dumps writes for the default above; the anchor for the patch below.
_PRINT_WIDTH_TOKEN = '"printWidthMm": null'


def record_print_width_mm(path: Path, width_mm: float) -> bool:
    """Store the measured figure width in an HTML that is already on disk.

    The interactive page is written before the PDF, on purpose: that is the order
    the outputs come in, and a plotting failure should not take the page down with
    it.  But the page's export control cannot promise "300 dpi" without knowing
    the width the figure actually came out at, and only the renderer knows that.
    So the number is written into the payload afterwards, by replacing the one
    token the default serialises to.  Returns False when the token is not there
    (a page that already carries a width), which the caller logs rather than
    guesses.
    """
    text = path.read_text(encoding="utf-8")
    if _PRINT_WIDTH_TOKEN not in text:
        return False
    value = json.dumps(round(float(width_mm), 1))
    path.write_text(
        text.replace(_PRINT_WIDTH_TOKEN, '"printWidthMm": ' + value, 1),
        encoding="utf-8",
    )
    return True
