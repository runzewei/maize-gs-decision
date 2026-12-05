"""Verify packaged source, mapped paths, and optionally offline RAG."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def verify_source(root: Path):
    manifest = json.loads((root / "SOURCE_SHA256.json").read_text(encoding="utf-8"))
    for name, expected in manifest.items():
        path = root / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"发布源码与基线不一致：{name}")
    print(f"PASS: {len(manifest)} packaged source files match the baseline", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-only", action="store_true")
    parser.add_argument("--rag", action="store_true")
    args = parser.parse_args()
    root = Path("/opt/app")
    verify_source(root)
    if args.source_only:
        return
    for name in ("00_input", "runs", "results", "knowledge/vector_db"):
        path = root / name
        if not path.is_dir() or not os.access(path, os.W_OK):
            raise RuntimeError(f"持久化目录不可写：{path}")
    print("PASS: writable input/output/index paths", flush=True)
    subprocess.run(["Rscript", "/opt/setup/check_gapit.R"], check=True)
    if args.rag:
        sys.path.insert(0, str(root))
        from decision.knowledge import vector_search
        rows = vector_search("What is genomic selection in maize breeding?", root, limit=3, fetch_k=3,
                             queries=["genomic selection maize breeding"])
        if not rows:
            raise RuntimeError("没有返回文献检索结果")
        for number, row in enumerate(rows, 1):
            print(f"[{number}] {row['source']}: {row['text'][:120]}", flush=True)
        print("PASS: offline RAG through packaged application code", flush=True)


if __name__ == "__main__":
    main()
