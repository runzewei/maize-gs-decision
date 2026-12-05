"""Apply a hash-guarded literature-library patch to development source only."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def merge_ignore(content):
    """Preserve local rules byte-for-byte; make the generated-data rule last.

    A later !knowledge/** can override an earlier exclusion, so checking for
    the rule anywhere in the file is insufficient. Repeated application is a no-op.
    """
    rule = b'/knowledge/managed/'
    lines = [line.strip() for line in content.splitlines()
             if line.strip() and not line.lstrip().startswith(b'#')]
    if lines and lines[-1] == rule:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    separator = b'' if not content or content.endswith(b'\n') else newline
    return content + separator + newline + b'# MaizeGS generated literature data' + newline + rule + newline


def apply(source, kit, check=False):
    source = source.resolve()
    if not (source/'run.py').is_file() or source.name != 'source':
        raise ValueError('请指定 maizegs-development/source；不直接更新原始项目')
    entries = json.loads((kit/'update_manifest.json').read_text())
    changed, contents, conflicts = [], {}, []
    for name, record in entries.items():
        relative = Path(name)
        target, payload = source/relative, kit/'payload'/relative
        if relative.is_absolute() or '..' in relative.parts or not target.resolve().is_relative_to(source):
            raise ValueError('非法更新路径：'+name)
        if digest(payload) != record['new_sha256']:
            raise ValueError('更新包文件校验失败：'+name)
        if name in {'.gitignore', '.dockerignore'}:
            if target.is_symlink():
                raise ValueError('忽略规则文件是符号链接，请先核对：'+name)
            original = target.read_bytes() if target.is_file() else b''
            content = merge_ignore(original)
        else:
            allowed = [record['old_sha256'], record['new_sha256'], *record.get('previous_sha256', [])]
            if digest(target) not in allowed:
                conflicts.append(f'{name} (当前 SHA256: {digest(target) or "文件不存在"})')
            content = payload.read_bytes()
        contents[name] = content
        if not target.is_file() or target.read_bytes() != content:
            changed.append(name)
    if conflicts:
        raise ValueError('源码与预期版本不一致，未写入任何文件：\n'+ '\n'.join(conflicts)+
                         '\n请保留文件并核对，不能强制覆盖。')
    if check or not changed:
        print(f'PASS: 校验通过，待更新 {len(changed)} 个文件；未写入源码。')
        return
    backup = source.parent/'.source-backups'/('knowledge-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(parents=True)
    existing = []
    for name in changed:
        if (source/name).is_file():
            target = backup/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source/name, target)
            existing.append(name)
    (backup/'changes.json').write_text(json.dumps({'changed':changed, 'existing':existing}, indent=2))
    try:
        for name in changed:
            target = source/name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name+'.knowledge-update.tmp')
            temporary.write_bytes(contents[name])
            temporary.replace(target)
    except Exception:
        for name in changed:
            if name in existing:
                shutil.copy2(backup/name, source/name)
            else:
                (source/name).unlink(missing_ok=True)
            target = source/name
            target.with_name(target.name+'.knowledge-update.tmp').unlink(missing_ok=True)
        raise
    print(f'PASS: 更新 {len(changed)} 个文件。源码备份：{backup}')
    print('未修改 dev-home、dev-data、原始项目或已发布镜像。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    apply(args.source, Path(__file__).resolve().parent, args.check)
