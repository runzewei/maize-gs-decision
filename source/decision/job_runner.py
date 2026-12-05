"""Supervise one pipeline process and persist its actual exit result."""
import argparse
import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import uuid


def write(path, data):
    temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    folder = args.run_dir.resolve()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('缺少计算命令')
    termination = []
    def requested(signum, frame):
        termination.append(signum)
    signal.signal(signal.SIGTERM, requested)
    signal.signal(signal.SIGINT, requested)
    start = datetime.datetime.now(datetime.timezone.utc).isoformat()
    code = 1
    error = ''
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
        write(folder/'job_process.json', {'supervisor_pid':os.getpid(), 'child_pid':child.pid, 'started_at':start})
        code = child.wait()
    except Exception as exc:
        error = type(exc).__name__+': '+str(exc)
    finally:
        reason = error or (f'收到终止信号 {termination[-1]}' if termination else
                           f'计算进程收到信号 {-code}' if code < 0 else f'计算入口退出码 {code}')
        write(folder/'job_exit.json', {'started_at':start, 'ended_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'exit_code':code, 'signal':termination[-1] if termination else -code if code < 0 else None, 'reason':reason})
    return code if code >= 0 else 128-code


if __name__ == '__main__':
    raise SystemExit(main())
