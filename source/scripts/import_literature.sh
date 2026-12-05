#!/usr/bin/env bash
# Run on the Linux analysis server. Copy literature without modifying originals.
set -euo pipefail
cd "$(dirname "$0")/.."
source_dir="${1:-/hdd3/wrz/runze_v6/GS_literature/papers}"
target_dir="$PWD/knowledge/papers"
[[ -d "$source_dir" ]] || { echo "文献目录不存在: $source_dir" >&2; exit 2; }
mkdir -p "$target_dir"
rsync -a --checksum --protect-args "$source_dir/" "$target_dir/"
find "$target_dir" -type f \( -iname '*.pdf' -o -iname '*.md' -o -iname '*.txt' \) | wc -l
printf '文献复制完成: %s\n' "$target_dir"
