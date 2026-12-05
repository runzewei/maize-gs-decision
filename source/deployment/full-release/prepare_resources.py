"""Stage a full candidate's resources from the previously audited deployment.

No container changes or uploads. Model/reference hardlinks are read-only build
inputs; the mutable Chroma index is always copied, never hardlinked.
"""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import tempfile
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_env(path):
    config = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, raw = line.partition("=")
        values = shlex.split(raw, comments=True)
        if len(values) != 1:
            raise RuntimeError(f"无效目录配置：{key}")
        config[key.strip()] = values[0]
    return config


def collect(release):
    config = read_env(release / ".env")
    def configured(key, default):
        value = config.get(key, default)
        if "$" in value or "~" in value:
            raise RuntimeError(f"{key} 请改为明确路径后再准备资源")
        return (release / value).resolve()
    resources = configured("GS_RESOURCES_DIR", "./resources")
    home = configured("GS_HOME_DIR", "./maizegs-home")
    model, papers, index = resources / "bge-m3", resources / "papers", home / "vector_db"
    required = [model / name for name in ("modules.json", "config.json", "tokenizer.json")]
    required += [index / name for name in ("build_manifest.json", "chroma.sqlite3")]
    required += [resources / "reference" / name for name in (
        "B73_RefGen_v3.fa", "geno_annotation_v3.gff3",
        "functional_annotation/GENE2GO_RefGen_v3.tsv", "functional_annotation/GENE2KEGG_RefGen_v3.tsv")]
    required += [resources / "prior/mapping/prior_snps_window_10000.tsv"]
    for path in required:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"缺少资源：{path}")
    weights = [model / name for name in ("pytorch_model.bin", "model.safetensors") if (model / name).is_file()]
    if not weights or max(path.stat().st_size for path in weights) < 1_000_000_000:
        raise RuntimeError("BGE-M3 权重不完整")
    paper_files = [p for p in papers.rglob("*") if p.is_file() and p.suffix.lower() in {".pdf", ".txt", ".md"}]
    names = {p.relative_to(papers).as_posix() for p in paper_files}
    manifest = json.loads((index / "build_manifest.json").read_text())
    if names != set(manifest.get("documents", {})) or not names:
        raise RuntimeError("论文集合和索引清单不完全对应，请先核对")
    if int(manifest.get("indexed_chunks", 0)) <= 0:
        raise RuntimeError("索引清单没有有效片段数")
    entries = []
    for directory, children, files in os.walk(model, followlinks=False):
        children[:] = [name for name in children if not name.startswith(".") and name.lower() not in {"onnx", "openvino", "coreml"}]
        for name in files:
            if name.startswith(".") or name.lower() in {"token", "credentials", "credentials.json"}:
                continue
            path = Path(directory) / name
            if path.suffix.lower() in {".json", ".txt", ".model", ".bin", ".safetensors", ".py", ".md"} or name.upper().startswith(("LICENSE", "NOTICE")):
                entries.append((path, "bge-m3/" + path.relative_to(model).as_posix(), False))
    entries += [(path, "papers/" + path.relative_to(papers).as_posix(), False) for path in paper_files]
    entries += [(path, "index/" + path.relative_to(index).as_posix(), True) for path in index.rglob("*")
                if path.is_file() and path.name != ".docker-copy.json" and not path.name.endswith(".lock")]
    entries += [(path, "reference/" + path.relative_to(resources / "reference").as_posix(), False) for path in required
                if path.is_relative_to(resources / "reference")]
    prior = resources / "prior/mapping/prior_snps_window_10000.tsv"
    entries.append((prior, "prior/mapping/prior_snps_window_10000.tsv", False))
    optional = resources / "reference/functional_annotation/KEGG_ID_TO_NAME.tsv"
    if optional.is_file():
        entries.append((optional, "reference/functional_annotation/KEGG_ID_TO_NAME.tsv", False))
    return entries, manifest


def prepare(release, destination):
    if destination.exists():
        raise RuntimeError(f"资源构建目录已存在，不覆盖：{destination}")
    entries, index_manifest = collect(release)
    destination.parent.mkdir(parents=True, exist_ok=True)
    copied_bytes = sum(path.stat().st_size for path, _, mutable in entries if mutable or path.stat().st_dev != destination.parent.stat().st_dev)
    if shutil.disk_usage(destination.parent).free < copied_bytes + 512 * 1024**2:
        raise RuntimeError("空间不足以准备资源（同文件系统的不可变文件优先硬链接）")
    staging = Path(tempfile.mkdtemp(prefix=".resources-", dir=destination.parent))
    try:
        records = {}
        for number, (source, relative, mutable) in enumerate(entries, 1):
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if not mutable:
                try:
                    os.link(source.resolve(), target)
                except OSError:
                    shutil.copyfile(source, target)
            else:
                shutil.copyfile(source, target)
            records[relative] = {"bytes": target.stat().st_size, "sha256": sha256(target)}
            if number == 1 or number % 100 == 0 or number == len(entries):
                print(f"校验资源 {number}/{len(entries)}", flush=True)
        info = {
            "bundle_version": "20261028-v3-initial", "reference_versions": ["v3"],
            "indexed_documents": index_manifest["indexed_documents"], "indexed_chunks": index_manifest["indexed_chunks"],
            "distribution_review": "Article/source redistribution terms have not been checked by this script.",
            "files": records,
        }
        (staging / "resource_manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=2))
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(f"PASS: {len(entries)} 资源文件，总计 {sum(r['bytes'] for r in records.values()) / 1024**3:.2f} GiB")
    print("已准备本地构建输入；未修改旧资源，未上传 Docker Hub。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-release", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(args.from_release.resolve(), Path(__file__).resolve().parent / ".resource-context")
    except (RuntimeError, ValueError, OSError) as exc:
        raise SystemExit(str(exc))
