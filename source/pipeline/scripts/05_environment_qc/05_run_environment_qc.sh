#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:?Usage: bash 05_run_environment_qc.sh PROJECT_ROOT}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
command -v python3 >/dev/null || { echo 'python3 is required' >&2; exit 1; }
if [[ "${GS_WEATHER_MODE:-environmental}" == "genotype_only" ]]; then
  python3 "$HERE/05_skip_weather.py" "$ROOT"
  exit 0
fi
args=(--root "$ROOT")
[[ -z "${ENV_INPUT_ROOT:-}" ]] || args+=(--input-root "$ENV_INPUT_ROOT")
[[ -z "${ENV_2023_DIR:-}" ]] || args+=(--env-2023 "$ENV_2023_DIR")
[[ -z "${ENV_2024_V1_DIR:-}" ]] || args+=(--env-2024-v1 "$ENV_2024_V1_DIR")
[[ -z "${ENV_2024_V2_DIR:-}" ]] || args+=(--env-2024-v2 "$ENV_2024_V2_DIR")
python3 "$HERE/05_analyze_environment.py" "${args[@]}"
