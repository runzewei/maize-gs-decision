#!/usr/bin/env bash
set -euo pipefail

# Usage: bash 03_run_population_pca.sh [project_root]
# Validation batches: VALIDATION_BATCHES=2024_v1,2024_v2 (default).
ROOT="${1:?Usage: bash 03_run_population_pca.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="$ROOT/results/01_genotype_qc/common_filtered"
OUT="$ROOT/results/03_population_pca"
TRAIN_BATCH="${GS_TRAIN_BATCH:-2023}"
VALIDATION_BATCHES="${GS_PREDICT_BATCHES:-${VALIDATION_BATCHES:-2024_v1,2024_v2}}"
THREADS="${THREADS:-8}"
N_PCS="${N_PCS:-20}"
PLOT_ONLY="${PLOT_ONLY:-0}"

command -v Rscript >/dev/null || { echo "Missing Rscript" >&2; exit 1; }
mkdir -p "$OUT/merged" "$OUT/plink" "$OUT/pca" "$OUT/figures" "$OUT/tables"
if [[ "$PLOT_ONLY" == 1 ]]; then
  Rscript "$HERE/03_plot_population_pca.R" \
    "$OUT/pca/population.eigenvec" "$OUT/pca/population.eigenval" \
    "$OUT/tables/sample_metadata.tsv" "$OUT/figures" "$OUT/tables"
  exit 0
fi
for exe in python3 plink2; do
  command -v "$exe" >/dev/null || { echo "Missing executable: $exe" >&2; exit 1; }
done
[[ -s "$IN/$TRAIN_BATCH.filtered.vcf.gz" ]] || { echo "Missing training VCF in $IN" >&2; exit 1; }
IFS=',' read -r -a requested <<< "$VALIDATION_BATCHES"
batches=("$TRAIN_BATCH")
for batch in "${requested[@]}"; do
  [[ "$batch" =~ ^[A-Za-z0-9_]+$ ]] || { echo "Invalid validation batch: $batch" >&2; exit 1; }
  for prior in "${batches[@]}"; do
    [[ "$prior" != "$batch" ]] || { echo "Duplicate batch: $batch" >&2; exit 1; }
  done
  [[ -s "$IN/$batch.filtered.vcf.gz" ]] || { echo "Missing validation VCF: $IN/$batch.filtered.vcf.gz" >&2; exit 1; }
  batches+=("$batch")
done
if (( ${#batches[@]} == 1 )); then
  echo "[SKIP] No validation batch provided; PCA requires training and validation input."
  exit 0
fi

echo "[INFO] PCA batches: ${batches[*]}"
python3 "$HERE/03_merge_aligned_vcfs.py" \
  --input-dir "$IN" --batches "${batches[@]}" \
  --vcf "$OUT/merged/population.vcf.gz" \
  --metadata "$OUT/tables/sample_metadata.tsv" \
  --summary "$OUT/tables/merge_summary.json"

plink2 --vcf "$OUT/merged/population.vcf.gz" --double-id \
  --make-bed --threads "$THREADS" --out "$OUT/plink/merged"
plink2 --bfile "$OUT/plink/merged" --indep-pairwise 50 5 0.2 \
  --threads "$THREADS" --out "$OUT/plink/ld_pruned"
[[ -s "$OUT/plink/ld_pruned.prune.in" ]] || { echo "LD pruning retained no SNPs" >&2; exit 1; }
plink2 --bfile "$OUT/plink/merged" --extract "$OUT/plink/ld_pruned.prune.in" \
  --make-bed --threads "$THREADS" --out "$OUT/plink/pruned"
plink2 --bfile "$OUT/plink/pruned" --pca "$N_PCS" \
  --threads "$THREADS" --out "$OUT/pca/population"
Rscript "$HERE/03_plot_population_pca.R" \
  "$OUT/pca/population.eigenvec" "$OUT/pca/population.eigenval" \
  "$OUT/tables/sample_metadata.tsv" "$OUT/figures" "$OUT/tables"
echo "[DONE] PCA results: $OUT"
