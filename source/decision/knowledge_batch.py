"""Incremental folder ingestion; publish bounded batches, preserve existing libraries."""
import argparse,json,os,sys,time,traceback
from pathlib import Path
from decision.chat_runtime import save_state
from decision.libraries import (storage,_lock,folder_batch,submit,build_job,current,recent_jobs,LIBRARIES,MAX_BATCH_BYTES,_process_token)

def run_batches(root,folder,library,wait_seconds=0):
    base=storage(root)/'bulk_import';base.mkdir(parents=True,exist_ok=True)
    state_path=base/(library+'-state.json');log_path=base/(library+'.log')
    with _lock(base,library+'.lock'):
        state={'library':library,'folder':folder,'status':'running','pid':os.getpid(),'process_token':_process_token(os.getpid()),'completed_batches':0,'added_this_run':0}
        def report(message):
            state['message']=message;state['updated_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z');save_state(state_path,state)
            with log_path.open('a',encoding='utf8') as log:log.write(state['updated_at']+' '+message+'\n')
            print(message,flush=True)
        try:
            report('开始增量入库；已经成功发布的文件将跳过。')
            deadline=time.monotonic()+wait_seconds
            while any(j.get('status') in ('queued','running') for j in recent_jobs(root,10000)):
                if time.monotonic()>=deadline:raise ValueError('已有文献入库任务运行，请等完成后重新执行')
                report('等待现有文献任务完成…');time.sleep(5)
            for _ in range(2000):
                batch=folder_batch(root,folder,library,limit=20)
                state['last_scan_count']=batch.get('scanned')
                documents=[];size=0
                for doc in batch['documents']:
                    if size+doc['bytes']>MAX_BATCH_BYTES:break
                    documents.append(doc);size+=doc['bytes']
                if not documents:
                    if batch['documents']:raise ValueError('单批容量不足，请核对文件大小')
                    state['status']='succeeded';state['published_documents']=len(current(root,library).get('documents',{}))
                    report('文件夹可处理PDF已全部入库或已存在；本库当前文献数：'+str(state['published_documents']))
                    return state
                ident=submit(root,library,documents,background=False)
                state['job']=ident;report('正在构建第'+str(state['completed_batches']+1)+'批，共'+str(len(documents))+'篇；任务 '+ident)
                result=build_job(root,ident)
                if result.get('status')!='succeeded':raise ValueError(result.get('message','构建失败'))
                state['completed_batches']+=1;state['added_this_run']+=result.get('added',0)
                report('本批已发布；累计新增'+str(state['added_this_run'])+'篇。')
            raise ValueError('达到批次数限制，请检查文件夹或重新运行')
        except Exception as error:
            state['status']='failed';report('停止：'+str(error)+'；已有发布版本保留，修复问题后可重跑。');return state

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--folder',default='density_papers');p.add_argument('--library',choices=list(LIBRARIES),default='density');p.add_argument('--wait-seconds',type=int,default=0);p.add_argument('--status',action='store_true');a=p.parse_args()
    if a.status:
        from decision.libraries import catalog
        state_path=storage(a.root)/'bulk_import'/(a.library+'-state.json')
        bulk=json.loads(state_path.read_text()) if state_path.is_file() else None
        if bulk and bulk.get('status')=='running' and _process_token(bulk.get('pid',0))!=bulk.get('process_token'):
            bulk=dict(bulk,status='interrupted',message='批量进程已退出，可重新执行增量入库；已有发布文献保留。')
        result={'libraries':catalog(a.root),'bulk':bulk,'recent_jobs':[{k:j.get(k) for k in ('id','library','status','message','added')} for j in recent_jobs(a.root,5)]}
    else:result=run_batches(a.root,a.folder,a.library,max(0,a.wait_seconds))
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return 1 if result.get('status')=='failed' else 0
if __name__=='__main__':raise SystemExit(main())
