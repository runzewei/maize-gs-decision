#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=${1:?Usage: bash run_all.sh PROJECT_ROOT [CONFIG]}
CONFIG=${2:-"$SCRIPT_DIR/config/config.json"}
PYTHON_BIN=${PYTHON_BIN:-python}
LOG_DIR="$ROOT/results/08_prediction/logs"
mkdir -p "$LOG_DIR"
trap 'code=$?; echo "[ERROR] exit=$code line=$LINENO" >&2; exit "$code"' ERR
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}
export OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-1}
echo "[START] root=$ROOT config=$CONFIG"
STEPS=(01_prepare_data.py 02_split_2023_cv.py 03_train_models.py 04_predict.py 05_evaluate.py 06_selection.py 07_plot_results.py 08_explain.py 09_annotate_genes.py)
for i in "${!STEPS[@]}"; do
  echo "[STEP $((i+1))/${#STEPS[@]}] ${STEPS[$i]}"
  "$PYTHON_BIN" -u "$SCRIPT_DIR/${STEPS[$i]}" "$ROOT" --config "$CONFIG"
done
echo "[DONE] all stages finished: $ROOT/results/08_prediction"
