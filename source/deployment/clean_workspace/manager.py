"""Manage a self-contained source checkout and independent persistent data."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

IMAGE='runzewei/maize-gs-decision:1.0.0-beta.2-full-v3'
ENV_KEYS=('GS_LLM_API_BASE','GS_LLM_MODEL','GS_LLM_API_KEY','SERPAPI_API_KEY','WOS_API_KEY','NCBI_API_KEY',
          'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY')
CONTAINER_ROOTS=('/opt/bundle/','/opt/app/','/opt/full/','/workspace/home/','/workspace/data/')


def run(args,root=None,capture=False):
    result=subprocess.run([str(a) for a in args],cwd=root,text=True,capture_output=capture)
    if result.returncode:raise RuntimeError('命令执行失败：'+str(args[0])+'；请按上方错误排查后重试')
    return result.stdout.strip() if capture else ''


def compose(root,*args,capture=False):return run(['docker','compose',*args],root,capture)


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def verify_package(root):
    manifest=json.loads((root/'PACKAGE_SHA256.json').read_text())
    bad=[]
    for name,expected in manifest.items():
        p=root/name
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()) or digest(p)!=expected:bad.append(name)
    if bad:raise ValueError('完整包校验不通过：'+', '.join(bad[:10]))
    return len(manifest)


def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');temp.replace(path)


def copy_tree(source,target):
    """Copy on write when supported; never share writable inodes with the old workspace."""
    if sys.platform.startswith('linux'):
        run(['cp','-a','--reflink=auto',source,target])
    else:shutil.copytree(source,target,symlinks=True)


def walk_links(base):
    for folder,dirs,files in os.walk(base,followlinks=False):
        for name in [*dirs,*files]:
            p=Path(folder)/name
            if p.is_symlink():yield p


def repair_links(staging,old,new):
    """Rebase old host paths; allow image/container links; reject undeclared external dependencies."""
    links=[]
    for area in ('dev-data','dev-home'):
        for path in walk_links(staging/area):
            value=os.readlink(path)
            old_path=old/area/path.relative_to(staging/area)
            target=Path(os.path.normpath(value if os.path.isabs(value) else str(old_path.parent/value)))
            if any(str(target).startswith(prefix) for prefix in CONTAINER_ROOTS):continue
            target=target.parent.resolve()/target.name
            if any(str(target).startswith(prefix) for prefix in CONTAINER_ROOTS):
                path.unlink();path.symlink_to(target);continue
            if target.is_relative_to(old):
                relative=target.relative_to(old)
                if relative.parts[0] not in ('dev-data','dev-home'):
                    raise ValueError('数据链接依赖旧源码而非持久化数据，先核对：'+str(old_path))
                # Host paths are not mounted at /hdd3 inside the container. Rebase
                # both absolute and relative links to the stable container mounts.
                area_root='/workspace/data' if relative.parts[0]=='dev-data' else '/workspace/home'
                destination=Path(area_root).joinpath(*relative.parts[1:])
                path.unlink();path.symlink_to(destination);links.append(str(old_path.relative_to(old)))
            else:raise ValueError('存在外部数据链接，尚不能独立迁移：'+str(old_path)+' -> '+value+'；请先将该数据复制进旧 dev-data/dev-home 并修正链接')
    return links


def snapshot_old_source(old,destination,new):
    """Save the previous code, excluding mounted data/resources and generated outputs."""
    source=old/'source';changes=[]
    skip={'.git','__pycache__','00_input','runs','results','models','release','outputs','.maizegs_conversations'}
    if not source.is_dir():return changes
    for folder,dirs,files in os.walk(source,followlinks=False):
        relative=Path(folder).relative_to(source)
        dirs[:]=[d for d in dirs if d not in skip and not (Path(folder)/d).is_symlink()
                 and not (relative==Path('knowledge') and d in ('papers','vector_db','managed','parsed'))]
        for name in files:
            p=Path(folder)/name
            if p.is_symlink() or name in ('.env','.DS_Store') or name.endswith(('.pyc','.log')):continue
            r=p.relative_to(source);target=destination/r;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
            candidate=new/'source'/r
            if not candidate.is_file() or digest(candidate)!=digest(p):changes.append(str(r))
    return changes


def migrate_data(old,new):
    old=old.resolve();new=new.resolve()
    if old==new or old.is_relative_to(new) or new.is_relative_to(old):raise ValueError('新旧工作区必须互不包含，不能在旧目录里解压新环境')
    for area in ('dev-data','dev-home'):
        if not (old/area).is_dir() or (old/area).is_symlink():raise ValueError('旧环境缺少独立目录：'+str(old/area))
        if (new/area).exists():raise ValueError('新环境数据目录已存在，不覆盖：'+str(new/area))
    staging=Path(tempfile.mkdtemp(prefix='.migration-',dir=new));published=[]
    try:
        for area in ('dev-data','dev-home'):
            print('正在独立复制 '+area+'（数据量大时需要等待）……',flush=True)
            copy_tree(old/area,staging/area)
        links=repair_links(staging,old,new)
        changes=snapshot_old_source(old,staging/'old-source',new)
        for area in ('dev-data','dev-home'):
            (staging/area).rename(new/area);published.append(area)
        backup=new/'backups'/('migration-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
        backup.mkdir(parents=True)
        (staging/'old-source').mkdir(exist_ok=True)
        (staging/'old-source').rename(backup/'source')
        for filename in ('.env','compose.yaml','compose.override.yaml','compose.override.yml'):
            if (old/filename).is_file():shutil.copy2(old/filename,backup/filename)
        report={'old_workspace':str(old),'copied':['dev-data','dev-home'],'rebased_links':links,
                'old_code_saved':str((backup/'source').relative_to(new)),'source_differences':changes,
                'note':'Old workspace unchanged. New active source comes from this complete kit; previous code is backed up for comparison.'}
        write_json(backup/'migration.json',report)
        return report
    except Exception:
        # Never leave a partially published copy to be mistaken for a successful migration.
        for area in published:
            if (new/area).exists():shutil.rmtree(new/area)
        raise
    finally:shutil.rmtree(staging,ignore_errors=True)


def dotenv(path):
    result={}
    if path.is_file():
        for line in path.read_text().splitlines():
            if re.match(r'^[A-Za-z_][A-Za-z_0-9]*=',line):
                key,value=line.split('=',1);result[key]=value.strip().strip('\"\'')
    return result


def write_env(root,settings):
    path=root/'.env'
    lines=[]
    for key,value in settings.items():
        value=str(value)
        if '\n' in value or '\r' in value:raise ValueError('环境变量值不能包含换行')
        lines.append(key+"='"+value.replace("'","\\'")+"'")
    with path.open('x') as stream:stream.write('\n'.join(lines)+'\n')
    path.chmod(0o600)


def source_resource_links(root):
    for relative,target in [('models/bge-m3','/opt/bundle/bge-m3'),('knowledge/papers','/opt/bundle/papers')]:
        p=root/'source'/relative;p.parent.mkdir(parents=True,exist_ok=True)
        if p.is_symlink() and os.readlink(p)==target:continue
        if p.exists() or p.is_symlink():raise ValueError('不覆盖已有资源位置：'+str(p))
        p.symlink_to(target,target_is_directory=True)


def old_environment(old):
    # Capture only in memory. Never print expanded compose configuration/secrets.
    config=json.loads(compose(old,'config','--format','json',capture=True))
    app=config['services']['app'];volumes={r.get('target'):Path(r['source']).resolve() for r in app.get('volumes',[]) if r.get('type')=='bind'}
    for target,area in [('/workspace/data','dev-data'),('/workspace/home','dev-home'),('/opt/app','source')]:
        if volumes.get(target)!=(old/area).resolve():raise ValueError('旧compose采用自定义挂载，暂不自动迁移：'+target)
    running=run(['docker','ps','-q','--filter','label=com.docker.compose.project='+config['name']],capture=True)
    if running:raise ValueError('旧工作区仍有运行中的容器，请先在旧目录执行 docker compose stop，再迁移')
    env=dotenv(old/'.env');environment=app.get('environment',{})
    for name in ('GS_CONVERSATION_DIR','GS_KNOWLEDGE_DIR','GS_TRAIT_DICTIONARY'):
        value=environment.get(name)
        if value and name=='GS_CONVERSATION_DIR' and value!='/workspace/home/conversations':raise ValueError('会话目录为自定义位置，请先核对迁移范围')
        if value and name=='GS_KNOWLEDGE_DIR' and value!='/workspace/home/knowledge':raise ValueError('知识库目录为自定义位置，请先核对迁移范围')
        if value and name=='GS_TRAIT_DICTIONARY' and value!='/workspace/home/trait_dictionary.json':raise ValueError('性状字典为自定义位置，请先核对迁移范围')
    for relative,expected in [('models/bge-m3','/opt/bundle/bge-m3'),('knowledge/papers','/opt/bundle/papers')]:
        resource=old/'source'/relative
        if resource.is_symlink() and os.readlink(resource)!=expected:raise ValueError('旧源码采用自定义资源链接，需单独核对后迁移：'+relative)
        if resource.exists() and not resource.is_symlink():raise ValueError('旧源码包含自定义资源目录，需单独核对后迁移：'+relative)
    standard={'/workspace/data','/workspace/home','/opt/app','/opt/app/00_input','/opt/app/runs','/opt/app/results','/opt/app/knowledge/vector_db'}
    if set(volumes)-standard:raise ValueError('发现自定义挂载，需先核对迁移范围：'+', '.join(sorted(set(volumes)-standard)))
    values={k:str(environment[k]).replace('$$','$') if environment.get(k) else env.get(k,'') for k in ENV_KEYS}
    published=next((p.get('published') for p in app.get('ports',[]) if p.get('target')==8501),None)
    return app['image'],published or env.get('GS_DEV_PORT','18507'),values


def initialize(root,old=None,image=None,port=None):
    root=root.resolve();root.chmod(0o700)
    if (root/'.env').exists() or (root/'.maizegs-workspace.json').exists():raise ValueError('工作区已初始化，不重复迁移；请使用 start / restart')
    verify_package(root)
    inherited={};chosen=image or IMAGE;chosen_port=port or 18507;report=None
    if old:
        old=Path(old).expanduser().resolve();old_image,old_port,inherited=old_environment(old)
        chosen=image or old_image;chosen_port=port or int(old_port)
    if not 1<=int(chosen_port)<=65535:raise ValueError('端口范围应为1—65535')
    run(['docker','image','inspect',chosen],capture=True)
    source_resource_links(root)
    if old:report=migrate_data(old,root)
    else:
        for area in ('dev-data','dev-home'):
            if (root/area).exists():raise ValueError('新建环境不覆盖已有数据目录：'+str(root/area))
        for area in ('dev-data','dev-home'):(root/area).mkdir()
    for relative in ('dev-home/code_jobs','dev-home/vector_db','dev-home/conversations','dev-home/knowledge','dev-data/00_input','dev-data/runs','dev-data/results','dev-data/inbox','backups'):
        (root/relative).mkdir(parents=True,exist_ok=True)
    source_resource_links(root)
    settings={'COMPOSE_PROJECT_NAME':'maizegs-'+hashlib.sha256(str(root).encode()).hexdigest()[:10],
              'GS_IMAGE':chosen,'GS_UID':os.getuid(),'GS_GID':os.getgid(),'GS_DEV_PORT':chosen_port,**inherited}
    write_env(root,settings)
    write_json(root/'.maizegs-workspace.json',{'schema':1,'initialized_at':datetime.now(timezone.utc).isoformat(),'image':chosen,'migration':report})
    print('PASS: 工作区已准备；持久化数据采用独立副本，旧目录未被修改。')
    if report:print('旧源码已备份，发现 '+str(len(report['source_differences']))+' 个与完整包不同的文件，详情见 backups/ 下 migration.json。')
    print('下一步：python3 manage.py start')


def ensure_initialized(root):
    if not (root/'.maizegs-workspace.json').is_file():raise ValueError('请先执行 python3 manage.py init [--from-old 旧目录]')


def doctor(root):
    ensure_initialized(root)
    compose(root,'run','--rm','--no-deps','app','python','scripts/verify_frozen.py')
    compose(root,'run','--rm','--no-deps','app','python','deployment/clean_workspace/check_runtime.py')


def main(root=None):
    root=Path(root) if root else Path.cwd()
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    init=commands.add_parser('init');init.add_argument('--from-old',type=Path);init.add_argument('--image');init.add_argument('--port',type=int)
    for name in ('start','stop','restart','status','logs','doctor'):commands.add_parser(name)
    arch=commands.add_parser('archive-updates');arch.add_argument('--old-root',type=Path,required=True);arch.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    try:
        if args.command=='init':initialize(root,args.from_old,args.image,args.port)
        elif args.command=='archive-updates':
            from deployment.clean_workspace.archive_updates import archive
            archive(args.old_root,args.apply)
        elif args.command=='doctor':doctor(root)
        else:
            ensure_initialized(root)
            if args.command in ('start','restart'):
                if args.command=='restart':compose(root,'stop','app','code-runner')
                doctor(root);compose(root,'up','-d','app');compose(root,'ps','app','code-runner')
            elif args.command=='stop':compose(root,'stop','app','code-runner')
            elif args.command=='status':compose(root,'ps','app','code-runner')
            elif args.command=='logs':compose(root,'logs','--tail=100','app')
    except (ValueError,OSError,RuntimeError,KeyError) as error:raise SystemExit(str(error))

if __name__=='__main__':main()
