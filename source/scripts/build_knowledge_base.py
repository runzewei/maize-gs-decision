#!/usr/bin/env python3
"""Incrementally parse literature PDFs and build a persistent BGE-M3/Chroma index."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from decision.rag_corpus import chunks, metadata


def choose_embedding_model(requested: str | None, previous: dict, root: Path) -> str:
    """Reuse an existing index model; otherwise prefer the installed local copy."""
    candidate = requested or previous.get('embedding_model') or str(root/'models/bge-m3')
    local = Path(candidate).expanduser()
    if local.is_dir():
        return str(local.resolve())
    if requested or previous.get('embedding_model'):
        return candidate
    return 'BAAI/bge-m3'


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda:handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def parse_pdf(path: Path, target: Path, parser: str) -> tuple[str, str]:
    if parser in ('auto', 'mineru'):
        from shutil import which
        if which('mineru'):
            result = subprocess.run(['mineru', 'parse', str(path), '--pages', 'all', '-o', str(target)],
                                    capture_output=True, text=True, timeout=1800)
            if result.returncode == 0 and target.is_file() and target.stat().st_size > 100:
                return target.read_text(encoding='utf-8', errors='replace'), 'mineru'
            if parser == 'mineru':
                raise RuntimeError(f'MinerU failed: {result.stderr[-800:]}')
        elif parser == 'mineru':
            raise RuntimeError('mineru CLI not found; install MinerU or choose --parser pymupdf')
    import fitz
    with fitz.open(path) as pdf:
        pages = [page.get_text('text', sort=True) for page in pdf]
    text = '\n\n'.join(f'# Page {i+1}\n{page}' for i, page in enumerate(pages))
    target.write_text(text, encoding='utf-8')
    return text, 'pymupdf'


def main() -> int:
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument('--papers', type=Path, default=ROOT/'knowledge/papers')
    arg.add_argument('--index', type=Path, default=ROOT/'knowledge/vector_db')
    arg.add_argument('--parser', choices=('auto','mineru','pymupdf'), default='pymupdf')
    arg.add_argument('--model', help='本地模型目录或 Hub 模型名；默认沿用现有索引，否则优先 models/bge-m3')
    arg.add_argument('--offline', action='store_true', help='仅使用已下载的本地模型或缓存，不访问 Hugging Face')
    arg.add_argument('--batch-size', type=int, default=32)
    arg.add_argument('--reranker', action='store_true', help='离线预载 BGE 重排序模型；需要 FlagEmbedding')
    arg.add_argument('--limit', type=int, help='只处理前 N 篇，供先行试运行')
    arg.add_argument('--force', action='store_true')
    arg.add_argument('--metadata-tsv', type=Path, help='可选书目信息：source,title,first_author,year,journal,doi,article_type')
    args = arg.parse_args()
    papers = args.papers.resolve(); index = args.index.resolve()
    if not papers.is_dir():
        arg.error(f'文献目录不存在：{papers}')
    if args.batch_size < 1:
        arg.error('--batch-size 必须为正数')
    sources = [p for p in sorted(papers.rglob('*')) if p.is_file() and p.suffix.lower() in ('.pdf','.md','.txt')]
    if args.limit:
        sources = sources[:args.limit]
    if not sources:
        arg.error('没有找到 PDF/Markdown/TXT 文献')
    supplied_metadata = {}
    if args.metadata_tsv:
        with args.metadata_tsv.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle, delimiter='\t'):
                if row.get('source'):
                    supplied_metadata[row['source'].strip()] = row
    try:
        import chromadb
        from sentence_transformers import SentenceTransformer
    except ImportError as error:
        arg.error(f'缺少 RAG 依赖，请安装 requirements-rag.txt：{error}')
    index.mkdir(parents=True, exist_ok=True)
    parsed_dir = ROOT/'knowledge/parsed'; parsed_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = index/'build_manifest.json'
    manifest = json.loads(manifest_file.read_text()) if manifest_file.is_file() else {}
    args.model = choose_embedding_model(args.model, manifest, ROOT)
    if manifest.get('embedding_model') not in (None, args.model) and manifest.get('documents'):
        arg.error('已有索引使用其他嵌入模型；请更换 --index 目录重新建库')
    model_path = Path(args.model).expanduser()
    if (model_path.is_absolute() or args.model.startswith('.')) and not model_path.is_dir():
        arg.error(f'本地模型目录不存在：{model_path}；请先下载完整 BGE-M3 仓库并复制到服务器')
    try:
        model = SentenceTransformer(args.model, local_files_only=args.offline or model_path.is_dir())
    except Exception as error:
        arg.error(f'无法加载嵌入模型 {args.model}：{type(error).__name__}: {error}。服务器不能访问 Hugging Face 时，'
                  '在联网电脑下载完整 BAAI/bge-m3 模型目录，复制到服务器后用 --model /绝对路径 --offline')
    reranker_name = manifest.get('reranker_model', '')
    if args.reranker:
        from FlagEmbedding import FlagReranker
        FlagReranker('BAAI/bge-reranker-v2-m3', use_fp16=False)
        reranker_name = 'BAAI/bge-reranker-v2-m3'
    db = chromadb.PersistentClient(path=str(index))
    collection = db.get_or_create_collection('maize_literature', metadata={'hnsw:space':'cosine'})
    previous = manifest.get('documents', {})
    audited = []
    for number, source in enumerate(sources, 1):
        relative = source.relative_to(papers).as_posix()
        digest = file_sha256(source)
        if not args.force and previous.get(relative, {}).get('sha256') == digest:
            continue
        parsed_file = parsed_dir/(hashlib.sha256(relative.encode()).hexdigest()[:20]+'.md')
        try:
            if source.suffix.lower() == '.pdf':
                text, parser_used = parse_pdf(source, parsed_file, args.parser)
            else:
                text = source.read_text(encoding='utf-8-sig', errors='replace')
                parsed_file.write_text(text, encoding='utf-8')
                parser_used = 'original_text'
            pieces = chunks(text)
            if not pieces:
                raise ValueError('提取后没有可用的正文段落')
            old = collection.get(where={'source': relative}, include=[])
            if old['ids']:
                collection.delete(ids=old['ids'])
            base = metadata(text, source)
            base.update({key: value.strip() for key, value in supplied_metadata.get(relative, {}).items()
                         if key in base and value and value.strip()})
            for offset in range(0, len(pieces), args.batch_size):
                batch = pieces[offset:offset+args.batch_size]
                documents = [str(item['text']) for item in batch]
                vectors = model.encode(documents, batch_size=args.batch_size, normalize_embeddings=True, show_progress_bar=False)
                collection.upsert(ids=[hashlib.sha256(f'{relative}:{offset+i}'.encode()).hexdigest() for i in range(len(batch))],
                                  documents=documents, embeddings=vectors.tolist(),
                                  metadatas=[dict(base, source=relative, section=str(item['section']),
                                                  is_abstract=bool(item['is_abstract']), parser=parser_used)
                                             for item in batch])
            previous[relative] = {'sha256':digest, 'chunks':len(pieces), 'parser':parser_used}
            audited.append({'source':relative,'status':'indexed','chunks':len(pieces),'parser':parser_used})
            print(f'[{number}/{len(sources)}] {relative}: {len(pieces)} chunks ({parser_used})', flush=True)
        except Exception as error:
            audited.append({'source':relative,'status':'failed','error':f'{type(error).__name__}: {error}'})
            print(f'[WARN] {relative}: {type(error).__name__}: {error}', file=sys.stderr, flush=True)
        manifest_file.write_text(json.dumps({'embedding_model':args.model,'reranker_model':reranker_name,'documents':previous,
                                             'indexed_documents':len(previous),'indexed_chunks':collection.count()},
                                            ensure_ascii=False, indent=2), encoding='utf-8')
    manifest_file.write_text(json.dumps({'embedding_model':args.model,'reranker_model':reranker_name,
                                         'documents':previous,'indexed_documents':len(previous),
                                         'indexed_chunks':collection.count()}, ensure_ascii=False, indent=2), encoding='utf-8')
    (index/'last_build_audit.json').write_text(json.dumps(audited,ensure_ascii=False,indent=2), encoding='utf-8')
    print(json.dumps({'papers_found':len(sources),'indexed_documents':len(previous),
                      'indexed_chunks':collection.count(),'failed_this_run':sum(x['status']=='failed' for x in audited)},ensure_ascii=False))
    return 0 if not any(x['status']=='failed' for x in audited) else 1

if __name__ == '__main__':
    raise SystemExit(main())
