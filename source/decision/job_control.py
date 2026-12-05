"""Inspect and stop only a verified launcher process owned by this run."""
from __future__ import annotations

import fcntl
import json
import os
import signal
import sys
import time
from pathlib import Path


def process_start_ticks(pid: int) -> int | None:
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return int(fields[19])  # Linux field 22, after pid and parenthesized comm.
    except (OSError, ValueError, IndexError):
        return None


def _verified_pid(folder: Path) -> int | None:
    try:
        record = json.loads((folder/'ui_job.json').read_text(encoding='utf-8'))
        pid = int(record['pid'])
        command = record['command']
        if pid <= 1 or not isinstance(command, list) or len(command) < 3:
            return None
        root = folder.parents[1]
        legacy = Path(command[1]).resolve() == (root/'run.py').resolve() and command[2] == 'run'
        supervised = Path(command[1]).resolve() == (root/'decision/job_runner.py').resolve() and '--run-dir' in command and Path(command[command.index('--run-dir')+1]).resolve() == folder.resolve()
        if not (legacy or supervised):
            return None
        if record.get('process_start_ticks') is not None and int(record['process_start_ticks']) != process_start_ticks(pid):
            return None
        actual = (Path(f'/proc/{pid}/cmdline').read_bytes().rstrip(b'\0').decode('utf-8', 'replace').split('\0'))
        if actual != command or os.getpgid(pid) != pid:
            return None
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
        return None if state == 'Z' else pid
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _locked(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    with path.open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def inspect_job(folder: Path) -> dict:
    from decision.run_paths import launcher_directory, output_directory
    owner = launcher_directory(folder)
    output = output_directory(owner)
    pid = _verified_pid(owner) if sys.platform == 'linux' else None
    locked = any(_locked(base/name) for base in {owner, output} for name in ('.ui_launch.lock', '.run.lock'))
    logs = [path for path in (owner/'launcher.log',) if path.is_file()]
    log_age = round(time.time()-max(path.stat().st_mtime for path in logs)) if logs else None
    return {'pid': pid, 'active': bool(pid or locked), 'lock_held': locked,
            'unverified_lock': bool(locked and not pid), 'log_age_seconds': log_age}


def stop_job(folder: Path, *, force: bool = False) -> dict:
    if sys.platform != 'linux':
        raise RuntimeError('停止任务仅支持 Linux 服务器')
    status = inspect_job(folder)
    pid = status['pid']
    if pid is None:
        raise RuntimeError('无法核实该运行的主进程 PID；请由管理员检查进程与锁，不能向不明进程发送信号')
    if folder.is_symlink() or folder.parent.name != 'runs':
        raise ValueError('运行目录不合法')
    # The launcher starts a fresh session, so this group contains only this job.
    os.killpg(pid, signal.SIGKILL if force else signal.SIGTERM)
    return inspect_job(folder)


def reconcile_interrupted(folder: Path) -> bool:
    """Replace stale running labels only after all run locks have been released."""
    if inspect_job(folder)['active']:
        return False
    from decision.run_paths import output_directory, launcher_directory
    owner = launcher_directory(folder)
    folder = output_directory(owner)
    try:
        terminal = json.loads((owner/'job_exit.json').read_text())
    except (OSError, ValueError):
        terminal = {}
    changed = False
    for path in (folder/'results/.state').glob('*.json'):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
            if record.get('status') != 'running':
                continue
            record.update(status='interrupted', ended_at=time.strftime('%Y-%m-%dT%H:%M:%S'),
                          reason=terminal.get('reason') or '未检测到任务进程，终止原因未记录',
                          exit_code=terminal.get('exit_code'), signal=terminal.get('signal'))
            temporary = path.with_suffix('.json.tmp')
            temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(path)
            changed = True
        except (OSError, ValueError):
            continue
    return changed
