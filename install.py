#!/usr/bin/env python3
"""Install reviewed scripts and verify the updated science baseline."""
import argparse,ast,datetime,hashlib,json,os,shutil,subprocess,sys,fcntl,contextlib
from pathlib import Path
HERE=Path(__file__).resolve().parent

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

ENTRY_COMMAND='services:\n  app:\n    command: [python, -m, streamlit, run, decision/chat_app.py, --server.address, 0.0.0.0, --server.port, "8501", --server.maxUploadSize, "1024", --server.fileWatcherType, none]\n'

@contextlib.contextmanager
def workspace_lock(root):
    with (root/'.maizegs-update.lock').open('a') as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('另一个更新或回滚正在进行，请等待完成')
        yield

def ensure_idle(root):
    for path in (root/'dev-home/code_jobs').glob('*/status.json'):
        if json.loads(path.read_text()).get('state') in ('queued','running','waiting_environment'):raise ValueError('存在未完成的自定义脚本任务，请先等待或停止该任务再更新')
    for path in (root/'dev-home/code_jobs/environments').glob('*/status.json'):
        if json.loads(path.read_text()).get('state') in ('queued','building'):raise ValueError('存在环境构建任务，请等待完成或取消后更新')
    running=subprocess.run(['docker','compose','ps','--status','running','--quiet','app'],cwd=root,check=True,capture_output=True,text=True)
    if running.stdout.strip():
        code="from pathlib import Path\nfrom decision.libraries import recent_jobs\nfrom decision.job_control import inspect_job\nimport os,fcntl\nfrom decision.chat_requests import snapshot\nroot=Path('/opt/app')\nbusy=any(j.get('status') in ('queued','running','waiting_environment') for j in recent_jobs(root,10000)) or any(inspect_job(p).get('active') for p in (root/'runs').glob('*') if p.is_dir())\nbase=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'\nfor session in base.glob('*'):\n    if session.is_dir() and len(session.name)==32 and snapshot(base,session.name,recover=False).get('active'):busy=True\nfor lock in base.glob('*/activity.lock'):\n    with lock.open('a+') as handle:\n        try:fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)\n        except BlockingIOError:busy=True\nprint('BUSY: 等待会话请求/文献入库/分析完成后重试' if busy else 'PASS: 无活动任务')\nraise SystemExit(2 if busy else 0)\n"
        subprocess.run(['docker','compose','exec','-T','app','python','-c',code],cwd=root,check=True)

def install(root,check_only=False):
    root=root.resolve();source=root/'source'
    if not (root/'.maizegs-workspace.json').is_file():raise ValueError('请指定已初始化的工作目录')
    if not source.is_dir() or source.is_symlink():raise ValueError('source须为工作目录中的真实源码目录')
    manifest=json.loads((HERE/'PACKAGE_SHA256.json').read_text());allowed=json.loads((HERE/'UPDATE_FILES.json').read_text())
    for rel,sha in manifest.items():
        path=HERE/rel
        if not path.is_file() or digest(path)!=sha:raise ValueError('更新包校验失败：'+rel)
    files=[HERE/'source'/name for name in allowed]
    frozen=json.loads((HERE/'source/config/pipeline_frozen_sha256.json').read_text())
    for name,expected in frozen.items():
        candidate=HERE/'source'/name
        if digest(candidate)!=expected:raise ValueError('科学脚本校验失败：'+name)
        if name not in allowed:
            installed=source/name
            if not installed.is_file() or installed.is_symlink() or digest(installed)!=expected:
                raise ValueError('目标科学脚本与支持的基线不同，尚未停止服务：'+name)
    root_allowed=json.loads((HERE/'ROOT_UPDATE_FILES.json').read_text())
    for rel,accepted in root_allowed.items():
        target=root/rel
        if target.is_symlink() or not target.is_file() or digest(target) not in accepted+[digest(HERE/rel)]:raise ValueError('部署配置存在未知修改，尚未覆盖：'+rel)
    all_same=all((root/rel).is_file() and digest(root/rel)==digest(HERE/rel) for rel in root_allowed)
    for file in files:
        if file.suffix=='.py':ast.parse(file.read_text(encoding='utf8'))
        rel=str(file.relative_to(HERE/'source'));dest=source/rel
        if not dest.resolve().is_relative_to(source) or dest.is_symlink():raise ValueError('目标脚本不能越界或为软链接：'+rel)
        if 'source/'+rel not in manifest:raise ValueError('安装文件未列入校验清单：'+rel)
        if dest.exists() and digest(dest) not in allowed.get(rel,[])+[digest(file)]:raise ValueError('检测到不同版本或手工修改：'+rel+'；未覆盖，请先合并')
        all_same=all_same and dest.is_file() and digest(dest)==digest(file)
    if check_only:print('PASS: v38.22更新包、目标源码版本和科学脚本校验通过；尚未停止服务或安装');return
    if all_same:print('已安装v38.22，无需重复安装');return
    override=root/'compose.override.yaml'
    command=ENTRY_COMMAND
    if not override.exists() and (root/'compose.override.yml').exists():
        raise ValueError('已有 compose.override.yml，请先合并入口配置')
    ensure_idle(root)
    if not (root/'backups').resolve().is_relative_to(root):raise ValueError('backups目录越界')
    backup=root/'backups'/('chat-v38.22-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'));backup.mkdir(parents=True)
    root_rows=[]
    for rel in root_allowed:
        saved=backup/'root'/rel;saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/rel,saved)
        root_rows.append({'relative':rel,'before_sha256':digest(root/rel),'installed_sha256':digest(HERE/rel)})
    rows=[]
    for file in files:
        rel=str(file.relative_to(HERE/'source'));dest=source/rel
        row={'relative':rel,'existed':dest.exists(),'before_sha256':digest(dest) if dest.exists() else None,'installed_sha256':digest(file)};rows.append(row)
        if dest.exists():
            saved=backup/'source'/rel;saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(dest,saved)
    (backup/'install.json').write_text(json.dumps({'version':'v38.22','files':rows,'root_files':root_rows,'override_created':not override.exists()},ensure_ascii=False,indent=2),encoding='utf8')
    subprocess.run([sys.executable,str(root/'manage.py'),'stop'],cwd=root,check=True)
    try:
        (root/'dev-home/code_jobs').mkdir(parents=True,exist_ok=True)
        for row in root_rows:shutil.copy2(HERE/row['relative'],root/row['relative'])
        for file,row in zip(files,rows):
            dest=source/row['relative'];dest.parent.mkdir(parents=True,exist_ok=True);temp=dest.with_name(dest.name+'.v38.22.tmp')
            try:shutil.copy2(file,temp);os.replace(temp,dest)
            finally:temp.unlink(missing_ok=True)
        if not override.exists():override.write_text(command)
        pointer=root/'.last-maizegs-update.json';temporary=pointer.with_suffix('.tmp')
        temporary.write_text(json.dumps({'version':'v38.22','backup':str(backup.relative_to(root))}));os.replace(temporary,pointer)
    except Exception:
        for row in root_rows:shutil.copy2(backup/'root'/row['relative'],root/row['relative'])
        for row in rows:
            dest=source/row['relative']
            if row['existed']:shutil.copy2(backup/'source'/row['relative'],dest)
            else:dest.unlink(missing_ok=True)
        meta=json.loads((backup/'install.json').read_text())
        if meta['override_created'] and override.exists() and override.read_text()==command:override.unlink()
        raise
    print('v38.22已安装。备份：'+str(backup)+'\n下一步：python3 manage.py start\n回滚：python3 maizegs-complete-v38.22/rollback.py --root "'+str(root)+'"')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--check',action='store_true');a=p.parse_args()
    try:
        if a.check:install(a.root,True)
        else:
            with workspace_lock(a.root.resolve()):install(a.root)
    except Exception as e:raise SystemExit(str(e))
