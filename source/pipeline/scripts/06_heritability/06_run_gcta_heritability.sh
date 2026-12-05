#!/usr/bin/env bash
set -euo pipefail

ROOT="${1:?Usage: bash 06_run_gcta_heritability.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$HERE/06_gcta_heritability.py" \
  --root "$ROOT" \
  --plink "${PLINK2:-plink2}" \
  --gcta "${GCTA:-gcta64}" \
  --threads "${THREADS:-8}" \
  --min-n "${MIN_N:-30}" \
  "${@:2}"
