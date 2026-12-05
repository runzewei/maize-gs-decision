"""Reversible conversation management; attachments and analysis runs stay put."""
import datetime,json,uuid
from decision.conversations import _locked,_read,_write,fresh_record,recent_sessions


def _trash(path):
    target=path.with_name(path.stem+'.trash.json')
    if target.is_symlink():raise ValueError('回收站文件不能是软链接')
    return target


def archived_sessions(root,namespace='chat_v2'):
    with _locked(root,namespace) as path:
        active={s['id'] for s in _read(path)}
        return [s for s in _read(_trash(path)) if s['id'] not in active]


def archive_session(root,namespace,ident):
    with _locked(root,namespace) as path:
        sessions=_read(path)
        selected=next((s for s in sessions if s['id']==ident),None)
        if selected is None:raise ValueError('会话不存在，请刷新')
        trash=_trash(path);saved=[s for s in _read(trash) if s['id']!=ident]
        saved.insert(0,{**selected,'archived_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})
        # Archive first, so a failure cannot destroy the only copy. A duplicate
        # after a crash is filtered while the session is still active.
        _write(trash,saved)
        sessions=[s for s in sessions if s['id']!=ident]
        if not sessions:sessions=[fresh_record()]
        _write(path,sessions)
        return (recent_sessions(sessions) if namespace=='chat_v2' else sessions)[0]['id']


def restore_session(root,namespace,ident):
    with _locked(root,namespace) as path:
        sessions=_read(path);trash=_trash(path);saved=_read(trash)
        selected=next((s for s in saved if s['id']==ident),None)
        if selected is None:raise ValueError('回收站中无此会话')
        if not any(s['id']==ident for s in sessions):
            restored={k:v for k,v in selected.items() if k!='archived_at'}
            _write(path,[restored]+sessions)
        _write(trash,[s for s in saved if s['id']!=ident])
        return ident


def purge_session(root,namespace,ident,*,confirmation):
    """Permanently remove one archived session and only its own local files."""
    import re,shutil
    if namespace!='chat_v2' or not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident):
        raise ValueError('只能删除有效的对话会话')
    if confirmation!=ident:raise ValueError('请先确认永久删除当前所选会话')
    with _locked(root,namespace) as path:
        if any(s['id']==ident for s in _read(path)):raise ValueError('不能彻底删除仍在使用的会话，请先移至回收站')
        trash=_trash(path);saved=_read(trash)
        if not any(s['id']==ident for s in saved):raise ValueError('回收站中无此会话')
        base=path.parent/namespace;target=base/ident
        if base.is_symlink() or target.is_symlink():raise ValueError('会话目录不能是软链接')
        if not target.resolve().is_relative_to(base.resolve()):raise ValueError('会话路径越界')
        if target.exists():
            if not target.is_dir():raise ValueError('会话附件路径异常')
            # Refuse unexpected references from another saved state. Normal
            # registration copies data to 00_input, outside this directory.
            for other in base.glob('*/state.json'):
                if other.parent.name==ident:continue
                if other.parent.is_symlink() or other.is_symlink():raise ValueError('存在异常会话状态路径，未清理附件')
                data=json.loads(other.read_text(encoding='utf8'))
                if any(str(row.get('relative','')).split('/')[0]==ident for row in data.get('files',{}).values()):
                    raise ValueError('附件被其他会话引用，未删除')
            shutil.rmtree(target)
        # On an I/O failure the archived record remains available for a retry;
        # physical deletion is irreversible and may already be partial.
        _write(trash,[s for s in saved if s['id']!=ident])
        return ident
