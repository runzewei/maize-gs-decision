"""Conversation rerun identities around the unchanged scientific launcher."""
import re
from pathlib import Path


def specification(root, selection, stages, controls=None, force=False, *, run_instance=None, threads=8):
    from decision.submission import specification as scientific_specification
    from decision.dashboard import read_json
    from decision.task_identity import DuplicateTask, fingerprint, status

    args, target = scientific_specification(root, selection, stages, controls, force)
    if not force or not run_instance:
        return args, target
    if not isinstance(run_instance,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',run_instance):
        raise ValueError('新运行编号无效')
    prefix = target.name.rsplit('__',1)[0]
    target = Path(root)/'runs'/(prefix+'__'+run_instance)
    previous = read_json(target/'task_fingerprint.json')
    if previous:
        identity, _ = fingerprint(root,selection,stages,threads)
        if previous.get('fingerprint') != identity:
            run_instance += '_'+identity[:12]
            target = Path(root)/'runs'/(prefix+'__'+run_instance)
            previous = read_json(target/'task_fingerprint.json')
        if previous and previous.get('fingerprint') == identity:
            progress = status(target, stages)
            if progress in ('completed','running'):
                raise DuplicateTask(target, progress)
    args[args.index('--run-instance')+1] = run_instance
    args[args.index('--run-dir')+1] = str(target)
    return args, target
