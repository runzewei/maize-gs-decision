#!/usr/bin/env python3
"""Export this initialized workspace for migration, with optional runtime image."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile
import stat
import os
import hashlib

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--include-image',action='store_true')
    args=parser.parse_args()
    root=args.root.expanduser().resolve()
    if not (root/'.maizegs-workspace.json').is_file():
        parser.error('请先初始化工作区，再导出已有数据')
    output=args.output.expanduser().resolve()
    if output.exists():parser.error('输出文件已存在，请使用另一个名称')
    config=json.loads(subprocess.check_output(['docker','compose','config','--format','json'],cwd=root))
    image=config['services']['app']['image']
    running=subprocess.check_output(['docker','compose','ps','--status','running','--quiet'],cwd=root,text=True).strip()
    if running:parser.error('导出前请结束任务并执行 python3 manage.py stop，以获得一致的数据副本')
    if any(output.is_relative_to(root/name) for name in ('source','dev-data','dev-home')):
        parser.error('输出压缩包必须放在源码和数据目录以外')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        image_tar=Path(tmp)/'maizegs-runtime.tar'
        environment_images=[]
        for file in (root/'dev-home/code_jobs/environments').glob('*/status.json'):
            value=json.loads(file.read_text())
            if value.get('state')=='ready' and value.get('image_id'):environment_images.append(value['image_id'])
        environment_images=list(dict.fromkeys(environment_images))
        if args.include_image:
            subprocess.run(['docker','image','save','--output',str(image_tar),image,*environment_images],check=True)
        partial=output.with_name(output.name+'.partial')
        if partial.exists():parser.error('同名临时包已存在，请核对后使用另一个名称')
        stream=partial.open('xb');os.chmod(partial,0o600)
        with stream,zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED,allowZip64=True) as archive:
            for folder in ['source','dev-data','dev-home']:
                for path in sorted((root/folder).rglob('*')):
                    if '__pycache__' in path.parts or path.suffix=='.pyc':continue
                    if path.is_symlink():
                        target=str(path.readlink())
                        if not target.startswith(('/opt/','/workspace/')):
                            resolved=path.resolve()
                            if not resolved.is_relative_to(root):
                                raise ValueError('外部资源链接需要核对 '+str(path.relative_to(root)))
                            relative=resolved.relative_to(root)
                            if relative.parts[0] not in ('dev-data','dev-home'):
                                raise ValueError('链接依赖源码资源，请先核对 '+str(path))
                            mount='/workspace/data' if relative.parts[0]=='dev-data' else '/workspace/home'
                            target=str(Path(mount).joinpath(*relative.parts[1:]))
                        item=zipfile.ZipInfo('maizegs-migrated/'+str(path.relative_to(root)))
                        item.create_system=3
                        item.external_attr=(stat.S_IFLNK|0o777)<<16
                        archive.writestr(item,target)
                        continue
                    if path.is_file():archive.write(path,'maizegs-migrated/'+str(path.relative_to(root)))
            for name in ['manage.py','compose.yaml','compose.override.yaml','.env.example',
                         '.env','.maizegs-workspace.json','README.md','restore_migration.py','export_migration.py']:
                source=ROOT/name if name in ('export_migration.py','restore_migration.py','README.md') else root/name
                if source.is_file():archive.write(source,'maizegs-migrated/'+name)
            if image_tar.exists():archive.write(image_tar,'maizegs-migrated/maizegs-runtime.tar',compress_type=zipfile.ZIP_STORED)
            archive.writestr('maizegs-migrated/MIGRATION.json',json.dumps({'image':image,'environment_images':environment_images,'includes_saved_credentials':True,'schema':2},ensure_ascii=False))
        partial.replace(output)
    print('已导出 '+str(output))
    print('包含会话、登记、结果、知识库和当前接口设置，请作为私人备份保存。')

if __name__=='__main__':main()
