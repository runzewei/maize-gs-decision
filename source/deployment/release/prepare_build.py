"""Extract a verified server baseline as an isolated Docker build context."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


def extract_baseline(archive_path: Path, destination: Path, expected_sha256: str):
    if destination.exists():
        raise RuntimeError(f"构建源码目录已存在，不覆盖：{destination}")
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != expected_sha256.lower():
        raise RuntimeError("基线 ZIP 的 SHA256 与预期不一致")
    with ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("基线 ZIP 损坏")
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise RuntimeError("ZIP 存在重复文件名")
        for info in archive.infolist():
            parts = PurePosixPath(info.filename)
            if parts.is_absolute() or ".." in parts.parts or "\\" in info.filename:
                raise RuntimeError(f"非法 ZIP 路径：{info.filename}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError(f"ZIP 不允许符号链接：{info.filename}")
        manifest = json.loads(archive.read("SOURCE_SHA256.json"))
        metadata = json.loads(archive.read("BASELINE_METADATA.json"))
        allowed = set(manifest) | {"SOURCE_SHA256.json", "BASELINE_METADATA.json", "BASELINE_R_PACKAGES.tsv"}
        if set(names) != allowed:
            raise RuntimeError("基线 ZIP 文件集合与清单不一致")
        for name, digest in manifest.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise RuntimeError(f"基线文件校验失败：{name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".extract-", dir=destination.parent))
        try:
            for name in names:
                target = staging / "source" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
                target.chmod(0o644)
            (staging / "source").rename(destination)
        finally:
            shutil.rmtree(staging)
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    # Check the exact previously tested local environment image before extracting.
    with ZipFile(args.archive) as archive:
        metadata = json.loads(archive.read("BASELINE_METADATA.json"))
    tag = metadata["baseline_image_tag"]
    result = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                            text=True, capture_output=True, check=True)
    if result.stdout.strip() != metadata["image_id"]:
        raise SystemExit("本机基线镜像 ID 与基线包记录不一致，停止构建准备")
    extract_baseline(args.archive, directory / ".build/source", args.sha256)
    print("PASS: server baseline source verified and extracted into .build/source")
    print("构建前执行：export GS_BUILD_BASE_IMAGE=" + tag)
