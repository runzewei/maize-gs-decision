#!/usr/bin/env bash
set -euo pipefail

ROOT="${1:?Usage: bash 07_run_gwas.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$ROOT/results/07_gwas"
mkdir -p "$OUT/logs" "$OUT/figures" "$OUT/tables"
for executable in python3 Rscript; do
  command -v "$executable" >/dev/null || { echo "[ERROR] Missing executable: $executable" >&2; exit 1; }
done

Rscript "$HERE/07_check_environment.R"
python3 "$HERE/07_prepare_gwas_inputs.py" "$ROOT"
IFS=',' read -r -a BATCHES <<< "${GS_BATCHES:-2023,2024_v1,2024_v2}"
for batch in "${BATCHES[@]}"; do
  echo "[INFO] GAPIT $batch (see $OUT/logs/$batch.log)"
  if ! Rscript "$HERE/07_run_gapit.R" "$ROOT" "$batch" >"$OUT/logs/$batch.log" 2>&1; then
    tail -n 70 "$OUT/logs/$batch.log" >&2
    exit 1
  fi
done
Rscript "$HERE/07_collect_plot_gwas.R" "$ROOT"
Rscript "$HERE/07_plot_gwas_circular.R" "$ROOT"
echo "[DONE] $OUT/tables"
echo "[DONE] $OUT/figures/circular/*.png and *.pdf"
