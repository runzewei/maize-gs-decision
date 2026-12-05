"""Resume an authorized paused request when its own queued work terminates."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path
from decision.chat_requests import read,write,session_folder,enqueue

def waiting(task):
    return {'environments':[i for i,r in task.get('environment_jobs',{}).items() if r.get('state') in ('queued','building')],
            'scripts':[i for i,r in task.get('code_jobs',{}).items() if r.get('state') in ('queued','running','waiting_environment')]}

def ready(state,targets):
    from decision.environment_jobs import owned as environment
    from decision.code_jobs import owned as code
    for kind,ids,op in [('environments',targets['environments'],environment),('scripts',targets['scripts'],code)]:
        for ident in ids:
            path,_=op(state,ident)
            if read(path/'status.json').get('state') in ('queued','building','running','waiting_environment',None):return False
    return True

def schedule(root,base,ident,request_id,config,task):
    targets=waiting(task)
    if not any(targets.values()):return
    folder=session_folder(base,ident)/'requests'/request_id;record=read(folder/'request.json')
    if record.get('auto_depth',0)>=3:return
    write(folder/'background-input.json',{'config':config,'targets':targets,'created_epoch':time.time()})
    record.update(auto_resume='waiting',message='后台任务仍在运行；就绪或失败后将自动接续原目标，无需重复输入继续')
    write(folder/'request.json',record)
    try:
        with (folder/'background.log').open('ab') as log:
            process=subprocess.Popen([sys.executable,'-m','decision.background_continue','--root',str(root),'--base',str(base),
                 '--session',ident,'--request',request_id],cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        __import__('threading').Thread(target=process.wait,daemon=True).start()
    except Exception as error:
        (folder/'background-input.json').unlink(missing_ok=True)
        record.update(auto_resume='failed',message='自动接续进程未能启动：'+type(error).__name__+'；后台任务仍单独运行，可从检查点继续')
        write(folder/'request.json',record)

def monitor(root,base,ident,request_id):
    folder=session_folder(base,ident);path=folder/'requests'/request_id;payload=path/'background-input.json'
    data=read(payload)
    try:
        if not data:return
        while time.time()-data['created_epoch']<2100:
            record=read(path/'request.json')
            if read(folder/'request-current.json').get('id')!=request_id or record.get('state')!='paused' or record.get('continued_by'):return
            state=read(folder/'state.json');state['_session_id']=ident
            if ready(state,data['targets']):
                enqueue(root,base,ident,'后台任务已结束，自动接续原目标',data['config'],resume_request=request_id,automatic=True)
                return
            time.sleep(2)
        record=read(path/'request.json');record.update(auto_resume='expired',message='后台等待超过35分钟，已保留检查点，请查看具体任务状态')
        write(path/'request.json',record)
    finally:payload.unlink(missing_ok=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--base',type=Path,required=True)
    p.add_argument('--session',required=True);p.add_argument('--request',required=True);a=p.parse_args()
    monitor(a.root,a.base,a.session,a.request)
