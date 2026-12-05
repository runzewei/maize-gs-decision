#!/usr/bin/env bash
# Download and verify the complete BGE-M3 repository on the analysis server.
set -euo pipefail
cd "$(dirname "$0")/.."
model_dir="${1:-$PWD/models/bge-m3}"
mkdir -p "$model_dir"
weight_file="$model_dir/pytorch_model.bin"
[[ -f "$weight_file" ]] || weight_file="$model_dir/model.safetensors"
weight_bytes=0
if [[ -f "$weight_file" ]]; then
    weight_bytes="$(stat -c %s "$weight_file")"
fi

if [[ ! -f "$model_dir/modules.json" ]] || [[ ! -f "$model_dir/config.json" ]] ||
   [[ ! -f "$model_dir/tokenizer.json" ]] || (( weight_bytes < 1000000000 )); then
    command -v hf >/dev/null || { echo '缺少 hf 命令；先安装 requirements-rag.txt' >&2; exit 2; }
    echo "[INFO] 下载完整 BAAI/bge-m3 仓库到 $model_dir"
    hf download BAAI/bge-m3 --local-dir "$model_dir"
else
    echo "[INFO] 已发现模型文件，跳过重复下载：$model_dir"
fi

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python - "$model_dir" <<'PY'
from pathlib import Path
import sys
from sentence_transformers import SentenceTransformer
path = Path(sys.argv[1]).resolve()
weights = [item for item in (path/'pytorch_model.bin', path/'model.safetensors') if item.is_file()]
required = [path/'modules.json', path/'config.json', path/'tokenizer.json']
missing = [str(item) for item in required if not item.is_file()]
if not weights or max(item.stat().st_size for item in weights) < 1_000_000_000:
    missing.append('pytorch_model.bin 或 model.safetensors（完整权重文件）')
if missing:
    raise SystemExit('模型下载不完整：'+', '.join(missing))
model = SentenceTransformer(str(path), local_files_only=True)
vector = model.encode(['玉米基因组选择'], normalize_embeddings=True)
print(f'[PASS] BGE-M3 已从本地加载：{path}；向量维度 {vector.shape[1]}')
PY
