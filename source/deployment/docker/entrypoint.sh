#!/usr/bin/env bash
set -euo pipefail
bash /opt/app/deployment/docker/init_workspace.sh
cd /opt/app
case "${1:-web}" in
  web)
    shift || true
    export GS_WEB_HOST=0.0.0.0 GS_WEB_PORT="${GS_WEB_PORT:-8501}" GS_WEB_AUTH_MODE=local
    export GS_CONVERSATION_DIR="${GS_CONVERSATION_DIR:-/workspace/.maizegs_conversations}"
    exec bash scripts/start_web.sh "$@" ;;
  *) exec "$@" ;;
esac
