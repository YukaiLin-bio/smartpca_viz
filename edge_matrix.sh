#!/bin/bash
# Final adversarial pass: run the CLI on degenerate / hostile inputs and report
# exit codes, produced files and any traceback. Expect: clean errors, no
# tracebacks, no half-written artifacts.
set -u
ROOT=$(cd "$(dirname "$0")" && pwd)
# `python -m` puts the caller's cwd ahead of PYTHONPATH on sys.path.  Exporting
# ROOT alone therefore did NOT guarantee which copy of smartpca_viz a baseline
# comparison ran: invoked from a directory holding another package, both the
# "before" and "after" passes silently used that one.  regression_matrix.sh
# already cds here; do the same so the matrix really measures the tree it names.
cd "$ROOT" || exit 1
export PYTHONPATH="$ROOT"
PY=${PY:-python3}
if [ $# -ge 1 ]; then
  E=$("$PY" -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$1") || exit 1
  HOME_ABS=$("$PY" -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "${HOME:-}") || exit 1
  case "$E" in
    ""|"/"|"$HOME_ABS"|"."|"$ROOT")
      echo "Refusing unsafe output directory: '$E'" >&2
      exit 1
      ;;
  esac
  mkdir -p "$E"
else
  E=$(mktemp -d) || exit 1
  trap 'rm -rf "$E"' EXIT
fi

failed=0

check () { # check <tag> <expect:0|nonzero> <extra args...>
  local tag=$1; local expect=$2; shift 2
  local proj=${PROJ:-$tag}
  local dir="$E/$tag"; mkdir -p "$dir"
  "$PY" -m smartpca_viz "$@" --out "$dir/out" --project "$proj" >"$dir/stdout" 2>"$dir/stderr"
  local code=$?
  local tb
  tb=$(grep -c "Traceback (most recent call last)" "$dir/stderr" || true)
  local status="OK"
  if [ "$tb" != "0" ]; then
    status="FAIL(traceback)"
    failed=$((failed + 1))
  elif [ "$expect" = "0" ] && [ "$code" -ne 0 ]; then
    status="FAIL(exit!=0)"
    failed=$((failed + 1))
  elif [ "$expect" = "nonzero" ] && [ "$code" -eq 0 ]; then
    status="FAIL(exit==0)"
    failed=$((failed + 1))
  fi
  printf '%-22s exit=%s expect=%-7s traceback=%s files=%s %s\n' \
    "$tag" "$code" "$expect" "$tb" "$(ls "$dir/out" 2>/dev/null | wc -l | tr -d ' ')" "$status"
  if [ "$tb" != "0" ]; then tail -5 "$dir/stderr"; fi
}

# 1. header-only evec
printf '#eigvals: 1.0\n' > "$E/header_only.evec"
printf 'pop,group\n' > "$E/empty_meta.csv"
check e_header_only nonzero --evec "$E/header_only.evec" --meta "$E/empty_meta.csv"

# 2. non-numeric PC values
printf 'A 1.0 2.0 PopA\nB xyz 1.5 PopA\nC 0.5 PopA\n' > "$E/nonnumeric.evec"
printf '====Grp====\nPopA\n' > "$E/meta.pl"
check e_nonnumeric 0 --evec "$E/nonnumeric.evec" --meta "$E/meta.pl"

# 3. single point -> degenerate axis bounds
printf 'A 0.5 0.5 PopA\n' > "$E/one.evec"
check e_single_point 0 --evec "$E/one.evec" --meta "$E/meta.pl"

# 4. duplicate sample ids + duplicate population in two groups
printf 'A 1.0 2.0 PopA\nA 3.0 4.0 PopB\nB -1.0 0.2 PopB\n' > "$E/dupes.evec"
printf '====G1====\nPopA\nPopB\n====G2====\nPopB\n' > "$E/dup_meta.pl"
check e_dupes 0 --evec "$E/dupes.evec" --meta "$E/dup_meta.pl"

# 5. hostile labels: script close tag, quotes, CJK, emoji, backslash
printf 'S</script> 1.0 2.0 A"b<>\n你好 emoji🧬 0.5 -1.0 中文群\nback\\slash 2 3 PopC\n' > "$E/hostile.evec"
printf '====</G>====\nA"b<>\n中文群\nPopC\n' > "$E/hostile_meta.pl"
printf 'sample_id,label\nS</script>,x"y\\z\n你好 emoji🧬,中文\n' > "$E/hostile_targets.csv"
check e_hostile 0 --evec "$E/hostile.evec" --meta "$E/hostile_meta.pl" --targets "$E/hostile_targets.csv"

# 6. all samples are targets
printf '====Target====\nPopA\n====Target2====\nPopB\n' > "$E/allt_meta.pl"
printf 'A 1 2 PopA\nB 2 3 PopB\nC 3 4 PopA\n' > "$E/allt.evec"
check e_all_targets 0 --evec "$E/allt.evec" --meta "$E/allt_meta.pl" --target-groups Target,Target2

# 7. negative / zero eigenvalues
printf '#eigvals: 0 -3.5 2.1\nA 1 2 3 PopA\nB 2 3 4 PopA\n' > "$E/neg.evec"
check e_neg_eigvals 0 --evec "$E/neg.evec" --meta "$E/meta.pl"

# 8. num_pc beyond the columns
printf 'A 1.0 2.0 PopA\nB 3.0 4.0 PopA\n' > "$E/two_pc.evec"
check e_num_pc_9 nonzero --evec "$E/two_pc.evec" --meta "$E/meta.pl" --num-pc 9

# 9. CRLF + BOM metadata CSV, tab-separated evec
printf '\xef\xbb\xbfpopulation,group\r\nPopA,Grp1\r\nPopB,Grp2\r\n' > "$E/bom_meta.csv"
printf 'A\t1.0\t2.0\tPopA\nB\t2.0\t3.0\tPopB\n' > "$E/tab.evec"
check e_bom_crlf 0 --evec "$E/tab.evec" --meta "$E/bom_meta.csv"

# 9b. metadata CSV without the required header: clean error, no traceback
printf 'PopA,Grp1\r\nPopB,Grp2\r\n' > "$E/headerless_meta.csv"
check e_headerless_csv nonzero --evec "$E/tab.evec" --meta "$E/headerless_meta.csv"

# 9c. targets CSV without a sample_id column
printf 'id,label\nA,x\n' > "$E/bad_targets.csv"
check e_bad_targets nonzero --evec "$E/tab.evec" --meta "$E/meta.pl" --targets "$E/bad_targets.csv"

# 10. empty config file + project name with a slash
printf '' > "$E/empty.yaml"
PROJ='a/b' check e_empty_config 0 --evec "$E/two_pc.evec" --meta "$E/meta.pl" --config "$E/empty.yaml"

# 11. eval with a single eigenvalue, mismatched counts
printf '1.0\n' > "$E/one.eval"
printf '#eigvals: 10 20 5\nA 1 2 3 PopA\nB 2 3 4 PopA\n' > "$E/three_pc.evec"
check e_eval_mismatch 0 --evec "$E/three_pc.evec" --eval "$E/one.eval" --meta "$E/meta.pl"

echo "--- HTML escaping in the hostile run ---"
hostile_html="$E/e_hostile/out/e_hostile_pca_interactive.html"
if [ ! -f "$hostile_html" ]; then
  echo "FAIL: missing $hostile_html"
  failed=$((failed + 1))
else
  script_close=$(grep -o '</script>' "$hostile_html" | wc -l | tr -d ' ')
  raw_unescaped=$(grep -cF 'A\"b<>' "$hostile_html" || true)
  esc_lt_gt=$(grep -cF '\u003c\u003e' "$hostile_html" || true)
  printf 'script_close=%s raw_unescaped=%s esc_lt_gt=%s\n' "$script_close" "$raw_unescaped" "$esc_lt_gt"
  if [ "$script_close" -ne 1 ]; then
    echo "FAIL: expected </script> count == 1, got $script_close"
    failed=$((failed + 1))
  fi
  if [ "$raw_unescaped" -ne 0 ]; then
    echo "FAIL: found literal unescaped A\\\"b<> in hostile HTML"
    failed=$((failed + 1))
  fi
  if [ "$esc_lt_gt" -lt 1 ]; then
    echo "FAIL: expected \\u003c\\u003e in hostile HTML"
    failed=$((failed + 1))
  fi
fi

if [ "$failed" -gt 0 ]; then
  echo "edge_matrix FAILED: $failed failure(s)" >&2
  exit 1
fi
