"""Verify bundled resources, or seed an empty writable workspace safely."""
import argparse
import fcntl
import hashlib
import json
import shutil
import tempfile
from pathlib import Path


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def verify(bundle):
    manifest = json.loads((bundle / "resource_manifest.json").read_text())
    for name, expected in manifest["files"].items():
        path = bundle / name
        if not path.is_file() or path.stat().st_size != expected["bytes"] or digest(path) != expected["sha256"]:
            raise RuntimeError(f"资源校验失败：{name}")
    print(f"PASS: {len(manifest['files'])} bundled resources verified", flush=True)


def initialize(bundle, home, data):
    if not (bundle / "resource_manifest.json").is_file():
        raise RuntimeError("镜像缺少资源清单")
    home.mkdir(parents=True, exist_ok=True)
    with (home / ".resource-init.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        for path in (data / "00_input", data / "runs", data / "results", home / "conversations", home / "vector_db"):
            path.mkdir(parents=True, exist_ok=True)
        for name in ("reference", "prior"):
            target = data / "00_input" / name
            expected = bundle / name
            if target.is_symlink() and target.resolve() == expected.resolve():
                continue
            if target.exists() or target.is_symlink():
                raise RuntimeError(f"不替换已有输入资源：{target}；请使用新的空部署目录")
            target.symlink_to(expected, target_is_directory=True)
        destination = home / "vector_db"
        marker = destination / ".maizegs-seed.json"
        if marker.is_file():
            print("保留已有持久化知识库，不覆盖。", flush=True)
            return
        if any(destination.iterdir()):
            raise RuntimeError("知识库目录非空但没有初始化标记，不自动覆盖；请核对部署目录")
        source = bundle / "index"
        required = sum(path.stat().st_size for path in source.rglob("*") if path.is_file())
        if shutil.disk_usage(home).free < required + 256 * 1024**2:
            raise RuntimeError("磁盘余量不足以初始化持久化索引")
        staging = Path(tempfile.mkdtemp(prefix=".seed-", dir=home))
        try:
            print("首次启动：从镜像初始化文献索引……", flush=True)
            shutil.copytree(source, staging / "index")
            # The destination is itself a bind-mount source. Preserve that directory
            # inode and move staged children into it; a partial failure is detected
            # next time rather than silently overwriting anything.
            for child in (staging / "index").iterdir():
                child.rename(destination / child.name)
            manifest = json.loads((bundle / "resource_manifest.json").read_text())
            marker.write_text(json.dumps({"bundle_version": manifest["bundle_version"],
                                          "indexed_documents": manifest["indexed_documents"],
                                          "indexed_chunks": manifest["indexed_chunks"]}))
        finally:
            shutil.rmtree(staging)
        print("PASS: 文献索引初始化完成。", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-bundle", action="store_true")
    args = parser.parse_args()
    try:
        if args.verify_bundle:
            verify(Path("/opt/bundle"))
        else:
            initialize(Path("/opt/bundle"), Path("/workspace/home"), Path("/workspace/data"))
    except (RuntimeError, ValueError, OSError) as exc:
        raise SystemExit(str(exc))
