"""Delete only finished, old per-user runs and unreferenced user uploads."""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import re
import shutil
from contextlib import ExitStack
from pathlib import Path

RUN_NAME = re.compile(r'^[A-Za-z0-9_.-]+$')
DAY = 24 * 60 * 60


def _managed_run(root: Path, name: str) -> Path:
    if not RUN_NAME.fullmatch(name):
        raise ValueError('运行名称无效')
    runs = root / 'runs'
    if runs.is_symlink():
        raise ValueError('运行目录不能是软链接')
    folder = runs / name
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('运行目录不存在或不是普通目录')
    if not ((folder / 'selection.json').is_file() or (folder / 'ui_job.json').is_file()):
        raise ValueError('该目录不是平台登记的运行')
    return folder


def _age_anchor(folder: Path) -> float:
    candidates = [folder / 'selection.json', folder / 'ui_job.json', folder / 'launcher.log']
    candidates.extend((folder / 'results/.state').glob('*.json'))
    observed = [path.stat().st_mtime for path in candidates if path.exists()]
    return max(observed) if observed else folder.stat().st_mtime


def _finished_and_unlocked(folder: Path, stack: ExitStack) -> bool:
    for name in ('.ui_launch.lock', '.run.lock'):
        lock = folder / name
        if lock.is_symlink():
            return False
        handle = stack.enter_context(lock.open('a+'))
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def delete_run(root: Path, name: str, *, older_than_days: int | None = None,
               now: float | None = None, dry_run: bool = False) -> bool:
    """Return False when a task is active or not yet old enough."""
    folder = _managed_run(root, name)
    if older_than_days is not None:
        if older_than_days < 1:
            raise ValueError('保留天数必须大于 0')
        current = now if now is not None else dt.datetime.now(dt.timezone.utc).timestamp()
        if current - _age_anchor(folder) < older_than_days * DAY:
            return False
    with ExitStack() as stack:
        if not _finished_and_unlocked(folder, stack):
            return False
        if not dry_run:
            shutil.rmtree(folder)
    return True


def prune_runs(root: Path, *, days: int = 30, now: float | None = None,
               dry_run: bool = False) -> list[str]:
    runs = root / 'runs'
    if not runs.is_dir() or runs.is_symlink():
        return []
    removed = []
    for folder in sorted(runs.iterdir()):
        try:
            if delete_run(root, folder.name, older_than_days=days, now=now, dry_run=dry_run):
                removed.append(folder.name)
        except (OSError, ValueError):
            continue
    return removed


def _referenced_batches(root: Path) -> set[str]:
    referenced = set()
    runs = root / 'runs'
    if not runs.is_dir() or runs.is_symlink():
        return referenced
    for folder in runs.iterdir():
        selection = folder / 'selection.json'
        if folder.is_symlink() or not selection.is_file():
            continue
        try:
            record = json.loads(selection.read_text(encoding='utf-8'))
            referenced.update(str(value) for value in record.get('batches', []))
            if record.get('train_batch'):
                referenced.add(str(record['train_batch']))
            referenced.update(str(value) for value in record.get('prediction_batches', []))
        except (OSError, ValueError):
            continue
    return referenced


def upload_blockers(root: Path, name: str, *, allow_unmarked: bool = False) -> list[str]:
    """Explain why one uploaded cohort cannot be removed from this workspace."""
    if not RUN_NAME.fullmatch(name):
        raise ValueError('批次名称无效')
    base = root / '00_input'
    phenotype = base / 'phenotype'
    audit = phenotype / name / 'upload_audit.json'
    parents = [base, phenotype, base / 'genotype', base / 'genotype/offspring_common',
               base / 'environment', base / 'environment/daily']
    targets = [phenotype / name, base / 'genotype/offspring_common' / name,
               base / 'environment/daily' / name]
    if any(path.is_symlink() for path in [*parents, *targets, audit]):
        raise ValueError('批次路径包含软链接，不能从网页删除')
    if audit.is_file():
        try:
            record = json.loads(audit.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ValueError('上传审计记录无法读取') from error
        if record.get('batch') != name or record.get('source') != 'user_upload':
            raise ValueError('该批次的上传审计记录不匹配，不能删除')
    elif not allow_unmarked:
        raise ValueError('该批次没有平台上传审计记录；须明确选择旧版批次管理')
    elif not (phenotype / name / 'phenotype_raw.tsv').is_file() or not (base / 'genotype/offspring_common' / name / 'genotype.vcf.gz').is_file():
        raise ValueError('旧版批次缺少完整的表型或基因型文件，不能从网页删除')
    blockers = []
    if name in _referenced_batches(root):
        blockers.append('已有运行引用该批次；先删除相关运行结果')
    for other in phenotype.iterdir():
        other_audit = other / 'upload_audit.json'
        if other.name == name or other.is_symlink() or not other_audit.is_file():
            continue
        try:
            other_record = json.loads(other_audit.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if other_record.get('train_batch') == name:
            blockers.append(f'预测批次 {other.name} 仍依赖此训练批次')
    runs = root / 'runs'
    if runs.is_symlink():
        raise ValueError('运行目录是软链接，不能安全核对引用')
    if runs.is_dir() and not runs.is_symlink():
        for folder in runs.iterdir():
            if folder.is_symlink() or not folder.is_dir():
                continue
            selection = folder / 'selection.json'
            if selection.is_file():
                try:
                    if not isinstance(json.loads(selection.read_text(encoding='utf-8')), dict):
                        raise ValueError('selection.json is not an object')
                except (OSError, ValueError):
                    blockers.append(f'运行 {folder.name} 的引用记录无法读取')
            with ExitStack() as stack:
                if not _finished_and_unlocked(folder, stack):
                    blockers.append('有分析任务正在运行；请任务结束后再删除批次')
                    break
    return blockers


def delete_upload(root: Path, name: str, *, allow_unmarked: bool = False) -> None:
    """Remove one unreferenced cohort; legacy cohorts need an explicit opt-in."""
    blockers = upload_blockers(root, name, allow_unmarked=allow_unmarked)
    if blockers:
        raise ValueError('；'.join(blockers))
    base = root / '00_input'
    for path in (base / 'genotype/offspring_common' / name,
                 base / 'phenotype' / name, base / 'environment/daily' / name):
        if path.is_dir():
            shutil.rmtree(path)


def prune_uploads(root: Path, *, days: int = 30, now: float | None = None,
                  dry_run: bool = False) -> list[str]:
    """Only uploads tagged by this app; preserve seeds and referenced batches."""
    base = root / '00_input'
    if not base.is_dir() or base.is_symlink():
        return []
    runs = root / 'runs'
    if runs.is_dir() and not runs.is_symlink():
        for folder in runs.iterdir():
            if folder.is_symlink() or not folder.is_dir():
                continue
            with ExitStack() as stack:
                if not _finished_and_unlocked(folder, stack):
                    return []
    referenced = _referenced_batches(root)
    phenotype = base / 'phenotype'
    if not phenotype.is_dir() or phenotype.is_symlink():
        return []
    current = now if now is not None else dt.datetime.now(dt.timezone.utc).timestamp()
    records = {}
    all_audits = {}
    for folder in phenotype.iterdir():
        audit = folder / 'upload_audit.json'
        if folder.is_symlink() or not folder.is_dir() or not audit.is_file():
            continue
        try:
            record = json.loads(audit.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if record.get('batch') != folder.name:
            continue
        all_audits[folder.name] = record
        if record.get('source') == 'user_upload':
            records[folder.name] = (record, audit.stat().st_mtime)
    protected = set(referenced)
    # A retained prediction cohort still needs its training cohort.
    for name, record in all_audits.items():
        if name not in records and record.get('train_batch'):
            protected.add(str(record['train_batch']))
    for name, (record, timestamp) in records.items():
        if (name in referenced or current - timestamp < days * DAY) and record.get('train_batch'):
            protected.add(str(record['train_batch']))
    removed = []
    for name, (_, timestamp) in sorted(records.items()):
        if name in protected or current - timestamp < days * DAY:
            continue
        targets = [base / 'genotype/offspring_common' / name,
                   phenotype / name, base / 'environment/daily' / name]
        if any(path.is_symlink() for path in targets):
            continue
        if dry_run:
            removed.append(name)
            continue
        for path in targets:
            if path.is_dir():
                shutil.rmtree(path)
        removed.append(name)
    return removed
