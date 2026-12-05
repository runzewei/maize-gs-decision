#!/usr/bin/env python3
"""Restore only scripts from a verified v38.22 installation backup."""
import argparse,json,os,shutil,subprocess,sys,uuid
from pathlib import Path
from install import digest,ensure_idle,workspace_lock,ENTRY_COMMAND

def rollback(root,backup=None):
    root=root.resolve();source=root/'source'
    if not (root/'.maizegs-workspace.json').is_file():raise ValueError('请指定已初始化的工作目录')
    if backup is None:
        pointer=json.loads((root/'.last-maizegs-update.json').read_text())
        if pointer.get('version')!='v38.22':raise ValueError('最近更新不是v38.22，请明确指定对应backup')
        backup=root/pointer['backup']
    backup=Path(backup)
    if not backup.is_absolute():backup=root/backup
    backup=backup.resolve()
    if not backup.is_relative_to((root/'backups').resolve()):raise ValueError('备份不属于当前工作目录')
    metadata=json.loads((backup/'install.json').read_text())
    if metadata.get('version')!='v38.22':raise ValueError('不是v38.22安装备份')
    root_rows=metadata.get('root_files',[])
    for row in root_rows:
        target=root/row['relative'];old=backup/'root'/row['relative']
        if target.is_symlink() or not target.is_file() or digest(target) not in (row['installed_sha256'],row['before_sha256']) or digest(old)!=row['before_sha256']:raise ValueError('部署配置或备份校验失败：'+row['relative'])
    rows=metadata['files'];same=all(digest(root/r['relative'])==r['before_sha256'] for r in root_rows)
    for row in rows:
        dest=source/row['relative'];old=backup/'source'/row['relative']
        if dest.is_symlink() or not dest.resolve().is_relative_to(source.resolve()):raise ValueError('目标脚本路径不安全')
        if row['existed'] and (not old.is_file() or digest(old)!=row['before_sha256']):raise ValueError('备份校验失败：'+row['relative'])
        current=digest(dest) if dest.is_file() else None
        if current not in (row['installed_sha256'],row['before_sha256']):raise ValueError('安装后源码被修改，未覆盖：'+row['relative'])
        same=same and current==row['before_sha256']
    override=root/'compose.override.yaml'
    if metadata.get('override_created') and override.exists() and override.read_text()!=ENTRY_COMMAND:raise ValueError('安装后入口配置被修改，请手动合并，未覆盖')
    if same:print('脚本已恢复，无需重复回滚');return
    ensure_idle(root)
    subprocess.run([sys.executable,str(root/'manage.py'),'stop'],cwd=root,check=True)
    for row in rows:
        dest=source/row['relative']
        if row['existed']:
            temp=dest.with_name(dest.name+'.rollback-'+uuid.uuid4().hex)
            try:shutil.copy2(backup/'source'/row['relative'],temp);os.replace(temp,dest)
            finally:temp.unlink(missing_ok=True)
        else:dest.unlink(missing_ok=True)
    for row in root_rows:shutil.copy2(backup/'root'/row['relative'],root/row['relative'])
    if metadata.get('override_created') and override.exists():override.unlink()
    print('已恢复更新前脚本，数据与会话保留。下一步：python3 manage.py start')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--backup',type=Path);a=p.parse_args()
    try:
        with workspace_lock(a.root.resolve()):rollback(a.root,a.backup)
    except Exception as error:raise SystemExit(str(error))
