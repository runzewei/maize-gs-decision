"""Small per-workspace conversation history for the three assistant surfaces.

Only messages and reviewed plan drafts are stored here; API keys are never included.
The JupyterHub deployment gives each account a separate application root.
"""
from __future__ import annotations

import fcntl
import datetime
import hashlib
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

NAMESPACE = re.compile(r'^[A-Za-z0-9_.-]+$')


def _paths(root: Path, namespace: str) -> tuple[Path, Path]:
    if not NAMESPACE.fullmatch(namespace):
        raise ValueError('会话范围无效')
    folder = Path(os.getenv('GS_CONVERSATION_DIR', str(root / '.maizegs_conversations')))
    if folder.is_symlink():
        raise ValueError('会话目录不能是软链接')
    folder.mkdir(mode=0o700, exist_ok=True)
    if not folder.is_dir():
        raise ValueError('会话目录无效')
    folder.chmod(0o700)
    return folder / f'{namespace}.json', folder / f'{namespace}.lock'


@contextmanager
def _locked(root: Path, namespace: str):
    path, lock = _paths(root, namespace)
    if path.is_symlink() or lock.is_symlink():
        raise ValueError('会话文件不能是软链接')
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield path


def _read(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise ValueError('会话历史格式错误')
    return data


def _write(path: Path, sessions: list[dict]) -> None:
    descriptor, name = tempfile.mkstemp(prefix='.chats_', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(sessions, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def fresh_record():
    return {'id':uuid.uuid4().hex,'title':'新会话','messages':[],
            'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}


def recent_sessions(sessions):
    def epoch(row):
        value=row.get('last_user_activity_at') or row.get('created_at')
        try:return datetime.datetime.fromisoformat(value.replace('Z','+00:00')).timestamp() if isinstance(value,str) else 0.
        except (ValueError,OverflowError):return 0.
    # Old records have no invented timestamps. Their existing relative order
    # remains a stable fallback until an actual user message records activity.
    return [row for _,row in sorted(enumerate(sessions),key=lambda pair:(-epoch(pair[1]),pair[0]))]


def user_marker(messages):
    users=[m for m in messages if m.get('role')=='user']
    if not users:return ''
    ident=users[-1].get('request_id')
    if isinstance(ident,str) and re.fullmatch('[0-9a-f]{32}',ident):return 'request:'+ident
    return 'history:'+hashlib.sha256(json.dumps(users[-1].get('content',''),ensure_ascii=False).encode()).hexdigest()


def rename_session(root,namespace,ident,title):
    if not isinstance(title,str) or not title.strip() or len(title.strip())>80 or any(ord(c)<32 for c in title):raise ValueError('会话名称请填写1至80个字符，不含换行或控制字符')
    with _locked(root,namespace) as path:
        sessions=_read(path);row=next((s for s in sessions if s['id']==ident),None)
        if row is None:raise ValueError('会话已不在当前列表，请刷新后重试')
        row['title']=title.strip();row['title_source']='user'
        _write(path,sessions)
    return ident


def list_sessions(root: Path, namespace: str) -> list[dict]:
    with _locked(root, namespace) as path:
        sessions = _read(path)
        if not sessions:
            sessions = [fresh_record()]
            _write(path, sessions)
        return recent_sessions(sessions) if namespace=='chat_v2' else sessions


def new_session(root: Path, namespace: str) -> str:
    with _locked(root, namespace) as path:
        sessions = _read(path)
        reusable = next((session for session in sessions if not session.get('messages') and
                         not session.get('draft_plan')), None)
        if reusable:
            return reusable['id']
        ident = uuid.uuid4().hex
        sessions.insert(0, {**fresh_record(),'id':ident})
        _write(path, sessions)
        return ident


def delete_session(root: Path, namespace: str, ident: str) -> str:
    """Delete the selected conversation only, returning the next active ID."""
    with _locked(root, namespace) as path:
        sessions = _read(path)
        if not any(session.get('id') == ident for session in sessions):
            raise ValueError('会话不存在')
        sessions = [session for session in sessions if session.get('id') != ident]
        if not sessions:
            sessions = [fresh_record()]
        _write(path, sessions)
        return sessions[0]['id']


def save_session(root: Path, namespace: str, ident: str, messages: list[dict],
                 *, draft_plan: dict | None = None, draft_issues: list[str] | None = None,
                 graph_thread: str | None = None) -> None:
    with _locked(root, namespace) as path:
        sessions = _read(path)
        for session in sessions:
            if session.get('id') == ident:
                clean = [{'role': str(item.get('role', 'assistant')),
                          'content': str(item.get('content', ''))[:30000]}
                         for item in messages[-60:]]
                for saved,item in zip(clean,messages[-60:]):
                    if isinstance(item.get('request_id'),str) and re.fullmatch(r'[0-9a-f]{32}',item['request_id']):saved['request_id']=item['request_id']
                    if item.get('role')=='assistant' and isinstance(item.get('task_status'),dict):
                        task=item['task_status']
                        public={k:str(task[k])[:1000] for k in ('id','mode','state','goal','delivery_requirement') if k in task}
                        receipt=task.get('receipt')
                        if isinstance(receipt,dict):public['receipt']={k:str(receipt[k])[:200] for k in ('kind','run','state','pid','report','revision_id','job_id','filename','sha256') if k in receipt}
                        public['steps']=[{k:str(step[k])[:80] for k in ('tool','state') if k in step} for step in task.get('steps',[])[:30] if isinstance(step,dict)]
                        saved['task_status']=public
                    if item.get('role')=='assistant' and isinstance(item.get('code_jobs'),list):
                        saved['code_jobs']=[value for value in item['code_jobs'] if isinstance(value,str) and re.fullmatch('[0-9a-f]{32}',value)][:12]
                    if item.get('role')=='assistant' and isinstance(item.get('script_sources'),list):
                        sources=[]
                        for source in item['script_sources'][:12]:
                            if not isinstance(source,dict) or not re.fullmatch('[0-9a-f]{32}',str(source.get('job_id',''))) or not re.fullmatch('[0-9a-f]{64}',str(source.get('sha256',''))):continue
                            value={k:str(source[k])[:1000] for k in ('job_id','title','language','filename','sha256','execution_state') if k in source}
                            for key in ('bytes','exit_code'):
                                if source.get(key) is None or isinstance(source.get(key),int):value[key]=source.get(key)
                            sources.append(value)
                        if sources:saved['script_sources']=sources
                    if item.get('role')=='assistant' and isinstance(item.get('evidence'),list):
                        fields=('id','document_id','source','title','author','year','journal','section','text','library_name','url','pdf_url','text_kind','library_id','index_version')
                        saved['evidence']=[{k:str(row.get(k,''))[:6000] for k in fields} for row in item['evidence'][:12] if isinstance(row,dict)]
                        saved['citation_id']=re.sub(r'[^A-Za-z0-9_-]','',str(item.get('citation_id','')))[:64] or uuid.uuid4().hex
                if namespace=='chat_v2':
                    before=user_marker(session.get('messages',[]));after=user_marker(clean)
                    if after and after!=before:
                        session['last_user_activity_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
                    session['updated_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
                session['messages'] = clean
                first = next((m['content'] for m in clean if m['role'] == 'user'), '')
                if namespace!='chat_v2' or session.get('title_source')!='user' and (not session.get('title') or session['title']=='新会话'):
                    session['title'] = first.replace('\n', ' ').strip()[:42] or '新会话'
                if namespace == 'planner':
                    session['draft_plan'] = draft_plan
                    session['draft_issues'] = draft_issues or []
                    session['graph_thread'] = graph_thread
                _write(path, sessions)
                return
        raise ValueError('会话不存在，请刷新会话列表')


def get_session(root: Path, namespace: str, ident: str) -> dict:
    for session in list_sessions(root, namespace):
        if session.get('id') == ident:
            return session
    raise ValueError('会话不存在，请选择其他会话')
