"""Workspace literature libraries with immutable index releases.

The published GS index is read-only. Managed additions live outside the image.
This module provides workspace scoping, not multi-user authorization.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

LIBRARIES = {'gs': 'GS 方法基础库', 'density': '玉米耐密专题库', 'workspace': '当前工作区文献库'}
CONFIG = {'parser': 'pymupdf-pages-v1', 'chunker': 'rag_corpus-v1', 'max_words': 512,
          'overlap': 50, 'metadata': 'rag_corpus-v1', 'normalization': True}
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_BATCH_BYTES = 500 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat()


def storage(root: Path) -> Path:
    if os.environ.get('GS_KNOWLEDGE_DIR'):
        return Path(os.environ['GS_KNOWLEDGE_DIR']).expanduser().resolve()
    if os.environ.get('GS_CONVERSATION_DIR'):
        return Path(os.environ['GS_CONVERSATION_DIR']).expanduser().resolve().parent / 'knowledge'
    return root.resolve() / 'knowledge' / 'managed'


def _library(library):
    if library not in LIBRARIES:
        raise ValueError('未知知识库')
    return library


def _id(value):
    if not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('非法任务/版本 ID')
    return value


def read_json(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding='utf-8'))


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _lock(base, name):
    base.mkdir(parents=True, exist_ok=True)
    with (base / name).open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('另一个文献任务正在操作，请稍后重试') from error
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def current(root, library):
    return read_json(storage(root) / 'libraries' / _library(library) / 'current.json')


def versions(root, library):
    directory = storage(root) / 'libraries' / _library(library) / 'versions'
    return sorted((read_json(p) for p in directory.glob('*.json')),
                  key=lambda row: row['published_at'], reverse=True)


def catalog(root):
    baseline = read_json(root / 'knowledge/vector_db/build_manifest.json')
    legacy_hashes = {d.get('sha256') for d in baseline.get('documents', {}).values() if d.get('sha256')}
    jobs = recent_jobs(root)
    result = []
    for ident, label in LIBRARIES.items():
        state = current(root, ident)
        managed = state.get('documents', {})
        base_count = int(baseline.get('indexed_documents', len(baseline.get('documents', {})))) if ident == 'gs' else 0
        total = base_count + len(managed) - (len(legacy_hashes & managed.keys()) if ident == 'gs' else 0)
        last = next((job for job in jobs if job['library'] == ident and job['status'] == 'succeeded'), {})
        result.append({'id': ident, 'name': label, 'documents': total,
                       'base_documents': base_count, 'managed_documents': len(managed),
                       'last_added': last.get('added'),
                       'chunks': state.get('indexed_chunks', 0) + (int(baseline.get('indexed_chunks', 0)) if ident == 'gs' else 0),
                       'version': state.get('version', '') or ('bundled' if base_count else ''),
                       'published_at': state.get('published_at', '')})
    return result


def document_inventory(root):
    """Published file identities only; no PDF or vector database is opened."""
    found = {}
    baseline = read_json(root / 'knowledge/vector_db/build_manifest.json')
    for source, doc in baseline.get('documents', {}).items():
        sha = doc.get('sha256')
        key = sha if sha and re.fullmatch(r'[0-9a-f]{64}', sha) else 'legacy:' + source
        found.setdefault(key, []).append({'library': 'gs', 'filename': source, 'kind': 'bundled'})
    # Legacy manifests without per-document identities can report counts only.
    for library in LIBRARIES:
        state = current(root, library)
        for sha, doc in state.get('documents', {}).items():
            found.setdefault(sha, []).append({'library': library, 'filename': doc['filename'],
                                              'kind': 'managed', 'state': state, 'document': doc})
    return found


def library_totals(root):
    rows = catalog(root)
    identities = document_inventory(root)
    # Preserve unknown legacy document counts without claiming they can be deduplicated.
    legacy_known = sum(any(hit['kind'] == 'bundled' for hit in hits) for hits in identities.values())
    unknown = max(0, rows[0]['base_documents'] - legacy_known)
    return {'documents': len(identities) + unknown,
            'memberships': sum(row['documents'] for row in rows),
            'chunks': sum(row['chunks'] for row in rows), 'unknown_identities': unknown}


def preview_documents(root, library, documents):
    _library(library)
    inventory, seen, rows = document_inventory(root), set(), []
    for doc in documents:
        matches = inventory.get(doc['id'], [])
        if doc['id'] in seen:
            status = 'batch_duplicate'
        elif any(hit['library'] == library for hit in matches):
            status = 'already_here'
        elif matches:
            status = 'other_library'
        else:
            status = 'new'
        seen.add(doc['id'])
        rows.append({'id': doc['id'], 'filename': doc['filename'], 'status': status,
                     'libraries': list(dict.fromkeys(hit['library'] for hit in matches))})
    return rows


def folder_batch(root, folder, library, limit=20):
    """Import PDFs from the inbox mount, never arbitrary paths supplied by a browser."""
    allowed = Path(os.getenv('GS_DOCUMENT_IMPORT_ROOT', '/workspace/data/inbox' if Path('/workspace/data/inbox').is_dir()
                             else str(root/'data/inbox'))).resolve()
    candidate = Path(folder).expanduser()
    candidate = (candidate if candidate.is_absolute() else allowed/candidate).resolve()
    if not candidate.is_relative_to(allowed) or not candidate.is_dir():
        raise ValueError('请选择已挂载 inbox 内的文献文件夹：'+str(allowed))
    inventory = document_inventory(root)
    selected, scanned, skipped = [], 0, 0
    for path in sorted(candidate.rglob('*')):
        if path.suffix.lower() != '.pdf' or not path.is_file():
            continue
        if not path.resolve().is_relative_to(allowed):
            raise ValueError('文献软链接指向 inbox 之外，停止导入')
        scanned += 1
        if scanned > 2000:
            break
        with path.open('rb') as handle:
            doc = stage_upload(root, path.name, handle)
        if any(hit['library'] == library for hit in inventory.get(doc['id'], [])) or any(d['id'] == doc['id'] for d in selected):
            skipped += 1
            continue
        selected.append(doc)
        if len(selected) == limit:
            break
    return {'documents': selected, 'scanned': min(scanned, 2000), 'skipped': skipped, 'folder': str(candidate)}


def stage_upload(root, filename, stream):
    """Stream an object to disk; names never determine storage paths or identity."""
    filename = str(filename).replace('\\', '/').rsplit('/', 1)[-1][:200]
    suffix = Path(filename).suffix.lower()
    if suffix not in ('.pdf', '.txt', '.md'):
        raise ValueError('只支持 PDF、TXT、Markdown 文献')
    base = storage(root)
    temporary = base / 'incoming' / (uuid.uuid4().hex + suffix)
    temporary.parent.mkdir(parents=True, exist_ok=True)
    digest, size, prefix = hashlib.sha256(), 0, b''
    try:
        with temporary.open('xb') as handle:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                size += len(block)
                if size > MAX_FILE_BYTES:
                    raise ValueError('单篇文献超过 100 MiB，请缩小文件')
                if not prefix:
                    prefix = block[:1024]
                digest.update(block)
                handle.write(block)
        if not size or (suffix == '.pdf' and b'%PDF-' not in prefix):
            raise ValueError('文件为空或不是有效 PDF 文件头')
        sha = digest.hexdigest()
        target = base / 'objects' / (sha + suffix)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Content-addressed immutable objects; simultaneous duplicates are identical.
        if not target.exists():
            temporary.replace(target)
        return {'id': sha, 'filename': filename, 'suffix': suffix, 'bytes': size}
    finally:
        temporary.unlink(missing_ok=True)


def _job_path(root, ident):
    return storage(root) / 'jobs' / (_id(ident) + '.json')


def _process_token(pid):
    try:
        fields = (Path('/proc') / str(pid) / 'stat').read_text().rsplit(') ', 1)[1].split()
        return '' if fields[0] == 'Z' else fields[19]
    except (OSError, IndexError):
        return ''


def job_status(root, ident):
    row = read_json(_job_path(root, ident))
    if row.get('status') == 'running' and row.get('pid'):
        if row.get('process_token') and _process_token(row['pid']) != row['process_token']:
            return dict(row, status='interrupted', message='后台进程已中断；已发布索引仍保留，可重新提交')
        try:
            os.kill(row['pid'], 0)
        except ProcessLookupError:
            return dict(row, status='interrupted', message='后台进程已退出；可重新提交，已发布索引仍保留')
        except PermissionError:
            pass
    if row.get('status') == 'queued' and row.get('created_at'):
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(row['created_at'])).total_seconds()
        if elapsed > 60:
            return dict(row, status='interrupted', message='任务未成功启动，可重新提交')
    return row


def recent_jobs(root, limit=10):
    paths = sorted((storage(root) / 'jobs').glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    return [job_status(root, path.stem) for path in paths[:limit]]


def submit(root, library, documents, remove=(), background=True):
    """Queue one bounded batch. The UI never loads embedding weights itself."""
    _library(library)
    if not documents and not remove:
        raise ValueError('请选择新增文献或需要移除的文献')
    if len(documents) > 20 or sum(d['bytes'] for d in documents) > MAX_BATCH_BYTES:
        raise ValueError('每次最多 20 篇、合计 500 MiB，请分批更新')
    base = storage(root)
    with _lock(base, 'submit.lock'):
        # One worker per workspace bounds CPU/memory and prevents competing writes.
        if any(row.get('status') in ('queued', 'running') for row in recent_jobs(root, 10000)):
            raise ValueError('已有文献更新任务，请等待完成或检查任务状态')
        known = current(root, library).get('documents', {})
        if set(remove) - set(known):
            raise ValueError('移除列表含不在当前索引中的文献')
        ident = uuid.uuid4().hex
        job = {'id': ident, 'library': library, 'status': 'queued', 'created_at': now(),
               'documents': documents, 'remove': list(remove), 'message': '等待后台处理'}
        _write_json(_job_path(root, ident), job)
        if background:
            try:
                with (base / 'jobs' / (ident + '.log')).open('ab') as log:
                    subprocess.Popen([sys.executable, '-m', 'decision.libraries', '--root', str(root.resolve()),
                                      'worker', ident], cwd=root, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            except Exception as error:
                _write_json(_job_path(root, ident), dict(job, status='failed', message=str(error)))
                raise
        return ident


def _client(root):
    import chromadb
    return chromadb.PersistentClient(path=str(storage(root) / 'chroma'))


def _embedding(root):
    from decision.knowledge import _model
    path = root / 'models' / 'bge-m3'
    if not path.is_dir():
        raise ValueError('缺少本地 models/bge-m3；本功能不自动下载模型')
    return _model(str(path.resolve()))


def _parse(path, target):
    if path.suffix == '.pdf':
        from scripts.build_knowledge_base import parse_pdf
        text, _ = parse_pdf(path, target, 'pymupdf')
    else:
        text = path.read_text(encoding='utf-8-sig')
        target.write_text(text, encoding='utf-8')
    if len(text.strip()) < 80:
        raise ValueError('未提取到足够正文；扫描 PDF 请先进行 OCR')
    return text


def build_job(root, ident):
    """Copy old vectors, embed only new objects, validate, then publish a pointer."""
    from decision.rag_corpus import chunks, metadata
    job = read_json(_job_path(root, ident))
    if job.get('status') != 'queued':
        raise ValueError('任务不存在或已经处理')
    base, collection, db = storage(root), None, None
    try:
        with _lock(base, 'worker.lock'):
            job.update(status='running', pid=os.getpid(), process_token=_process_token(os.getpid()),
                       message='准备索引', started_at=now())
            _write_json(_job_path(root, ident), job)
            library = _library(job['library'])
            old = current(root, library)
            documents = dict(old.get('documents', {}))
            removed = set(job['remove'])
            for key in removed:
                documents.pop(key, None)
            legacy_hashes = set()
            if library == 'gs':
                baseline = read_json(root / 'knowledge' / 'vector_db' / 'build_manifest.json')
                legacy_hashes = {entry.get('sha256') for entry in baseline.get('documents', {}).values()}
            additions = {d['id']: d for d in job['documents']
                         if d['id'] not in documents and d['id'] not in legacy_hashes}
            duplicates = len(job['documents']) - len(additions)
            if not additions and not removed:
                job.update(status='succeeded', message='全部为重复文件，索引未改动', added=0,
                           duplicates=duplicates, version=old.get('version', ''), finished_at=now())
                _write_json(_job_path(root, ident), job)
                return job
            model_path = str((root / 'models' / 'bge-m3').resolve())
            config = dict(CONFIG, embedding_model=model_path)
            if old and old['config'] != config:
                raise ValueError('处理配置或模型位置已变化；请创建新库/迁移索引，不能混用旧向量')
            db = _client(root)
            name = 'lib_' + library + '_' + ident
            collection = db.create_collection(name, metadata={'hnsw:space': 'cosine'})
            if old:
                source = db.get_collection(old['collection'])
                for offset in range(0, source.count(), 256):
                    part = source.get(limit=256, offset=offset, include=['documents', 'metadatas', 'embeddings'])
                    indices = [i for i, meta in enumerate(part['metadatas']) if meta['document_id'] not in removed]
                    if indices:
                        collection.add(ids=[part['ids'][i] for i in indices],
                                       documents=[part['documents'][i] for i in indices],
                                       metadatas=[part['metadatas'][i] for i in indices],
                                       embeddings=[[float(x) for x in part['embeddings'][i]] for i in indices])
            reusable = document_inventory(root)
            model = None
            config_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16]
            parsed = base / 'parsed' / config_hash
            parsed.mkdir(parents=True, exist_ok=True)
            for number, (sha, doc) in enumerate(additions.items(), 1):
                if not re.fullmatch(r'[0-9a-f]{64}', sha) or doc['suffix'] not in ('.pdf', '.md', '.txt'):
                    raise ValueError('非法文献对象')
                path = base / 'objects' / (sha + doc['suffix'])
                if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                    raise ValueError('文献对象哈希校验失败')
                job.update(message=f"处理 {number}/{len(additions)}：{doc['filename']}")
                _write_json(_job_path(root, ident), job)
                reuse = next((hit for hit in reusable.get(sha, [])
                              if hit['kind'] == 'managed' and hit['state']['config'] == config), None)
                if reuse:
                    source = db.get_collection(reuse['state']['collection'])
                    copied = 0
                    while True:
                        part = source.get(where={'document_id': sha}, limit=256, offset=copied,
                                          include=['documents','metadatas','embeddings'])
                        if not part['ids']:
                            break
                        collection.add(ids=part['ids'], documents=part['documents'],
                                       metadatas=[dict(meta, source=doc['filename']) for meta in part['metadatas']],
                                       embeddings=[[float(x) for x in v] for v in part['embeddings']])
                        copied += len(part['ids'])
                    if copied != reuse['document']['chunks']:
                        raise ValueError('已有文献向量与清单不一致，取消复用及发布')
                    documents[sha] = dict(doc, chunks=copied, metadata=reuse['document']['metadata'],
                                          reused_from={'library': reuse['library'], 'version': reuse['state']['version']})
                    job['reused'] = job.get('reused', 0) + 1
                    continue
                cache = parsed / (sha + '.md')
                text = cache.read_text(encoding='utf-8') if cache.is_file() else _parse(path, cache)
                pieces = chunks(text, max_words=CONFIG['max_words'], overlap=CONFIG['overlap'])
                if not pieces:
                    raise ValueError('解析结果没有可索引片段')
                meta = metadata(text, Path(doc['filename']))
                provenance=read_json(storage(root)/'provenance'/(sha+'.json'))
                for field in ('title','year','journal','doi','url','pdf_url'):
                    if provenance.get(field):meta[field]=str(provenance[field])
                if provenance.get('author'):meta['first_author']=provenance['author']
                if provenance:meta['text_kind']='abstract' if provenance.get('import_kind')=='abstract' else 'full_text'

                if model is None:
                    model = _embedding(root)
                for offset in range(0, len(pieces), 16):
                    batch = pieces[offset:offset+16]
                    texts = [str(item['text']) for item in batch]
                    vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()
                    if len(vectors) != len(texts) or any(not v or not all(math.isfinite(x) for x in v) for v in vectors):
                        raise ValueError('嵌入结果无效，取消发布')
                    collection.add(ids=[f'{sha}:{offset+i}' for i in range(len(batch))],
                                   documents=texts, embeddings=vectors,
                                   metadatas=[dict(meta, source=doc['filename'], document_id=sha,
                                                   section=str(item['section']), is_abstract=bool(item['is_abstract']))
                                              for item in batch])
                documents[sha] = dict(doc, chunks=len(pieces), metadata=meta)
            expected = sum(d['chunks'] for d in documents.values())
            if collection.count() != expected:
                raise ValueError('索引片段数与文献清单不一致，取消发布')
            if expected:
                sample = collection.get(limit=1, include=['embeddings'])
                probe = collection.query(query_embeddings=[[float(x) for x in sample['embeddings'][0]]], n_results=1)
                if not probe['ids'] or not probe['ids'][0]:
                    raise ValueError('索引查询检查失败，取消发布')
            release = {'library': library, 'version': ident, 'collection': name, 'published_at': now(),
                       'documents': documents, 'indexed_chunks': expected, 'config': config,
                       'embedding_model': model_path, 'reranker_model': '', 'previous_version': old.get('version', '')}
            directory = base / 'libraries' / library
            _write_json(directory / 'versions' / (ident + '.json'), release)
            # Everything above can fail without changing this reader-visible pointer.
            _write_json(directory / 'current.json', release)
            collection = None  # Published snapshots must never be removed on status-write failure.
            job.update(status='succeeded', message='更新完成，已发布', added=len(additions),
                       removed=len(removed), duplicates=duplicates, version=ident, finished_at=now())
            _write_json(_job_path(root, ident), job)
            return job
    except Exception as error:
        if collection is not None and db is not None:
            db.delete_collection(collection.name)
            (base / 'libraries' / job['library'] / 'versions' / (ident + '.json')).unlink(missing_ok=True)
        job.update(status='failed', message=f'{type(error).__name__}: {error}', finished_at=now())
        _write_json(_job_path(root, ident), job)
        return job


def rollback(root, library, version):
    """Select an existing immutable release, without deleting newer snapshots."""
    base = storage(root)
    with _lock(base, 'submit.lock'), _lock(base, 'worker.lock'):
        if any(row.get('status') in ('queued', 'running') for row in recent_jobs(root, 10000)):
            raise ValueError('更新任务进行中，暂不能回退')
        directory = base / 'libraries' / _library(library)
        release = read_json(directory / 'versions' / (_id(version) + '.json'))
        if release.get('library') != library:
            raise ValueError('找不到该知识库的指定版本')
        if _client(root).get_collection(release['collection']).count() != release['indexed_chunks']:
            raise ValueError('目标版本索引损坏，取消回退')
        _write_json(directory / 'current.json', release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('status')
    worker = sub.add_parser('worker'); worker.add_argument('job')
    add = sub.add_parser('add'); add.add_argument('library', choices=LIBRARIES); add.add_argument('files', nargs='+', type=Path)
    remove = sub.add_parser('remove'); remove.add_argument('library', choices=LIBRARIES); remove.add_argument('ids', nargs='+')
    back = sub.add_parser('rollback'); back.add_argument('library', choices=LIBRARIES); back.add_argument('version')
    args = parser.parse_args()
    if args.command == 'status':
        result = {'storage': str(storage(args.root)), 'libraries': catalog(args.root), 'jobs': recent_jobs(args.root)}
    elif args.command == 'worker':
        result = build_job(args.root, args.job)
    elif args.command in ('add', 'remove'):
        documents = []
        if args.command == 'add':
            for path in args.files:
                with path.open('rb') as handle:
                    documents.append(stage_upload(args.root, path.name, handle))
        ident = submit(args.root, args.library, documents, getattr(args, 'ids', ()), background=False)
        result = build_job(args.root, ident)
    else:
        rollback(args.root, args.library, args.version)
        result = {'status': 'succeeded', 'version': args.version}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get('status') == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
