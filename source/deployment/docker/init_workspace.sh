#!/usr/bin/env bash
set -euo pipefail
mkdir -p /workspace/00_input /workspace/vector_db /workspace/results /workspace/runs
if [[ ! -f /workspace/.maizegs_examples_ready ]]; then
  for item in /opt/bundle/00_input/*; do
    [[ -e "$item" ]] || continue
    [[ "${item##*/}" == reference ]] && continue
    cp -R -n "$item" /workspace/00_input/
  done
  cp -R -n /opt/bundle/vector_db/. /workspace/vector_db/
  touch /workspace/.maizegs_examples_ready
fi
if [[ ! -e /workspace/00_input/reference && ! -L /workspace/00_input/reference ]]; then
  ln -s /opt/bundle/00_input/reference /workspace/00_input/reference
fi
