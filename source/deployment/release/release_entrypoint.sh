#!/usr/bin/env bash
set -euo pipefail
case "${1:-web}" in
  web)
    shift || true
    for path in /workspace/home /workspace/data/00_input /workspace/data/runs /workspace/data/results /opt/app/knowledge/vector_db; do
      [[ -d "$path" && -w "$path" ]] || {
        echo "持久化目录不可写：$path。请核对 .env 的目录、GS_UID/GS_GID，并运行 setup_deployment.py。" >&2
        exit 2
      }
    done
    mkdir -p "$HOME" "$MPLCONFIGDIR" "$GS_CONVERSATION_DIR"
    cd /opt/app
    exec bash scripts/start_web.sh "$@" ;;
  check-release)
    shift
    exec python /opt/release/check_release.py "$@" ;;
  check-env)
    exec python /opt/setup/check_env.py ;;
  *) exec "$@" ;;
esac
