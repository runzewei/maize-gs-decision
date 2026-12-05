"""Browser-local active conversation, independent of widget identity and ordering."""
import hashlib
import json
from collections import Counter

ACTIVE='chat_session'  # Preserve existing state consumers; never bind a widget.
PICKER='mg_session_picker'
SEEN='mg_seen_session_replies'


def activate(state,ident):
    if state.get(ACTIVE)!=ident:state.pop('mg_prompt',None)
    state[ACTIVE]=ident
    state['mg_view']='chat'


def resolve(state,sessions):
    ids=[row['id'] for row in sessions]
    if not ids:raise ValueError('没有可用会话，请刷新列表')
    if state.get(ACTIVE) not in ids:activate(state,ids[0])
    return state[ACTIVE]


def select(state):
    # Called only for a committed user selection, never for a timed refresh.
    ident=state.get(PICKER)
    if ident:activate(state,ident)


def reply_token(row):
    answer=next((m for m in reversed(row.get('messages',[])) if m.get('role')=='assistant'),None)
    if answer is None:return ''
    return hashlib.sha256(json.dumps([answer.get('request_id'),answer.get('content','')],ensure_ascii=False).encode()).hexdigest()


def labels(state,sessions,active):
    seen=state.setdefault(SEEN,{})
    seen={row['id']:seen.get(row['id'],reply_token(row)) for row in sessions}
    state[SEEN]=seen
    counts=Counter(str(row.get('title') or '新会话') for row in sessions)
    result={}
    for row in sessions:
        ident=row['id'];title=str(row.get('title') or '新会话');token=reply_token(row)
        if ident==active:seen[ident]=token
        result[ident]=title+(' · '+ident[:8] if counts[title]>1 else '')+(' · 有新回复' if seen[ident]!=token else '')
    return result


def render_picker(st,state,sessions,*,query=None,viewing_chat=True):
    ids=[r['id'] for r in sessions]
    if state.get(ACTIVE) not in ids and query is not None and query.get('chat') in ids:
        state[ACTIVE]=query.get('chat')
    ident=resolve(state,sessions);ids=[r['id'] for r in sessions]
    display=labels(state,sessions,ident if viewing_chat else None)
    # Re-seed the temporary widget on every full rerun. A changed option list,
    # title, framework default or widget cleanup cannot overwrite ACTIVE.
    state[PICKER]=ident
    st.selectbox('最近的对话',ids,index=ids.index(ident),format_func=display.get,
                 key=PICKER,on_change=select,args=(state,),help='按最近提问排序；刷新和其他会话的新回复不会切换当前会话。')
    if query is not None and query.get('chat')!=ident:query['chat']=ident
    return ident


def queue_prompt(state,ident,text):
    state['mg_prompt']={'session_id':ident,'text':text}


def take_prompt(state,ident):
    prompt=state.pop('mg_prompt',None)
    return prompt.get('text') if isinstance(prompt,dict) and prompt.get('session_id')==ident else None


def is_current(state,ident):return state.get(ACTIVE)==ident


def history_revision(path):
    """Cheap polling marker; no selection state or history contents are changed."""
    try:
        stat=path.stat();return stat.st_mtime_ns,stat.st_size
    except FileNotFoundError:return None
