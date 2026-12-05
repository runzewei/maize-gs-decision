"""Per-conversation request liveness, separate from scientific-job completion.

A heartbeat proves only a live request thread, never scientific progress.
The owner PID, native TID and Linux thread start time avoid stale PID reuse.
"""
import contextvars,datetime,json,os,threading,time,uuid,fcntl
from pathlib import Path
_CURRENT=contextvars.ContextVar('maizegs_activity',default=None)

def thread_birth(pid,tid):
    try:return Path(f'/proc/{int(pid)}/task/{int(tid)}/stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,ValueError,IndexError):return None

def location(base,ident):
    if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ValueError('会话ID无效')
    return Path(base)/ident/'activity.json'

def snapshot(base,ident):
    path=location(base,ident)
    try:row=json.loads(path.read_text())
    except (OSError,ValueError):return {}
    if not isinstance(row, dict):
        return {'state': 'unverified', 'active': False, 'elapsed_seconds': 0,
                'message': '活动记录格式异常，预期为 JSON 对象。'}
    now=time.time();running=row.get('state')=='running'
    row['elapsed_seconds']=max(0,int((now if running else row.get('ended',now))-row.get('started',now)))
    row['stage_seconds']=max(0,int(now-row.get('stage_started',now))) if running else 0
    row['heartbeat_age_seconds']=max(0,int(now-row.get('heartbeat',0)))
    birth=thread_birth(row.get('pid',0),row.get('tid',0))
    row['active']=bool(running and birth and birth==row.get('thread_birth') and row['heartbeat_age_seconds']<=20)
    if running and not row['active']:
        row['elapsed_seconds']=max(0,int(row.get('heartbeat',row.get('started',now))-row.get('started',now)))
        row['state']='unverified';row['message']='上轮请求的活动状态未核实，可能已中断；请核对登记清单和日志，不要连续重复提交。'
    return row

class ActivityBusy(ValueError):pass

class Activity:
    def __init__(self,base,ident,notify=None,request_id=None):
        self.path=location(base,ident);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.guard=self.path.with_suffix('.lock').open('a+')
        try:fcntl.flock(self.guard.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.guard.close();raise ActivityBusy('当前会话已有请求在处理，请先查看当前状态，不要重复提交')
        self.notify=notify;self.lock=threading.RLock();self.stop=threading.Event();self.cancelled=threading.Event();self.owner=threading.current_thread()
        now=time.time();pid=os.getpid();tid=threading.get_native_id()
        self.row={'request_id':request_id or uuid.uuid4().hex,'state':'running','phase':'received','message':'请求已收到，正在检查输入','started':now,'stage_started':now,'heartbeat':now,'pid':pid,'tid':tid,'thread_birth':thread_birth(pid,tid)}
        self._write();self.token=_CURRENT.set(self)
        self.worker=threading.Thread(target=self._heartbeat,daemon=True);self.worker.start()
    def _write(self):
        from decision.chat_runtime import save_state
        save_state(self.path,dict(self.row))
    def _heartbeat(self):
        while not self.stop.wait(2):
            if not self.owner.is_alive():return
            with self.lock:
                self.row['heartbeat']=time.time();self._write()
    def mark(self,phase,message):
        changed=self.row.get('phase')!=phase
        with self.lock:
            self.row.update(phase=phase,message=message,stage_started=time.time(),heartbeat=time.time());self._write()
            elapsed=int(time.time()-self.row['started'])
        if changed:
            from decision.request_events import emit,ENTRYPOINTS,update_checkpoint
            update_checkpoint(phase=phase,phase_message=message)
            emit('phase',message,state='entered',tool=phase,entrypoints=ENTRYPOINTS.get(phase,[]))
        if self.notify:self.notify(message,elapsed)
    def finish(self,state='finished',message='本轮处理结束，不代表科学计算已完成'):
        self.stop.set()
        with self.lock:
            self.row.update(state=state,message=message,ended=time.time(),heartbeat=time.time());self._write()
        _CURRENT.reset(self.token)
        fcntl.flock(self.guard.fileno(),fcntl.LOCK_UN);self.guard.close()

def mark_current(phase,message):
    item=_CURRENT.get()
    if item:item.mark(phase,message)

def is_cancelled():
    item=_CURRENT.get()
    return bool(item and (item.cancelled.is_set() or (item.path.parent/'requests'/item.row['request_id']/'cancel-requested.json').is_file()))

def current_request_id():
    item = _CURRENT.get()
    return item.row['request_id'] if item else None

def set_submission_status(state, status):
    request_id = current_request_id()
    state['submission_status'] = {**status, 'request_id': request_id} if request_id else status

def render(st,base,ident):
    import html
    row=snapshot(base,ident)
    if not row:return
    icon='◔' if row.get('active') else {'failed':'!','waiting':'?','unverified':'!','interrupted':'!','paused':'!','partial':'!','finished_with_warnings':'?','cancelled':'!','waiting_information':'?'}.get(row.get('state'),'✓')
    css='mg-activity-spin' if row.get('active') else ''
    text=html.escape(row.get('message',''))
    st.markdown('<div class="mg-activity" role="status"><span class="'+css+'">'+icon+'</span><div>'+text+'<small>本轮已用 '+str(row['elapsed_seconds'])+' 秒 · 请求 '+html.escape(row.get('request_id','')[:8])+'</small></div></div>',unsafe_allow_html=True)
    if row.get('active') and row.get('stage_seconds',0)>120:st.caption('当前步骤已超过2分钟；心跳只说明请求线程仍在，不能证明已登记成功。')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--status',action='store_true');parser.add_argument('--session')
    args=parser.parse_args();base=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    ids=[args.session] if args.session else [p.parent.name for p in base.glob('*/activity.json')]
    print(json.dumps([dict(session=i,**snapshot(base,i)) for i in ids],ensure_ascii=False,indent=2))


def run_with_progress(work, on_tick, interval=0.5):
    """Execute tools in a context-propagated worker; UI updates stay on the caller."""
    from concurrent.futures import ThreadPoolExecutor, wait
    context = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='maizegs-request') as pool:
        future = pool.submit(context.run, work)
        try:
            while not future.done():
                on_tick()
                wait([future], timeout=interval)
        except BaseException:
            item=_CURRENT.get()
            if item:item.cancelled.set()
            # Keep the activity lock until an in-flight tool returns. The loop
            # then stops before another action; do not orphan a mutation.
            raise
        return future.result()
