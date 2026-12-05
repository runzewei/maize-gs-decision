"""Freeze run inputs before any atomic batch supplement changes their source."""
import os,shutil,uuid,fcntl
from pathlib import Path

def _link_or_copy(source,dest):
    try:os.link(source,dest)
    except OSError:shutil.copy2(source,dest)
    return dest

def freeze(root,run,locked=False):
    root,run=Path(root),Path(run);target=run/'00_input'
    if not locked:
        with (root/'input-revision.lock').open('a+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            return freeze(root,run,locked=True)
    if target.exists() and not target.is_symlink():return
    staged=run/('.inputs-'+uuid.uuid4().hex)
    try:
        shutil.copytree(root/'00_input',staged,copy_function=_link_or_copy)
        if target.is_symlink():target.unlink()
        staged.replace(target)
    finally:
        if staged.exists():shutil.rmtree(staged)

def preserve_runs(root):
    from decision.job_control import inspect_job
    from decision.libraries import recent_jobs
    runs=[p for p in (Path(root)/'runs').glob('*') if p.is_dir() and not p.is_symlink()]
    if any(inspect_job(p).get('active') for p in runs) or any(j.get('status') in ('queued','running') for j in recent_jobs(Path(root),10000)):
        raise ValueError('已有分析正在使用输入，请待其完成后追加批次数据；不会改变运行中的输入')
    for run in runs:
        if (run/'00_input').is_symlink():freeze(root,run,locked=True)
