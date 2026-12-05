"""Copy a quiescent index for Docker validation without opening the original DB."""
import json
import shutil
import tempfile
from pathlib import Path


def copy_index(source: Path, destination: Path) -> None:
    if destination.exists():
        raise SystemExit(f"目标已存在，不覆盖：{destination}。已有副本可直接用于下一步；本脚本不会自动更新它。")
    for name in ("chroma.sqlite3", "build_manifest.json"):
        if not (source / name).is_file():
            raise SystemExit(f"缺少源文件：{source / name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    required = sum(p.stat().st_size for p in source.rglob("*") if p.is_file())
    if shutil.disk_usage(destination.parent).free < required + 512 * 1024**2:
        raise SystemExit("可用空间不足以复制索引并保留 512 MiB 余量")
    staging = Path(tempfile.mkdtemp(prefix=".copy-", dir=destination.parent))
    try:
        print(f"复制 {required / 1024**3:.2f} GiB: {source} -> {destination}", flush=True)
        shutil.copytree(source, staging / "index")
        (staging / "index" / ".docker-copy.json").write_text(
            json.dumps({"source": str(source.resolve()), "purpose": "RAG validation copy"}),
            encoding="utf-8",
        )
        (staging / "index").rename(destination)
    finally:
        shutil.rmtree(staging)
    print("PASS: 索引副本已准备，原库未打开或修改。", flush=True)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    copy_index(root / "knowledge/vector_db", root / ".docker-rag/vector_db")
