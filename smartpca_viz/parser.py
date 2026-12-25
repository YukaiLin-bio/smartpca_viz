"""File parsing and data merging for smartpca results."""

from __future__ import annotations

import csv
import math
import re
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any

from smartpca_viz.model import Sample, Styles
from smartpca_viz.palette import (
    GROUP_PALETTE,
    POP_PALETTE,
    SYMBOLS,
    normalize_hex_color,
    sanitize_prefix,
)


# ─── Input reading ───────────────────────────────────────────────


def open_text(path: Path, newline: str | None = None):
    """Open a text input as UTF-8, dropping a byte-order mark if present.

    EIGENSOFT output and Excel-exported metadata both routinely arrive with a
    leading BOM; without ``utf-8-sig`` it becomes part of the first token, which
    silently hides the ``#eigvals`` header or corrupts the first CSV column name.
    """
    return path.open(newline=newline, encoding="utf-8-sig")


# ─── Evec parsing ────────────────────────────────────────────────


def find_similar_path(path: Path) -> str | None:
    """Suggest similar existing files if path doesn't exist."""
    if path.exists():
        return None
    parent = path.parent
    if not parent.exists():
        return None
    name = path.name
    candidates = sorted(parent.glob(f"*{path.suffix}"))
    if not candidates:
        return None
    # Score by prefix similarity
    scored = []
    for c in candidates:
        cn = c.name
        # Count matching prefix characters
        match_count = sum(1 for a, b in zip(name, cn) if a == b)
        scored.append((match_count, cn))
    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score, best = scored[0]
    if best == name or best_score == 0:
        return None
    return str((parent / best).resolve())


def check_file_exists(path: Path, label: str) -> list[str]:
    """Check file exists and is a regular file, returning warning if not."""
    if not path.exists():
        suggestion = find_similar_path(path)
        msg = f"[parser] {label} not found: {path}"
        if suggestion:
            msg += f"\n  → Did you mean: {suggestion}?"
        return [msg]
    if not path.is_file():
        return [f"[parser] {label} is not a file: {path}"]
    return []


def parse_evec(
    path: Path, num_pc: int | None = None
) -> tuple[list[dict[str, Any]], list[float], list[str]]:
    """Parse smartpca .evec file. Returns (rows, eigvals, warnings).

    Each row dict has keys: sample_id, population, PC1, PC2, ...
    Improved validation with line numbers and suggestions.
    """
    warnings: list[str] = []
    warnings.extend(check_file_exists(path, "Evec file"))

    rows: list[dict[str, Any]] = []
    eigvals: list[float] = []
    seen_evec: Counter[str] = Counter()
    # 0 used to be coerced to None by `num_pc or None`, which silently turned
    # an explicit request into "infer the columns from the file".  Say what
    # happened instead of letting the caller believe their flag was honoured.
    if num_pc is not None and num_pc < 2:
        warnings.append(
            f"[parser] --num-pc {num_pc} is not a usable PC count (at least 2 "
            "are required); falling back to the columns the evec declares"
        )
        num_pc = None
    explicit_num_pc = num_pc is not None

    if not path.is_file():
        return rows, eigvals, warnings

    # Quick empty-file check
    try:
        file_size = path.stat().st_size
        if file_size == 0:
            warnings.append(f"[parser] Evec file is empty: {path}")
            return rows, eigvals, warnings
    except OSError:
        pass

    eigvals_seen = False
    try:
        with open_text(path) as handle:
            for line_no, raw in enumerate(handle, 1):
                line = raw.strip()
                if not line:
                    continue

                # Eigvals header
                if line.startswith("#eigvals"):
                    if eigvals_seen or rows:
                        warnings.append(
                            f"[parser] evec line {line_no}: ignoring duplicate or "
                            "mid-file #eigvals header"
                        )
                        continue
                    eigvals_seen = True
                    eigvals_warnings: list[str] = []
                    parsed_eigvals = parse_eigvals_line(line, eigvals_warnings)
                    warnings.extend(eigvals_warnings)
                    corrupted = any(
                        "non-numeric" in w or "non-finite" in w
                        for w in eigvals_warnings
                    )
                    if corrupted:
                        warnings.append(
                            f"[parser] evec line {line_no}: ignoring malformed #eigvals "
                            "header to avoid shifting PC slots"
                        )
                        continue
                    eigvals = parsed_eigvals
                    if len(eigvals) == 1:
                        warnings.append(
                            f"[parser] evec line {line_no}: #eigvals lists only 1 value; "
                            "inferring PC column count from data rows"
                        )
                    elif len(eigvals) >= 2:
                        if explicit_num_pc and len(eigvals) != num_pc:
                            # An explicit --num-pc is a request, not a hint. The
                            # header used to overwrite it silently, so the caller
                            # believed four PCs were read when five were. Keep
                            # the request; the field-count check below rejects a
                            # genuinely incompatible file with a named warning.
                            warnings.append(
                                f"[parser] #eigvals declares {len(eigvals)} values but "
                                f"--num-pc {num_pc} was given; keeping --num-pc and "
                                "checking every row against it"
                            )
                        else:
                            num_pc = len(eigvals)
                    continue

                # Skip other comment lines
                if line.startswith("#"):
                    continue

                parts = line.split()
                if len(parts) < 4:
                    warnings.append(
                        f"[parser] evec line {line_no}: fewer than 4 fields ({len(parts)}), skipping"
                    )
                    continue

                # Determine PC column count once, from the header or the first data
                # row, then hold every later row to it. Inferring it per row let a
                # truncated row silently produce a sample with a different PC count.
                if num_pc is None:
                    num_pc = len(parts) - 2
                n = num_pc
                if n < 2:
                    warnings.append(
                        f"[parser] evec line {line_no}: fewer than 2 PC columns detected ({n}), skipping"
                    )
                    continue

                if len(parts) != n + 2:
                    if explicit_num_pc:
                        # --num-pc disagrees with the file. Plotting anyway would
                        # silently fold PC values into sample_id, so stop here.
                        warnings.append(
                            f"[parser] evec line {line_no}: {len(parts)} fields but --num-pc "
                            f"{num_pc} implies {n + 2}. Either --num-pc is wrong or sample_ids "
                            "contain spaces. Aborting this file rather than mis-splitting it."
                        )
                        rows = []
                        break
                    warnings.append(
                        f"[parser] evec line {line_no}: expected {n + 2} fields "
                        f"({n} PCs + id + population) but got {len(parts)}, skipping: {line[:60]!r}"
                    )
                    continue

                population = parts[-1]
                pc_tokens = parts[-(n + 1) : -1]
                sample_id = " ".join(parts[: -(n + 1)])

                if not sample_id:
                    warnings.append(
                        f"[parser] evec line {line_no}: empty sample_id, skipping"
                    )
                    continue

                try:
                    pcs = [float(token) for token in pc_tokens]
                except ValueError as exc:
                    warnings.append(
                        f"[parser] evec line {line_no}: non-numeric PC value ({exc}), skipping"
                    )
                    continue

                if not math.isfinite(pcs[0]) or not math.isfinite(pcs[1]):
                    warnings.append(
                        f"[parser] evec line {line_no}: PC1/PC2 contains NaN or infinite value, skipping"
                    )
                    continue

                seen_evec[sample_id] += 1
                row: dict[str, Any] = {"sample_id": sample_id, "population": population}
                for idx, value in enumerate(pcs, 1):
                    row[f"PC{idx}"] = value
                rows.append(row)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read evec file {path}: {exc}") from exc

    # Report duplicates
    for sample_id, count in seen_evec.items():
        if count > 1:
            warnings.append(
                f"[parser] Duplicate sample_id in evec: {sample_id!r} occurs {count} times"
            )

    if not rows:
        warnings.append(f"[parser] No valid rows parsed from evec file: {path}")
    else:
        # Check PC column consistency
        pc_count = sum(1 for k in rows[0] if k.startswith("PC"))
        for idx, row in enumerate(rows[1:], 2):
            this_count = sum(1 for k in row if k.startswith("PC"))
            if this_count != pc_count:
                warnings.append(
                    f"[parser] evec row {idx} has {this_count} PC columns, expected {pc_count} (inconsistent)"
                )

    return rows, eigvals, warnings


def parse_eigvals_line(
    line: str, warnings: list[str] | None = None
) -> list[float]:
    """Parse eigenvalue line from evec file."""
    tail = (
        line.split(":", 1)[1]
        if ":" in line
        else re.sub(r"^#eigvals\b", "", line, count=1)
    )
    out: list[float] = []
    for token in tail.split():
        try:
            value = float(token)
        except ValueError:
            if warnings is not None:
                warnings.append(
                    f"[parser] Ignoring non-numeric value in #eigvals: {token!r}"
                )
            continue
        if not math.isfinite(value):
            if warnings is not None:
                warnings.append(
                    f"[parser] Ignoring non-finite value in #eigvals: {token!r}"
                )
            continue
        if value < 0 and warnings is not None:
            warnings.append(
                f"[parser] Negative eigenvalue in #eigvals: {value}"
            )
        out.append(value)
    return out


# ─── Eval parsing ────────────────────────────────────────────────


def read_eigenvalues(path: Path, warnings: list[str]) -> list[float]:
    """Read one eigenvalue per line from a .eval file, skipping comments."""
    eigvals: list[float] = []
    try:
        with open_text(path) as handle:
            for raw in handle:
                token = raw.strip().split()
                if not token or token[0].startswith("#"):
                    continue
                try:
                    value = float(token[0])
                except ValueError:
                    warnings.append(
                        f"[parser] Ignoring non-numeric eval value in {path.name}: {raw.strip()}"
                    )
                    continue
                if not math.isfinite(value):
                    warnings.append(
                        f"[parser] Ignoring non-finite eval value in {path.name}: {raw.strip()}"
                    )
                    continue
                if value < 0:
                    warnings.append(
                        f"[parser] Negative eigenvalue in {path.name}: {value}"
                    )
                eigvals.append(value)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read .eval file {path}: {exc}") from exc
    return eigvals


def parse_eval(
    path: Path | None, evec_path: Path
) -> tuple[list[float], Path | None, list[str]]:
    """Parse .eval file for eigenvalues.

    Returns (eigenvalues, source_path, warnings).

    Only the explicitly requested file, or the .eval that shares the evec's own
    stem when no file was requested, is considered. v2.0.0 additionally fell back
    to *any* ``*.eval`` in the directory, so a leftover eigenvalue file from
    another run could quietly relabel the axes of a publication figure.
    """
    warnings: list[str] = []

    if path is not None:
        if not path.exists():
            return [], None, [f"[parser] Requested .eval file not found: {path}"]
        if not path.is_file():
            return [], None, [f"[parser] Requested .eval path is not a file: {path}"]
        eigvals = read_eigenvalues(path, warnings)
        if eigvals:
            return eigvals, path, warnings
        warnings.append(f"[parser] No numeric eigenvalues found in {path}")
        return [], None, warnings

    sibling = evec_path.with_suffix(".eval")
    if sibling.is_file():
        eigvals = read_eigenvalues(sibling, warnings)
        if eigvals:
            return eigvals, sibling, warnings
        warnings.append(f"[parser] No numeric eigenvalues found in {sibling}")

    return [], None, warnings


# ─── Metadata parsing ────────────────────────────────────────────


# A ====Group==== header, optionally with a population glued in front of it
# (``Pop1====Han====Pop2``) when a file lacking a trailing newline was
# concatenated with another, and optionally with junk after it.
POP_LIST_HEADER = re.compile(
    r"^(?P<lead>.*?)={4,}(?P<name>[^=]+?)={4,}(?P<trail>.*)$"
)


_QUOTED_CSV_RE = re.compile(r'"(?:""|[^"])*"')


def _read_delimited_table(
    path: Path,
    label: str,
) -> tuple[list[str], list[tuple[int, dict[str, str]]]] | None:
    """Read a CSV/TSV file, skipping blank and ``#`` comment lines.

    Returns ``(stripped_fieldnames, [(line_no, row_dict), ...])`` or ``None`` if
    the file has no non-blank, non-comment header line.
    """
    try:
        with open_text(path, newline="") as handle:
            lines = handle.readlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read {label} {path}: {exc}") from exc

    header_idx = next(
        (
            i
            for i, line in enumerate(lines)
            if line.strip() and not line.strip().startswith("#")
        ),
        None,
    )
    if header_idx is None:
        return None

    # Strip quoted substrings before counting delimiters so a quoted header like
    # "a,b,c" in a TSV does not fool delimiter detection.
    unquoted = _QUOTED_CSV_RE.sub("", lines[header_idx])
    tab_count = unquoted.count("\t")
    comma_count = unquoted.count(",")
    if tab_count > comma_count or (path.suffix.lower() == ".tsv" and tab_count > 0):
        delimiter = "\t"
    else:
        delimiter = ","

    data_lines: list[str] = []
    data_line_nos: list[int] = []
    for idx in range(header_idx + 1, len(lines)):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("#"):
            continue
        data_lines.append(lines[idx])
        data_line_nos.append(idx + 1)

    reader = csv.DictReader([lines[header_idx], *data_lines], delimiter=delimiter)
    fieldnames = [(name or "").strip() for name in (reader.fieldnames or [])]
    reader.fieldnames = fieldnames
    rows = list(zip(data_line_nos, reader))
    return fieldnames, rows


def detect_meta_format(path: Path) -> str:
    """Detect metadata format (poplist vs csv)."""
    if not path.is_file():
        return "poplist"
    if path.suffix.lower() in {".csv", ".tsv"}:
        return "csv"
    try:
        with open_text(path) as handle:
            for raw in handle:
                stripped = raw.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("====") or POP_LIST_HEADER.match(stripped):
                    return "poplist"
                if "," in stripped or "\t" in stripped:
                    return "csv"
                break
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read metadata file {path}: {exc}") from exc
    return "poplist"


def _record_population(
    population: str,
    line_no: int,
    current_group: str,
    mapping: dict[str, str],
    pop_order: list[str],
    warnings: list[str],
) -> None:
    """Assign one population to the current group, warning on conflicts."""
    if population in mapping:
        if mapping[population] != current_group:
            warnings.append(
                f"[parser] Population {population!r} (line {line_no}) appears in "
                f"{mapping[population]!r} and {current_group!r}; keeping first"
            )
        return
    mapping[population] = current_group
    pop_order.append(population)


def parse_metadata(
    path: Path, meta_format: str = "auto"
) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """Parse metadata (population→group mappings). Returns (mapping, pop_order, group_order, warnings)."""
    warnings: list[str] = []
    warnings.extend(check_file_exists(path, "Metadata file"))

    if not path.is_file():
        return {}, [], [], warnings

    if meta_format == "auto":
        meta_format = detect_meta_format(path)
    if meta_format == "csv":
        return parse_metadata_csv(path)
    elif meta_format == "poplist":
        return parse_metadata_poplist(path)
    else:
        raise ValueError(f"Unsupported metadata format: {meta_format}")


def parse_metadata_csv(
    path: Path,
) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """Parse metadata from CSV format (population,group columns)."""
    mapping: dict[str, str] = {}
    pop_order: list[str] = []
    group_order: list[str] = []
    warnings: list[str] = []

    table = _read_delimited_table(path, "metadata CSV")
    if table is None:
        warnings.append(f"[parser] No valid metadata entries found in: {path}")
        return mapping, pop_order, group_order, warnings

    fieldnames, table_rows = table
    required = {"population", "group"}
    if not fieldnames or not required.issubset(set(fieldnames)):
        raise ValueError(
            f"Metadata CSV {path} must contain 'population' and 'group' columns. "
            f"Found: {fieldnames}"
        )
    extra = [name for name in fieldnames if name and name not in required]
    if extra:
        # A population-keyed CSV cannot carry sample-level measurements:
        # 105 of the 141 populations in the real input have several samples,
        # so silently dropping these columns used to look like they had
        # been read.  Say exactly which ones went nowhere.
        warnings.append(
            f"[parser] metadata CSV {path.name} has columns this tool does "
            f"not read: {', '.join(extra)}. They were ignored; a population "
            "CSV cannot express sample-level attributes."
        )
    for row_no, row in table_rows:
        population = (row.get("population") or "").strip()
        group = (row.get("group") or "").strip()
        if not population or not group:
            warnings.append(
                f"[parser] metadata CSV row {row_no}: missing population or group, skipping: {dict(row)}"
            )
            continue
        if population in mapping:
            if mapping[population] != group:
                warnings.append(
                    f"[parser] Population {population!r} (row {row_no}) in multiple groups: "
                    f"{mapping[population]!r} vs {group!r}; keeping first"
                )
            continue
        mapping[population] = group
        pop_order.append(population)
        if group not in group_order:
            group_order.append(group)

    if not mapping:
        warnings.append(f"[parser] No valid metadata entries found in: {path}")
    return mapping, pop_order, group_order, warnings


def parse_metadata_poplist(
    path: Path,
) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """Parse metadata from ====Group==== format.

    Blank lines and ``#`` comments are ignored. A line that holds a header plus
    trailing content is reported rather than having the trailing content turned
    into a second, phantom group.
    """
    mapping: dict[str, str] = {}
    pop_order: list[str] = []
    group_order: list[str] = []
    warnings: list[str] = []
    current_group = "Unknown"
    header_count = 0
    glued = 0

    def enter_group(name: str, line_no: int) -> None:
        nonlocal current_group, header_count
        header_count += 1
        current_group = name
        if current_group not in group_order:
            group_order.append(current_group)

    try:
        with open_text(path) as handle:
            for line_no, raw in enumerate(handle, 1):
                if "\ufeff" in raw:
                    warnings.append(
                        f"[parser] poplist line {line_no}: stripped unexpected BOM character"
                    )
                    raw = raw.replace("\ufeff", "")
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue

                header = POP_LIST_HEADER.match(line)
                if header:
                    lead = header.group("lead").strip()
                    if lead:
                        # "Pop1====Han====" — the population belongs to the group
                        # that was current before this header.
                        glued += 1
                        lead_tokens = lead.split()
                        if len(lead_tokens) > 1:
                            warnings.append(
                                f"[parser] poplist line {line_no}: extra columns after "
                                f"{lead_tokens[0]!r} ignored: {' '.join(lead_tokens[1:])[:40]!r}"
                            )
                        if current_group == "Unknown" and header_count == 0:
                            warnings.append(
                                f"[parser] Population {lead_tokens[0]!r} at line {line_no} "
                                "appears before any ====Group==== header"
                            )
                            if current_group not in group_order:
                                group_order.append(current_group)
                        _record_population(
                            lead_tokens[0], line_no, current_group,
                            mapping, pop_order, warnings,
                        )
                    name = header.group("name").strip()
                    if not name:
                        warnings.append(
                            f"[parser] poplist line {line_no}: group header has an empty "
                            f"name ({line!r}); ignoring it"
                        )
                        continue
                    trail = header.group("trail").strip()
                    if trail:
                        warnings.append(
                            f"[parser] poplist line {line_no}: ignoring content after "
                            f"===={name}==== header: {trail[:40]!r}"
                        )
                    enter_group(name, line_no)
                    continue

                tokens = line.split()
                population = tokens[0]
                if set(population) == {"="}:
                    warnings.append(
                        f"[parser] poplist line {line_no}: group header has an empty "
                        f"name ({line!r}); ignoring it"
                    )
                    continue
                if len(tokens) > 1:
                    warnings.append(
                        f"[parser] poplist line {line_no}: extra columns after "
                        f"{population!r} ignored: {' '.join(tokens[1:])[:40]!r}"
                    )

                if current_group == "Unknown" and header_count == 0:
                    warnings.append(
                        f"[parser] Population {population!r} at line {line_no} appears before any ====Group==== header"
                    )
                    if current_group not in group_order:
                        group_order.append(current_group)

                _record_population(population, line_no, current_group, mapping, pop_order, warnings)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read metadata poplist {path}: {exc}") from exc

    if glued:
        warnings.append(
            f"[parser] {glued} {'line was' if glued == 1 else 'lines were'} glued "
            "population-name + ====Group==== header, which usually means a poplist "
            "without a trailing newline was concatenated with another"
        )

    if header_count == 0:
        warnings.append(
            f"[parser] No '====Group====' headers found in {path.name}; every sample "
            "was assigned group 'Unknown'. If this file is a CSV, pass --meta-format csv."
        )

    if not mapping:
        warnings.append(f"[parser] No valid metadata entries found in: {path}")
    return mapping, pop_order, group_order, warnings


# ─── Poplist group extraction ────────────────────────────────────


def parse_poplist_groups(path: Path) -> tuple[list[str], list[str]]:
    """Parse a poplist file and return all group names (====Group==== headers).

    Returns (groups, warnings).
    """
    warnings: list[str] = []
    if not path.exists():
        warnings.append(f"[parser] Poplist not found: {path}")
        return [], warnings
    if not path.is_file():
        warnings.append(f"[parser] Poplist path is not a file: {path}")
        return [], warnings

    groups: list[str] = []
    try:
        with open_text(path) as handle:
            for line_no, raw in enumerate(handle, 1):
                if "\ufeff" in raw:
                    warnings.append(
                        f"[parser] {path.name} line {line_no}: stripped unexpected BOM character"
                    )
                    raw = raw.replace("\ufeff", "")
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                header = POP_LIST_HEADER.match(line)
                if not header:
                    continue
                group = header.group("name").strip()
                if not group:
                    warnings.append(
                        f"[parser] {path.name} line {line_no}: group header has an empty name"
                    )
                    continue
                if group not in groups:
                    groups.append(group)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read poplist {path}: {exc}") from exc

    if not groups:
        warnings.append(f"[parser] No ====Group==== headers found in poplist: {path}")

    return groups, warnings


# ─── Targets parsing ─────────────────────────────────────────────


def parse_targets(
    path: Path | None,
) -> tuple[list[dict[str, str]], list[str]]:
    """Parse targets CSV file. Returns (targets, warnings)."""
    warnings: list[str] = []
    if path is None:
        return [], warnings

    if not path.exists():
        warnings.append(f"[parser] Targets file not found: {path}")
        return [], warnings
    if not path.is_file():
        warnings.append(f"[parser] Targets path is not a file: {path}")
        return [], warnings

    targets: list[dict[str, str]] = []
    table = _read_delimited_table(path, "targets CSV")
    if table is None:
        warnings.append(f"[parser] No valid target entries found in: {path}")
        return [], warnings

    fieldnames, table_rows = table
    if not fieldnames or "sample_id" not in fieldnames:
        raise ValueError(
            f"Targets CSV must contain 'sample_id' column. Found: {fieldnames}"
        )
    for row_no, row in table_rows:
        sample_id = (row.get("sample_id") or "").strip()
        if not sample_id:
            warnings.append(
                f"[parser] Targets CSV row {row_no}: missing sample_id, skipping: {dict(row)}"
            )
            continue
        label = (row.get("label") or "").strip() or sample_id
        targets.append({"sample_id": sample_id, "target_label": label})

    if not targets:
        warnings.append(f"[parser] No valid target entries found in: {path}")
    return targets, warnings


# ─── HTML-only optional inputs (extra PCs & sample metadata) ────


_MISSING_META_TOKENS = frozenset({"", "na", "n/a", "nan", "null", ".", "-"})


def parse_extra_pcs(
    path: Path,
    num_pc: int | None = None,
    max_pcs: int = 10,
) -> dict[str, Any] | None:
    """Parse up to ``max_pcs`` PC columns aligned with ``parse_evec`` output.

    Reuses ``parse_evec`` so comment handling, ``#eigvals`` parsing, explicit
    ``num_pc`` enforcement, and row filtering stay identical. Returns
    ``{"names": ["PC1", ...], "rows": [[...], ...]}`` or ``None`` if the file
    is missing, yields no rows, or has fewer than 2 PC columns.
    """
    if not path.is_file():
        return None
    if (
        isinstance(max_pcs, bool)
        or not isinstance(max_pcs, (int, float))
        or not math.isfinite(max_pcs)
    ):
        cap = 10
    else:
        cap = max(2, int(max_pcs))

    rows, _eigvals, _warnings = parse_evec(path, num_pc=num_pc)
    if not rows:
        return None

    pc_indices = sorted(
        int(key[2:]) for key in rows[0] if key.startswith("PC") and key[2:].isdigit()
    )[:cap]
    if len(pc_indices) < 2:
        return None

    names = [f"PC{idx}" for idx in pc_indices]
    extra_rows: list[list[float | None]] = []
    for row in rows:
        vals: list[float | None] = []
        for name in names:
            v = row.get(name)
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not math.isfinite(float(v))
            ):
                vals.append(None)
            else:
                vals.append(float(v))
        extra_rows.append(vals)

    return {"names": names, "rows": extra_rows}


def parse_sample_metadata(
    path: Path | None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Parse optional sample-level metadata CSV/TSV for HTML-only enrichment.

    Requires a ``sample_id`` column and preserves all other non-empty columns.
    Each extra column is typed as ``"numeric"`` when at least one non-missing
    value exists and all non-missing values parse as finite floats (ignoring
    ``NA``/``N/A``/``nan``/``null``/``.``/``-`` and blanks), else
    ``"categorical"``. Returns ``(metadata_dict_or_None, warnings)``.
    """
    warnings: list[str] = []
    if path is None:
        return None, warnings

    file_warnings = check_file_exists(path, "Sample metadata file")
    if file_warnings:
        warnings.extend(file_warnings)
        return None, warnings

    table = _read_delimited_table(path, "sample metadata")
    if table is None:
        warnings.append(f"[parser] No valid sample metadata entries found in: {path}")
        return None, warnings

    fieldnames, table_rows = table
    if not fieldnames or "sample_id" not in fieldnames:
        raise ValueError(
            f"Sample metadata {path} must contain 'sample_id' column. "
            f"Found: {fieldnames}"
        )

    extra_cols = list(
        dict.fromkeys(name for name in fieldnames if name and name != "sample_id")
    )
    if not extra_cols:
        warnings.append(
            f"[parser] Sample metadata {path.name} has no extra columns beyond "
            "'sample_id'; skipping HTML sample metadata"
        )
        return None, warnings

    raw_by_sample: dict[str, dict[str, str | None]] = {}
    for row_no, row in table_rows:
        sample_id = (row.get("sample_id") or "").strip()
        if not sample_id:
            warnings.append(
                f"[parser] Sample metadata row {row_no}: missing sample_id, skipping"
            )
            continue
        if sample_id in raw_by_sample:
            warnings.append(
                f"[parser] Duplicate sample_id in sample metadata: {sample_id!r}; "
                "keeping first"
            )
            continue
        entry: dict[str, str | None] = {}
        for col in extra_cols:
            raw = (row.get(col) or "").strip()
            entry[col] = None if raw.lower() in _MISSING_META_TOKENS else raw
        raw_by_sample[sample_id] = entry

    if not raw_by_sample:
        warnings.append(f"[parser] No valid sample metadata entries found in: {path}")
        return None, warnings

    columns: list[dict[str, Any]] = []
    col_types: dict[str, str] = {}
    parsed_numeric: dict[str, dict[str, float]] = {}

    for col in extra_cols:
        non_missing = [
            (sid, vals[col])
            for sid, vals in raw_by_sample.items()
            if vals[col] is not None
        ]
        is_numeric = False
        nums_map: dict[str, float] = {}
        if non_missing:
            is_numeric = True
            for sid, raw_val in non_missing:
                assert raw_val is not None
                try:
                    num = float(raw_val)
                except ValueError:
                    is_numeric = False
                    break
                if not math.isfinite(num):
                    is_numeric = False
                    break
                nums_map[sid] = num

        if is_numeric:
            col_types[col] = "numeric"
            parsed_numeric[col] = nums_map
            nums = list(nums_map.values())
            columns.append(
                {
                    "name": col,
                    "type": "numeric",
                    "values": None,
                    "min": min(nums),
                    "max": max(nums),
                }
            )
        else:
            col_types[col] = "categorical"
            unique_vals = sorted({raw_val for _sid, raw_val in non_missing if raw_val is not None})
            columns.append(
                {
                    "name": col,
                    "type": "categorical",
                    "values": unique_vals,
                    "min": None,
                    "max": None,
                }
            )

    by_sample: dict[str, dict[str, float | str | None]] = {}
    for sid, vals in raw_by_sample.items():
        typed: dict[str, float | str | None] = {}
        for col in extra_cols:
            if col_types[col] == "numeric":
                typed[col] = parsed_numeric[col].get(sid)
            else:
                typed[col] = vals[col]
        by_sample[sid] = typed

    return {"columns": columns, "bySample": by_sample}, warnings


# ─── Data merging ────────────────────────────────────────────────


def _resolve_view_3d(
    pca_rows: list[dict[str, Any]],
    config: dict[str, Any],
    warnings: list[str],
) -> bool:
    """Decide whether PC3 may travel into the outputs, appending any warning.

    ``view_3d`` asks for a third axis; the evec decides whether one exists. The
    answer is carried by the merged rows themselves (only they know), so a
    degraded run writes the same eight columns as a default one instead of an
    empty PC3. Non-finite PC3 values degrade too: they would place a point at
    NaN in a WebGL scene, which is a crash rather than a warning.
    """
    if not config.get("view_3d", False) or not pca_rows:
        return False

    axes = max(
        (int(key[2:]) for key in pca_rows[0] if key.startswith("PC") and key[2:].isdigit()),
        default=0,
    )
    if not all("PC3" in row for row in pca_rows):
        warnings.append(
            f"[3d] view_3d is on but the evec carries {axes} PC column(s); a third "
            "axis needs PC1-PC3, so every figure stays 2D and no PC3 column is written"
        )
        return False

    bad = [
        row["sample_id"]
        for row in pca_rows
        if isinstance(row["PC3"], bool)
        or not isinstance(row["PC3"], (int, float))
        or not math.isfinite(row["PC3"])
    ]
    if bad:
        warnings.append(
            f"[3d] view_3d is on but {len(bad)} sample(s) have a non-finite PC3 "
            f"(first: {bad[0]!r}), so every figure stays 2D and no PC3 column is written"
        )
        return False
    return True


def merge_data(
    pca_rows: list[dict[str, Any]],
    metadata: dict[str, str] | None,
    targets: list[dict[str, str]] | None,
    config: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Merge PCA data with metadata and targets. Returns (merged_rows, warnings)."""
    warnings: list[str] = []
    # The public PCAVisualizer API allows omitting either input file.
    metadata = metadata or {}
    target_map: dict[str, str] = {}
    for target in targets or ():
        if target["sample_id"] in target_map:
            warnings.append(
                f"[parser] Duplicate target sample_id: {target['sample_id']!r}; keeping first label"
            )
            continue
        target_map[target["sample_id"]] = target["target_label"]

    sample_ids = {row["sample_id"] for row in pca_rows}
    for sample_id in target_map:
        if sample_id not in sample_ids:
            warnings.append(
                f"[parser] Target sample_id {sample_id!r} not found in evec data"
            )

    missing_pops: set[str] = set()
    raw_target_groups = config.get("target_groups", ["Target"])
    target_groups = set(raw_target_groups) if raw_target_groups is not None else set()
    raw_modern_groups = config.get("modern_groups", [])
    modern_groups = set(raw_modern_groups) if raw_modern_groups is not None else set()
    modern_background = bool(config.get("modern_background", False))

    merged: list[dict[str, Any]] = []
    view_3d = _resolve_view_3d(pca_rows, config, warnings)
    for row in pca_rows:
        population = row["population"]
        group = metadata.get(population)
        if group is None:
            group = "Unknown"
            missing_pops.add(population)

        metadata_target = group in target_groups
        target_label = target_map.get(
            row["sample_id"], row["sample_id"] if metadata_target else ""
        )
        is_target = row["sample_id"] in target_map or metadata_target
        is_modern_background = modern_background and group in modern_groups and not is_target

        out_row: dict[str, Any] = {
            "sample_id": row["sample_id"],
            "population": population,
            "group": group,
            "PC1": row["PC1"],
            "PC2": row["PC2"],
        }
        if view_3d:
            out_row["PC3"] = row["PC3"]
        out_row.update(
            {
                "is_target": is_target,
                "target_label": target_label,
                "is_modern_background": is_modern_background,
            }
        )
        merged.append(out_row)

    for population in sorted(missing_pops):
        warnings.append(
            f"[parser] Population {population!r} missing from metadata; assigned group 'Unknown'"
        )

    # It is not enough for the group names to match: the whole layer is behind
    # the `modern_background` master switch, which defaults to False.  A run
    # that supplied only --meta used to produce zero background samples with no
    # explanation anywhere, which looks exactly like a broken colour switch.
    if not modern_background and modern_groups:
        hit = sorted({row["group"] for row in merged if row["group"] in modern_groups})
        if hit:
            count = sum(1 for row in merged if row["group"] in modern_groups)
            warnings.append(
                f"[parser] {count} samples belong to modern_groups {hit}, but "
                "modern_background is False, so none of them are drawn as "
                "background. Set modern_background: true in the config, pass "
                "--modern-background, or supply --modern-poplist to enable it."
            )

    return merged, warnings


# ─── Ordering and style assignment ──────────────────────────────


def ordered_unique(values: list[str]) -> list[str]:
    """Return unique values preserving first-occurrence order."""
    return list(OrderedDict.fromkeys(values))


def build_orders(
    rows: list[dict[str, Any]],
    pop_order: list[str],
    group_order: list[str],
) -> tuple[list[str], list[str]]:
    """Build final group and population orders, incorporating observed data."""
    observed_groups = ordered_unique([row["group"] for row in rows])
    observed_pops = ordered_unique([row["population"] for row in rows])
    groups = (
        [g for g in group_order if g in observed_groups]
        + [g for g in observed_groups if g not in group_order]
    )
    pops = (
        [p for p in pop_order if p in observed_pops]
        + [p for p in observed_pops if p not in pop_order]
    )
    return groups, pops


def assign_styles(
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    config: dict[str, Any],
) -> tuple[Styles, list[str]]:
    """Assign colors and symbols to each row based on group/population order.

    Returns ``(styles, warnings)``. Palette-exhaustion warnings are only emitted
    for the palette the chosen ``color_by`` actually draws with, and the symbol
    collision warning covers the case where a group-coloured plot has more
    populations than symbols (so two populations become indistinguishable).
    """
    warnings: list[str] = []
    color_by = config.get("color_by", "group")

    non_unknown_groups = [group for group in group_order if group != "Unknown"]
    group_colors = {
        group: GROUP_PALETTE[idx % len(GROUP_PALETTE)]
        for idx, group in enumerate(non_unknown_groups)
    }
    if color_by == "group" and len(non_unknown_groups) > len(GROUP_PALETTE):
        warnings.append(
            f"[style] {len(non_unknown_groups)} groups but only {len(GROUP_PALETTE)} "
            "group-palette colors; groups will repeat colors"
        )

    raw_target_groups = config.get("target_groups", ["Target"])
    target_color = normalize_hex_color(
        config.get("target_color", "#D81B60"), fallback="#D81B60"
    )
    for group in (raw_target_groups if raw_target_groups is not None else ()):
        group_colors[group] = target_color

    pop_colors = {
        pop: POP_PALETTE[idx % len(POP_PALETTE)]
        for idx, pop in enumerate(pop_order)
    }
    if color_by == "population" and len(pop_order) > len(POP_PALETTE):
        warnings.append(
            f"[style] {len(pop_order)} populations but only {len(POP_PALETTE)} "
            "population-palette colors; populations will repeat colors"
        )

    pop_symbols = {
        pop: SYMBOLS[idx % len(SYMBOLS)]
        for idx, pop in enumerate(pop_order)
    }
    if color_by == "group" and len(pop_order) > len(SYMBOLS):
        by_symbol: dict[str, list[str]] = {}
        for pop, symbol in pop_symbols.items():
            by_symbol.setdefault(symbol, []).append(pop)
        colliding = sum(len(pops) for pops in by_symbol.values() if len(pops) > 1)
        warnings.append(
            f"[style] color_by=group uses population symbols to tell populations "
            f"apart, but {len(pop_order)} populations share only {len(SYMBOLS)} "
            f"symbols: {colliding} populations collide with another on both color "
            "and symbol"
        )

    group_colors["Unknown"] = "#999999"

    for row in rows:
        row["group_color"] = group_colors.get(row["group"], "#999999")
        row["population_color"] = pop_colors.get(row["population"], "#999999")
        row["symbol"] = pop_symbols.get(row["population"], "circle")

    return (
        Styles(
            group_colors=group_colors,
            population_colors=pop_colors,
            population_symbols=pop_symbols,
        ),
        warnings,
    )


# ─── Legend / Summary helpers ────────────────────────────────────


def build_shape_legend(
    population_symbols: dict[str, str],
    pop_order: list[str],
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build shape legend data for HTML rendering."""
    observed = {row["population"] for row in rows if not row.get("is_target")}
    grouped: OrderedDict[str, list[str]] = OrderedDict()
    for pop in pop_order:
        if pop not in observed:
            continue
        symbol = population_symbols.get(pop, "circle")
        grouped.setdefault(symbol, []).append(pop)
    return [{"symbol": symbol, "populations": pops} for symbol, pops in grouped.items()]


def build_grouped_population_legend(
    rows: list[dict[str, Any]],
    group_order: list[str],
    pop_order: list[str],
    population_symbols: dict[str, str],
) -> list[dict[str, Any]]:
    """Build grouped population legend (group → [populations]) for HTML."""
    pop_to_group: dict[str, str] = {}
    for row in rows:
        if row.get("is_target"):
            continue
        pop_to_group.setdefault(row["population"], row["group"])

    result = []
    for group in group_order:
        pops = [
            {"population": pop, "symbol": population_symbols.get(pop, "circle")}
            for pop in pop_order
            if pop_to_group.get(pop) == group
        ]
        if pops:
            result.append({"group": group, "populations": pops})
    return result


# ─── Bounds / Labels ─────────────────────────────────────────────


def bounds(rows: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    """Compute plot bounds with 6% padding."""
    if not rows:
        return 0.0, 1.0, 0.0, 1.0
    xs = [float(row["PC1"]) for row in rows]
    ys = [float(row["PC2"]) for row in rows]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    dx = max(max_x - min_x, abs(max_x) * 1e-9, 1e-9)
    dy = max(max_y - min_y, abs(max_y) * 1e-9, 1e-9)
    return min_x - dx * 0.06, max_x + dx * 0.06, min_y - dy * 0.06, max_y + dy * 0.06


def _valid_eigvals_total(eigvals: list[float]) -> float | None:
    """Return finite positive sum if all eigenvalues are finite and non-negative."""
    if not eigvals or any(
        isinstance(v, bool) or not math.isfinite(v) or v < 0 for v in eigvals
    ):
        return None
    total = sum(eigvals)
    if not math.isfinite(total) or total <= 0:
        return None
    return total


def explained_variance_label(eigvals: list[float], index: int) -> str:
    """Axis label for one PC (0-based), carrying the same denominator as the others.

    Every axis in a figure must divide by the same total, or the percentages stop
    being comparable — which is why this takes the set, not a single value.
    """
    total = _valid_eigvals_total(eigvals)
    if 0 <= index < len(eigvals) and total is not None:
        return f"PC{index + 1} ({eigvals[index] / total * 100:.2f}%)"
    return f"PC{index + 1}"


def explained_variance_labels(eigvals: list[float]) -> tuple[str, str]:
    """Generate axis labels with variance percentages."""
    if len(eigvals) >= 2 and _valid_eigvals_total(eigvals) is not None:
        return (explained_variance_label(eigvals, 0), explained_variance_label(eigvals, 1))
    return "PC1", "PC2"


def resolve_eigenvalues(
    eval_eigvals: list[float],
    eval_source: Path | None,
    evec_eigvals: list[float],
    config: dict[str, Any],
) -> tuple[list[float], dict[str, Any], list[str]]:
    """Pick which eigenvalue set the axis labels are computed from.

    Returns (eigvals, provenance, warnings).

    The .eval file lists every eigenvalue smartpca computed while the evec's
    ``#eigvals`` line lists only the retained columns, so the two give very
    different explained-variance percentages for the same PC1. v2.0.0 chose
    silently, which made the figure's axis label depend on whether an .eval
    happened to sit next to the evec.
    """
    warnings: list[str] = []
    preference = str(config.get("eigenvalue_source", "auto")).lower()
    if preference not in {"auto", "eval", "evec"}:
        warnings.append(
            f"[config] eigenvalue_source={preference!r} is not one of "
            "['auto', 'evec', 'eval']; using 'auto'"
        )
        preference = "auto"

    eval_label = f"eval:{eval_source.name}" if eval_source else "eval"

    chosen: list[float] = []
    used: str | None = None
    if preference == "eval":
        if eval_eigvals:
            chosen, used = eval_eigvals, eval_label
        elif evec_eigvals:
            warnings.append(
                "[parser] eigenvalue_source='eval' but no .eval eigenvalues were read; "
                "falling back to the evec #eigvals line"
            )
            chosen, used = evec_eigvals, "evec:#eigvals"
    elif preference == "evec":
        if evec_eigvals:
            chosen, used = evec_eigvals, "evec:#eigvals"
        elif eval_eigvals:
            warnings.append(
                "[parser] eigenvalue_source='evec' but the evec has no #eigvals line; "
                "falling back to the .eval file"
            )
            chosen, used = eval_eigvals, eval_label
    elif eval_eigvals:
        chosen, used = eval_eigvals, eval_label
    elif evec_eigvals:
        chosen, used = evec_eigvals, "evec:#eigvals"
        warnings.append(
            "[parser] No .eval eigenvalues available, so axis percentages are "
            f"computed from the evec #eigvals line: the denominator is the "
            f"{len(evec_eigvals)} retained PC"
            f"{'s' if len(evec_eigvals) != 1 else ''} only, which overstates "
            "explained variance relative to the full smartpca run"
        )

    if not chosen:
        warnings.append(
            "[parser] No eigenvalues available from either source; axis labels will "
            "omit explained-variance percentages"
        )

    if eval_eigvals and evec_eigvals and len(eval_eigvals) != len(evec_eigvals):
        def pc1_percent(vals: list[float]) -> float:
            total = sum(vals)
            return vals[0] / total * 100 if vals and total > 0 else float("nan")

        warnings.append(
            f"[parser] Eigenvalue count differs between sources: .eval has "
            f"{len(eval_eigvals)} values, the evec #eigvals line has "
            f"{len(evec_eigvals)}. Explained variance for PC1 is "
            f"{pc1_percent(eval_eigvals):.2f}% over the .eval set but "
            f"{pc1_percent(evec_eigvals):.2f}% over the retained columns; this run labels "
            f"the axes with '{used}'. Set eigenvalue_source to choose deliberately."
        )

    provenance = {
        "eigenvalue_source": used,
        "eigenvalue_count": len(chosen),
        "eigenvalue_total": sum(chosen) if chosen else None,
    }
    return chosen, provenance, warnings


def resolve_project_prefix(project: str | None, targets: list[dict[str, str]]) -> str:
    """Determine project prefix from CLI arg or first target label."""
    if project:
        return sanitize_prefix(project)
    if targets and targets[0].get("target_label"):
        return sanitize_prefix(targets[0]["target_label"])
    return "smartpca_viz"
