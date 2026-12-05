"""Durable conversation requests with progress, truthful outcomes and continuation."""
import argparse
from contextlib import contextmanager
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

RESUMABLE={'paused','interrupted','failed','cancelled','partial'}

def write(path,value):
    from decision.request_events import write as atomic
    atomic(path,value)

def read(path):
    from decision.request_events import read as read_object
    return read_object(path)

def session_folder(base,ident):
    if not isinstance(ident,str) or not re.fullmatch('[0-9a-f]{32}',ident):raise ValueError('会话编号无效')
    folder=Path(base)/ident
    if folder.is_symlink():raise ValueError('会话目录不能是链接')
    folder.mkdir(parents=True,exist_ok=True)
    return folder

@contextmanager
def lock(folder):
    with (folder/'request-submit.lock').open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        yield

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()

def process_alive(record):
    from decision.job_control import process_start_ticks
    pid=record.get('pid')
    return isinstance(pid,int) and record.get('process_start_ticks') is not None and process_start_ticks(pid)==record['process_start_ticks']


def requests(base,ident,limit=50):
    folder=session_folder(base,ident)
    paths=sorted((folder/'requests').glob('*/request.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    rows=[]
    for path in paths[:limit]:
        row=read(path)
        if not row:continue
        row['active']=row.get('state') in ('queued','running') and process_alive(row)
        if row.get('state') in ('queued','running') and not row['active']:row['state']='interrupted'
        rows.append(row)
    return rows


def snapshot(base,ident,recover=True):
    folder=session_folder(base,ident)
    request_id=read(folder/'request-current.json').get('id')
    if not isinstance(request_id,str) or not re.fullmatch('[0-9a-f]{32}',request_id):return {}
    path=folder/'requests'/request_id
    record=read(path/'request.json')
    record['active']=record.get('state') in ('queued','running') and process_alive(record)
    if record.get('state') in ('queued','running') and not record['active']:
        from decision.request_events import pause_summary
        record.update(state='interrupted',message='请求进程已退出，终止原因未记录；可从已保存检查点继续。')
        if recover:
            from decision.conversations import get_session,save_session
            root=Path(__file__).resolve().parents[1]
            with lock(folder):
                latest=read(path/'request.json')
                if latest.get('state') in ('queued','running') and not process_alive(latest):
                    history=list(get_session(root,'chat_v2',ident).get('messages',[]))
                    result=read(path/'result.json')
                    if not any(m.get('request_id')==request_id and m.get('role')=='assistant' for m in history):
                        history.append({'role':'assistant','content':result.get('answer') or pause_summary(record['message'],path),'request_id':request_id})
                        save_session(root,'chat_v2',ident,history)
                    if result.get('state'):record.update(state=result['state'],message=result.get('message') or record['message'])
                    write(path/'request.json',record)
                    (path/'input.json').unlink(missing_ok=True)
    return record


def is_continue(question):
    return bool(re.fullmatch(r'(?:请|好的?[，,]?|好[，,]?)?(?:继续(?:处理|执行|上次任务|这个请求|此请求)?|接着(?:处理|执行)?|从中断处继续|恢复上次任务)[。！!\s]*',str(question).strip()))


def enqueue(root,base,ident,question,config,resume_request=None,*,automatic=False):
    from decision.conversations import get_session,save_session
    from decision.job_control import process_start_ticks
    folder=session_folder(base,ident)
    with lock(folder):
        if automatic and read(folder/'request-current.json').get('id')!=resume_request:return None
        if snapshot(base,ident,recover=False).get('active'):raise ValueError('这次会话仍在处理，请查看当前进度')
        resumed=None
        if not resume_request and is_continue(question) and snapshot(base,ident,recover=False).get('state')=='waiting_information':
            raise ValueError('当前请求等待补充信息，请先回答具体阻断；恢复更早请求可在监控中明确选择。')
        if resume_request or is_continue(question):
            candidates=[r for r in requests(base,ident) if r.get('state') in RESUMABLE and not r.get('continued_by')]
            resumed=next((r for r in candidates if not resume_request or r['id']==resume_request),None)
            if not resumed:raise ValueError('没有可续接的未完成请求，请说明新的目标')
            checkpoint=read(folder/'requests'/resumed['id']/'checkpoint.json')
            if not checkpoint:raise ValueError('旧请求没有执行检查点，请描述需要继续的具体目标；不会盲目重放操作')
        request_id=uuid.uuid4().hex
        path=folder/'requests'/request_id;path.mkdir(mode=0o700,parents=True)
        history=list(get_session(root,'chat_v2',ident).get('messages',[]))
        effective=resumed.get('effective_question') or resumed['question'] if resumed else question
        if resumed:
            # Follow-up commands are one-shot controls, not the scientific goal.
            # Use the answered goal saved before any model/tool work instead.
            effective = checkpoint.get('effective_question') or effective
            legacy = (checkpoint.get('task') or {}).get('request')
            if (re.match(r'^补充信息[：:]', effective) and isinstance(legacy, str)
                    and '\n\n用户补充信息：' in legacy):
                effective = legacy
        record={'id':request_id,'question':question,'effective_question':effective,'state':'queued','created_at':now(),
                'message':'已提交续接，保留原目标与成功步骤' if resumed else '问题已提交，等待处理',
                'resume_of':resumed['id'] if resumed else None,'root':str(root),'automatic':automatic,'auto_depth':resumed.get('auto_depth',0)+1 if automatic and resumed else 0}
        write(path/'input.json',{'question':effective,'history':history,'config':config,'resume_of':record['resume_of']})
        write(path/'request.json',record)
        if not automatic:
            public_question = re.sub(r'^(同意本次操作|跳过本次操作) [0-9a-f]{32}$', r'\1', question)
            public_question = re.sub(r'^补充信息[：:][0-9a-f]{32}[：:]', '补充信息：', public_question)
            history.append({'role':'user','content':public_question,'request_id':request_id})
        save_session(root,'chat_v2',ident,history)
        command=[sys.executable,'-m','decision.chat_requests','--root',str(root),'--base',str(base),'--session',ident,'--request',request_id]
        try:
            with (path/'worker.log').open('ab') as log:
                process=subprocess.Popen(command,cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            __import__('threading').Thread(target=process.wait,daemon=True).start()
            record.update(pid=process.pid,process_start_ticks=process_start_ticks(process.pid))
            write(path/'request.json',record);write(folder/'request-current.json',{'id':request_id})
            if resumed:
                previous=read(folder/'requests'/resumed['id']/'request.json');previous['continued_by']=request_id
                write(folder/'requests'/resumed['id']/'request.json',previous)
        except Exception:
            (path/'input.json').unlink(missing_ok=True)
            record.update(state='failed',message='请求进程启动失败',ended_at=now());write(path/'request.json',record)
            raise
    return request_id


def outcome_for(trace):
    task=next((r.get('result',{}) for r in reversed(trace) if r.get('tool')=='task_result'),{})
    if task.get('state')=='partial' or any(r.get('result',{}).get('partial_answer') for r in trace):return 'partial','已保留部分回答或检索证据，综合回答尚未完整，可继续'
    if task.get('state')=='finished_with_warnings':return 'finished_with_warnings','回答已生成，部分知识检索受限，请核对来源说明'
    if task.get('state')=='cancelled':return 'cancelled','本轮处理已停止，成功步骤保留，科学计算单独管理'
    if task.get('state')=='paused' or any(r.get('tool')=='request_limit' for r in trace):return 'paused','本轮暂停，执行进度已保存，可继续此请求'
    if task.get('state') in ('waiting_information','not_submitted'):return 'waiting_information','本轮目标尚未完成，请处理具体阻断'
    if task.get('mode')=='code' and task.get('state')=='failed':
        return 'failed','本轮脚本任务未完成，展开执行记录查看错误。此前提交的科学计算请到任务面板查看。'
    if task.get('state')=='failed':return 'failed','请求未完成，请查看实际错误和已完成步骤'
    if task.get('state') in ('submitted','associated'):return 'finished','已取得计算提交或关联回执，科学计算状态单独监控'
    if task.get('state')=='generated':return 'finished','脚本产物已生成，可在聊天预览和下载' if task.get('mode')=='code' else '新版报告已生成，可在聊天中下载'
    if task.get('state')=='environment_ready':return 'finished','环境已构建并验证，后续脚本可复用；科学环境未修改'
    if task.get('state')=='delivered':return 'finished','所需原脚本文件已提供，可直接下载'
    if task.get('state')=='registered':return 'finished','批次登记已核实完成，尚未提交科学计算'
    if not task:
        results=[r.get('result',{}) for r in trace if isinstance(r.get('result'),dict)]
        if any(r.get('submitted') or r.get('existing_run') for r in results):
            return 'finished','已取得计算提交或关联回执，科学计算状态单独监控'
        followup=next((r for r in reversed(results) if r.get('followup_id')),None)
        if followup:
            return 'waiting_information', '等待你确认本次操作' if followup.get('approval') else '等待你补充信息，已保存任务进度'
        if any(r.get('needs_information') and not (r.get('recovered') or r.get('superseded')) for r in results):return 'waiting_information','本轮等待补充信息，已完成步骤保留'
        if any((r.get('error') or r.get('blocked')) and not r.get('recovered') for r in results):return 'failed','本轮有未解决错误，请查看实际诊断'
        if any(r.get('registered') for r in results):
            return 'finished','登记工具已返回批次回执，尚未提交科学计算'
        if any(r.get('coordinate_receipts') for r in results):
            return 'finished','已从磁盘核实批次坐标声明，尚未提交计算'
    return 'finished','本轮回答已生成，请查看内容及实际执行记录'


def execute_request(root,base,ident,request_id):
    from decision.chat_activity import Activity
    from decision.chat_runtime import turn,save_state
    from decision.conversations import get_session,save_session
    from decision.chat_libraries import response_message
    from decision.chat_diagnostics import explain,record_current_failure
    from decision import request_events as events
    folder=session_folder(base,ident)
    if not re.fullmatch('[0-9a-f]{32}',request_id):raise ValueError('请求编号无效')
    path=folder/'requests'/request_id
    with lock(folder):record=read(path/'request.json')
    data=read(path/'input.json');state=read(folder/'state.json');state['_session_id']=ident
    persist=lambda value:save_state(folder/'state.json',value)
    activity=Activity(base,ident,request_id=request_id)
    outcome='failed';message='本轮未完成'
    try:
        record.update(state='running',started_at=now());write(path/'request.json',record)
        previous=folder/'requests'/data['resume_of'] if data.get('resume_of') else None
        checkpoint=events.initialize(root,state,base,previous)
        events.update_checkpoint(original_question=data['question'],goal=checkpoint.get('goal') or data['question'])
        if previous and checkpoint.get('task'):
            state['_resume_task']=checkpoint['task'];state['_resume_inputs_changed']=checkpoint.get('inputs_changed',False)
        def mark(tool):activity.mark(tool,events.LABELS.get(tool,'正在处理 '+tool))
        answer,trace=turn(root,state,base,data['question'],data['config'],data.get('history',[]),persist,on_tool=mark)
        outcome,message=outcome_for(trace)
        response=response_message(answer,trace)
    except BaseException as error:
        import socket
        from urllib.error import URLError
        failure=record_current_failure(base,ident,error,'request')
        timeout=isinstance(error,(TimeoutError,socket.timeout)) or isinstance(error,URLError) and isinstance(error.reason,(TimeoutError,socket.timeout))
        if timeout:
            outcome='paused';message='模型接口等待超时，成功步骤已保存，可继续此请求'
            events.save_task({**state.get('chat_task',{}),'state':'paused','pause_reason':message})
            answer=events.pause_summary(message)+'\n\n'+explain(error,'api')
        else:answer=explain(error);message='请求执行失败，实际诊断已返回聊天'
        if isinstance(state.get('chat_task'),dict):
            state['chat_task'].update(state=outcome,error=type(error).__name__,pause_reason=message)
            events.save_task(state['chat_task'])
        trace=[{'tool':'request_limit' if timeout else 'script_diagnostic','result':{'error':answer,'state':outcome,'script_failure':failure}}]
        response={'role':'assistant','content':answer}
    finally:
        (path/'input.json').unlink(missing_ok=True)
        state.pop('_resume_task',None);state.pop('_resume_inputs_changed',None)
    try:
        write(path/'result.json',{'answer':answer,'trace':trace,'state':outcome,'message':message})
        persist(state)
        with lock(folder):
            history=list(get_session(root,'chat_v2',ident).get('messages',[]))
            save_state(folder/('message_'+str(len(history))+'.json'),trace)
            response['request_id']=request_id
            if not any(m.get('role')=='assistant' and m.get('request_id')==request_id for m in history):history.append(response)
            save_session(root,'chat_v2',ident,history)
        record.update(state=outcome,ended_at=now(),message=message);write(path/'request.json',record)
        events.emit('request',message,state=outcome)
    finally:activity.finish(outcome,message)
    if outcome=='paused':
        from decision.background_continue import schedule
        schedule(root,base,ident,request_id,data.get('config',{}),state.get('chat_task') or {})


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--base',type=Path,required=True)
    parser.add_argument('--session',required=True);parser.add_argument('--request',required=True)
    args=parser.parse_args()
    execute_request(args.root.resolve(),args.base.resolve(),args.session,args.request)
