#!/usr/bin/env bash
set -euo pipefail
port="${1#--port=}"
export GS_WEB_HOST=127.0.0.1 GS_WEB_PORT="$port" GS_WEB_AUTH_MODE=jupyterhub
bash /opt/app/deployment/docker/init_workspace.sh
cd /opt/app
exec bash scripts/start_web.sh
