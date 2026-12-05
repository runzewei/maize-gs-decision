#!/usr/bin/env bash
# Run on the Linux server that owns both the complete source and literature.
set -euo pipefail
cd "$(dirname "$0")/.."
image="${1:?用法: bash scripts/build_docker.sh 仓库名:版本}"
input_dir="${GS_INPUT_DIR:-$PWD/00_input}"
paper_dir="${GS_PAPERS_DIR:-$PWD/knowledge/papers}"
index_dir="${GS_INDEX_DIR:-$PWD/knowledge/vector_db}"
model_dir="${GS_BGE_MODEL_DIR:-$PWD/models/bge-m3}"
annotation_dir="${GS_ANNOTATION_DIR:-$input_dir/reference/functional_annotation}"
gapit_dir="${GS_GAPIT_SOURCE:-$PWD/GAPIT}"
for dir in "$input_dir" "$paper_dir" "$index_dir" "$model_dir" "$annotation_dir" "$gapit_dir"; do
  [[ -d "$dir" ]] || { echo "缺少构建目录: $dir" >&2; exit 2; }
done
[[ -f "$gapit_dir/DESCRIPTION" ]] || { echo "GAPIT 源码目录缺少 DESCRIPTION: $gapit_dir" >&2; exit 2; }
python scripts/validate_docker_knowledge.py --papers "$paper_dir" --index "$index_dir" --model "$model_dir"
docker buildx build --load --progress=plain --platform "${GS_DOCKER_PLATFORM:-linux/amd64}" \
  --build-context "inputs=$input_dir" \
  --build-context "papers=$paper_dir" \
  --build-context "index=$index_dir" \
  --build-context "embedding=$model_dir" \
  --build-context "annotations=$annotation_dir" \
  --build-context "gapit=$gapit_dir" \
  -f deployment/docker/Dockerfile -t "$image" .
docker image inspect "$image" --format '{{.Id}} {{.Size}}'
echo "镜像已包含示例数据、论文、完整 Chroma 索引与 BGE-M3。发布需登录仓库后另行 docker push $image"
