#!/usr/bin/env python3
"""Check library dependencies; --real exercises an isolated PDF/BGE/Chroma transaction."""
import argparse
import hashlib
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--real', action='store_true')
    args = parser.parse_args()
    from decision import libraries as lib
    from decision.knowledge import vector_search
    missing = [name for name in ('chromadb', 'sentence_transformers', 'fitz')
               if importlib.util.find_spec(name) is None]
    print('Storage:', lib.storage(ROOT), flush=True)
    print('Missing dependencies:', missing, flush=True)
    print('Local BGE-M3:', (ROOT/'models/bge-m3').is_dir(), flush=True)
    if not args.real:
        print('Inventory only; pass --real to test PDF ingestion and retrieval.')
        return 1 if missing else 0
    if missing:
        raise RuntimeError('容器缺少 RAG 依赖，请先确认使用完整 RAG 镜像')
    import fitz
    baseline = ROOT/'knowledge/vector_db/build_manifest.json'
    before = hashlib.sha256(baseline.read_bytes()).hexdigest() if baseline.is_file() else None
    with tempfile.TemporaryDirectory(prefix='maizegs-library-check-') as directory:
        previous = os.environ.get('GS_KNOWLEDGE_DIR')
        os.environ['GS_KNOWLEDGE_DIR'] = directory
        try:
            initial_count = lib.library_totals(ROOT)['documents']
            pdf = fitz.open()
            page = pdf.new_page()
            page.insert_text((40, 60), 'Density tolerance in maize\n\n'+
                             'Genomic selection predicts breeding values.\n'*8)
            content = pdf.tobytes()
            pdf.close()
            doc = lib.stage_upload(ROOT, 'maize-density-check.pdf', BytesIO(content))
            job = lib.submit(ROOT, 'density', [doc], background=False)
            result = lib.build_job(ROOT, job)
            assert result['status'] == 'succeeded', result
            print('PASS: PDF parsed, embedded and published in isolated test storage.', flush=True)
            rows = vector_search('maize density genomic selection', ROOT, library_ids=['density'])
            assert rows and rows[0]['index_version'] == result['version'], rows
            assert 'Page 1' in rows[0]['section'], rows[0]
            print('PASS: real BGE/Chroma retrieval, library/version/page provenance.', flush=True)
            assert lib.library_totals(ROOT)['documents'] == initial_count + 1
            preview = lib.preview_documents(ROOT, 'workspace', [doc])
            assert preview[0]['status'] == 'other_library', preview
            shared = lib.build_job(ROOT, lib.submit(ROOT, 'workspace', [doc], background=False))
            assert shared['status'] == 'succeeded' and shared.get('reused') == 1, shared
            assert lib.library_totals(ROOT)['documents'] == initial_count + 1
            print('PASS: total count, duplicate preview and cross-library vector reuse.', flush=True)
            duplicate = lib.build_job(ROOT, lib.submit(ROOT, 'density', [doc], background=False))
            assert duplicate['added'] == 0 and duplicate['version'] == result['version'], duplicate
            lib.build_job(ROOT, lib.submit(ROOT, 'density', [], remove=[doc['id']], background=False))
            assert not lib.current(ROOT, 'density')['documents']
            lib.rollback(ROOT, 'density', result['version'])
            assert doc['id'] in lib.current(ROOT, 'density')['documents']
            print('PASS: duplicate skip, removal and rollback.', flush=True)
        finally:
            if previous is None:
                os.environ.pop('GS_KNOWLEDGE_DIR', None)
            else:
                os.environ['GS_KNOWLEDGE_DIR'] = previous
    after = hashlib.sha256(baseline.read_bytes()).hexdigest() if baseline.is_file() else None
    assert before == after, '原始 GS 清单被修改'
    print(json.dumps({'status': 'PASS', 'legacy_manifest_unchanged': True,
                      'scope': 'Synthetic PDF only; not retrieval relevance or scientific validation.'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
