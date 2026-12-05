#!/usr/bin/env bash
set -euo pipefail

# One-time setup for the R plotting dependency in the chosen conda environment.
# Usage: bash 00_setup_R.sh [conda_environment_name]
ENV_NAME="${1:-vcf_merge}"

command -v conda >/dev/null || { echo "Missing executable: conda" >&2; exit 1; }
conda install -y -n "$ENV_NAME" -c conda-forge r-cmplot
conda run -n "$ENV_NAME" Rscript -e 'stopifnot(requireNamespace("CMplot", quietly = TRUE)); cat("CMplot ", as.character(packageVersion("CMplot")), "\n", sep = "")'

echo "[DONE] Activate $ENV_NAME before running 01_filter_genotypes.sh."
