"""Persistent viewing choice, separate from in-flight chat checkpoints."""
import datetime
import os
from pathlib import Path
import re


def folder(state,base=None):
    sid=state.get('_session_id')
    if not re.fullmatch('[0-9a-f]{32}',sid or ''):return None
    base=Path(base) if base is not None else Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    target=base/sid
    if target.is_symlink():raise ValueError('会话目录不能为软链接')
    return target


def read(state,base=None):
    from decision.run_history import read as load
    target=folder(state,base)
    return load(target/'run_view.json') if target else {}


def choose(state,name,base=None):
    from decision.run_history import write
    target=folder(state,base)
    if target is None:raise ValueError('缺少当前会话身份，无法保存查看对象')
    if name is not None and (not isinstance(name,str) or Path(name).name!=name):raise ValueError('运行名称无效')
    entry={'name':name,'manual':bool(name),'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    write(target/'run_view.json',entry)
    return entry


def notice(state,message,*,success,base=None):
    from decision.run_history import write
    target=folder(state,base)
    if target:write(target/'run_notice.json',{'success':success,'message':message,
                  'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})


def apply(root,state,base=None):
    selected=read(state,base).get('name')
    if not selected:return None
    from decision.run_context import catalog
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    row=next((r for r in rows if selected in (r['name'],*r.get('aliases',[]))),None)
    if not row:
        choose(state,None,base);return None
    state['run']=row['name']
    if row['name'] not in state.setdefault('runs',[]):state['runs'].append(row['name'])
    return row


def indices(state,records):
    from decision.run_history import read as load,write
    import fcntl
    target=folder(state)
    if target is None:return {r['name']:i for i,r in enumerate(sorted(records,key=lambda r:(r['recorded_at'],r['name'])),1)}
    target.mkdir(parents=True,exist_ok=True)
    with (target/'run_index.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        known=load(target/'run_index.json');changed=False
        next_value=max([n for n in known.values() if isinstance(n,int)],default=0)
        for row in sorted(records,key=lambda r:(r['recorded_at'],r['name'])):
            if row['name'] not in known:
                next_value+=1;known[row['name']]=next_value;changed=True
        if changed:write(target/'run_index.json',known)
        return known
