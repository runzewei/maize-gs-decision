#!/usr/bin/env python3
"""Build a compact source release without inputs, results, or legacy archives."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "release/maize_gs_decision_source_v1.6.18.zip"
INCLUDE = ["README.md", ".dockerignore", "environment.yml", "requirements-ui.txt", "requirements-rag.txt", "run.py", "config", "decision", "deployment", "docs", "knowledge", "pipeline", "scripts", "tests"]

files = []
for item in INCLUDE:
    path = ROOT / item
    files.extend(sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path])
files = [p for p in files if "__pycache__" not in p.parts and p.suffix != ".pyc"
         and not any(part in {"papers", "parsed", "vector_db", "managed", "certs"} for part in p.relative_to(ROOT).parts)
         and p.name != '.env']
frozen = json.loads((ROOT / 'config/pipeline_frozen_sha256.json').read_text(encoding='utf-8'))
for name, digest in frozen.items():
    if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
        raise SystemExit(f'Frozen pipeline modified: {name}')
manifest = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
(ROOT / "SOURCE_SHA256.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
    for p in files:
        archive.write(p, p.relative_to(ROOT).as_posix())
    archive.write(ROOT / "SOURCE_SHA256.json", "SOURCE_SHA256.json")
print(f"{OUTPUT} ({len(files)} source files)")
