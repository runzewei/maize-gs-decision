"""Freeze server source and running-image metadata, without data or credentials."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
DIRECTORIES = ("config", "decision", "deployment", "docs", "knowledge", "pipeline", "scripts", "tests")
EXCLUDE = {".git", "__pycache__", "papers", "parsed", "vector_db", "managed", "certs", "vendor", "node_modules", ".maizegs_conversations"}
EXTENSIONS = {".py", ".r", ".sh", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt", ".md", ".tsv", ".csv", ".css", ".html", ".js", ".mjs", ".ts", ".tsx", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".bib"}


def command(args: list[str], *, check: bool = True) -> str:
    env = dict(os.environ)
    env.setdefault("GS_UID", str(os.getuid()))
    env.setdefault("GS_GID", str(os.getgid()))
    result = subprocess.run(args, cwd=ROOT, env=env, text=True, capture_output=True, timeout=90)
    if result.returncode and check:
        raise RuntimeError(f"命令失败：{' '.join(args)}\n{result.stderr.strip()}")
    return result.stdout.strip() if result.returncode == 0 else ""


def source_files():
    roots = [ROOT / name for name in DIRECTORIES]
    roots += [p for p in ROOT.iterdir() if p.is_file()]
    paths = set()
    for start in roots:
        if start.is_dir():
            for directory, children, names in os.walk(start, followlinks=False):
                children[:] = [name for name in children if name not in EXCLUDE
                               and not name.startswith(".") and not (Path(directory) / name).is_symlink()]
                paths.update(Path(directory) / name for name in names)
        elif start.is_file():
            paths.add(start)
    for path in sorted(paths):
        name = path.name
        lower = name.lower()
        if path.is_symlink() or not path.is_file():
            continue
        if name.startswith(".") and name not in {".gitignore", ".dockerignore", ".env.example"}:
            continue
        if lower in {"credentials.json", "secrets.json", "token.json", "config.local.json"}:
            continue
        if any(word in lower for word in ("private_key", "credentials", "service-account")):
            continue
        if path.suffix.lower() not in EXTENSIONS and not name.startswith("Dockerfile") and name not in {".gitignore", ".dockerignore", ".env.example", "Makefile", "LICENSE"}:
            continue
        # Exclude old hash lists: the archive receives a fresh self-contained one.
        if path == ROOT / "SOURCE_SHA256.json":
            continue
        if path.stat().st_size > 64 * 1024**2:
            raise RuntimeError(f"源码白名单中出现超过 64 MiB 的文件，请先检查：{path}")
        yield path


def freeze(label: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,79}", label):
        raise RuntimeError("label 只能包含小写字母、数字、点、下划线和连字符")
    output = ROOT / "release" / f"{label}.zip"
    if output.exists():
        raise RuntimeError(f"基线包已存在，不覆盖：{output}")

    # Preserve the existing scientific source gate. Do not update its hashes.
    print(command([sys.executable, "scripts/verify_frozen.py"]), flush=True)
    ids = command(["docker", "compose", "-f", "compose.rag.yaml", "ps", "-q", "app"]).splitlines()
    if len(ids) != 1:
        raise RuntimeError("需要恰好一个正在运行的开发网页容器；请先检查 compose.rag.yaml 的 ps")
    container = ids[0]
    image_id = command(["docker", "inspect", "--format", "{{.Image}}", container])
    image_name = command(["docker", "inspect", "--format", "{{.Config.Image}}", container])
    if image_name != "maizegs-dev:0.3-rag":
        raise RuntimeError(f"运行中的镜像是 {image_name}，预期为 maizegs-dev:0.3-rag，请先核对")
    baseline_tag = f"maizegs-dev:{label}"
    if command(["docker", "image", "inspect", baseline_tag, "--format", "{{.Id}}"], check=False):
        raise RuntimeError(f"镜像基线标签已存在，不覆盖：{baseline_tag}")
    # Versions only: do not collect container environment variables or pip URLs.
    version_code = 'import importlib.metadata as m,json; print(json.dumps(sorted([(d.metadata.get("Name", ""), d.version) for d in m.distributions()])))'
    packages = json.loads(command(["docker", "exec", container, "python", "-c", version_code]))
    r_code = 'cat(paste(capture.output(write.table(installed.packages()[,c("Package","Version")],row.names=FALSE,sep="\\t")),collapse="\\n"))'
    r_packages = command(["docker", "exec", container, "Rscript", "-e", r_code])
    metadata = {
        "label": label,
        "created_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
        "source_root": str(ROOT),
        "container_image_name": image_name,
        "image_id": image_id,
        "baseline_image_tag": baseline_tag,
        "git_commit": command(["git", "rev-parse", "HEAD"], check=False),
        "python_distributions": packages,
        "scope": "Source and version metadata; no inputs, outputs, models, papers, vector database or container environment variables.",
        "validation": "Existing analysis source hash check passed. This script does not rerun scientific analyses or RAG tests.",
    }
    index_manifest = ROOT / ".docker-rag/vector_db/build_manifest.json"
    if index_manifest.is_file():
        index = json.loads(index_manifest.read_text(encoding="utf-8"))
        metadata["rag_manifest_summary"] = {key: index.get(key) for key in ("embedding_model", "indexed_documents", "indexed_chunks")}

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".zip.partial")
    if temporary.exists():
        raise RuntimeError(f"发现之前未完成的输出，请先检查：{temporary}")
    manifest = {}
    try:
        with ZipFile(temporary, "x", ZIP_DEFLATED) as archive:
            for path in source_files():
                relative = path.relative_to(ROOT).as_posix()
                content = path.read_bytes()
                manifest[relative] = hashlib.sha256(content).hexdigest()
                archive.writestr(relative, content)
            frozen = json.loads((ROOT / "config/pipeline_frozen_sha256.json").read_text())
            for relative, expected in frozen.items():
                if manifest.get(relative) != expected:
                    raise RuntimeError(f"打包期间源码发生变化或缺失：{relative}")
            archive.writestr("BASELINE_METADATA.json", json.dumps(metadata, ensure_ascii=False, indent=2))
            archive.writestr("BASELINE_R_PACKAGES.tsv", r_packages + "\n")
            archive.writestr("SOURCE_SHA256.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("ZIP 完整性检查失败")
        command(["docker", "tag", image_id, baseline_tag])
        temporary.rename(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"PASS: {len(manifest)} source files", flush=True)
    print(f"基线镜像标签：{baseline_tag}", flush=True)
    print(f"基线源码包：{output}", flush=True)
    print(f"包 SHA256：{hashlib.sha256(output.read_bytes()).hexdigest()}", flush=True)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    parser.add_argument("--label", default=now.strftime("baseline-%Y%m%d-%H%M%S"))
    arguments = parser.parse_args()
    try:
        freeze(arguments.label)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc))
