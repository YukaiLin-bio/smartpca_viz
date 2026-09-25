#!/bin/bash
# Regression harness: runs a fixed matrix of invocations through smartpca_viz and
# collects every generated artifact plus the stderr/stdout of each run.
#
#   ./regression_matrix.sh smartpca_viz output_after
#
# $1 = package dir name on PYTHONPATH root (cwd), $2 = output dir.
# Used to diff the before/after behaviour of the tool; output dirs are gitignored.
set -u
ROOT=$(cd "$(dirname "$0")" && pwd)
PKG_ROOT="${1:-$ROOT}"
OUT="${2:-$ROOT/output_matrix}"
cd "$ROOT" || exit 1
rm -rf "$OUT"; mkdir -p "$OUT"
export PYTHONPATH="$PKG_ROOT"
PY=${PY:-python3}

run () {  # run <tag> <args...>
  local tag=$1; shift
  mkdir -p "$OUT/$tag"
  $PY -m smartpca_viz "$@" --out "$OUT/$tag" >"$OUT/$tag.stdout" 2>"$OUT/$tag.stderr"
  echo "$?" > "$OUT/$tag/exit"
}

# 1. Modern + ancient poplists, no config (the documented happy path)
run s1_poplists_default --evec smartpca.evec --eval smartpca.eval \
    --modern-poplist modern.poplist --ancient-poplist ancient.poplist --project s1
# 2. metadata.poplist + fixture config (Target group, custom colors)
run s2_meta_config --evec smartpca.evec --eval smartpca.eval \
    --meta metadata.poplist --config config.yaml --project s2
# 3. Explicit targets CSV + labels on
printf 'sample_id,label\nSZY-311dong,Monk\nSZY-412,Second\n' > "$OUT/targets.csv"
run s3_targets_labels --evec smartpca.evec --eval smartpca.eval --meta metadata.poplist \
    --targets "$OUT/targets.csv" --config config.yaml --project s3
# 4. color_by population (drives the palette-exhaustion path)
run s4_color_by_population --evec smartpca.evec --eval smartpca.eval \
    --meta metadata.poplist --project s4 --config "$ROOT/tests_edge/config_color_by_population.yaml"
# 5. sci style, legend combined
run s5_sci_style --evec smartpca.evec --eval smartpca.eval --meta metadata.poplist \
    --project s5 --config "$ROOT/tests_edge/config_sci.yaml"
# 6. evec with no sibling eval present (eigenvalues must come from the header)
mkdir -p "$OUT/noeval" && cp smartpca.evec "$OUT/noeval/"
run s6_no_eval --evec "$OUT/noeval/smartpca.evec" --meta metadata.poplist --project s6
# 7. 3D-style PC count limit
run s7_num_pc3 --evec smartpca.evec --eval smartpca.eval --meta metadata.poplist \
    --project s7 --num-pc 3
# 8. missing evec (error path)
run s8_missing_evec --evec /nonzero.evec --meta metadata.poplist --project s8
# 9. --modern-groups contradicting --modern-poplist (hits the cli.py warnings.append path)
run s9_group_conflict --evec smartpca.evec --eval smartpca.eval \
    --modern-poplist modern.poplist --modern-groups "Han,NotARealGroup" \
    --ancient-poplist ancient.poplist --project s9
# 10. modern_label_mode population (needs adjustText; exercises the label path)
run s10_modern_labels --evec smartpca.evec --eval smartpca.eval \
    --modern-poplist modern.poplist --ancient-poplist ancient.poplist \
    --config "$ROOT/tests_edge/config_modern_labels.yaml" --project s10

echo "--- exits ---"
for d in "$OUT"/s*/; do t=$(basename "$d"); printf '%-28s exit=%s files=%s\n' "$t" \
  "$(cat "$d/exit")" "$(ls "$d" | wc -l | tr -d ' ')"; done
echo "--- stderr non-empty ---"
for f in "$OUT"/*.stderr; do [ -s "$f" ] && { echo "## $(basename "$f")"; cat "$f"; }; done
