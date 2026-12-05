"""Read request evidence and current computation state without inferring a cause."""
from pathlib import Path
import re
from decision.chat_requests import read, snapshot


def collect(root, state, base):
    ident=state.get('_session_id')
    if not isinstance(ident,str) or not re.fullmatch('[0-9a-f]{32}',ident):
        raise ValueError('缺少当前会话身份')
    folder=Path(base)/ident
    if folder.is_symlink():raise ValueError('会话目录不能为链接')
    recent=[]
    candidates=sorted((folder/'requests').glob('*/request.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    for path in candidates[:5]:
        record=read(path)
        recent.append({key:record.get(key) for key in ('id','question','state','message','created_at','started_at','ended_at')})
    failures=[]
    candidates=sorted(folder.glob('script-error-*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    for path in candidates[:5]:
        if path.is_symlink():continue
        record=read(path)
        failures.append({key:record.get(key) for key in ('time','request_id','stage','diagnostic','frames','exception_chain')})
    old=state.get('last_interrupted_task')
    if not isinstance(old,dict):old={}
    result={'current_request':snapshot(base,ident),'recent_requests':recent,'failures':failures,
            'historical_interrupted_task':{key:old.get(key) for key in ('mode','state','request','updated_at','contract','receipt','error')},
            'historical_submission_record':state.get('submission_status'),
            'execution_checkpoints':[{k:r.get(k) for k in ('id','state','message','resume_of','continued_by')} for r in __import__('decision.chat_requests',fromlist=['requests']).requests(base,ident,10)],
            'evidence_rules':['提交记录中的旧PID不证明当前存活；以job.active和终止记录核对。',
                              '聊天请求中断、数据追加失败和计算进程退出是不同事件，须按请求编号和任务对应。',
                              'receipt为空不证明后台未启动或没有异常；没有退出记录和堆栈就说明原因未记录。']}
    if state.get('run'):
        from decision.chat_panels import snapshot as run_snapshot
        try:result['computation']=run_snapshot(root,state['run'])
        except (ValueError,OSError) as error:result['computation_read_error']=type(error).__name__+': '+str(error)
    return result
