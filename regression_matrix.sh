#!/bin/bash
# Regression harness: runs a fixed matrix of invocations through smartpca_viz and
# collects every generated artifact plus the stderr/stdout of each run.
#
#   ./regression_matrix.sh /path/to/parent_of_smartpca_viz output_after
#
# $1 = parent directory of smartpca_viz (added to PYTHONPATH), $2 = output dir.
# Used to diff the before/after behaviour of the tool; output dirs are gitignored.
set -u
ROOT=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-python3}
PKG_ROOT=$(cd "${1:-$ROOT}" && pwd) || exit 1
OUT=$("$PY" -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "${2:-$ROOT/output_matrix}") || exit 1
HOME_ABS=$("$PY" -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "${HOME:-}") || exit 1
case "$OUT" in
  ""|"/"|"$HOME_ABS"|"."|"$ROOT")
    echo "Refusing unsafe output directory: '$OUT'" >&2
    exit 1
    ;;
esac
rm -rf "$OUT"
mkdir -p "$OUT"
NEUTRAL_CWD=$(mktemp -d) || exit 1
trap 'rm -rf "$NEUTRAL_CWD"' EXIT
cd "$NEUTRAL_CWD" || exit 1
export PYTHONPATH="$PKG_ROOT"

failed=0

run () {  # run <tag> <expect:0|nonzero> <args...>
  local tag=$1; local expect=$2; shift 2
  mkdir -p "$OUT/$tag"
  "$PY" -m smartpca_viz "$@" --out "$OUT/$tag" >"$OUT/$tag.stdout" 2>"$OUT/$tag.stderr"
  local rc=$?
  echo "$rc" > "$OUT/$tag/exit"
  echo "$expect" > "$OUT/$tag/expect"
}

# 1. Modern + ancient poplists, no config (the documented happy path)
run s1_poplists_default 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --modern-poplist "$ROOT/modern.poplist" --ancient-poplist "$ROOT/ancient.poplist" --project s1
# 2. metadata.poplist + fixture config (Target group, custom colors)
run s2_meta_config 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --meta "$ROOT/metadata.poplist" --config "$ROOT/config.yaml" --project s2
# 3. Explicit targets CSV + labels on
printf 'sample_id,label\nSZY-311dong,Monk\nSZY-412,Second\n' > "$OUT/targets.csv"
run s3_targets_labels 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --meta "$ROOT/metadata.poplist" --targets "$OUT/targets.csv" \
    --config "$ROOT/config.yaml" --project s3
# 4. color_by population (drives the palette-exhaustion path)
run s4_color_by_population 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --meta "$ROOT/metadata.poplist" --project s4 \
    --config "$ROOT/tests_edge/config_color_by_population.yaml"
# 5. sci style, legend combined
run s5_sci_style 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --meta "$ROOT/metadata.poplist" --project s5 --config "$ROOT/tests_edge/config_sci.yaml"
# 6. evec with no sibling eval present (eigenvalues must come from the header)
mkdir -p "$OUT/noeval" && cp "$ROOT/smartpca.evec" "$OUT/noeval/"
run s6_no_eval 0 --evec "$OUT/noeval/smartpca.evec" --meta "$ROOT/metadata.poplist" --project s6
# 7. Explicit --num-pc mismatch (strict --num-pc 3 rejects a 5-PC .evec)
run s7_num_pc3 nonzero --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --meta "$ROOT/metadata.poplist" --project s7 --num-pc 3
# 8. missing evec (error path)
run s8_missing_evec nonzero --evec /nonzero.evec --meta "$ROOT/metadata.poplist" --project s8
# 9. --modern-groups contradicting --modern-poplist (hits the cli.py warnings.append path)
run s9_group_conflict 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --modern-poplist "$ROOT/modern.poplist" --modern-groups "Han,NotARealGroup" \
    --ancient-poplist "$ROOT/ancient.poplist" --project s9
# 10. modern_label_mode population (needs adjustText; exercises the label path)
run s10_modern_labels 0 --evec "$ROOT/smartpca.evec" --eval "$ROOT/smartpca.eval" \
    --modern-poplist "$ROOT/modern.poplist" --ancient-poplist "$ROOT/ancient.poplist" \
    --config "$ROOT/tests_edge/config_modern_labels.yaml" --project s10

echo "--- exits ---"
for d in "$OUT"/s*/; do
  t=$(basename "$d")
  code=$(cat "$d/exit")
  expect=$(cat "$d/expect")
  status="OK"
  if [ "$expect" = "0" ] && [ "$code" -ne 0 ]; then
    status="FAIL(exit!=0)"
    failed=$((failed + 1))
  elif [ "$expect" = "nonzero" ] && [ "$code" -eq 0 ]; then
    status="FAIL(exit==0)"
    failed=$((failed + 1))
  fi
  printf '%-28s exit=%s expect=%-7s files=%s %s\n' "$t" \
    "$code" "$expect" "$(ls "$d" | wc -l | tr -d ' ')" "$status"
done
echo "--- stderr non-empty ---"
for f in "$OUT"/*.stderr; do
  if [ -s "$f" ]; then
    echo "## $(basename "$f")"
    cat "$f"
  fi
done
if [ "$failed" -gt 0 ]; then
  echo "regression_matrix FAILED: $failed failure(s)" >&2
  exit 1
fi
