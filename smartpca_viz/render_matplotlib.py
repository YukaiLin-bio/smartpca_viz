"""Matplotlib-based PDF rendering for PCA plots (fallback and high-quality).

Supports two styles:
- 'sci': standard scientific publication quality (existing)
- 'nature': Nature-grade output with professional typography, layout, and colour
"""

from __future__ import annotations

import os
import sys
import tempfile
import math
from collections import Counter
from pathlib import Path
from typing import Any

# ─── Graceful degradation ────────────────────────────────────────

HAS_MATPLOTLIB = False
try:
    os.environ.setdefault(
        "MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "smartpca_viz_matplotlib")
    )
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    HAS_MATPLOTLIB = True
except ImportError:
    pass

HAS_ADJUSTTEXT = False
# Whether the installed adjustText takes an iteration budget.  The tool needs
# `iter_lim` to make label placement deterministic (see `_adjust_labels`), and
# the dependency is unpinned, so ask rather than assume.
ADJUST_SUPPORTS_ITER_LIM = False
ADJUST_SUPPORTS_ENSURE_INSIDE_AXES = False
try:
    from adjustText import adjust_text

    HAS_ADJUSTTEXT = True
    try:
        import inspect

        _adjust_params = inspect.signature(adjust_text).parameters
        ADJUST_SUPPORTS_ITER_LIM = "iter_lim" in _adjust_params
        ADJUST_SUPPORTS_ENSURE_INSIDE_AXES = "ensure_inside_axes" in _adjust_params
    except (TypeError, ValueError):  # pragma: no cover - exotic builds
        pass
except ImportError:
    pass

# ─── KDE dependencies ────────────────────────────────────────────
HAS_SCIPY = False
HAS_NUMPY = False
try:
    import numpy as np

    HAS_NUMPY = True
except ImportError:
    pass

try:
    from scipy import stats

    HAS_SCIPY = True
except ImportError:
    pass

MARKER_MAP = {
    "circle": "o",
    "square": "s",
    "triangle": "^",
    "diamond": "D",
    "cross": "P",
    "x": "X",
    "pentagon": "p",
    "hexagon": "h",
}


# ─── KDE on matplotlib axes ──────────────────────────────────────


def _add_kde_to_axes(ax: Any, rows: list[dict[str, Any]], config: dict[str, Any]) -> None:
    """Render per-group KDE density heatmap on a matplotlib axes (under plot points).

    Gracefully skips if scipy/numpy are unavailable.
    """
    if not HAS_SCIPY or not HAS_NUMPY:
        return
    import numpy as np

    modern = [row for row in rows if row.get("is_modern_background") and not row.get("is_target")]
    if len(modern) < 5:
        return

    from collections import OrderedDict

    groups: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for row in modern:
        g = row.get("group", "Unknown")
        groups.setdefault(g, []).append(row)

    from smartpca_viz.parser import bounds
    from smartpca_viz.kde_heatmap import _muted_color as muted_color_for_kde
    from matplotlib.colors import LinearSegmentedColormap
    from scipy import stats

    min_x, max_x, min_y, max_y = bounds(rows)
    grid_size = max(20, int(config.get("kde_grid_size", 400)))
    xi = np.linspace(min_x, max_x, grid_size)
    yi = np.linspace(min_y, max_y, grid_size)
    X, Y = np.meshgrid(xi, yi)

    # Estimate every group first so the colour ramp can be scaled against the
    # single busiest population. Normalizing each group by its own peak — what
    # this function used to do — made a five-sample smear read as dense as a
    # thousand-sample cluster, which is a claim about the data, not a style.
    shared_scale = bool(config.get("kde_shared_scale", True))
    densities: list[tuple[str, np.ndarray, Any]] = []
    peaks: list[float] = []
    for gname, gpoints in groups.items():
        if len(gpoints) < 5:
            continue
        xs = np.array([float(row["PC1"]) for row in gpoints])
        ys = np.array([float(row["PC2"]) for row in gpoints])
        try:
            kde = stats.gaussian_kde([xs, ys], bw_method=0.25)
            zi = np.log1p(kde([X.ravel(), Y.ravel()]).reshape(grid_size, grid_size))
        except Exception:
            continue
        if zi.size:
            zmax = float(zi.max())
            if not math.isfinite(zmax):
                continue
            densities.append((gname, zi, gpoints))
            peaks.append(zmax)

    if not densities or (shared_scale and not peaks):
        return
    global_peak = max(peaks) if shared_scale else None

    for gname, zi, gpoints in densities:
        span = global_peak if shared_scale else float(zi.max())
        if not math.isfinite(span):
            continue
        zi = zi / (span + 1e-10)

        group_color = normalize_hex_color(gpoints[0].get("group_color"), "#6699CC")
        muted_rgb = muted_color_for_kde(group_color)
        colors = [
            (1, 1, 1, 0),
            (muted_rgb[0], muted_rgb[1], muted_rgb[2], 0.10),
            (muted_rgb[0], muted_rgb[1], muted_rgb[2], 0.35),
        ]
        cmap = LinearSegmentedColormap.from_list(f"kde_{gname}", colors)
        ax.imshow(
            zi,
            extent=[min_x, max_x, min_y, max_y],
            origin="lower",
            cmap=cmap,
            aspect="auto",
            zorder=0,
            # Without an explicit range imshow rescales the colormap to each
            # group's own minimum and maximum, which silently undoes the shared
            # peak above and puts the comparison back to per-group density.
            vmin=0.0,
            vmax=1.0,
        )


# ─── Nature-style color handling ─────────────────────────────────

from smartpca_viz.palette import (
    muted_color as palette_muted_color,
    normalize_hex_color,
)


def _nature_modern_color(group_color: str) -> str:
    """Muted modern-background colour that still reads as *its* group's hue.

    0.25 was too aggressive once ``muted_color`` stopped flattening every hue
    onto the same pale grey: the cloud was soft, but a reader could not tell one
    modern population from another, so the background carried no information.
    0.42 keeps it clearly lighter and softer than the foreground points (mean
    Lab L* 0.80 against 0.53, HSL saturation 0.33 against 0.61) while the first
    eight palette entries stay ΔE >= 8.1 apart.
    """
    return palette_muted_color(group_color, strength=0.42)


def _rgba(color: Any, alpha: float) -> Any:
    """A colour with its own alpha, so a patch's fill and edge can differ.

    Passing ``alpha=`` to a Patch sets face and edge together, which made the
    group envelopes a 0.10 wash on both: readable as an outline, but the fill
    muddied the background cloud wherever a group had a wide spread.
    """
    from matplotlib.colors import to_rgba

    try:
        return to_rgba(color, alpha)
    except (TypeError, ValueError):
        return (0.4, 0.4, 0.4, alpha)


# ─── Style presets ───────────────────────────────────────────────

_NATURE_RCPARAMS = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "pdf.fonttype": 42,  # Type 42 (TrueType) — ensures text is searchable
    "ps.fonttype": 42,
    "svg.fonttype": "none",  # Keep text as editable text elements
    "axes.linewidth": 0.5,        # Nature uses thin axes
    "axes.labelsize": 9,
    "axes.titlesize": 10,
    "xtick.major.width": 0.4,
    "ytick.major.width": 0.4,
    "xtick.major.size": 3.0,
    "ytick.major.size": 3.0,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "xtick.direction": "in",      # Nature uses inward ticks
    "ytick.direction": "in",
    "legend.fontsize": 6.5,
    "legend.title_fontsize": 7.5,
    "figure.dpi": 300,
    "savefig.dpi": 600,
}

_SCI_RCPARAMS = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "axes.linewidth": 0.8,
    "axes.labelsize": 10,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 7,
}


# ─── Star marker matching HTML ────────────────────────────────────
import math

STAR_PATH = None
try:
    from matplotlib.path import Path
    # Build star vertices matching HTML starPoints() exactly
    # HTML 16x16 viewBox: outer r≈6.25, inner r≈2.85 → ratio 0.456
    verts = []
    codes = [Path.MOVETO]
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = 1.0 if i % 2 == 0 else 0.456
        verts.append([math.cos(a) * r, math.sin(a) * r])
        codes.append(Path.LINETO)
    codes[-1] = Path.CLOSEPOLY
    STAR_PATH = Path(verts, codes)
except Exception:
    pass


_notified: set[str] = set()

# Iteration budget handed to adjust_text when the caller does not choose one.
# See `_adjust_labels` for why the library's own default is not usable here.
_LABEL_ITER_LIMIT = 200

# Paint order for the leader lines adjust_text leaves behind.  The measured
# layer map in this figure is: KDE density 0, modern background points 1, class
# envelopes 1.5, background sample points 2, centroids and group names 3,
# targets 4, target names 5-6.  0.9 puts a leader above the density and below
# every point, which is what "the line must not cut across the cloud" means —
# neither branch default does it (FancyArrowPatch is 1, i.e. painted after the
# equally-1 background scatter, and the ax.annotate fallback is 3).
_LEADER_ZORDER = 0.9


def _notify(message: str, seen: set[str] | None = None) -> None:
    """Print a warning once per render run (or once per process if ``seen`` is None).

    The report re-renders the same figure to embed it, so without deduplication
    every layout notice was emitted twice per run.
    """
    target = _notified if seen is None else seen
    if message in target:
        return
    target.add(message)
    print(message, file=sys.stderr)


def _adjust_labels(
    texts: list[Any],
    *,
    notified: set[str] | None = None,
    **kwargs: Any,
) -> None:
    """adjust_text() with a deterministic budget, leaders under the points, and
    the library's noise muted.

    Three things are wrapped here, two because the defaults lie:

    * adjustText 1.3.0 ends its signature with "if both are None, time_lim is
      set to 1 seconds".  A wall-clock cap makes the placed labels a function of
      how busy the machine is — the demo's 95 labels (47 sample names, 48 group
      names) got about ten iterations each before the clock cut the pass off,
      and a figure rendered on a loaded cluster node came out differently from
      the same one rendered on a warm desktop.  Measured on the demo at the
      shipping Nature geometry (120 x 166 mm, equal aspect): the implicit
      one-second pass left 213 overlapping pairs of 8 pt labels; `iter_lim=200`
      leaves 57 and cuts the 8 pt x 5 pt cross overlaps from 117 to 29, for
      roughly +3 s per figure.  Iterations are the unit that does not care what
      else the CPU is doing.
    * 1.3.0 also ships a leftover ``print(i, shifts[i])`` in its arrow loop,
      which landed in the middle of this tool's ``✓`` progress lines and read as
      our output.  The call is wrapped rather than the library patched, so the
      suppression is visible at every site, and anything adjust_text writes to
      stderr (its logger, its warnings) still reaches the user.
    * the leader lines it returns carry no z-order of their own that we can rely
      on: the ``FancyArrowPatch`` branch defaults to 1, which is the modern
      background scatter's own z-order and therefore paints after it, and the
      ``ax.annotate`` fallback it takes whenever the constructor raises
      ``AttributeError`` — which any keyword this adjustText build does not
      recognize triggers, because the leftovers are forwarded to the patch —
      lands at 3, i.e. above every point on the figure.  Every leader is
      therefore repainted explicitly to ``_LEADER_ZORDER``.
    """
    if not texts:
        return
    if ADJUST_SUPPORTS_ITER_LIM:
        kwargs.setdefault("iter_lim", _LABEL_ITER_LIMIT)
    if "ensure_inside_axes" in kwargs and not ADJUST_SUPPORTS_ENSURE_INSIDE_AXES:
        kwargs.pop("ensure_inside_axes")
        _notify(
            "WARNING: this adjustText build has no ensure_inside_axes argument; "
            "inset labels may extend past the panel border",
            notified,
        )
    import contextlib
    import io

    try:
        with contextlib.redirect_stdout(io.StringIO()):
            placed = adjust_text(texts, **kwargs)
    except Exception as exc:
        _notify(
            f"WARNING: label de-overlap failed ({exc}); labels left unadjusted",
            notified,
        )
        return
    # 1.3.0 returns (texts, patches); the patches are the leaders, and are
    # either FancyArrowPatch or, in the fallback, empty Annotation carriers.
    if isinstance(placed, tuple) and len(placed) == 2:
        for leader in placed[1]:
            leader.set_zorder(_LEADER_ZORDER)


# ─── Publication PDF ─────────────────────────────────────────────


def _marker_for(shape: str) -> Any:
    """Resolve a config/palette shape into a matplotlib marker.

    'star' draws the same ten-vertex outline as the HTML/SVG renderer rather
    than matplotlib's five-armed asterisk glyph, so a target cannot look like a
    different shape in the static figure than in the interactive one.
    """
    if shape == "star":
        return STAR_PATH if STAR_PATH is not None else "*"
    return MARKER_MAP.get(shape, "o")


def _save_flat_tiff(fig: Any, path: Path, dpi: float, tight: Any) -> None:
    """Write a LZW-compressed TIFF that carries no alpha channel.

    Agg hands out an RGBA buffer and submission portals reject TIFFs with an
    alpha layer, so the raster is flattened onto the opaque white background.
    """
    import io

    from PIL import Image

    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=dpi, bbox_inches=tight,
        facecolor="white", edgecolor="none",
    )
    buf.seek(0)
    Image.open(buf).convert("RGB").save(
        path, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi)
    )


# ─── Group summary layer: envelope, centroid, SD bars ────────────

# scipy.stats.chi2.ppf(0.95, 2): the radius factor that turns a covariance
# ellipse of two PC coordinates into the region holding 95% of the group.
CHISQ_95_TWO_DOF = 5.991464547107979


def _convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain hull, in pure Python.

    numpy/scipy are optional dependencies here (a machine with only PyYAML still
    renders the draft PDF), and a hull of a few hundred points is not a
    performance problem.
    """
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def half(seq: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for p in seq:
            while len(out) >= 2:
                (x1, y1), (x2, y2) = out[-2], out[-1]
                cross = (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1)
                if cross <= 0:
                    out.pop()
                else:
                    break
            out.append(p)
        return out

    lower = half(pts)
    upper = half(list(reversed(pts)))
    return lower[:-1] + upper[:-1]


def _group_stats(xs: list[float], ys: list[float]) -> dict[str, float]:
    """Mean, sample SDs and the covariance terms of one group."""
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs) / (n - 1)
    syy = sum((y - mean_y) ** 2 for y in ys) / (n - 1)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / (n - 1)
    return {
        "n": float(n),
        "mean_x": mean_x,
        "mean_y": mean_y,
        "sd_x": math.sqrt(max(sxx, 0.0)),
        "sd_y": math.sqrt(max(syy, 0.0)),
        "cov": sxy,
        "var_x": sxx,
        "var_y": syy,
    }


def _ellipse_axes(stats: dict[str, float]) -> tuple[float, float, float]:
    """Semi-axes (a, b) and rotation in degrees of the 95% data ellipse.

    Eigen-decomposition of the 2x2 covariance, written out because the matrix is
    two-by-two and a linear-algebra dependency is not worth the import: it keeps
    this path working on a machine that has matplotlib but not numpy.
    """
    tx, ty, cov = stats["var_x"], stats["var_y"], stats["cov"]
    trace = tx + ty
    det_diff = math.sqrt(max((tx - ty) ** 2 + 4.0 * cov * cov, 0.0))
    lam1 = max((trace + det_diff) / 2.0, 0.0)
    lam2 = max((trace - det_diff) / 2.0, 0.0)
    angle = math.degrees(0.5 * math.atan2(2.0 * cov, tx - ty))
    scale = math.sqrt(CHISQ_95_TWO_DOF)
    return (
        math.sqrt(lam1) * scale,
        math.sqrt(lam2) * scale,
        angle,
    )


def _add_group_envelopes(
    ax: Any,
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    *,
    notified: set[str] | None = None,
) -> str | None:
    """Draw one summary per modern-background group: envelope, centroid, SD bars.

    Colour alone cannot carry 100+ groups — two palette colours close in Lab
    space read as one cloud. The envelope adds a shape-independent second
    channel (spread) without touching the palette, so no group's colour changes
    and the palette tests keep their meaning.

    The layer characterises the reference populations, so it is drawn only over
    the samples the run marked modern background: an ancient or target group is
    a handful of individuals placed *among* those clouds, and a 95% region
    around three of them reads as a claim about a population that is not being
    sampled.  With no modern background in the input the layer draws nothing,
    and says so — a silently empty layer looks like a broken switch.  The
    sentence comes back as well as going to stderr, so the run log can carry it:
    an automated run that redirected stderr would otherwise read an empty figure
    and a silent log as a broken switch.
    """
    mode = str(config.get("group_envelope", "none") or "none").lower()
    if mode not in ("convex", "ellipse95"):
        return None

    from matplotlib.patches import Ellipse, Polygon

    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for row in rows:
        if not row.get("is_modern_background"):
            continue
        g = row.get("group", "Unknown")
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(row)

    if not order:
        notice = (
            f"[layers] group_envelope={mode}: nothing drawn — no sample is marked "
            f"modern background, so no group qualifies (needs --modern-poplist)."
        )
        _notify(notice, notified)
        return notice

    skipped_small = 0
    skipped_degenerate = 0
    drawn = 0
    for g in order:
        grows = groups[g]
        if len(grows) < 3:
            # A hull or ellipse of 2 points is a line segment and of 1 a dot:
            # a shape that looks like a group but asserts nothing.
            skipped_small += 1
            continue
        xs = [float(r["PC1"]) for r in grows]
        ys = [float(r["PC2"]) for r in grows]
        color = normalize_hex_color(grows[0].get("group_color"), "#666666")
        st = _group_stats(xs, ys)

        if mode == "convex":
            hull = _convex_hull(list(zip(xs, ys)))
            if len(hull) < 3:
                skipped_degenerate += 1
                continue
            ax.add_patch(Polygon(
                hull, closed=True,
                facecolor=_rgba(color, 0.06), edgecolor=_rgba(color, 0.50),
                alpha=None, linewidth=0.5, zorder=1.5,
            ))
        else:
            a, b, theta = _ellipse_axes(st)
            if a <= 0 or b <= 0:
                skipped_degenerate += 1
                continue
            ax.add_patch(Ellipse(
                (st["mean_x"], st["mean_y"]), 2.0 * a, 2.0 * b, angle=theta,
                facecolor=_rgba(color, 0.06), edgecolor=_rgba(color, 0.50),
                alpha=None, linewidth=0.5, zorder=1.5,
            ))

        ax.errorbar(
            st["mean_x"], st["mean_y"],
            xerr=st["sd_x"], yerr=st["sd_y"],
            fmt="none", ecolor=color, elinewidth=0.5,
            capsize=1.2, capthick=0.5, alpha=0.85, zorder=3,
        )
        ax.plot(
            [st["mean_x"]], [st["mean_y"]],
            marker="+", color=color, markersize=3.0,
            markeredgewidth=0.6, linestyle="none", zorder=3,
        )
        drawn += 1

    notices: list[str] = []
    if skipped_small:
        notice = (
            f"[layers] group_envelope={mode}: {skipped_small} group(s) with fewer than "
            f"3 samples were skipped ({drawn} summarised)."
        )
        _notify(notice, notified)
        notices.append(notice)
    if skipped_degenerate:
        notice = (
            f"[layers] group_envelope={mode}: {skipped_degenerate} degenerate "
            f"(collinear/zero-area) group(s) were skipped ({drawn} summarised)."
        )
        _notify(notice, notified)
        notices.append(notice)
    if notices:
        # The reason comes back only when the layer ended up empty: a partially
        # drawn layer is not the case a reader mistakes for a broken switch.
        return " ".join(notices) if not drawn else None
    return None


def _draw_target_inset(
    fig: Any,
    ax: Any,
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    is_nature: bool,
    fontsize_floor: float,
    *,
    styles: Any = None,
    notified: set[str] | None = None,
) -> bool:
    """Add a magnified panel around the target cluster. Returns True if drawn.

    47 targets in the demo occupy 8.5 x 7.1 mm of the page, and the stars are
    ~4 mm across, so 79% of the pairs overlap and no label can be read at print
    size. This does not suppress anything (the labels all stay, per P2): it
    gives them a panel about four times the linear scale, in the corner farthest
    from the cluster so the main view stays unobstructed.
    """
    targets = [row for row in rows if row.get("is_target")]
    if len(targets) < 2:
        return False

    xs = [float(r["PC1"]) for r in targets]
    ys = [float(r["PC2"]) for r in targets]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    # A 30% margin is what turns "the targets" into "the targets and the
    # reference samples they sit among", without letting a spread-out target set
    # swallow the whole figure.
    pad_x = max((x1 - x0) * 0.30, 1e-6)
    pad_y = max((y1 - y0) * 0.30, 1e-6)
    reg = (x0 - pad_x, x1 + pad_x, y0 - pad_y, y1 + pad_y)

    pos = ax.get_position()
    in_w, in_h = 0.46, 0.40
    fig_w_in, fig_h_in = fig.get_size_inches()
    panel_ratio = (in_w * pos.width * fig_w_in) / (in_h * pos.height * fig_h_in)

    # Make the region isotropic *before* the panel exists, by widening the short
    # axis about its centre — the same rule the main axes and app.js apply.
    # Setting manual limits and then asking matplotlib for a fixed data aspect
    # made it print "Ignoring fixed x limits to fulfill fixed data aspect",
    # once per render, and quietly resize the panel's view anyway.
    if config.get("pdf_equal_aspect", False) and panel_ratio > 0:
        mid_x = (reg[0] + reg[1]) / 2.0
        mid_y = (reg[2] + reg[3]) / 2.0
        have = (reg[1] - reg[0]) / max(reg[3] - reg[2], 1e-12)
        if have < panel_ratio:
            half = (reg[3] - reg[2]) * panel_ratio / 2.0
            reg = (mid_x - half, mid_x + half, reg[2], reg[3])
        else:
            half = (reg[1] - reg[0]) / panel_ratio / 2.0
            reg = (reg[0], reg[1], mid_y - half, mid_y + half)

    # Where the cluster sits inside the axes, in axes fraction.
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    span_x = xlim[1] - xlim[0]
    span_y = ylim[1] - ylim[0]
    cx = ((x0 + x1) / 2.0 - xlim[0]) / span_x if span_x else 0.5
    cy = ((y0 + y1) / 2.0 - ylim[0]) / span_y if span_y else 0.5
    m = 0.02  # gap between the panel and the plot frame, axes fraction

    # The panel hides whatever is under it, so it goes where the fewest samples
    # are rather than simply opposite the cluster: in the demo the target cluster
    # sits mid-frame, which put a "far" corner straight over the Siberian cline.
    best = None
    for fx in (0, 1):
        for fy in (0, 1):
            xf0, xf1 = sorted((m if fx == 0 else 1.0 - m - in_w,
                               m + in_w if fx == 0 else 1.0 - m))
            yf0, yf1 = sorted((m if fy == 0 else 1.0 - m - in_h,
                               m + in_h if fy == 0 else 1.0 - m))
            dx0 = xlim[0] + xf0 * span_x
            dx1 = xlim[0] + xf1 * span_x
            dy0 = ylim[0] + yf0 * span_y
            dy1 = ylim[0] + yf1 * span_y
            covered = sum(
                1 for r in rows
                if dx0 <= float(r["PC1"]) <= dx1 and dy0 <= float(r["PC2"]) <= dy1
            )
            centre_dist = ((xf0 + xf1) / 2.0 - cx) ** 2 + ((yf0 + yf1) / 2.0 - cy) ** 2
            key = (covered, -centre_dist)
            if best is None or key < best[0]:
                best = (key, fx, fy, covered)
    _key, fx, fy, covered = best
    if fx == 0:
        left = pos.x0 + m * pos.width
    else:
        left = pos.x0 + (1.0 - m - in_w) * pos.width
    if fy == 0:
        bottom = pos.y0 + m * pos.height
    else:
        bottom = pos.y0 + (1.0 - m - in_h) * pos.height
    _notify(
        f"[layout] target_inset placed in the "
        f"{'lower' if fy == 0 else 'upper'}-{'left' if fx == 0 else 'right'} corner; "
        + (f"it still covers {covered} sample(s), the fewest of the four."
           if covered else "it covers no sample at all."),
        notified,
    )
    ax_in = fig.add_axes([left, bottom, in_w * pos.width, in_h * pos.height])
    # Limits first: everything drawn after this is inside the panel, and
    # adjust_text() needs the final view to keep the labels inside it.
    ax_in.set_xlim(reg[0], reg[1])
    ax_in.set_ylim(reg[2], reg[3])

    inside = [
        row for row in rows
        if not row.get("is_target")
        and reg[0] <= float(row["PC1"]) <= reg[1]
        and reg[2] <= float(row["PC2"]) <= reg[3]
    ]
    point_size = float(config.get("point_size", 5.0))
    point_size_base = point_size * 4.0 * (0.75 if is_nature else 1.0)
    bg_size_ratio = float(config.get("modern_background_size_multiplier", 1.0))
    bg_s = point_size_base * (bg_size_ratio ** 2)
    fg_s = point_size_base
    bg_alpha = float(config.get("modern_background_alpha", 0.55))
    color_by_pop = str(config.get("color_by", "group")).lower() == "population"
    pop_symbols = getattr(styles, "population_symbols", {}) or {}
    batches: dict[tuple[str, str, float, float, int, str], tuple[Any, list[float], list[float], float]] = {}
    for row in inside:
        is_bg = bool(row.get("is_modern_background"))
        if is_bg:
            color = normalize_hex_color(
                row.get("group_color") or config.get("modern_background_color"), "#B0B8C4"
            )
            if is_nature:
                color = _nature_modern_color(color)
                alpha = bg_alpha * 0.6
            else:
                alpha = bg_alpha
            marker_name = "circle"
            marker = "o"
            size = bg_s
            zorder = 1
            edgecolor = "none"
            lw = 0.0
        else:
            raw_color = (
                (row.get("population_color") or row.get("group_color"))
                if color_by_pop
                else row.get("group_color")
            )
            color = normalize_hex_color(raw_color, "#B0B8C4")
            pop_sym = str(pop_symbols.get(row.get("population", ""), row.get("symbol", "circle")))
            if is_nature and not color_by_pop:
                marker_name = "circle"
                marker = "o"
            else:
                marker_name = pop_sym
                marker = _marker_for(pop_sym)
            alpha = 0.5 if is_nature else 0.45
            size = fg_s
            zorder = 2
            edgecolor = "white"
            lw = 0.22 if is_nature else 0.35
        key = (color, marker_name, size, alpha, zorder, edgecolor)
        if key not in batches:
            batches[key] = (marker, [], [], lw)
        batches[key][1].append(float(row["PC1"]))
        batches[key][2].append(float(row["PC2"]))

    for (color, _marker_name, size, alpha, zorder, edgecolor), (marker, bxs, bys, lw) in batches.items():
        ax_in.scatter(
            bxs, bys,
            s=size,
            c=color,
            alpha=alpha,
            marker=marker,
            linewidths=lw,
            edgecolors=edgecolor,
            zorder=zorder,
        )

    target_color = normalize_hex_color(config.get("target_color"), "#D81B60")
    target_outline = normalize_hex_color(config.get("target_outline_color"), "#000000")
    inset_target_s = (
        point_size * 20.0 * float(config.get("target_size_multiplier", 1.8))
    )
    if is_nature:
        inset_target_s *= 1.2
    ax_in.scatter(
        xs, ys,
        s=inset_target_s,
        c=target_color,
        alpha=1.0,
        marker=_marker_for(config.get("target_shape", "star")),
        linewidths=0.5,
        edgecolors=target_outline,
        zorder=4,
    )

    label_font = max(5.0, fontsize_floor) if is_nature else 6.0
    drawn_labels = 0
    if config.get("inset_target_labels", True):
        inset_labels = [
            ax_in.text(
                float(r["PC1"]), float(r["PC2"]),
                r.get("target_label") or r["sample_id"],
                fontsize=label_font, weight="bold",
                color="#1a1a1a" if is_nature else "black",
                ha="center", va="center", zorder=6, clip_on=True,
                bbox=dict(
                    boxstyle="round,pad=0.15,rounding_size=0.25",
                    facecolor="white", edgecolor="none", alpha=0.6,
                ),
            )
            for r in targets
        ]
        drawn_labels = len(inset_labels)
        if HAS_ADJUSTTEXT:
            # ensure_inside_axes is what keeps the panel from bleeding over the
            # main figure: without it adjust_text flung the labels out of the
            # small box, and text is not clipped by default, so the main view
            # picked up a second copy of every target label.
            _adjust_labels(
                inset_labels,
                notified=notified,
                ax=ax_in,
                ensure_inside_axes=True,
                arrowprops=dict(arrowstyle="-", color="#555555", lw=0.3),
                force_text=0.8,
            )

    # Tick marks stay, the numbers do not: the panel's own scale printed beside
    # it landed in the main axes' tick gutter and read as a second, contradictory
    # axis. The magnification factor and the leader lines carry the context.
    ax_in.tick_params(
        direction="in", length=2.0, width=0.4,
        labelbottom=False, labelleft=False,
    )
    for spine in ax_in.spines.values():
        spine.set_visible(True)
        spine.set_linewidth(0.5)
        spine.set_color("#333333")
    ax_in.grid(False)
    ax_in.patch.set_facecolor("white")
    ax_in.patch.set_alpha(1.0)
    ax_in.set_zorder(20)

    if drawn_labels:
        # Say it out loud when the panel is asked to hold more type than it has
        # room for: the labels stay, but the number is what the author needs to
        # decide P2 (and it is not recoverable from the rendered figure alone).
        box_pt = (in_w * pos.width * fig_w_in * 72.0) * (in_h * pos.height * fig_h_in * 72.0)
        avg_chars = sum(len(str(r.get("target_label") or r["sample_id"])) for r in targets)
        avg_chars /= max(len(targets), 1)
        text_pt = drawn_labels * (avg_chars * 0.55 * label_font) * (label_font * 1.35)
        if box_pt > 0 and text_pt / box_pt > 0.35:
            _notify(
                f"[layout] target_inset: {drawn_labels} labels need about "
                f"{text_pt / box_pt:.0%} of the panel's area "
                f"({avg_chars:.0f} characters at {label_font:.2f} pt). They are kept "
                "and clamped inside the panel; set inset_target_labels: false to "
                "magnify the points only.",
                notified,
            )

    from matplotlib.patches import ConnectionPatch, Rectangle

    ax.add_patch(Rectangle(
        (reg[0], reg[2]), reg[1] - reg[0], reg[3] - reg[2],
        fill=False, edgecolor="#333333", linewidth=0.5,
        linestyle=(0, (2.0, 1.5)), zorder=3.6,
    ))
    for src, dst in (
        ((reg[0], reg[2]), (ax_in.get_xlim()[0], ax_in.get_ylim()[0])),
        ((reg[1], reg[3]), (ax_in.get_xlim()[1], ax_in.get_ylim()[1])),
    ):
        ax_in.add_artist(ConnectionPatch(
            xyA=src, xyB=dst, coordsA="data", coordsB="data",
            axesA=ax, axesB=ax_in, color="#999999", linewidth=0.4,
            linestyle=(0, (1.5, 1.5)), zorder=3.7,
        ))

    # How much bigger the panel is than the region it shows, in linear scale.
    # Reported rather than drawn: the only places left for the text were inside
    # the label pile, where "×3.4" read as one more garbled label.
    dpi = float(fig.dpi)
    (px0, _py0) = ax.transData.transform((reg[0], 0.0))
    (px1, _py1) = ax.transData.transform((reg[1], 0.0))
    region_pt = max((px1 - px0) * 72.0 / dpi, 1e-9)
    panel_pt = in_w * pos.width * fig_w_in * 72.0
    _notify(
        f"[layout] target_inset: a {panel_pt:.0f} x "
        f"{in_h * pos.height * fig_h_in * 72.0:.0f} pt panel magnifying a "
        f"{region_pt:.0f} pt region of the main view (×{panel_pt / region_pt:.1f}).",
        notified,
    )
    return True


# ─── Publication legend and page layout ──────────────────────────

def build_publication_legend(
    rows: list[dict[str, Any]],
    group_order: list[str],
    styles: Any,
    config: dict[str, Any],
    pop_order: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build legend entries for the publication figure.

    Produces group-level entries by default, or population-level entries when
    ``color_by == "population"`` or ``publication_legend == "populations"``,
    plus a single Target entry if targets exist.
    """
    entries: list[dict[str, Any]] = []
    use_populations = (
        str(config.get("color_by", "group")).lower() == "population"
        or str(config.get("publication_legend", "groups")).lower() == "populations"
    )

    if use_populations:
        pop_colors_attr = getattr(styles, "population_colors", {}) or {}
        pop_symbols_attr = getattr(styles, "population_symbols", {}) or {}
        observed_pop_colors: dict[str, str] = {}
        for row in rows:
            if not row.get("is_target"):
                pop = row.get("population", "Unknown")
                if pop and pop != "Unknown" and pop not in observed_pop_colors:
                    observed_pop_colors[pop] = (
                        row.get("population_color") or row.get("group_color") or "#999999"
                    )
        ordered_pops = (
            [p for p in pop_order if p in observed_pop_colors]
            if pop_order is not None
            else list(observed_pop_colors.keys())
        )
        for pname in ordered_pops:
            raw = pop_colors_attr.get(pname) or observed_pop_colors[pname]
            entries.append({
                "kind": "population",
                "name": pname,
                "color": normalize_hex_color(raw, "#999999"),
                "symbol": pop_symbols_attr.get(pname, "circle"),
            })
    else:
        observed_groups: set[str] = set()
        for row in rows:
            if not row.get("is_target"):
                g = row.get("group", "Unknown")
                if g and g != "Unknown":
                    observed_groups.add(g)

        # Follow metadata order for groups
        for gname in group_order:
            if gname in observed_groups:
                entries.append({
                    "kind": "group",
                    "name": gname,
                    "color": normalize_hex_color(
                        styles.group_colors.get(gname), "#999999"
                    ),
                })

    # Target entry
    target_rows = [row for row in rows if row.get("is_target")]
    if target_rows:
        entries.append({
            "kind": "target",
            "name": "Target",
            "color": normalize_hex_color(config.get("target_color"), "#D81B60"),
        })

    return entries


def _measure_legend_labels(entries: list[dict[str, Any]], fontsize: float) -> list[float]:
    """Width of each legend label in typographic points, rendered at ``fontsize``.

    A throwaway figure is needed because text metrics only exist once a renderer
    with the active font is available.
    """
    if not entries:
        return []
    fig = plt.figure(figsize=(4.0, 1.0), dpi=300)
    try:
        probe = fig.add_axes([0.0, 0.0, 1.0, 1.0])
        probe.set_axis_off()
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        widths = []
        for entry in entries:
            text = probe.text(0, 0, entry["name"], fontsize=fontsize,
                              transform=probe.transAxes)
            widths.append(text.get_window_extent(renderer=renderer).width * 72.0 / 300.0)
            text.remove()
        return widths
    finally:
        plt.close(fig)


def generate_publication_pdf_matplotlib(
    path: Path,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    eigvals: list[float],
    config: dict[str, Any],
    project: str,
    png_path: Path | None = None,
    emit_svg: bool = True,
    raster_paths: list[Path] | None = None,
    metrics: dict[str, Any] | None = None,
) -> bool:
    """Generate publication-quality PDF using matplotlib. Returns True if successful.

    Supports two styles via config['pdf_style']:
    - 'sci' : standard scientific (default)
    - 'nature' : Nature-grade output

    ``emit_svg=False`` suppresses the ``.svg`` sidecar that is otherwise written
    next to ``path``; the report renders this figure into a throwaway path and
    must not leave a hidden stray behind in the output directory.

    ``raster_paths`` are extra bitmap renders of the same figure at
    ``pdf_dpi``, and ``metrics`` is filled in with the resulting page geometry
    so the caller can record it in the run log.
    """
    if not HAS_MATPLOTLIB:
        return False

    style = str(config.get("pdf_style", "sci"))
    is_nature = style == "nature"
    color_by_pop = str(config.get("color_by", "group")).lower() == "population"
    run_notified: set[str] = set()
    # Nature sets a real floor below; the sci layout keeps absolute sizes.
    label_font_floor = 0.0

    # Apply style-specific rcParams only for the duration of this render
    with plt.rc_context(_NATURE_RCPARAMS if is_nature else _SCI_RCPARAMS):
        if is_nature:
            # ── Nature layout: build legend first, measure text, auto-column ──
            legend_entries = build_publication_legend(
                rows, group_order, styles, config, pop_order=pop_order
            )
            n_entries = len(legend_entries)

            # Target font size for legend
            legend_fontsize = 7.0

            # Absolute layout dimensions (inches)
            top_margin       = 0.25
            x_axis_clearance = 0.45
            legend_gap       = 0.15
            entry_height     = 0.17
            legend_pad       = 0.10
            bottom_margin    = 0.20
            side_margin      = 0.10
            # Room left of the axes for the rotated y label plus its tick labels.
            y_gutter         = 0.50
            marker_and_gap_pt = 18.0   # marker circle + gap between marker and text
            col_safety_pt     = 14.0   # safety gap between columns

            # Nature accepts two column widths: 89 mm single, 180 mm double.
            target_width = float(config.get("pdf_nature_col_width", 3.5))
            max_width = float(config.get("pdf_nature_max_width", 7.09))
            legend_max_rows = max(1, int(config.get("pdf_nature_legend_max_rows", 8)))

            label_widths_pt = _measure_legend_labels(legend_entries, legend_fontsize)

            def packing(cols: int) -> tuple[float, int, list[float]]:
                """Legend width, entries per column, and per-column label widths."""
                per_col = -(-n_entries // cols) if n_entries else 1
                needs = [
                    max(label_widths_pt[i * per_col:(i + 1) * per_col], default=0.0)
                    for i in range(cols)
                ]
                return sum(needs) + cols * (marker_and_gap_pt + col_safety_pt), per_col, needs

            # Prefer the most columns (widest, shortest legend) that still fits the
            # page, so a long group list cannot make the figure unreasonably tall.
            n_legend_cols = 1
            if n_entries:
                n_legend_cols = max(1, min(5, -(-n_entries // legend_max_rows)))
            legend_width_pt, entries_per_col, col_needs_pt = packing(n_legend_cols)
            while n_legend_cols > 1 and legend_width_pt > (max_width - 2 * side_margin) * 72.0:
                n_legend_cols -= 1
                legend_width_pt, entries_per_col, col_needs_pt = packing(n_legend_cols)

            # v2.0.0 sized the page as max(7.0, col_width + 0.8) and then centred a
            # col_width square inside it, so most of every Nature figure was empty
            # whitespace. The page now takes the wider of the requested column and
            # what the measured legend needs, and the square plot fills the rest.
            fig_width = max(
                target_width,
                legend_width_pt / 72.0 + 2 * side_margin,
                2 * side_margin + y_gutter + 1.0,
            )

            # Snap up to the smallest accepted width that still holds the measured
            # legend. A 116.3 mm page is not a size an editor can place (Nature
            # accepts 89/120/160/180 mm), and the only way to land on one is to
            # round *up* — rounding to the nearest could drop below the width the
            # legend text needs and overlap the columns.
            tiers_mm = [
                float(t)
                for t in (config.get("pdf_nature_width_tiers") or ())
                if isinstance(t, (int, float)) and not isinstance(t, bool) and t > 0
            ]
            if tiers_mm:
                need_mm = fig_width * 25.4
                limit_mm = max_width * 25.4
                fits = sorted(t for t in tiers_mm if t >= need_mm and t <= limit_mm)
                if fits and abs(fits[0] - need_mm) > 0.05:
                    fig_width = fits[0] / 25.4
                    _notify(
                        f"[layout] Page width snapped to {fits[0]:g} mm "
                        f"(pdf_nature_width_tiers); the measured legend needed "
                        f"{need_mm:.1f} mm.",
                        run_notified,
                    )

            # Typography floor: whatever the editor does with the page, no label
            # may fall under 5 pt in print. A figure laid out at width W and
            # reproduced at the requested column shrinks by W_column / W_page, so
            # text drawn here must clear 5 pt divided by that factor. Capped at
            # Nature's 8 pt figure-text ceiling — past that the key is telling you
            # the width is wrong, and the notice below says so instead of setting
            # 12 pt labels.
            shrink = min(1.0, target_width / fig_width) if fig_width > 0 else 1.0
            label_font_floor = min(8.0, 5.0 / shrink) if shrink > 0 else 8.0
            for name, size in (("legend", legend_fontsize), ("tick", 7.5)):
                if size * shrink < 5.0 - 1e-9:
                    _notify(
                        f"[layout] {name} text is {size:g} pt on a "
                        f"{fig_width * 25.4:.0f} mm page, i.e. "
                        f"{size * shrink:.1f} pt once the figure is reduced to the "
                        f"{target_width * 25.4:.0f} mm column — under the 5 pt "
                        "floor. Keep this figure at its own width or raise "
                        "pdf_nature_col_width.",
                        run_notified,
                    )

            plot_side = fig_width - 2 * side_margin - y_gutter

            legend_height_abs = max(0.6, entries_per_col * entry_height + legend_pad)
            fig_height = top_margin + plot_side + x_axis_clearance + legend_gap + legend_height_abs + bottom_margin

            # Create real figure
            fig = plt.figure(figsize=(fig_width, fig_height), dpi=300)
        else:
            combine_legend = bool(config.get("pdf_combine_plot_and_legend", True))
            if combine_legend:
                fig = plt.figure(
                    figsize=(
                        float(config.get("pdf_combined_width_in", 12.0)),
                        float(config.get("pdf_combined_height_in", 14.2)),
                    ),
                    dpi=300,
                )
            else:
                fig = plt.figure(
                    figsize=(
                        float(config.get("pdf_width_in", 8.0)),
                        float(config.get("pdf_height_in", 6.5)),
                    ),
                    dpi=300,
                )

        try:
            if is_nature:
                # Plot axes (absolute → fractional)
                plot_left   = (side_margin + y_gutter) / fig_width
                plot_bottom = (bottom_margin + legend_height_abs + legend_gap + x_axis_clearance) / fig_height
                plot_w      = plot_side / fig_width
                plot_h      = plot_side / fig_height
                ax = fig.add_axes([plot_left, plot_bottom, plot_w, plot_h])

                # Legend axes
                legend_left   = side_margin / fig_width
                legend_bottom = bottom_margin / fig_height
                legend_w      = (fig_width - 2 * side_margin) / fig_width
                legend_h      = legend_height_abs / fig_height
                legend_ax = fig.add_axes([legend_left, legend_bottom, legend_w, legend_h])
                legend_ax.set_axis_off()

                available_pt = (fig_width - 2 * side_margin) * 72.0
                legend_start_x = 4.0 / available_pt if available_pt > 0 else 0.02
                max_cols_frac = max(0.01, 1.0 - 2.0 * legend_start_x)
                col_fracs = [
                    (need + marker_and_gap_pt + col_safety_pt) / available_pt
                    for need in col_needs_pt
                ]
                total_frac = sum(col_fracs)
                if total_frac > max_cols_frac:
                    _notify(
                        f"WARNING: Nature legend columns needed {total_frac * available_pt:.0f} pt "
                        f"but only {max_cols_frac * available_pt:.0f} pt are available; "
                        "compressing column widths may clip or overlap long labels.",
                        run_notified,
                    )
                    col_fracs = [f * max_cols_frac / total_frac for f in col_fracs]

                if metrics is not None:
                    metrics.update({
                        "legend_columns": n_legend_cols,
                        "legend_entries": n_entries,
                        "figure_width_requested_mm": round(target_width * 25.4, 1),
                        "figure_width_snap_mm": round(fig_width * 25.4, 1),
                        "label_font_floor_pt": round(label_font_floor, 2),
                    })
                if fig_width > max_width + 0.01:
                    _notify(
                        f"WARNING: {n_entries} legend entries need {fig_width * 25.4:.0f} mm of "
                        f"width, more than the {max_width * 25.4:.0f} mm limit; shorten the group "
                        "names, raise pdf_nature_max_width, or set publication_legend: none and "
                        "put the key in the caption.",
                        run_notified,
                    )
                elif fig_width > target_width + 0.01:
                    _notify(
                        f"[layout] Legend needs {fig_width * 25.4:.0f} mm; the figure was widened "
                        f"from the requested {target_width * 25.4:.0f} mm column "
                        f"(Nature single column = 89 mm, double = 180 mm).",
                        run_notified,
                    )
            else:
                combine_legend = bool(config.get("pdf_combine_plot_and_legend", True))
                if combine_legend:
                    grid = fig.add_gridspec(2, 1, height_ratios=[1.0, 1.28], hspace=0.16)
                    ax = fig.add_subplot(grid[0, 0])
                    legend_ax = fig.add_subplot(grid[1, 0])
                else:
                    ax = fig.add_subplot(1, 1, 1)
                    legend_ax = None

            fig.patch.set_facecolor("white")
            ax.set_facecolor("white")
            ax.grid(False)

            # Axis styling — Nature: only bottom and left spines
            if is_nature:
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                ax.spines["bottom"].set_linewidth(0.5)
                ax.spines["left"].set_linewidth(0.5)
                ax.tick_params(pad=2.5)
            else:
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)

            # Density heatmap layer (under points)
            if config.get("modern_background", False):
                _add_kde_to_axes(ax, rows, config)

            # Group summary layer (envelope + centroid + SD bars), under the points
            if str(config.get("group_envelope", "none") or "none").lower() != "none":
                notice = _add_group_envelopes(ax, rows, config, notified=run_notified)
                if notice and metrics is not None:
                    metrics["group_envelope_notice"] = notice

            modern_rows = [row for row in rows if row["is_modern_background"] and not row["is_target"]]
            other_rows = [row for row in rows if not row["is_modern_background"] and not row["is_target"]]
            target_rows = [row for row in rows if row["is_target"]]

            # One foreground marker area, resolved before the background layer is drawn
            # so the background can be expressed as a ratio of it. matplotlib's `s` is
            # an *area* in points squared, so a diameter ratio needs the square of the
            # multiplier — the same thing the HTML (`_pointRadius`) and the SimplePDF
            # draft already applied to a radius.
            point_size_base = float(config.get("point_size", 5.0)) * 4.0
            if is_nature:
                point_size_base *= 0.75
            background_size_ratio = float(config.get("modern_background_size_multiplier", 1.0))

            # ── Modern background ──────────────────────────────────────
            # Background/centroid labels are collected here and de-overlapped together
            # with the target labels in one adjust_text() call at the end of the
            # function. Two separate calls could not see each other, which left 87
            # measured cross-overlaps between 5 pt group names and 8 pt target names in
            # demo_pca_plot.pdf.
            background_label_objs: list[Any] = []
            if modern_rows:
                modern_groups_in_data = sorted(set(row["group"] for row in modern_rows))
                modern_alpha = float(config.get("modern_background_alpha", 0.55))
                # For Nature style the background stays subordinate to the ancient
                # samples, but 0.45 pushed it below the point where a reader could see
                # the cloud at all — 0.6 with the softer tint still sits well under the
                # 0.82 alpha of the foreground.
                if is_nature:
                    modern_alpha *= 0.6
                for mg in modern_groups_in_data:
                    mg_rows = [row for row in modern_rows if row["group"] == mg]
                    mg_color = normalize_hex_color(
                        mg_rows[0].get("group_color") or config.get("modern_background_color"),
                        "#B0B8C4",
                    )
                    # In Nature style, compute extra-muted per-group colour
                    if is_nature:
                        mg_color = _nature_modern_color(mg_color)
                    ax.scatter(
                        [row["PC1"] for row in mg_rows],
                        [row["PC2"] for row in mg_rows],
                        s=point_size_base * background_size_ratio ** 2,
                        c=mg_color,
                        alpha=modern_alpha,
                        marker="o",
                        linewidths=0,
                        rasterized=len(mg_rows) > 500,
                        zorder=1,
                    )

                # Modern group text labels (if enabled)
                if is_nature and config.get("modern_background_labels", False) and modern_rows:
                    # Text uses the group's full palette colour, not the muted tint the
                    # points use.  Measured on the old formula at strength=0.6:
                    # #D55E00 -> #d9d0c9, #0072B2 -> #c9d3d9, i.e. L* 0.82-0.84 and
                    # 1.5:1 against the page — 5.5 pt text that disappears in print. The
                    # palette colours are all >= 2.8:1 by construction (these three
                    # examples are 3.1-5.2:1), and matching the swatch in the legend
                    # makes the label self-explanatory.
                    label_colors = {}
                    for mg in modern_groups_in_data:
                        mg_rows_g = [row for row in modern_rows if row["group"] == mg]
                        if mg_rows_g:
                            label_colors[mg] = normalize_hex_color(
                                mg_rows_g[0].get("group_color")
                                or config.get("modern_background_color"),
                                "#B0B8C4",
                            )
                    for mg in modern_groups_in_data:
                        mg_rows = [row for row in modern_rows if row["group"] == mg]
                        if not mg_rows:
                            continue
                        mean_pc1 = sum(float(r["PC1"]) for r in mg_rows) / len(mg_rows)
                        mean_pc2 = sum(float(r["PC2"]) for r in mg_rows) / len(mg_rows)
                        background_label_objs.append(
                            ax.text(
                                mean_pc1, mean_pc2, mg,
                                fontsize=max(5.5, label_font_floor),
                                color=label_colors.get(mg, "#555555"), alpha=0.92,
                                weight="normal", ha="center", va="center",
                                # Below the target labels: a 5.5 pt group name must not
                                # cover an 8 pt sample name.
                                zorder=5,
                            )
                        )

                # Modern population centroid labels (if enabled)
                label_mode = config.get("modern_label_mode", "none")
                if is_nature and label_mode == "population" and modern_rows:
                    # Compute centroids per modern population
                    pop_centroids: dict[str, dict[str, Any]] = {}
                    for row in modern_rows:
                        pop = row.get("population", "Unknown")
                        if pop not in pop_centroids:
                            pop_centroids[pop] = {
                                "sum_pc1": 0.0,
                                "sum_pc2": 0.0,
                                "n": 0,
                                "color": normalize_hex_color(
                                    row.get("group_color"), "#999999"
                                ),
                            }
                        pop_centroids[pop]["sum_pc1"] += float(row["PC1"])
                        pop_centroids[pop]["sum_pc2"] += float(row["PC2"])
                        pop_centroids[pop]["n"] += 1

                    for pop_name, data in sorted(pop_centroids.items()):
                        cx = data["sum_pc1"] / data["n"]
                        cy = data["sum_pc2"] / data["n"]
                        # Same reason as the group labels: the muted tint is too light
                        # to read as 5 pt text on paper.
                        background_label_objs.append(
                            ax.text(
                                cx, cy, pop_name,
                                fontsize=max(5.0, label_font_floor),
                                color=data["color"], alpha=0.9,
                                weight="normal", ha="center", va="center",
                                zorder=5,
                            )
                        )
            for pop in pop_order:
                subset = [row for row in other_rows if row["population"] == pop]
                if not subset:
                    continue
                marker = _marker_for(styles.population_symbols.get(pop, "circle"))
                colors = [
                    normalize_hex_color(
                        (row.get("population_color") or row.get("group_color"))
                        if color_by_pop
                        else row.get("group_color"),
                        "#999999",
                    )
                    for row in subset
                ]
                # Nature: circles only. The one exception is colour_by=population, where
                # colour already encodes the population and shape is the only channel
                # left to separate them — the interactive view gives those points
                # distinct symbols, and the static figure was silently dropping them.
                if is_nature and not color_by_pop:
                    marker = "o"
                ax.scatter(
                    [row["PC1"] for row in subset],
                    [row["PC2"] for row in subset],
                    s=point_size_base,
                    c=colors,
                    alpha=0.85 if not is_nature else 0.82,
                    marker=marker,
                    # A white hairline around every point: in a PCA cloud the samples
                    # overlap constantly, and without it touching points fuse into one
                    # blob whose size cannot be judged. 0.22 pt stays invisible as a
                    # ring at print size — it only separates neighbours.
                    linewidths=0.35 if not is_nature else 0.22,
                    edgecolors="white",
                    zorder=2,
                )

            # ── Target samples ──────────────────────────────────────────
            target_label_texts = []
            target_color = normalize_hex_color(config.get("target_color"), "#D81B60")
            target_outline = normalize_hex_color(config.get("target_outline_color"), "#000000")
            if target_rows:
                target_s = float(config.get("point_size", 5.0)) * 20.0 * float(config.get("target_size_multiplier", 1.8))
                if is_nature:
                    target_s *= 1.2  # More prominent in Nature style
                # Use configured target_shape, not hardcoded star
                target_marker = _marker_for(config.get("target_shape", "star"))
                ax.scatter(
                    [row["PC1"] for row in target_rows],
                    [row["PC2"] for row in target_rows],
                    s=target_s,
                    c=target_color,
                    alpha=1.0,
                    marker=target_marker,
                    linewidths=0.9,
                    edgecolors=target_outline,
                    zorder=4,
                )
                # Use publication_target_label in Nature mode, label_targets otherwise
                show_label = config.get("publication_target_label", True) if is_nature else config.get("label_targets", True)
                if show_label:
                    # The 12 pt default is a sci-style size; Nature typesets figure text
                    # at 5-9 pt, and at 12 pt every label in a 90 mm column collided.
                    label_fontsize = float(config.get("target_label_fontsize", 12))
                    if is_nature and label_fontsize > 8:
                        _notify(
                            f"[layout] target_label_fontsize {label_fontsize:g} pt exceeds "
                            "Nature's 8 pt figure text limit; drawing at 8 pt",
                            run_notified,
                        )
                        label_fontsize = 8.0
                    # The page may be wider than the column the figure is destined for,
                    # in which case the floor above lifts every label so it still reads
                    # at 5 pt after the editor scales the page down.
                    if is_nature and label_fontsize < label_font_floor:
                        label_fontsize = label_font_floor
                    if len(target_rows) > 12:
                        _notify(
                            f"WARNING: {len(target_rows)} targets cannot be labelled legibly "
                            "in one PCA panel; turn off publication_target_label "
                            "(sci style: label_targets) and list the samples in the caption.",
                            run_notified,
                        )
                    for row in target_rows:
                        label_text = row.get("target_label") or row["sample_id"]
                        target_label_texts.append(
                            ax.text(
                                row["PC1"],
                                row["PC2"],
                                label_text,
                                fontsize=label_fontsize,
                                weight="bold",
                                color="black" if not is_nature else "#1a1a1a",
                                # The targets sit inside the cloud by definition, so the
                                # label needs a plate to separate it from the points
                                # behind it. A white stroke halo would look lighter, but
                                # matplotlib converts text carrying path effects into
                                # outlines, which would silently undo the deliberate
                                # `svg.fonttype: none` choice and ship a figure whose
                                # sample names are no longer editable or searchable.
                                # A bbox keeps the text live in SVG and PDF alike.
                                bbox=dict(
                                    boxstyle="round,pad=0.15,rounding_size=0.25",
                                    facecolor="white",
                                    edgecolor="none",
                                    # Half the labels in a dense target set overlap the
                                    # cloud. A solid plate made the centre of the plot a
                                    # white void that hid the very samples the labels
                                    # point at, so the plate is deliberately translucent:
                                    # enough to lift the glyphs off the points, not
                                    # enough to erase them.
                                    alpha=0.5,
                                ),
                                zorder=6,
                            )
                        )

            # ── Equal aspect (before label de-overlap) ──────────────────
            # The interactive figure has been isotropic since E14; the static one was
            # not, so PC1:PC2 read 1.386x wider in the PDF than on screen and a cloud
            # that is round in the browser is an ellipse on paper. `adjustable` is
            # deliberately 'datalim': the axes box is already square and placed
            # absolutely in the layout, so only the data limits may move — matplotlib
            # widens the shorter axis about its centre and never crops, which is the
            # same rule `_squareView()` applies in app.js.
            # Applying this before `_adjust_labels` ensures adjust_text optimizes
            # in the final equal-aspect pixel coordinates.
            if config.get("pdf_equal_aspect", False):
                ax.set_aspect("equal", adjustable="datalim")
                ax.apply_aspect()

            # ── One de-overlap pass for every label on the figure ───────
            # Targets come first in the list: adjust_text walks it in order, so the
            # sample names claim their space before the 5 pt group names are pushed
            # around them, and the zorder swap above keeps the same precedence if a
            # pair still ends up touching.
            all_labels = target_label_texts + background_label_objs
            if all_labels:
                if not HAS_ADJUSTTEXT:
                    _notify(
                        "WARNING: label de-overlap requires adjustText; labels may "
                        "overlap. Install: pip install adjustText",
                        run_notified,
                    )
                else:
                    arrow_lw = 0.3 if is_nature else 0.4
                    # Logged so a reader can tell whether the placement in front of them
                    # was reproducible: a number means iteration-bounded, None means
                    # this adjustText build only understands a clock.
                    budget = _LABEL_ITER_LIMIT if ADJUST_SUPPORTS_ITER_LIM else None
                    if metrics is not None:
                        metrics["label_adjust_iter_budget"] = budget
                    if budget is None:
                        _notify(
                            "WARNING: this adjustText build has no iter_lim argument, so "
                            "label placement falls back to its one-second time budget and "
                            "may differ between runs and machines (pip install -U adjustText)",
                            run_notified,
                        )
                    # No force_points here: adjustText 1.3.0 has no such keyword (its
                    # equivalent is force_static), so it used to be forwarded to the
                    # arrow patch, raise AttributeError inside the constructor, and push
                    # every leader into the ax.annotate fallback that paints at zorder 3
                    # — over the background points.  Point-repulsion strength is left at
                    # this adjustText build's default, which is what the placed labels
                    # were computed with all along.
                    _adjust_labels(
                        all_labels,
                        notified=run_notified,
                        ax=ax,
                        arrowprops=dict(
                            arrowstyle="-",
                            color="#555555" if is_nature else "black",
                            lw=arrow_lw,
                        ),
                        force_text=0.8,
                    )

            # ── Target magnifier ────────────────────────────────────────
            if config.get("target_inset", False):
                if not is_nature:
                    _notify(
                        "[layout] target_inset is only supported by the Nature layout; "
                        "the sci style places its axes with tight_layout, so no inset "
                        "was drawn.",
                        run_notified,
                    )
                elif _draw_target_inset(
                    fig, ax, rows, config, is_nature, label_font_floor,
                    styles=styles, notified=run_notified,
                ):
                    if metrics is not None:
                        metrics["target_inset"] = True

            # ── Axis labels ─────────────────────────────────────────────
            from smartpca_viz.parser import explained_variance_labels

            x_label, y_label = explained_variance_labels(eigvals)
            if is_nature:
                ax.set_xlabel(x_label, fontsize=9, labelpad=3)
                ax.set_ylabel(y_label, fontsize=9, labelpad=3)
                # Nature papers do not put titles on figures (they are in captions)
            else:
                ax.set_xlabel(x_label, fontsize=10)
                ax.set_ylabel(y_label, fontsize=10)
                ax.tick_params(labelsize=8)
                ax.set_title(f"{project}: PC1 vs PC2", fontsize=11, weight="bold")

            # ── Legend ──────────────────────────────────────────────────
            if is_nature:
                # Legend below plot, multi-column with measured widths
                legend_ax.set_axis_off()

                if n_entries > 0:
                    # Convert marker/text offsets from typographic points to axes fraction
                    legend_w_pt = max(available_pt, 1e-6)
                    marker_dx = 5.0 / legend_w_pt
                    text_dx = marker_and_gap_pt / legend_w_pt
                    # Compute cumulative column positions from col_fracs
                    col_x_positions = [legend_start_x]
                    for cf in col_fracs[:-1]:
                        col_x_positions.append(col_x_positions[-1] + cf)

                    ry_step = 0.88 / (entries_per_col + 0.5)

                    target_marker = config.get("target_shape", "star")
                    # Same resolver as the plot: the incomplete dict used to redraw a
                    # cross/x/pentagon/hexagon target as a star in the legend only.
                    target_matplotlib_marker = _marker_for(target_marker)

                    for idx, entry in enumerate(legend_entries):
                        col_idx = idx // entries_per_col
                        row_idx = idx % entries_per_col
                        cx = col_x_positions[col_idx]
                        ry = 0.94 - row_idx * ry_step

                        if entry["kind"] == "target":
                            legend_ax.scatter(
                                [cx + marker_dx], [ry],
                                s=26, c=entry["color"], marker=target_matplotlib_marker,
                                transform=legend_ax.transAxes,
                                edgecolors=target_outline,
                                linewidths=0.4, zorder=3,
                            )
                        else:
                            entry_marker = (
                                _marker_for(entry.get("symbol", "circle"))
                                if (entry["kind"] == "population" and color_by_pop)
                                else "o"
                            )
                            # Same white hairline as the points on the plot, so the
                            # swatch is a true miniature of what it stands for.
                            legend_ax.scatter(
                                [cx + marker_dx], [ry],
                                s=17, c=entry["color"], marker=entry_marker,
                                transform=legend_ax.transAxes,
                                edgecolors="white", linewidths=0.25, zorder=3,
                            )
                        legend_ax.text(
                            cx + text_dx, ry, entry["name"],
                            transform=legend_ax.transAxes,
                            fontsize=legend_fontsize, va="center", ha="left",
                        )
            elif legend_ax is not None:
                draw_population_legend_axes(legend_ax, rows, group_order, pop_order, styles, config)
                fig.subplots_adjust(left=0.08, right=0.98, top=0.96, bottom=0.035, hspace=0.16)
            else:
                # sci style without combined legend — place legend inside plot
                handles, labels_list = [], []
                if color_by_pop:
                    pop_colors_attr = getattr(styles, "population_colors", {}) or {}
                    pop_symbols_attr = getattr(styles, "population_symbols", {}) or {}
                    used_pops = set(r["population"] for r in other_rows)
                    for p in pop_order:
                        if p in used_pops:
                            p_rows = [r for r in other_rows if r["population"] == p]
                            if p_rows:
                                pc = normalize_hex_color(
                                    pop_colors_attr.get(p)
                                    or p_rows[0].get("population_color")
                                    or p_rows[0].get("group_color"),
                                    "#999999",
                                )
                                handles.append(plt.Line2D(
                                    [0], [0],
                                    marker=_marker_for(pop_symbols_attr.get(p, "circle")),
                                    color="w",
                                    markerfacecolor=pc,
                                    markersize=5,
                                    linewidth=0,
                                ))
                                labels_list.append(p)
                else:
                    used_groups = set(r["group"] for r in other_rows)
                    for g in group_order:
                        if g in used_groups:
                            g_rows = [r for r in other_rows if r["group"] == g]
                            if g_rows:
                                gc = normalize_hex_color(g_rows[0].get("group_color"), "#999999")
                                handles.append(plt.Line2D([0], [0], marker="o", color="w",
                                                          markerfacecolor=gc, markersize=5, linewidth=0))
                                labels_list.append(g)
                if target_rows:
                    handles.append(plt.Line2D([0], [0],
                                              marker=_marker_for(config.get("target_shape", "star")),
                                              color="w",
                                              markerfacecolor=target_color,
                                              markeredgecolor=target_outline,
                                              markersize=7, linewidth=0))
                    labels_list.append("Target")
                if handles:
                    ax.legend(handles, labels_list, loc="best", frameon=False, fontsize=6.5)
                fig.tight_layout()

            # ── Save ────────────────────────────────────────────────────
            # Nature delivers figures at a stated millimetre size, so the raster and
            # vector copies must keep the page we laid out: cropping with
            # bbox_inches="tight" made the SVG/PNG measure differently from the PDF.
            save_dpi = float(config.get("pdf_dpi", 600)) if is_nature else 300.0
            tight = None if is_nature else "tight"
            if metrics is not None:
                w_in, h_in = fig.get_size_inches()
                metrics["figure_width_mm"] = float(round(w_in * 25.4, 1))
                metrics["figure_height_mm"] = float(round(h_in * 25.4, 1))
                metrics["raster_dpi"] = save_dpi
                # Isotropy has to be checkable from the outside. transData returns pixel
                # offsets at the figure's own dpi, so converting to points gives the cost
                # of one PC unit per axis; the two are equal only when pdf_equal_aspect
                # actually took effect.
                try:
                    fig.canvas.draw()
                    dpi = float(fig.dpi)
                    (x0, y0) = ax.transData.transform((0.0, 0.0))
                    (x1, _y1) = ax.transData.transform((1.0, 0.0))
                    (_x2, y2) = ax.transData.transform((0.0, 1.0))
                    metrics["points_per_pc_unit"] = [
                        # float(): transData hands back numpy scalars, and those print as
                        # "np.float64(1160.66)" in the run log instead of as a number.
                        float(round((x1 - x0) * 72.0 / dpi, 4)),
                        float(round((y2 - y0) * 72.0 / dpi, 4)),
                    ]
                except Exception:
                    pass
            if png_path is not None:
                fig.savefig(png_path, dpi=save_dpi, bbox_inches=tight,
                            facecolor="white", edgecolor="none")
            with PdfPages(path) as pdf_pages:
                pdf_pages.savefig(fig, dpi=save_dpi, bbox_inches=tight)
            # SVG export for editable vector graphics
            if emit_svg and is_nature and config.get("publication_output_svg", True):
                svg_path = path.with_suffix(".svg")
                fig.savefig(svg_path, dpi=save_dpi, bbox_inches=tight,
                            facecolor="white", edgecolor="none",
                            format="svg")
            for raster in raster_paths or ():
                fmt = raster.suffix.lstrip(".").lower()
                try:
                    if fmt == "tiff":
                        _save_flat_tiff(fig, raster, save_dpi, tight)
                    else:
                        fig.savefig(raster, dpi=save_dpi, bbox_inches=tight,
                                    facecolor="white", edgecolor="none", format=fmt)
                    if metrics is not None:
                        metrics.setdefault("raster_outputs", []).append(
                            f"{raster.name} @ {save_dpi:.0f} dpi"
                        )
                except Exception as exc:  # e.g. Pillow missing for TIFF
                    print(
                        f"WARNING: could not write {raster.name}: {exc}; "
                        "install Pillow for TIFF output",
                        file=sys.stderr,
                    )
        finally:
            plt.close(fig)
    return True


def draw_population_legend_axes(
    ax: Any,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    config: dict[str, Any],
) -> None:
    """Draw grouped population legend on a matplotlib axes."""
    from smartpca_viz.parser import build_grouped_population_legend
    import matplotlib.pyplot as plt

    grouped = build_grouped_population_legend(rows, group_order, pop_order, styles.population_symbols)
    color_by_pop = str(config.get("color_by", "group")).lower() == "population"
    pop_colors_attr = getattr(styles, "population_colors", {}) or {}
    observed_pop_colors: dict[str, str] = {}
    if color_by_pop:
        for row in rows:
            p = row.get("population", "")
            if p and p not in observed_pop_colors:
                observed_pop_colors[p] = row.get("population_color") or row.get("group_color") or "#999999"

    entries: list[tuple[str, str, str, str]] = []
    for block in grouped:
        grp_color = normalize_hex_color(styles.group_colors.get(block["group"]), "#999999")
        entries.append(("__GROUP__", block["group"], grp_color, ""))
        for pop in block["populations"]:
            pname = pop["population"]
            if color_by_pop:
                raw_pcolor = pop_colors_attr.get(pname) or observed_pop_colors.get(pname) or grp_color
                pcolor = normalize_hex_color(raw_pcolor, "#999999")
            else:
                pcolor = grp_color
            entries.append(("POP", pname, pcolor, pop["symbol"]))

    target_rows = [row for row in rows if row.get("is_target")]
    target_outline = normalize_hex_color(config.get("target_outline_color"), "#000000")
    if target_rows:
        target_color = normalize_hex_color(config.get("target_color"), "#D81B60")
        target_shape = config.get("target_shape", "star")
        entries.append(("__GROUP__", "Target", target_color, ""))
        # One row per target population: labelling by population meant 47
        # identical entries for a 47-sample cluster, which pushed the legend
        # past its own height without adding information.
        seen_pops: set[str] = set()
        for row in target_rows:
            pop = row["population"]
            if pop in seen_pops:
                continue
            seen_pops.add(pop)
            entries.append(("TARGET", pop, target_color, target_shape))

    columns = 4
    rows_per_col = math.ceil(len(entries) / columns)
    ax.set_axis_off()
    ax.add_patch(
        plt.Rectangle(
            (0.035, 0.035),
            0.93,
            0.90,
            transform=ax.transAxes,
            fill=False,
            edgecolor="black",
            linewidth=0.8,
        )
    )

    for idx, (kind, label, color, symbol) in enumerate(entries):
        col = idx // rows_per_col
        row = idx % rows_per_col
        x = 0.06 + col * 0.235
        y = 0.91 - row * (0.86 / max(rows_per_col - 1, 1))

        if kind == "__GROUP__":
            ax.text(x + 0.020, y, label, transform=ax.transAxes, fontsize=7.3, va="center", color="black")
        elif kind == "TARGET":
            ax.scatter(
                [x + 0.006],
                [y],
                s=30,
                c=[color],
                marker=_marker_for(symbol),
                transform=ax.transAxes,
                clip_on=False,
                edgecolors=target_outline,
                linewidths=0.8,
            )
            ax.text(x + 0.022, y, label[:32], transform=ax.transAxes, fontsize=6.1, va="center")
        else:
            ax.scatter(
                [x + 0.006],
                [y],
                s=24,
                c="none",
                marker=_marker_for(symbol),
                transform=ax.transAxes,
                clip_on=False,
                edgecolors=color,
                linewidths=0.85,
            )
            ax.text(x + 0.022, y, label[:32], transform=ax.transAxes, fontsize=6.1, va="center")


def add_population_legend_pages(
    pdf_pages: Any,
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    styles: Any,
    config: dict[str, Any],
    project: str,
) -> None:
    """Add population legend pages to a PDF file."""
    if not HAS_MATPLOTLIB:
        return
    fig, ax = plt.subplots(figsize=(12, 8), dpi=300)
    fig.patch.set_facecolor("white")
    draw_population_legend_axes(ax, rows, group_order, pop_order, styles, config)
    pdf_pages.savefig(fig)
    plt.close(fig)


# ─── Three-view PC pair page (report PDF) ───────────────────────

# Inches. The report embeds the triptych at this size, so it is a constant the
# two modules share rather than a number written down twice.
PC_PAIRSET_SIZE_IN = (7.2, 3.4)


def generate_pc_pairset_png(
    path: Path,
    rows: list[dict[str, Any]],
    pop_order: list[str],
    eigvals: list[float],
    config: dict[str, Any],
) -> bool:
    """Write a PC1/PC2 + PC1/PC3 + PC2/PC3 triptych as one PNG. Returns True if drawn.

    The three panels are the cheap half of a 3D view: they let a reader check
    whether a cluster that looks separated in PC1/PC2 is still separated once the
    third axis enters, without needing the interactive page. Point styling copies
    the main figure's rules (same colours, same alpha ladder, same Nature
    circle-only convention) so the panels are comparable to it.

    The 2D-only layers stay off here on purpose: a KDE, a convex hull, or a 95%
    ellipse is defined in one plane, and drawing the PC1/PC2 version of them
    under a PC2/PC3 panel would be a false statement.
    """
    if not HAS_MATPLOTLIB:
        return False

    from smartpca_viz.parser import explained_variance_label

    style = str(config.get("pdf_style", "sci"))
    is_nature = style == "nature"
    pairs = [("PC1", "PC2"), ("PC1", "PC3"), ("PC2", "PC3")]

    with plt.rc_context(_NATURE_RCPARAMS if is_nature else _SCI_RCPARAMS):
        fig, panels = plt.subplots(1, 3, figsize=PC_PAIRSET_SIZE_IN, dpi=300)
        try:
            fig.patch.set_facecolor("white")

            point_size_base = float(config.get("point_size", 5.0)) * 4.0
            if is_nature:
                point_size_base *= 0.75
            modern_alpha = float(config.get("modern_background_alpha", 0.55))
            if is_nature:
                modern_alpha *= 0.6
            background_size = point_size_base * float(
                config.get("modern_background_size_multiplier", 1.0)
            ) ** 2
            color_by_population = str(config.get("color_by", "group")).lower() == "population"
            target_color = normalize_hex_color(config.get("target_color"), "#D81B60")
            target_outline = normalize_hex_color(config.get("target_outline_color"), "#000000")

            modern_rows = [row for row in rows if row["is_modern_background"] and not row["is_target"]]
            other_rows = [row for row in rows if not row["is_modern_background"] and not row["is_target"]]
            target_rows = [row for row in rows if row["is_target"]]

            for ax, (x_key, y_key) in zip(panels, pairs):
                for group in sorted({row["group"] for row in modern_rows}):
                    subset = [row for row in modern_rows if row["group"] == group]
                    color = normalize_hex_color(
                        subset[0].get("group_color") or config.get("modern_background_color"),
                        "#B0B8C4",
                    )
                    if is_nature:
                        color = _nature_modern_color(color)
                    ax.scatter(
                        [row[x_key] for row in subset],
                        [row[y_key] for row in subset],
                        s=background_size,
                        c=color,
                        alpha=modern_alpha,
                        marker="o",
                        linewidths=0,
                        zorder=1,
                    )

                for pop in pop_order:
                    subset = [row for row in other_rows if row["population"] == pop]
                    if not subset:
                        continue
                    marker = _marker_for(str(subset[0].get("symbol", "circle")))
                    if is_nature and not color_by_population:
                        # Same rule as the main figure: at print size a crowded cloud of
                        # distinct shapes reads as texture, not as identity.
                        marker = "o"
                    ax.scatter(
                        [row[x_key] for row in subset],
                        [row[y_key] for row in subset],
                        s=point_size_base,
                        c=[
                            normalize_hex_color(
                                (row.get("population_color") or row.get("group_color"))
                                if color_by_population
                                else row.get("group_color"),
                                "#999999",
                            )
                            for row in subset
                        ],
                        alpha=0.85 if not is_nature else 0.82,
                        marker=marker,
                        linewidths=0.35 if not is_nature else 0.22,
                        edgecolors="white",
                        zorder=2,
                    )

                if target_rows:
                    target_s = (
                        float(config.get("point_size", 5.0))
                        * 20.0
                        * float(config.get("target_size_multiplier", 1.8))
                    )
                    if is_nature:
                        target_s *= 1.2
                    ax.scatter(
                        [row[x_key] for row in target_rows],
                        [row[y_key] for row in target_rows],
                        s=target_s,
                        c=target_color,
                        alpha=1.0,
                        marker=_marker_for(str(config.get("target_shape", "star"))),
                        linewidths=0.9,
                        edgecolors=target_outline,
                        zorder=4,
                    )

                ax.set_xlabel(
                    explained_variance_label(eigvals, int(x_key[2:]) - 1), fontsize=6.5
                )
                ax.set_ylabel(
                    explained_variance_label(eigvals, int(y_key[2:]) - 1), fontsize=6.5
                )
                ax.tick_params(labelsize=5.5)
                # Isotropic, the same rule the main figure follows when
                # pdf_equal_aspect is on: equal axes are what makes the three panels
                # comparable to each other rather than three independently stretched
                # projections.
                ax.set_aspect("equal", adjustable="datalim")
                for spine in ("top", "right"):
                    ax.spines[spine].set_visible(False)

            fig.tight_layout(pad=0.6)
            dpi = float(config.get("pdf_dpi", 600)) if is_nature else 300.0
            fig.savefig(path, dpi=dpi, bbox_inches="tight", facecolor="white", edgecolor="none")
        finally:
            plt.close(fig)
    return True
