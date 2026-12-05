#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python scripts/verify_frozen.py
exec python -m streamlit run decision/chat_app.py --server.address "${GS_WEB_HOST:-127.0.0.1}" --server.port "${GS_WEB_PORT:-8501}" --server.maxUploadSize "${GS_WEB_MAX_UPLOAD_MB:-1024}" --server.fileWatcherType none
