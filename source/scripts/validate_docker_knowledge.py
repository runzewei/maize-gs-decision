#!/usr/bin/env python3
"""Fail a Docker build unless the complete offline literature RAG bundle exists."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate(papers: Path, index: Path, model: Path, minimum: int, verify_db: bool = False) -> dict:
    sources = {p.relative_to(papers).as_posix() for p in papers.rglob('*')
               if p.is_file() and p.suffix.lower() in {'.pdf', '.md', '.txt'}}
    if len(sources) < minimum:
        raise ValueError(f'文献只有 {len(sources)} 篇，要求至少 {minimum} 篇；请从服务器复制完整论文目录')
    manifest_file = index / 'build_manifest.json'
    if not manifest_file.is_file() or not (index / 'chroma.sqlite3').is_file():
        raise ValueError('缺少完整 Chroma 索引；请先运行 scripts/build_knowledge_base.py')
    manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
    if 'bge-m3' not in str(manifest.get('embedding_model', '')).lower():
        raise ValueError('索引不是用 BGE-M3 建立，不能与镜像内的 BGE-M3 模型配对')
    indexed = set(manifest.get('documents', {}))
    missing = sorted(sources - indexed)
    if missing:
        raise ValueError(f'{len(missing)} 篇文献尚未索引，例如 {missing[:3]}')
    if int(manifest.get('indexed_chunks', 0)) <= 0:
        raise ValueError('Chroma 索引没有文本片段')
    required = ['modules.json', 'config.json', 'tokenizer.json']
    absent = [name for name in required if not (model / name).is_file()]
    weights = [model / name for name in ('pytorch_model.bin', 'model.safetensors')]
    if absent or not any(p.is_file() and p.stat().st_size >= 1_000_000_000 for p in weights):
        raise ValueError(f'BGE-M3 模型不完整：缺少 {absent or "完整权重文件"}')
    if verify_db:
        import chromadb
        actual = chromadb.PersistentClient(path=str(index)).get_collection('maize_literature').count()
        if actual != int(manifest['indexed_chunks']):
            raise ValueError(f'索引片段数不一致：Chroma={actual}，清单={manifest["indexed_chunks"]}')
    return {'papers': len(sources), 'indexed_papers': len(indexed),
            'chunks': int(manifest['indexed_chunks']), 'model': str(model)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--papers', type=Path, required=True)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--min-papers', type=int, default=1000)
    parser.add_argument('--verify-db', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.papers, args.index, args.model, args.min_papers, args.verify_db), ensure_ascii=False))
    except ValueError as error:
        parser.exit(2, f'[ERROR] {error}\n')


if __name__ == '__main__':
    main()
