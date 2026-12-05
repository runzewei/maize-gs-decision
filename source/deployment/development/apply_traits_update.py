"""Apply this specific update to an existing P0 development source, with preimage checks."""
import argparse
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def apply(source, kit):
    source = source.resolve()
    if not (source/'run.py').is_file():
        raise ValueError('source 必须是已有开发环境的 source 目录')
    records = json.loads((kit/'update_manifest.json').read_text())
    changed = []
    for name, record in records.items():
        target, payload = source/name, kit/'payload'/name
        if not target.resolve().is_relative_to(source) or digest(payload) != record['new_sha256']:
            raise ValueError('更新包校验或目标路径检查失败：'+name)
        actual = digest(target)
        if actual not in (record['old_sha256'], record['new_sha256']):
            raise ValueError('源码已被修改，停止更新且未写入任何文件：'+name)
        if actual != record['new_sha256']:
            changed.append(name)
    if not changed:
        print('PASS: 本更新已应用，无需重复写入。')
        return
    backup = source.parent/'.source-backups'/('custom-traits-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(parents=True)
    existing = []
    for name in changed:
        target = source/name
        if target.is_file():
            saved = backup/name
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
            existing.append(name)
    (backup/'changes.json').write_text(json.dumps({'changed':changed,'existing':existing}, indent=2))
    try:
        for name in changed:
            target = source/name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name+'.traits-update.tmp')
            temporary.write_bytes((kit/'payload'/name).read_bytes())
            temporary.replace(target)
    except Exception:
        for name in changed:
            target = source/name
            if name in existing:
                shutil.copy2(backup/name, target)
            else:
                target.unlink(missing_ok=True)
        raise
    print(f'PASS: {len(changed)} 个文件更新成功。备份：{backup}')
    print('未修改 dev-data、dev-home、原始项目或已发布镜像。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    apply(args.source, Path(__file__).resolve().parent)
