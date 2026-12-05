#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-web}" == web ]]; then
  python /opt/full/init_full.py
  mkdir -p "$HOME" "$MPLCONFIGDIR" "$GS_CONVERSATION_DIR"
  cd /opt/app
  exec bash scripts/start_web.sh
fi
exec "$@"
