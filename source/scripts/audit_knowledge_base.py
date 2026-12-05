#!/usr/bin/env python3
"""Compare imported literature with the persistent index manifest."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
papers = ROOT / 'knowledge/papers'
manifest_path = ROOT / 'knowledge/vector_db/build_manifest.json'
audit_path = ROOT / 'knowledge/vector_db/last_build_audit.json'
sources = {p.relative_to(papers).as_posix() for p in papers.rglob('*')
           if p.is_file() and p.suffix.lower() in ('.pdf', '.md', '.txt')} if papers.is_dir() else set()
manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.is_file() else {}
indexed = set(manifest.get('documents', {}))
last = json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.is_file() else []
failed = [row for row in last if row.get('status') == 'failed']
missing = sorted(sources - indexed)
gs_terms = ('genomic_selection', 'genomic selection', 'genomic_prediction', 'genomic prediction',
            '基因组选择', '基因组预测')
gs_files = [name for name in sorted(sources) if any(term in name.lower() for term in gs_terms)]
report = {
    'source_documents': len(sources),
    'indexed_documents': len(indexed & sources),
    'indexed_chunks': manifest.get('indexed_chunks', 0),
    'not_indexed_count': len(missing),
    'not_indexed_examples': missing[:20],
    'failed_last_build': failed[:20],
    'gs_title_matches': len(gs_files),
    'gs_title_examples': gs_files[:20],
    'gs_title_not_indexed': [name for name in gs_files if name not in indexed][:20],
}
print(json.dumps(report, ensure_ascii=False, indent=2))
