#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-web}" == web ]]; then
  python deployment/clean_workspace/check_runtime.py
  exec bash scripts/start_web.sh
fi
exec "$@"
