#!/usr/bin/env bash
set -euo pipefail

# Stage 02: offspring-only marker diversity statistics and LD decay.
# Usage: bash 02_run_genotype_statistics.sh [project_root]
ROOT="${1:?Usage: bash 02_run_genotype_statistics.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INPUT="$ROOT/results/01_genotype_qc/common_filtered"
OUT="$ROOT/results/02_genotype_statistics"
MAX_DIST_KB="${MAX_DIST_KB:-1000}"
LD_MAF="${LD_MAF:-0.05}"
LD_MISS="${LD_MISS:-0.20}"
THREADS="${THREADS:-4}"
SKIP_LD="${SKIP_LD:-0}"
PLOT_ONLY="${PLOT_ONLY:-0}"
R2_THRESHOLD="${R2_THRESHOLD:-0.25}"
IFS=',' read -r -a BATCHES <<< "${GS_BATCHES:-2023,2024_v1,2024_v2}"

command -v Rscript >/dev/null || { echo "Missing executable: Rscript" >&2; exit 1; }
if [[ "$PLOT_ONLY" == 1 ]]; then
  [[ -s "$OUT/tables/${BATCHES[0]}.markers.tsv" && -s "$OUT/ld/${BATCHES[0]}.stat.gz" ]] || {
    echo "Missing existing marker tables or LD stats under $OUT" >&2; exit 1;
  }
  mkdir -p "$OUT/figures"
  Rscript "$HERE/02_plot_genotype_statistics.R" "$OUT/tables" "$OUT/figures"
  Rscript "$HERE/02_plot_ld_decay.R" "$OUT/ld" "$OUT/figures" "$MAX_DIST_KB" "$R2_THRESHOLD"
  echo "[DONE] Figures redrawn in $OUT/figures"
  exit 0
fi
command -v python3 >/dev/null || { echo "Missing executable: python3" >&2; exit 1; }
if [[ "$SKIP_LD" != 1 ]]; then
  command -v PopLDdecay >/dev/null || {
    echo "Missing executable: PopLDdecay (install once: conda install -n vcf_merge -c bioconda poplddecay)" >&2
    exit 1
  }
fi
mkdir -p "$OUT/tables" "$OUT/ld" "$OUT/figures" "$OUT/logs"

for batch in "${BATCHES[@]}"; do
  vcf="$INPUT/$batch.filtered.vcf.gz"
  [[ -s "$vcf" ]] || { echo "Missing filtered offspring VCF: $vcf" >&2; exit 1; }
  echo "[INFO] $batch: calculating per-marker and per-sample statistics"
  python3 "$HERE/02_summarize_vcf.py" "$vcf" "$batch" "$OUT/tables"
done
Rscript "$HERE/02_plot_genotype_statistics.R" "$OUT/tables" "$OUT/figures"

if [[ "$SKIP_LD" == 1 ]]; then
  echo "[INFO] SKIP_LD=1: LD calculation skipped"
  exit 0
fi

# Older PopLDdecay versions do not recognize -Thread.
thread_args=()
if PopLDdecay -help 2>&1 | grep -q -- '-Thread'; then
  thread_args=(-Thread "$THREADS")
else
  echo "[INFO] This PopLDdecay build has no -Thread option"
fi

for batch in "${BATCHES[@]}"; do
  vcf="$INPUT/$batch.filtered.vcf.gz"
  prefix="$OUT/ld/$batch"
  echo "[INFO] $batch: PopLDdecay (max ${MAX_DIST_KB} kb)"
  PopLDdecay -InVCF "$vcf" -OutStat "$prefix" \
    -MaxDist "$MAX_DIST_KB" -MAF "$LD_MAF" -Miss "$LD_MISS" \
    "${thread_args[@]}" > "$OUT/logs/${batch}_ld.log" 2>&1 || {
      echo "PopLDdecay failed for $batch; see $OUT/logs/${batch}_ld.log" >&2
      exit 1
    }
  [[ -s "$prefix.stat.gz" ]] || {
    echo "PopLDdecay produced no $prefix.stat.gz; see $OUT/logs/${batch}_ld.log" >&2
    exit 1
  }
done
Rscript "$HERE/02_plot_ld_decay.R" "$OUT/ld" "$OUT/figures" "$MAX_DIST_KB" "$R2_THRESHOLD"
echo "[DONE] $OUT"
