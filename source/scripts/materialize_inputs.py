#!/usr/bin/env python3
"""Copy existing 00_input into the project, removing a dependency on external folders."""
from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "00_input"


def inventory(directory: Path) -> tuple[int, int]:
    files = [p for p in directory.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def main() -> int:
    parser = argparse.ArgumentParser(description="将 00_input 复制到本项目，去除对旧目录的依赖")
    parser.add_argument("--source", type=Path, help="原始 00_input 目录；已有符号链接时可省略")
    args = parser.parse_args()
    if DEST.is_dir() and not DEST.is_symlink():
        print(f"00_input 已是项目内的真实目录：{DEST}")
        return 0
    if args.source is None and not DEST.is_symlink():
        parser.error("没有可用的 00_input 符号链接；请提供 --source /path/to/00_input")
    source = (args.source or DEST).resolve()
    if not source.is_dir() or source == DEST:
        parser.error(f"来源目录无效：{source}")
    expected = inventory(source)
    free = shutil.disk_usage(ROOT).free
    if free < expected[1]:
        parser.error(f"项目磁盘可用空间不足：需要至少 {expected[1]} 字节，当前 {free} 字节")
    staged = Path(tempfile.mkdtemp(prefix=".00_input_stage_", dir=ROOT))
    original_link = os.readlink(DEST) if DEST.is_symlink() else None
    try:
        shutil.copytree(source, staged, dirs_exist_ok=True, symlinks=False)
        actual = inventory(staged)
        if actual != expected:
            raise RuntimeError(f"复制校验失败：源文件数/大小 {expected}，目标 {actual}")
        if DEST.is_symlink():
            if DEST.resolve() != source:
                raise RuntimeError("复制期间 00_input 链接目标发生变化")
            DEST.unlink()
        if DEST.exists():
            raise RuntimeError(f"目标已存在，未覆盖：{DEST}")
        try:
            staged.rename(DEST)
        except Exception:
            if original_link is not None and not DEST.exists():
                DEST.symlink_to(original_link)
            raise
    finally:
        if staged.exists():
            shutil.rmtree(staged)
    print(f"已复制 {actual[0]} 个文件、{actual[1]} 字节到 {DEST}；不再依赖 {source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
