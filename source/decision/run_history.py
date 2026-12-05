"""Session-owned run versions, readable names and reversible result removal."""
import contextlib
import csv
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import uuid


def read(path):
    try:
        data=json.loads(Path(path).read_text());return data if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}


def write(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)


def describe(root,target,data):
    target=Path(target)
    from decision.run_paths import launcher_directory
    owner=launcher_directory(target)
    version=read(owner/'run_version.json');config=read(target/'config.json')
    models=version.get('models') or data.get('models') or data.get('model_variants') or config.get('models') or []
    matrix=version.get('models_by_trait') or data.get('models_by_trait') or {}
    if not models:models=list(dict.fromkeys(m for names in matrix.values() for m in names))
    # Report generated models separately: configured does not mean successful.
    actual=[];path=target/'results/08_prediction/predictions/predictions_all.tsv'
    if path.is_file():
        stamp=[path.stat().st_mtime_ns,path.stat().st_size]
        cached=_MODEL_CACHE.get(str(path))
        if cached and cached[0]==stamp:actual=cached[1]
        else:
            try:
                with path.open(newline='') as stream:
                    for row in csv.DictReader(stream,delimiter='\t'):
                        model=row.get('model')
                        if model and model not in actual:actual.append(model)
                _MODEL_CACHE[str(path)]=(stamp,actual)
                if len(_MODEL_CACHE)>64:_MODEL_CACHE.pop(next(iter(_MODEL_CACHE)))
            except (OSError,ValueError):actual=[]
    coordinates=version.get('coordinate_versions') or {}
    if not coordinates:
        for batch in [data.get('train_batch') or data.get('train'),*(data.get('prediction_batches') or data.get('predictions') or [])]:
            if batch and Path(str(batch)).name==batch:
                audit=read(target/'00_input/phenotype'/batch/'upload_audit.json')
                coordinates[batch]=audit.get('coordinate_version') or '未记录'
    from decision.job_control import inspect_job
    job=inspect_job(target)
    stages={p.stem:read(p) for p in (target/'results/.state').glob('*.json')}
    failed=[s for s,r in stages.items() if r.get('status') in ('failed','interrupted')]
    status='运行中' if job['active'] else '失败或中断' if failed else '已有预测结果' if actual else '未运行或已停止，尚无预测'
    return {'models':models,'models_by_trait':matrix,'generated_models':actual,'coordinate_versions':coordinates,
            'run_status':status,'active':job['active'],'failed_stages':failed,
            'version_id':version.get('version_id') or target.name[-12:],'parent_run':version.get('parent_run')}


_MODEL_CACHE={}


def record(root,state,name,scope,parent=None):
    from decision.chat_files import resolve_run
    from decision.run_paths import launcher_directory
    target=resolve_run(root,name);owner=launcher_directory(target);path=owner/'run_version.json'
    if path.is_file():return read(path)
    names=[scope.get('train'),*scope.get('predictions',[])]
    coordinates={batch:read(Path(root)/'00_input/phenotype'/batch/'upload_audit.json').get('coordinate_version') for batch in names if batch}
    entry={'schema':1,'version_id':uuid.uuid4().hex[:12],'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'session':state.get('_session_id'),'run':target.name,'parent_run':parent if parent!=target.name else None,
           'models':scope.get('models',[]),'models_by_trait':scope.get('models_by_trait',{}),
           'traits':scope.get('traits',[]),'coordinate_versions':coordinates,'execution_scope':scope}
    # One launcher owns the immutable provenance record, even on retries.
    try:
        with path.open('x') as stream:json.dump(entry,stream,ensure_ascii=False,indent=2)
    except FileExistsError:return read(path)
    return entry


def owned(root,state,name):
    from decision.run_context import catalog
    candidates=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    matches=[row for row in candidates if name in (row['name'],row['label'],row['display_name'])]
    if len(matches)!=1:raise ValueError('请先从本会话运行列表选择唯一运行，不操作其他会话结果')
    return matches[0]


def rename(root,state,base,args):
    row=owned(root,state,args['name']);title=args['title'].strip()
    if not title or len(title)>80:raise ValueError('分析名称须为1至80个字符')
    sid=state.get('_session_id')
    if not re.fullmatch('[0-9a-f]{32}',sid or ''):raise ValueError('缺少当前会话身份')
    write(Path(base)/sid/'run_names'/(row['name']+'.json'),{'label':title})
    return {'renamed_run':row['name'],'title':title,'message':'已更新本次分析名称；结果目录和计算内容保留。'}


def _trash_root(root):
    runs=(Path(root)/'runs').resolve();folder=runs/'.maizegs-trash'
    if folder.is_symlink() or not folder.resolve().is_relative_to(runs):raise ValueError('结果回收站路径无效')
    return folder


def trash_catalog(root,state):
    folder=_trash_root(root);sid=state.get('_session_id');items=[]
    if not sid:return {'runs':[],'total':0}
    legacy=Path(root)/'run_trash'
    paths=[*folder.glob('*/receipt.json'),*(legacy.glob('*/receipt.json') if not legacy.is_symlink() else [])]
    for path in paths:
        if path.parent.is_symlink() or path.is_symlink():continue
        entry=read(path)
        if entry.get('session')==sid and entry.get('state')=='trashed':
            items.append({k:entry[k] for k in ('trash_id','run','label','removed_at','models')})
    items.sort(key=lambda row:row['removed_at'],reverse=True)
    return {'runs':items,'total':len(items)}


@contextlib.contextmanager
def _lock(root):
    with ((Path(root)/'runs').resolve()/'.maizegs-management.lock').open('a+') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX);yield


def trash(root,state,base,args):
    from decision.chat_files import resolve_run
    from decision.run_paths import launcher_directory,output_directory
    from decision.job_control import inspect_job
    root=Path(root).resolve();runs=(root/'runs').resolve();row=owned(root,state,args['name']);target=resolve_run(root,row['name']);owner=launcher_directory(target)
    if row['ownership']!='owned':raise ValueError('这是历史关联或批次归属不一致的运行，不能移动其他批次的结果。可选择“移除本会话关联”。')
    folders={target,owner}
    # Historical launchers can share one output folder; preserve them as a unit.
    for candidate in (root/'runs').iterdir():
        if candidate.is_dir() and not candidate.is_symlink() and (candidate/'ui_job.json').is_file() and output_directory(candidate)==target:folders.add(candidate.resolve())
    names={folder.name for folder in folders};sid=state.get('_session_id')
    if not re.fullmatch('[0-9a-f]{32}',sid or ''):raise ValueError('缺少当前会话身份')
    with _lock(root),contextlib.ExitStack() as stack:
        for folder in folders:
            if folder.parent!=runs or folder.is_symlink():raise ValueError('运行目录无效')
            if inspect_job(folder)['active']:raise ValueError('运行仍在计算，先等待完成或停止任务后再移入回收站')
        for folder in folders:
            for filename in ('.ui_launch.lock','.run.lock'):
                lock=stack.enter_context((folder/filename).open('a+'))
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:raise ValueError('运行被执行器占用，未移动结果')
        for path in Path(base).glob('*/state.json'):
            if path.parent.name==sid:continue
            other=read(path)
            if names&{other.get('run'),*other.get('runs',[])}:raise ValueError('其他会话仍引用此运行，不能移动共享结果')
        trash_id=uuid.uuid4().hex;destination=_trash_root(root)/trash_id
        destination.mkdir(parents=True);moved=[]
        entry={'schema':1,'trash_id':trash_id,'session':sid,'run':row['name'],'label':row['label'],'models':row['models'],
               'removed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'state':'trashed','folders':sorted(names)}
        try:
            for folder in sorted(folders):
                os.replace(folder,destination/folder.name);moved.append(folder)
            write(destination/'receipt.json',entry)
        except Exception:
            for folder in reversed(moved):os.replace(destination/folder.name,folder)
            raise
    state['runs']=[name for name in state.get('runs',[]) if name not in names]
    if state.get('run') in names:state.pop('run',None)
    if state.get('latest_run') in names:state.pop('latest_run',None)
    if (state.get('report_revision') or {}).get('run') in names:state.pop('report_revision',None)
    from decision.run_view import read as view,choose
    if view(state,base).get('name') in names:choose(state,None,base)
    return {'trashed_run':row['name'],'trash_id':trash_id,'message':'已将所选运行结果移入回收站，可恢复。已登记批次、原始上传与其他运行保留。'}


def restore(root,state,base,args):
    ident=args['trash_id']
    if not re.fullmatch('[0-9a-f]{32}',ident or ''):raise ValueError('回收站编号无效')
    root=Path(root).resolve();folder=_trash_root(root)/ident
    legacy=root/'run_trash'/ident
    if not (folder/'receipt.json').is_file() and not legacy.parent.is_symlink() and (legacy/'receipt.json').is_file():folder=legacy
    if folder.is_symlink():raise ValueError('回收站目录无效')
    entry=read(folder/'receipt.json')
    if entry.get('session')!=state.get('_session_id') or entry.get('state')!='trashed':raise ValueError('不是本会话可恢复的运行')
    with _lock(root):
        names=entry.get('folders') or []
        if not names or any(not isinstance(name,str) or Path(name).name!=name for name in names):raise ValueError('回收站目录记录无效')
        if any((root/'runs'/name).exists() or (root/'runs'/name).is_symlink() for name in names):raise ValueError('原运行目录已被占用，未覆盖现有结果')
        if any(not (folder/name).is_dir() or (folder/name).is_symlink() for name in names):raise ValueError('回收站内容不完整，未恢复')
        moved=[]
        try:
            for name in names:os.replace(folder/name,root/'runs'/name);moved.append(name)
            entry['state']='restored';write(folder/'receipt.json',entry)
        except Exception:
            for name in reversed(moved):os.replace(root/'runs'/name,folder/name)
            raise
    state['run']=entry['run']
    if entry['run'] not in state.setdefault('runs',[]):state['runs'].append(entry['run'])
    from decision.run_view import choose
    choose(state,entry['run'],base)
    return {'restored_run':entry['run'],'message':'已恢复所选运行，可重新查看其原始结果。'}


def unlink(root,state,base,args):
    row=owned(root,state,args['name']);path=Path(base)/state['_session_id']/'hidden_runs.json'
    entry=read(path);names={row['name'],*row['aliases']}
    entry['names']=sorted(set(entry.get('names',[]))|names)
    entry.setdefault('records',{})[row['name']]={'label':row['display_name'],'aliases':row['aliases']}
    write(path,entry)
    state['runs']=[name for name in state.get('runs',[]) if name not in names]
    if state.get('run') in names:state.pop('run',None)
    from decision.run_view import read as view,choose
    if view(state,base).get('name') in names:choose(state,None,base)
    return {'unlinked_run':row['name'],'message':'已移除本会话对该运行的关联。实际结果文件和其他会话保持不变，可以恢复关联。'}


def relink(root,state,base,args):
    from decision.chat_files import resolve_run
    name=args['name'];path=Path(base)/state['_session_id']/'hidden_runs.json';entry=read(path)
    item=entry.get('records',{}).get(name)
    if not item:raise ValueError('没有这条可恢复的本会话关联')
    resolve_run(root,name)
    entry['names']=[value for value in entry.get('names',[]) if value not in {name,*item['aliases']}]
    entry['records'].pop(name);write(path,entry)
    state['run']=name
    if name not in state.setdefault('runs',[]):state['runs'].append(name)
    from decision.run_view import choose
    choose(state,name,base)
    return {'restored_link':name,'message':'已恢复本会话关联，未移动或修改结果文件。'}


def render(st,root,state,base,ident,selected):
    """Manage only the concrete run selected in the result pane."""
    from decision.chat_runtime import save_state
    state.setdefault('_session_id',ident)
    last=read(Path(base)/ident/'run_notice.json')
    if last.get('message'):
        (st.success if last.get('success') else st.error)(last['message'])
    with st.expander('运行版本与回收站'):
        if selected:
            try:
                row=owned(root,state,selected)
                st.write('第'+str(row['sequence'])+'次 · '+row['created_display']+' · '+row['run_status'])
                st.code(row['directory'],language=None)
                st.caption(row['ownership_note'])
                if len(row['aliases'])>1:st.caption('关联的启动／输出记录：'+'、'.join(row['aliases']))
                st.caption('训练批次：'+str(row['train'])+'；预测批次：'+'、'.join(row['predictions']))
                st.caption('版本 '+row['version_id']+' · 配置模型：'+('、'.join(row['models']) or '未记录'))
                st.caption('已产生预测的模型：'+('、'.join(row['generated_models']) or '尚未生成或无法核实'))
                st.write('运行坐标快照：'+str(row['coordinate_versions']))
                st.caption('切换运行仅改变查看对象。移入回收站会隐藏所选运行结果，原始附件与已登记批次保留。')
                if row['ownership']=='owned' and st.button('将所选运行移入回收站',key='trash_run_'+ident+'_'+selected):
                    ui_mutation(root,state,base,ident,trash,{'name':selected});st.rerun()
                if row['ownership']!='owned':st.warning('该记录不是已核实的本会话运行，只能移除关联，不能删除其他批次结果。')
                if st.button('移除本会话关联（保留文件）',key='unlink_run_'+ident+'_'+selected):
                    ui_mutation(root,state,base,ident,unlink,{'name':selected});st.rerun()
            except (ValueError,OSError) as error:st.warning(str(error))
        entries=trash_catalog(root,state)['runs']
        if entries:
            labels={r['trash_id']:r['label']+' · '+r['removed_at'] for r in entries}
            choice=st.selectbox('可恢复的运行',list(labels),format_func=labels.get,key='run_trash_'+ident)
            if st.button('恢复所选运行',key='restore_run_'+ident):
                try:
                    ui_mutation(root,state,base,ident,restore,{'trash_id':choice})
                    st.session_state['mg_seen_run_'+ident]=None
                    st.rerun()
                except (ValueError,OSError) as error:st.warning(str(error))
        else:st.caption('本会话结果回收站为空。')
        hidden=read(Path(base)/ident/'hidden_runs.json').get('records',{})
        if hidden:
            name=st.selectbox('已移除的本会话关联',list(hidden),format_func=lambda n:hidden[n]['label'],key='hidden_run_'+ident)
            if st.button('恢复本会话关联',key='relink_run_'+ident):
                try:ui_mutation(root,state,base,ident,relink,{'name':name});st.rerun()
                except (ValueError,OSError) as error:st.warning(str(error))


def ui_mutation(root,state,base,ident,operation,args):
    """A result-pane action must not overwrite an in-flight chat checkpoint."""
    from decision.chat_runtime import save_state
    folder=Path(base)/ident;folder.mkdir(parents=True,exist_ok=True)
    from decision.run_view import notice,choose
    try:
        with (folder/'activity.lock').open('a+') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError('当前对话请求的进程仍持有请求锁；这与科学计算是否运行不同。请结束当前对话处理后再管理结果。')
            fresh=read(folder/'state.json') or dict(state);fresh['_session_id']=ident
            result=operation(root,fresh,base,args)
            save_state(folder/'state.json',fresh);state.clear();state.update(fresh)
            choose(fresh,fresh.get('run'),base)
            subject=str(args.get('name') or args.get('trash_id') or '')
            notice(fresh,subject+'：'+result['message'],success=True,base=base)
            return result
    except (ValueError,OSError) as error:
        subject=str(args.get('name') or args.get('trash_id') or '')
        notice({'_session_id':ident},subject+'：'+type(error).__name__+'：'+str(error),success=False,base=base)
        raise
