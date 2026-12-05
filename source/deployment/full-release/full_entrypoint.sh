#!/usr/bin/env bash
set -euo pipefail
case "${1:-web}" in
  web|check-release)
    python /opt/full/init_full.py ;;
esac
exec /usr/local/bin/maizegs-release "$@"
