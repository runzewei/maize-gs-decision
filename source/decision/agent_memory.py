"""Private provider protocol memory, separate from user-visible chat and traces."""
import hashlib,json,os
from pathlib import Path

def _path(base,state):
    sid=state.get('_session_id','')
    if len(sid)!=32 or any(c not in '0123456789abcdef' for c in sid):return None
    base=Path(base).resolve();folder=(base/sid).resolve()
    if not folder.is_relative_to(base) or folder.is_symlink():raise ValueError('模型会话目录越界')
    target=folder/'provider_context.json'
    if target.is_symlink():raise ValueError('模型会话文件不能是软链接')
    return target

def _identity(config):
    return hashlib.sha256((str(config.get('base_url',''))+'\n'+str(config.get('model',''))).encode()).hexdigest()

def _invalid(path,state):
    raw=path.read_bytes()
    backup=path.with_name('provider_context.before-v31-'+hashlib.sha256(raw).hexdigest()[:16]+'.json')
    if backup.is_symlink():raise ValueError('模型协议备份不能为软链接')
    if not backup.exists():
        import uuid
        temp=backup.with_name(backup.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            temp.write_bytes(raw);temp.chmod(0o600);os.replace(temp,backup)
        finally:temp.unlink(missing_ok=True)
    state['provider_memory_notice']='旧模型协议记忆结构无效；本轮从工作区事实和聊天记录重建上下文，旧内容已备份为'+backup.name+'。'
    return []

def load(base,state,config):
    path=_path(base,state)
    if path is None:return []
    try:record=json.loads(path.read_text())
    except ValueError:return _invalid(path,state)
    except OSError:return []
    messages=record.get('messages') if isinstance(record,dict) else None
    if not isinstance(messages,list) or any(not isinstance(m,dict) or m.get('role') not in ('user','assistant','tool') for m in messages):
        # Keep the original protocol file for diagnosis. User-visible history
        # and source files are independent; they are still used by this turn.
        return _invalid(path,state)
    if record.get('provider')!=_identity(config) or not record.get('native'):return []
    # Reject incomplete tool transactions before sending them to a provider.
    outstanding=set()
    for m in messages:
        if m['role']=='assistant':
            calls=m.get('tool_calls',[])
            if outstanding or not isinstance(calls,list) or any(not isinstance(c,dict) or not isinstance(c.get('id'),str) or not isinstance(c.get('function'),dict) for c in calls):return _invalid(path,state)
            outstanding={c['id'] for c in calls}
            if len(outstanding)!=len(calls):return _invalid(path,state)
        elif m['role']=='tool':
            ident=m.get('tool_call_id')
            if not isinstance(ident,str) or ident not in outstanding:return _invalid(path,state)
            outstanding.remove(ident)
        elif outstanding:return _invalid(path,state)
    return _invalid(path,state) if outstanding else messages

def save(base,state,config,messages,native):
    path=_path(base,state)
    if path is None:return
    groups=[]
    for m in messages:
        if m.get('role')=='system':continue
        if m.get('role')=='user' or not groups:groups.append([])
        groups[-1].append(m)
    kept=[];size=0
    for group in reversed(groups[-8:]):
        n=len(json.dumps(group,ensure_ascii=False))
        if size+n>60000:
            state['provider_memory_notice']='部分协议记录超过上下文预算；保留完整工具事务，当前事实通过工作区工具重新读取。'
            continue
        kept.insert(0,group);size+=n
    from decision.chat_runtime import save_state
    save_state(path,{'provider':_identity(config),'native':native,'messages':[m for group in kept for m in group]})
    path.chmod(0o600)
