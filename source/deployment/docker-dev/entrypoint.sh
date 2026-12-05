#!/usr/bin/env bash
set -euo pipefail
case "${1:-web}" in
  check-env)
    exec python /opt/setup/check_env.py ;;
  web)
    shift || true
    cd /opt/app
    [[ -f run.py && -f scripts/start_web.sh ]] || {
      echo '项目未挂载：请在项目根目录使用 compose.local.yaml 启动。' >&2
      exit 2
    }
    [[ -w . ]] || {
      echo '项目目录不可写：请将 GS_UID、GS_GID 设置为服务器当前用户的 id -u、id -g。' >&2
      exit 2
    }
    mkdir -p "${HOME}" "${MPLCONFIGDIR}"
    exec bash scripts/start_web.sh "$@" ;;
  *) exec "$@" ;;
esac
