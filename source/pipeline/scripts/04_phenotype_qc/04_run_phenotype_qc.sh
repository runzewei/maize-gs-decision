#!/usr/bin/env bash
set -euo pipefail

# Usage: bash 04_run_phenotype_qc.sh [project_root]
ROOT="${1:?Usage: bash 04_run_phenotype_qc.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="$ROOT/00_input/phenotype"
OUT="$ROOT/results/04_phenotype_qc"
NTREE="${NTREE:-100}"
MAXITER="${MAXITER:-10}"
PLOT_ONLY="${PLOT_ONLY:-0}"
INPUT_FILE="${INPUT_FILE:-phenotype_raw.tsv}"
IFS=',' read -r -a BATCHES <<< "${GS_BATCHES:-2023,2024_v1,2024_v2}"
[[ "$INPUT_FILE" == phenotype_raw.tsv || "$INPUT_FILE" == phenotype.tsv ]] || {
  echo "INPUT_FILE must be phenotype_raw.tsv or phenotype.tsv" >&2; exit 1;
}

command -v Rscript >/dev/null || { echo "Missing executable: Rscript" >&2; exit 1; }
mkdir -p "$OUT/processed" "$OUT/tables" "$OUT/figures"
if [[ "$PLOT_ONLY" != 1 ]]; then
  for batch in "${BATCHES[@]}"; do
    [[ -s "$IN/$batch/$INPUT_FILE" ]] || {
      echo "Missing phenotype file: $IN/$batch/$INPUT_FILE" >&2; exit 1;
    }
  done
  echo "[INFO] Phenotype source: $INPUT_FILE"
  Rscript "$HERE/04_impute_phenotypes.R" "$IN" "$OUT" "$NTREE" "$MAXITER" "$INPUT_FILE"
else
  [[ -s "$OUT/tables/phenotype_source.txt" ]] || {
    echo "No recorded phenotype source; rerun without PLOT_ONLY=1" >&2; exit 1;
  }
  [[ "$(cat "$OUT/tables/phenotype_source.txt")" == "$INPUT_FILE" ]] || {
    echo "Processed data came from a different phenotype source; rerun without PLOT_ONLY=1" >&2; exit 1;
  }
fi
Rscript "$HERE/04_plot_and_test_phenotypes.R" "$OUT"
echo "[DONE] Phenotype results: $OUT"
