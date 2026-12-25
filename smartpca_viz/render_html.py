"""HTML rendering for interactive PCA visualization.

Uses Jinja2 templates from templates/ directory when available,
with a fallback that reads template files directly (string.Template).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from smartpca_viz.parser import (
    _valid_eigvals_total,
    build_shape_legend,
    build_grouped_population_legend,
    explained_variance_label,
    explained_variance_labels,
)
from smartpca_viz.exporter import csv_columns

# ─── Template path resolution ────────────────────────────────────

TEMPLATE_DIR = Path(__file__).parent / "templates"

# The 3D view is two extra chunks (three.min.js, app3d.js), appended only to a
# page whose points actually carry PC3.  A default run therefore gets the
# byte-identical document it got before this feature existed: the third axis
# costs nothing on a page that has no third axis.

# Pinned so a swapped vendored build fails a test instead of quietly shipping a
# different library in every generated page. Checked by test_view_3d, not at
# import time — hashing 608 KB on every run is not worth it.
THREE_SHA256 = "f34446bf875b5fb0dcd93819ffe1d9e182d46634ee855f5d904c6c4ac7cdbc95"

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
    enhancements_js: str = "",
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
        enhancements_js=enhancements_js,
    )


_TEMPLATE_TOKEN_RE = re.compile(
    r"\{\{ (payload_json|css_content|js_content|enhancements_js) \}\}"
)


def _render_with_string_template(
    payload_json: str,
    js_content: str,
    enhancements_js: str = "",
) -> str:
    """Render HTML using single-pass placeholder substitution (stdlib fallback)."""
    replacements = {
        "payload_json": payload_json,
        "css_content": _read_template("styles.css"),
        "js_content": js_content,
        "enhancements_js": enhancements_js,
    }
    html = _read_template("base.html")
    return _TEMPLATE_TOKEN_RE.sub(lambda match: replacements[match.group(1)], html)


def _script_body(with_3d: bool) -> str:
    """Build the body of the page's single <script> element from templates/.

    app.js always comes first because the 3D scene reads its colours, sizes and
    visibility rules off the live PCAPlot instance.  three.min.js is a UMD build
    that only assigns to globalThis, so it is safe in the same execution unit;
    its own file already carries the MIT notice, and the pin below says which
    build was vendored.
    """
    js = _read_template("app.js")
    if not with_3d:
        return js
    three = _read_template("three.min.js")
    app3d = _read_template("app3d.js")
    if "</script" in three.lower() or "<!--" in three:
        # Would close the element early and execute the rest as markup.  Checked
        # rather than assumed: the file is vendored, and a silent rebuild is the
        # failure mode this guards.
        raise ValueError("templates/three.min.js is not safe to inline in a <script> element")
    return (
        js
        + "\n/* Vendored three.js r147 (MIT). sha256 "
        + THREE_SHA256
        + " */\n"
        + three
        + "\n"
        + app3d
    )


def _render_html_template(payload_json: str, with_3d: bool = False) -> str:
    """Render the complete HTML document from templates/.

    Priority: Jinja2 when installed, otherwise the stdlib placeholder swap. Both
    read the same template files. A missing template is a hard error: the page is
    unusable without app.js, and writing a broken file that looks like a success
    is worse than failing the run.
    """
    try:
        js = _script_body(with_3d)
        enh = _read_template("enhancements.js")
        if "</script" in enh.lower():
            raise ValueError(
                "templates/enhancements.js is not safe to inline in a <script> element"
            )
        if HAS_JINJA2:
            css = _read_template("styles.css")
            return _render_with_jinja2(payload_json, css, js, enh)
        return _render_with_string_template(payload_json, js, enh)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"{exc}. The interactive HTML requires smartpca_viz/templates/"
            " (base.html, app.js, styles.css, enhancements.js"
            + (", three.min.js, app3d.js" if with_3d else "")
            + "); reinstall the package or point TEMPLATE_DIR at a complete copy."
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
    extra_pcs: dict[str, Any] | None = None,
    sample_meta: dict[str, Any] | None = None,
) -> None:
    """Generate interactive HTML PCA visualization."""
    x_label, y_label = explained_variance_labels(eigvals)

    data = []
    columns = csv_columns(rows)
    # csv_columns is the single source of "did the third axis actually survive
    # the degradation check", so the page that asks for 3D but cannot get it
    # ships exactly the page that never asked: no PC3 key, no three.js, no 3D
    # scene code.
    with_3d = "PC3" in columns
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

    payload: dict[str, Any] = {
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
        # The 3D scene has to name its third axis with the same Σ denominator the
        # other two labels use, and the eigenvalues themselves do not travel in
        # the payload.  Absent on a 2D page, which is what keeps those bytes flat.
        **({"zLabel": explained_variance_label(eigvals, 2)} if with_3d else {}),
        "kdeImage": kde_image,
    }

    # Gate extra PCs and eigenvalues so a degraded 2D run (view_3d=True, only
    # 2 PCs available, html_extra_pcs=False) stays byte-identical to a default
    # 2D run once view_3d is flipped.
    if with_3d or bool(config.get("html_extra_pcs", False)):
        eig_clean = [
            float(v)
            for v in eigvals
            if not isinstance(v, bool)
            and isinstance(v, (int, float))
            and math.isfinite(float(v))
        ]
        eig_total = _valid_eigvals_total(eigvals)
        payload["eigvals"] = eig_clean[:50]
        if eig_total is not None:
            payload["eigvalTotal"] = eig_total
        if (
            isinstance(extra_pcs, dict)
            and isinstance(extra_pcs.get("names"), list)
            and len(extra_pcs["names"]) >= 2
            and isinstance(extra_pcs.get("rows"), list)
            and len(extra_pcs["rows"]) == len(rows)
        ):
            payload["extraPCs"] = extra_pcs
        elif with_3d:
            payload["extraPCs"] = {
                "names": ["PC1", "PC2", "PC3"],
                "rows": [[row["PC1"], row["PC2"], row["PC3"]] for row in rows],
            }

    if sample_meta and sample_meta.get("columns"):
        row_ids = {row["sample_id"] for row in rows}
        raw_by_sample = sample_meta.get("bySample") or {}
        payload["sampleMeta"] = {
            "columns": sample_meta["columns"],
            "bySample": {
                sid: attrs for sid, attrs in raw_by_sample.items() if sid in row_ids
            },
        }

    # Keep printWidthMm as the very last key so record_print_width_mm's rfind
    # always patches the intended trailing anchor.
    # What the exported raster is meant to be printed at.  The Nature
    # renderer snaps the figure to a width tier, so this is almost never the
    # requested column width; the CLI fills it in from the measurement once
    # the PDF has been drawn (see record_print_width_mm).
    payload["printWidthMm"] = print_width_mm

    payload_json = _json_for_script(payload)
    doc = _render_html_template(payload_json, with_3d)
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
    if isinstance(width_mm, bool):
        return False
    try:
        width = float(width_mm)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(width) or width <= 0:
        return False

    text = path.read_text(encoding="utf-8")
    idx = text.rfind(_PRINT_WIDTH_TOKEN)
    if idx == -1:
        return False
    value = json.dumps(round(width, 1))
    patched = (
        text[:idx]
        + '"printWidthMm": '
        + value
        + text[idx + len(_PRINT_WIDTH_TOKEN):]
    )
    path.write_text(patched, encoding="utf-8")
    return True
