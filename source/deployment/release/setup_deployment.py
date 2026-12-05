"""Initialize persistent deployment directories, preserving existing configuration."""
import argparse
import os
import shlex
import shutil
import tempfile
from pathlib import Path


def read_env(path: Path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, raw = line.partition("=")
        if not separator:
            raise ValueError(f"无效配置行：{key}")
        value = shlex.split(raw, comments=True)
        if len(value) > 1:
            raise ValueError(f"含空格的值请加引号：{key}")
        values[key.strip()] = value[0] if value else ""
    return values


def resource_link(target: Path, source: Path):
    if target.exists() or target.is_symlink():
        if target.resolve() == source.resolve():
            return
        raise RuntimeError(f"资源目标已存在，不替换：{target}")
    if source.is_dir():
        target.symlink_to(source.resolve(), target_is_directory=True)
        print(f"资源映射：{target} -> {source.resolve()}")
    else:
        target.mkdir()
        print(f"原项目缺少资源目录，暂留空：{target}")


def setup(directory: Path, reuse_project: Path | None = None):
    env_file = directory / ".env"
    if not env_file.exists():
        text = (directory / ".env.example").read_text(encoding="utf-8")
        text = text.replace("GS_UID=10001", f"GS_UID={os.getuid()}")
        text = text.replace("GS_GID=10001", f"GS_GID={os.getgid()}")
        with env_file.open("x", encoding="utf-8") as handle:
            handle.write(text)
        env_file.chmod(0o600)
        print("已创建 .env；API 继续在网页填写。")
    config = read_env(env_file)
    if config.get("GS_UID") != str(os.getuid()) or config.get("GS_GID") != str(os.getgid()):
        raise RuntimeError(".env 的 GS_UID/GS_GID 与当前用户不同，请核对；脚本不自动更改目录所有权")
    def configured(key):
        raw = config[key]
        if not raw or "$" in raw or "~" in raw:
            raise RuntimeError(f"{key} 请填写明确的相对路径或绝对路径，不使用变量或 ~")
        path = Path(raw)
        return (directory / path).resolve() if not path.is_absolute() else path.resolve()
    home, data, resources = (configured(key) for key in ("GS_HOME_DIR", "GS_DATA_DIR", "GS_RESOURCES_DIR"))
    if len({home, data, resources}) != 3:
        raise RuntimeError("HOME、DATA、RESOURCES 必须使用不同目录")
    for path in (home, data, resources, home / "conversations", data / "00_input", data / "runs", data / "results", data / "inbox"):
        path.mkdir(parents=True, exist_ok=True)
        if not os.access(path, os.W_OK):
            raise RuntimeError(f"目录不可写：{path}")
    if reuse_project:
        reuse_project = reuse_project.resolve()
        pairs = {"bge-m3": "models/bge-m3", "papers": "knowledge/papers",
                 "reference": "00_input/reference", "prior": "00_input/prior"}
        for name, relative in pairs.items():
            resource_link(resources / name, reuse_project / relative)
        source = reuse_project / ".docker-rag/vector_db"
        destination = home / "vector_db"
        if destination.exists():
            print(f"保留已有索引目录，不复制或覆盖：{destination}")
        elif (source / "chroma.sqlite3").is_file():
            required = sum(path.stat().st_size for path in source.rglob("*") if path.is_file())
            if shutil.disk_usage(home).free < required + 512 * 1024**2:
                raise RuntimeError("可用空间不足，无法复制向量索引")
            staging = Path(tempfile.mkdtemp(prefix=".index-copy-", dir=home))
            try:
                print("复制发布测试专用索引，请保持原索引没有写入……", flush=True)
                shutil.copytree(source, staging / "index")
                (staging / "index").rename(destination)
            finally:
                shutil.rmtree(staging)
        else:
            destination.mkdir()
            print("未找到已有 Docker 索引，保留空索引目录。")
    else:
        for name in ("bge-m3", "papers", "reference", "prior"):
            (resources / name).mkdir(exist_ok=True)
        (home / "vector_db").mkdir(exist_ok=True)
    print("PASS: deployment directories ready")
    print("数据：", data)
    print("会话与索引：", home)
    print("资源：", resources)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-project", type=Path,
                        help="首次初始化时，复用原项目资源并复制索引；不迁移用户数据")
    args = parser.parse_args()
    try:
        setup(Path(__file__).resolve().parent, args.reuse_project)
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc))
