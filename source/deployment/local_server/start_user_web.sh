#!/usr/bin/env bash
set -euo pipefail
port="${1#--port=}"
[[ "$port" =~ ^[0-9]+$ ]] || { echo 'Invalid proxy port' >&2; exit 2; }
[[ -f "$HOME/app/run.py" ]] || { echo 'Private user workspace is missing' >&2; exit 2; }
export GS_WEB_HOST=127.0.0.1 GS_WEB_PORT="$port" GS_WEB_AUTH_MODE=jupyterhub
cd "$HOME/app"
exec bash scripts/start_web.sh
