"""Create a fresh, resource-independent full-image deployment workspace."""
import os
import shlex
from pathlib import Path


def setup(root):
    env = root / ".env"
    if not env.exists():
        text = (root / ".env.example").read_text()
        text = text.replace("GS_UID=10001", f"GS_UID={os.getuid()}").replace("GS_GID=10001", f"GS_GID={os.getgid()}")
        with env.open("x") as handle:
            handle.write(text)
        env.chmod(0o600)
    config = {}
    for line in env.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, raw = line.partition("=")
        value = shlex.split(raw, comments=True)
        if len(value) != 1:
            raise SystemExit(f"无效配置：{key}")
        config[key.strip()] = value[0]
    if config["GS_UID"] != str(os.getuid()) or config["GS_GID"] != str(os.getgid()):
        raise SystemExit("GS_UID/GS_GID 必须与运行初始化脚本的账号一致")
    def configured(key):
        raw = config[key]
        if "$" in raw or "~" in raw:
            raise SystemExit(f"{key} 请使用明确的相对或绝对路径")
        return (root / raw).resolve()
    home, data = configured("GS_HOME_DIR"), configured("GS_DATA_DIR")
    if home == data:
        raise SystemExit("HOME 和 DATA 不能使用同一个目录")
    for path in (home, home / "conversations", home / "vector_db", data, data / "00_input", data / "runs", data / "results", data / "inbox"):
        path.mkdir(parents=True, exist_ok=True)
    print("PASS: 新部署目录已准备，不依赖旧项目的资源链接。")


if __name__ == "__main__":
    setup(Path(__file__).resolve().parent)
