"""Initialize missing image-backed resources and inspect migrated runtime paths."""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import tempfile


def _initialize(bundle,home,data):
    bundle,home,data=map(Path,(bundle,home,data))
    for p in (home/'conversations',home/'vector_db',home/'knowledge',data/'00_input',data/'runs',data/'results',data/'inbox'):p.mkdir(parents=True,exist_ok=True)
    for name in ('reference','prior'):
        target=data/'00_input'/name
        if not target.exists() and not target.is_symlink():target.symlink_to(bundle/name,target_is_directory=True)
        if not target.is_dir():raise ValueError('输入资源不可访问：'+str(target))
    index=home/'vector_db'
    if not any(index.iterdir()):
        source=bundle/'index'
        if not source.is_dir():raise ValueError('镜像缺少初始文献索引')
        required=sum(p.stat().st_size for p in source.rglob('*') if p.is_file())
        if shutil.disk_usage(home).free<required+256*1024*1024:raise ValueError('磁盘空间不足以初始化文献索引')
        stage=Path(tempfile.mkdtemp(prefix='.index-seed-',dir=home))
        try:
            shutil.copytree(source,stage/'index')
            for child in (stage/'index').iterdir():child.rename(index/child.name)
        finally:shutil.rmtree(stage,ignore_errors=True)
    if not (index/'chroma.sqlite3').is_file() or not (index/'build_manifest.json').is_file():
        raise ValueError('知识库索引不完整；不自动覆盖已有文件，请核对 dev-home/vector_db')
    return index


def initialize(bundle,home,data):
    import fcntl
    home=Path(home);home.mkdir(parents=True,exist_ok=True)
    with (home/'.clean-init.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _initialize(bundle,home,data)


def main():
    root=Path('/opt/app');home=Path('/workspace/home');data=Path('/workspace/data')
    initialize(Path('/opt/bundle'),home,data)
    for relative in ('models/bge-m3','knowledge/papers'):
        if not (root/relative).is_dir():raise ValueError('镜像资源不可访问：'+relative)
    missing=[m for m in ('streamlit','pandas','chromadb','sentence_transformers','fitz','langgraph') if importlib.util.find_spec(m) is None]
    if missing:raise ValueError('运行镜像缺少依赖：'+', '.join(missing))
    import sys
    sys.path.insert(0,str(root))
    from pipeline.selection import inventory
    from decision.libraries import library_totals
    cohorts=inventory(root);totals=library_totals(root)
    # Names/content/API keys are excluded from this status output.
    print(json.dumps({'status':'PASS','registered_batches':len(cohorts),'run_directories':sum(p.is_dir() for p in (data/'runs').iterdir()),
                      'library_documents':totals['documents'],'workspace_home':str(home)},ensure_ascii=False))

if __name__=='__main__':
    try:main()
    except (ValueError,OSError) as e:raise SystemExit(str(e))
