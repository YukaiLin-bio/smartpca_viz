#!/usr/bin/env python3
"""Measure the static figure's label crowding, and whether it repeats.

    PY=/path/to/.pcaenv/bin/python
    $PY label_overlap_matrix.py /tmp/lab --repeat 3 --busy 0,0,6

Why this exists: two of this tool's claims are about geometry that only shows up
in a rendered PDF, and neither can be read off the source.

* crowding — how many pairs of labels still overlap after the de-overlap pass
  (adjustText) has run.  Reported per font size, plus the count of overlaps
  *between* the two label sizes, because the sizes sit on top of each other.
* reproducibility — whether the same code, on the same machine, produces the
  same placement twice.  A wall-clock iteration cap inside adjustText would make
  the answer "no", so each run also prints a digest of every text span's size
  and bounding box.  Two runs with the same digest are the same drawing; the
  digest is the thing `--repeat` and `--busy` exist to compare.

`--busy K` holds K spinning `yes` processes for the duration of each run, which
is how a loaded cluster node gets simulated.  Output goes under the directory
given as the first argument (gitignored scratch, not an artifact).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import itertools
import re
import subprocess  # noqa: S403 - `yes` is the whole point of --busy
import sys
import time
from pathlib import Path

_TICK_RE = re.compile(r"^[\u2212+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    import fitz  # PyMuPDF: reads back the rendered page, not matplotlib's memory
except ImportError:  # pragma: no cover - environment, not code
    sys.exit("PyMuPDF is required to read the rendered page: pip install pymupdf")

# `smartpca_viz.cli` is imported inside main(), after --repo has been put first
# on sys.path — pointing the harness at a different checkout (a `git worktree`
# baseline) is the only way to A/B the label pass between two versions of the
# code, and the import has to follow that choice.

# Provenance keys the report echoes, so a reader can tie a drawing to the
# settings that produced it without opening the log.
LOG_KEYS = (
    "figure_width_mm",
    "points_per_pc_unit",
    "label_adjust_iter_budget",
    "label_font_floor_pt",
    "group_envelope",
    "target_inset",
)


def text_spans(pdf_path: Path) -> list[tuple[float, tuple[float, float, float, float], str]]:
    """Every drawn span as (rounded size, rounded bbox, stripped text)."""
    with fitz.open(pdf_path) as doc:
        page = doc[0]
        return [
            (
                round(span["size"], 2),
                tuple(round(float(v), 2) for v in span["bbox"]),
                str(span.get("text", "")).strip(),
            )
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line.get("spans", [])
        ]


def overlap_area(a, b) -> float:
    """Area shared by two bounding boxes, in pt^2."""
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, dx) * max(0.0, dy)


def _is_axis_tick(text: str) -> bool:
    return bool(text) and bool(_TICK_RE.match(text))


def crowding(spans, threshold=0.5, cross_max=8.0):
    """Label counts and overlapping pairs per size, plus cross-size overlaps.

    Repeating axis tick numbers are excluded so they are not counted as labels,
    and cross-size overlaps are summed across every distinct pair of recurring
    label sizes at or below ``cross_max`` pt.
    """
    filtered = [
        (item[0], item[1])
        for item in spans
        if not (len(item) > 2 and _is_axis_tick(item[2]))
    ]
    counts: dict[float, int] = {}
    for size, _box in filtered:
        counts[size] = counts.get(size, 0) + 1
    sizes = sorted(size for size, n in counts.items() if n > 3)
    per = {}
    for size in sizes:
        boxes = [box for s, box in filtered if s == size]
        pairs = sum(
            1 for a, b in itertools.combinations(boxes, 2)
            if overlap_area(a, b) > threshold
        )
        per[size] = (len(boxes), pairs)
    cross = None
    label_sizes = [size for size in sizes if size <= cross_max]
    if len(label_sizes) >= 2:
        by_size = {
            size: [box for s, box in filtered if s == size]
            for size in label_sizes
        }
        cross = sum(
            1
            for s1, s2 in itertools.combinations(label_sizes, 2)
            for x in by_size[s1]
            for y in by_size[s2]
            if overlap_area(x, y) > threshold
        )
    return per, cross, label_sizes


def digest(spans) -> str:
    geom = [(item[0], item[1]) for item in spans]
    blob = repr(sorted(geom)).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()[:12]


def read_log(log_path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    if not log_path.exists():
        return found
    in_rendering = False
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if line == "Rendering:":
            in_rendering = True
            continue
        if not in_rendering:
            continue
        if line and not line.startswith(" "):
            break
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key = stripped.split(":", 1)[0].strip()
        if key in LOG_KEYS and key not in found:
            found[key] = stripped
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="scratch directory for the rendered runs")
    ap.add_argument(
        "--repo", default=str(HERE),
        help="checkout to import and to take the fixtures from: a `git worktree` "
             "of the pre-change code gives the 'before' numbers with this same "
             "script (the 'after' numbers need no flag)",
    )
    ap.add_argument("--config", default=None)
    ap.add_argument("--targets", default=None)
    ap.add_argument("--project", default="lab")
    ap.add_argument("--evec", default=None)
    ap.add_argument("--eval", default=None)
    ap.add_argument("--meta", default=None)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument(
        "--busy", default="0",
        help="`yes` processes to spin during each run: one number, or a comma-"
             "separated list with one entry per --repeat slot (e.g. 0,0,6 to "
             "compare an idle render against two loaded ones)",
    )
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    for name, fallback in (
        ("config", repo / "config.yaml"),
        ("targets", repo / "tests_edge" / "demo_targets.csv"),
        ("evec", repo / "smartpca.evec"),
        ("eval", repo / "smartpca.eval"),
        ("meta", repo / "metadata.poplist"),
    ):
        if getattr(args, name) is None:
            setattr(args, name, str(fallback))

    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from smartpca_viz import cli  # noqa: PLC0415 - see the note above

    if args.repeat < 1:
        sys.exit("--repeat must be >= 1")
    try:
        loads = [int(value.strip()) for value in str(args.busy).split(",")]
    except ValueError:
        sys.exit("--busy must be an integer or comma-separated integers")
    if any(load < 0 for load in loads):
        sys.exit("--busy values must be >= 0")
    if len(loads) == 1:
        loads = loads * args.repeat
    if len(loads) != args.repeat:
        sys.exit("--busy takes one number or exactly one per --repeat slot")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []

    for index, load in enumerate(loads, start=1):
        run_dir = out / f"run{index}"
        pdf = run_dir / f"{args.project}_pca_plot.pdf"
        run_log = run_dir / f"{args.project}_run.log"
        pdf.unlink(missing_ok=True)
        run_log.unlink(missing_ok=True)
        spinners: list[subprocess.Popen[bytes]] = []
        started = time.time()
        try:
            for _ in range(load):
                spinners.append(
                    subprocess.Popen(  # noqa: S603 - fixed argv, `yes` writes nowhere
                        ["yes"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
                )
            with contextlib.redirect_stdout(io.StringIO()):
                rc = cli.main([
                    "--evec", args.evec, "--eval", args.eval, "--meta", args.meta,
                    "--targets", args.targets, "--config", args.config,
                    "--project", args.project, "--out", str(run_dir),
                ])
        finally:
            for proc in spinners:
                proc.kill()
            for proc in spinners:
                proc.wait()
        if rc != 0:
            sys.exit(f"run{index} failed with exit code {rc}")
        wall = time.time() - started

        spans = text_spans(pdf)
        per, cross, sizes = crowding(spans)
        with fitz.open(pdf) as doc:
            page_w = doc[0].rect.width
            page_h = doc[0].rect.height
        report = "  ".join(
            f"{size}pt:{count}/{pairs}" for size, (count, pairs) in sorted(per.items())
        )
        print(
            f"run{index} busy={load} wall {wall:5.1f}s  "
            f"page {page_w:.2f}x{page_h:.2f} pt  "
            f"spans {len(spans)}  digest {digest(spans)}  {report}"
            + (f"  cross:{cross}" if cross is not None else "")
        )
        for key, line in sorted(read_log(run_log).items()):
            print(f"    {line}")
        results.append((digest(spans), len(spans), sizes))

    if len(results) > 1:
        base = results[0]
        for index, other in enumerate(results[1:], start=2):
            same = base[0] == other[0]
            print(
                f"run1 vs run{index}: digest {'MATCH' if same else 'DIFFER'}"
                f" ({base[1]} vs {other[1]} spans, sizes {other[2]})"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
