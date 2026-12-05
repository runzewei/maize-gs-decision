#!/usr/bin/env bash
set -euo pipefail

# Apply the selected training batch's PLINK2 marker QC to all selected aligned VCFs.
# Usage: bash 01_filter_genotypes.sh [project_root]
ROOT="${1:?Usage: bash 01_filter_genotypes.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INPUT="$ROOT/00_input/genotype/offspring_common"
OUT="$ROOT/results/01_genotype_qc/common_filtered"
FASTA="${FASTA:-$ROOT/00_input/reference/B73_RefGen_v3.fa}"
FAI="${FAI:-$ROOT/results/01_genotype_qc/reference/B73_RefGen_v3.fa.fai}"
THREADS="${THREADS:-8}"
PLOT_ONLY="${PLOT_ONLY:-0}"
TRAIN_BATCH="${GS_TRAIN_BATCH:-2023}"
IFS=',' read -r -a BATCHES <<< "${GS_BATCHES:-2023,2024_v1,2024_v2}"

CHIP_WITHOUT_COORDINATES=0
if [[ "${GS_ANALYSIS_MODE:-reference}" == "chip" && ! "${GS_COORDINATE_VERSION:-unknown}" =~ ^v[345]$ ]]; then
  CHIP_WITHOUT_COORDINATES=1
fi
mkdir -p "$OUT"
if [[ "$CHIP_WITHOUT_COORDINATES" == 0 ]]; then
command -v samtools >/dev/null || { echo "Missing executable: samtools" >&2; exit 1; }
[[ -s "$FASTA" ]] || { echo "Missing reference FASTA: $FASTA" >&2; exit 1; }
mkdir -p "$(dirname "$FAI")" "$OUT"

# Build into a new file. Replace the copied .fai only after successful indexing.
FAI_TMP="${FAI}.tmp.$$"
[[ ! -e "$FAI_TMP" ]] || { echo "Temporary FAI already exists: $FAI_TMP" >&2; exit 1; }
echo "[INFO] Rebuilding reference index from $FASTA"
samtools faidx --fai-idx "$FAI_TMP" "$FASTA"
[[ -s "$FAI_TMP" ]] || { echo "Empty reference index: $FAI_TMP" >&2; exit 1; }
awk -F '\t' 'NF < 5 || $2 !~ /^[0-9]+$/ || $2 <= 0 {exit 1}' "$FAI_TMP" || {
  echo "Invalid reference index: $FAI_TMP" >&2; exit 1;
}
mv -f -- "$FAI_TMP" "$FAI"
echo "[INFO] Reference index updated: $FAI"

else
  echo "[INFO] Chip mode: reference unverified; FASTA indexing and physical SNP density plot are disabled."
fi

if [[ "$PLOT_ONLY" == 1 && "$CHIP_WITHOUT_COORDINATES" == 1 ]]; then
  echo "Chip mode does not support reference density plots" >&2; exit 1
fi
if [[ "$PLOT_ONLY" == 1 ]]; then
  [[ -s "$OUT/snp_positions.tsv" ]] || {
    echo "Missing filtered SNP positions: $OUT/snp_positions.tsv" >&2; exit 1;
  }
  [[ -s "$FAI" ]] || { echo "Missing reference FAI: $FAI" >&2; exit 1; }
  command -v Rscript >/dev/null || { echo "Missing Rscript" >&2; exit 1; }
  Rscript "$HERE/01_plot_snp_density.R" \
    "$OUT/snp_positions.tsv" "$FAI" "$OUT/cmplot_snp_density"
  exit 0
fi

for command in plink2 python3; do
  command -v "$command" >/dev/null || { echo "Missing executable: $command" >&2; exit 1; }
done
for batch in "${BATCHES[@]}"; do
  [[ -s "$INPUT/$batch/genotype.vcf.gz" ]] || {
    echo "Missing common VCF: $INPUT/$batch/genotype.vcf.gz" >&2; exit 1;
  }
done
plink2 \
  --vcf "$INPUT/$TRAIN_BATCH/genotype.vcf.gz" \
  --allow-extra-chr \
  --snps-only \
  --maf 0.05 \
  --geno 0.2 \
  --threads "$THREADS" \
  --export vcf bgz \
  --out "$OUT/${TRAIN_BATCH}_train_plink_filter"

python3 "$HERE/01_apply_train_marker_mask.py" \
  --filtered-train "$OUT/${TRAIN_BATCH}_train_plink_filter.vcf.gz" \
  --input-root "$INPUT" \
  --output-root "$OUT" --train-batch "$TRAIN_BATCH" --batches "${BATCHES[@]}"

if [[ "$CHIP_WITHOUT_COORDINATES" == 1 ]]; then
  python3 "$HERE/01_plot_marker_qc.py" "$ROOT"
  echo "[DONE] Chip marker QC complete; coordinate-free marker overview generated; no genome-reference plot."
  exit 0
fi
python3 "$HERE/01_plot_marker_qc.py" "$ROOT" --coordinates
command -v Rscript >/dev/null || { echo "Missing Rscript for density plot" >&2; exit 1; }
Rscript "$HERE/01_plot_snp_density.R" \
  "$OUT/snp_positions.tsv" "$FAI" "$OUT/cmplot_snp_density"

echo "[DONE] Output: $OUT"
