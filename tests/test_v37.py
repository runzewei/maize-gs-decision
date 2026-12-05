import ast,csv,gzip,hashlib,io,json,os,shutil,subprocess,sys,tarfile,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from decision.code_common import read,write,digest,artifacts

class LocalDockerFixture:
    """Transport fixture, NOT isolation. Executes only authored test code."""
    def __init__(self,root):
        self.root=Path(root);self.configuration=None;self.process=None;self.executions={};self.specs={}
    def inspect(self,ident):return {'Id':'container','Config':{'Labels':self.configuration['Labels']},'State':{'Running':True,'OOMKilled':False}}
    def request(self,method,path,data=None,binary=False,destination=None):
        if '/archive?' in path:raise AssertionError('Docker archive API cannot access tmpfs; use an attached exec export')
        if path.startswith('/containers/create'):
            self.configuration=data;self.output=self.root/'output';self.output.mkdir();self.input=Path(data['HostConfig']['Mounts'][0]['Source']);self.code=Path(data['HostConfig']['Mounts'][1]['Source']);return {'Id':'container'}
        if path.endswith('/exec'):
            ident=uuid.uuid4().hex;self.specs[ident]=data['Cmd'];return {'Id':ident}
        if path.startswith('/exec/') and path.endswith('/json'):
            ident=path.split('/')[2];process=self.executions.get(ident)
            return {'Running':process is not None and process.poll() is None,'ExitCode':process.poll() if process else None}
        if path.endswith('/kill') or method=='DELETE':
            for process in self.executions.values():
                if process.poll() is None:process.kill();process.wait()
            return {}
        return {}
    def capture(self,eid,stdout_path=None,stderr_path=None,destination=None,**kwargs):
        import threading
        from decision.code_manager import ExecCapture
        capture=ExecCapture();command=self.specs[eid]
        if destination:code=command[-1]
        else:code=(self.code/'script.py').read_text()
        code=code.replace("'/output'",repr(str(self.output))).replace('/inputs/',str(self.input)+'/').replace('/output/',str(self.output)+'/')
        entry=self.root/(eid+'.py');entry.write_text(code)
        out=open(destination or stdout_path,'wb');err=open(stderr_path or (self.root/(eid+'.stderr')),'wb')
        process=subprocess.Popen([sys.executable,str(entry)],cwd=self.output,stdout=out,stderr=err)
        self.executions[eid]=process
        if not destination:self.process=process
        capture.started.set()
        def wait():
            process.wait();out.close();err.close()
            if destination:capture.stderr.extend((self.root/(eid+'.stderr')).read_bytes())
            capture.finished.set()
        threading.Thread(target=wait,daemon=True).start()
        return capture

PLOT_CODE='''import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
p=pd.read_csv('/inputs/pred.tsv',sep='\\t');c=pd.read_csv('/inputs/checks.csv')
c=c[(c.year==2024)&(c.site=='YaL')];c['value']=pd.to_numeric(c['PH_6500'],errors='coerce')
r=c.groupby('variety',as_index=False).agg(mean=('value','mean'),n=('value','count')).dropna(subset=['mean'])
t=p[(p.year==2024)&(p.site=='YaL')&(p.trait=='PH_6500')].nlargest(20,'prediction')
assert not t.offspring_id.duplicated().any()
fig,ax=plt.subplots(figsize=(12,6));ax.bar(t.offspring_id,t.prediction,color='#4E79A7',label='Candidate prediction')
for row,color in zip(r.itertuples(),['#59A14F','#E15759','#F28E2B','#B07AA1','#79706E']):
    ax.axhline(row.mean,color=color,linestyle='--',label=f'{row.variety} observed mean (2024, n={row.n})')
ax.set_ylabel('Original trait scale');ax.set_title('2024 | YaL | PH_6500');ax.set_ylim(bottom=0);ax.tick_params(axis='x',rotation=65);ax.legend(fontsize=7)
fig.tight_layout();fig.savefig('/output/候选与对照.png',dpi=150);fig.savefig('/output/候选与对照.pdf');plt.close(fig)
r.to_csv('/output/对照均值.tsv',sep='\\t',index=False);t.to_csv('/output/候选数据.tsv',sep='\\t',index=False)
print(r.to_json(orient='records'))
'''

class CodeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.base=self.root/'conversations/chat_v2';self.ident='a'*32
        self.env=patch.dict(os.environ,{'GS_CODE_QUEUE':str(self.root/'queue'),'GS_CONVERSATION_DIR':str(self.base.parent)});self.env.start()
        from decision.code_jobs import queue
        write(queue()/'health.json',{'state':'ready','heartbeat':time.time()})
        self.state={'_session_id':self.ident,'files':{}}
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def upload(self,name,text):
        path=self.base/self.ident/'files'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
        self.state['files'][name]={'name':name,'relative':str(path.relative_to(self.base))};return path
    def submit(self,code,inputs=(),expected=('answer.json',),**kw):
        from decision.code_jobs import submit
        return submit(self.root,self.state,self.base,dict(title='对照比较',language='python',code=code,inputs=list(inputs),expected_outputs=list(expected),**kw))
    def perform(self,ident,**kw):
        from decision.code_manager import perform
        target=self.root/('docker-fixture-'+uuid.uuid4().hex);target.mkdir();engine=LocalDockerFixture(target)
        perform(engine,self.root/'queue',self.root/'queue','test-image',ident,os.getuid(),os.getgid(),lambda:None)
        return engine
    def test_actual_plot_and_reference_statistics_preserve_originals(self):
        import pandas as pd
        pred='year\tsite\ttrait\toffspring_id\tprediction\n'+''.join(f'2024\tYaL\tPH_6500\tP{i}\t{250+i/100}\n' for i in range(320))
        checks='year,site,variety,PH_6500\n'+''.join(f'2024,YaL,C{i},{v}\n' for i in range(5) for v in [240+i,260+i])+ '2024,YaL,C0,NA\n2023,YaL,C0,99999\n2024,XiX,C0,99999\n'
        p=self.upload('pred.tsv',pred);c=self.upload('checks.csv',checks);before=(p.read_bytes(),c.read_bytes())
        result=self.submit(PLOT_CODE,[{'name':'pred.tsv','source':'attachment','file':'pred.tsv'},{'name':'checks.csv','source':'attachment','file':'checks.csv'}],['候选与对照.png','候选与对照.pdf','对照均值.tsv','候选数据.tsv'])
        self.perform(result['job_id'])
        from decision.code_jobs import status,read_output
        result=status(self.root,self.state,self.base,{'job_id':result['job_id']});self.assertEqual(result['state'],'completed',result)
        path=self.root/'queue'/result['job_id']/'output';means=pd.read_csv(path/'对照均值.tsv',sep='\t')
        self.assertEqual(means['n'].tolist(),[2]*5);self.assertEqual(means['mean'].tolist(),[250,251,252,253,254])
        self.assertEqual(len(pd.read_csv(path/'候选数据.tsv',sep='\t')),20)
        self.assertGreater((path/'候选与对照.png').stat().st_size,5000);self.assertEqual(before,(p.read_bytes(),c.read_bytes()))
        self.assertIn('C0',read_output(self.state,{'job_id':result['job_id'],'path':'对照均值.tsv'})['text'])
    def test_script_error_is_actual_stderr_then_corrected_job_can_finish(self):
        result=self.submit("raise ValueError('missing required column: site')");self.perform(result['job_id'])
        from decision.code_jobs import status
        failed=status(self.root,self.state,self.base,{'job_id':result['job_id']})
        self.assertEqual(failed['state'],'failed');self.assertIn('missing required column: site',failed['stderr'])
        fixed=self.submit("from pathlib import Path\nPath('/output/answer.json').write_text('{\"ok\": true}')",parent_job=result['job_id'])
        self.perform(fixed['job_id']);self.assertEqual(status(self.root,self.state,self.base,{'job_id':fixed['job_id']})['state'],'completed')
    def test_zero_exit_without_expected_artifact_does_not_claim_completion(self):
        result=self.submit('print("finished")');self.perform(result['job_id'])
        from decision.code_jobs import status
        failed=status(self.root,self.state,self.base,{'job_id':result['job_id']})
        self.assertEqual(failed['state'],'failed');self.assertIn('未生成',failed['error'])
    def test_invalid_png_does_not_count_as_success(self):
        result=self.submit("open('/output/fake.png','w').write('not an image')",expected=['fake.png']);self.perform(result['job_id'])
        self.assertEqual(read(self.root/'queue'/result['job_id']/'status.json')['state'],'failed')
    def test_source_path_and_cross_session_artifact_are_rejected(self):
        from decision.code_jobs import source,status
        with self.assertRaises(ValueError):source(self.root,self.state,self.base,{'source':'result','run':'foreign','path':'/etc/passwd'})
        job=self.submit('print(1)')
        with self.assertRaises(ValueError):status(self.root,{'_session_id':'b'*32},self.base,{'job_id':job['job_id']})
    def test_unknown_root_path_cannot_be_selected_as_attachment(self):
        with self.assertRaises(ValueError):self.submit('print(1)',[{'name':'secret','source':'attachment','file':'/etc/passwd'}])
    def test_expired_script_job_stops_actual_child_and_records_timeout(self):
        result=self.submit('import time;time.sleep(60)')
        write(self.root/'queue'/result['job_id']/'status.json',{'state':'queued','start_epoch':time.time()-900})
        engine=self.perform(result['job_id'])
        self.assertIsNotNone(engine.process.poll())
        self.assertEqual(read(self.root/'queue'/result['job_id']/'status.json')['state'],'timed_out')
    def test_queued_job_is_not_duplicated_after_frontend_state_loss(self):
        code="open('/output/answer.json','w').write('{}')"
        first=self.submit(code);self.state['code_jobs']=[]
        second=self.submit(code)
        self.assertTrue(second['reused']);self.assertEqual(first['job_id'],second['job_id'])
    def test_queued_cancel_never_starts_executor(self):
        from decision.code_jobs import cancel
        from decision.code_manager import perform
        from unittest.mock import Mock
        result=self.submit('print(1)');cancel(self.state,{'job_id':result['job_id']});engine=Mock()
        perform(engine,self.root/'queue',self.root/'queue','test',result['job_id'],os.getuid(),os.getgid(),lambda:None)
        engine.request.assert_not_called();self.assertEqual(read(self.root/'queue'/result['job_id']/'status.json')['state'],'cancelled')
    def test_idempotence_even_when_request_worker_did_not_persist_state(self):
        result=self.submit('print(1)');self.state['code_jobs']=[]
        again=self.submit('print(1)');self.assertEqual(again['job_id'],result['job_id']);self.assertTrue(again['reused'])
    def test_docker_contract_gives_no_socket_workspace_secrets_or_network_to_code(self):
        from decision.code_manager import configuration
        result=configuration('image',Path('/job'),{'id':'a'*32,'language':'r'},1000,1000,'queue')
        host=result['HostConfig'];self.assertTrue(host['ReadonlyRootfs']);self.assertEqual(host['NetworkMode'],'none');self.assertEqual(host['CapDrop'],['ALL'])
        self.assertEqual([m['Target'] for m in host['Mounts']],['/inputs','/code']);self.assertTrue(all(m['ReadOnly'] for m in host['Mounts']))
        self.assertNotIn('/var/run/docker.sock',str(result));self.assertEqual(result['User'],'1000:1000')
        self.assertEqual(host['Memory'],2*1024**3);self.assertIn('/output',host['Tmpfs']);self.assertIn('GS_LLM_API_KEY=',result['Env'])
    def test_tar_output_symlink_and_traversal_rejected(self):
        from decision.code_manager import extract
        for name,kind in [('../secret',tarfile.REGTYPE),('output/link',tarfile.SYMTYPE)]:
            archive=self.root/(uuid.uuid4().hex+'.tar')
            with tarfile.open(archive,'w') as stream:
                item=tarfile.TarInfo(name);item.type=kind;item.linkname='/etc/passwd';stream.addfile(item)
            with self.assertRaises(ValueError):extract(archive,self.root/uuid.uuid4().hex,(os.getuid(),os.getgid()))
    def test_missing_runner_fails_clearly_and_never_runs_locally(self):
        write(self.root/'queue/health.json',{'state':'stopped'})
        with patch('subprocess.Popen',side_effect=AssertionError('no local fallback')):result=self.submit('print(1)')
        self.assertIn('needs_information',result)
    def test_python_syntax_error_rejected_before_enqueue(self):
        with self.assertRaises(SyntaxError):self.submit('if:')
    def test_plot_intent_is_execution_but_how_to_and_code_only_are_not(self):
        from decision.execution_intent import code_requested
        self.assertTrue(code_requested('可以帮我根据结果绘制柱形图吗'))
        self.assertFalse(code_requested('如何绘制柱形图'))
        self.assertFalse(code_requested('只给代码，不要运行'))
    def test_no_artifact_receipt_means_code_task_is_not_complete(self):
        from decision.agent_task import Task
        task=Task('请绘制柱形图',{},lambda:None)
        self.assertEqual(task.mode,'code');answer,result=task.finish('图已完成')
        self.assertNotEqual(result['result']['state'],'generated');self.assertNotEqual(answer,'图已完成')

    def test_wrong_container_record_is_not_deleted(self):
        from decision.code_manager import perform
        from unittest.mock import Mock
        result=self.submit('print(1)');path=self.root/'queue'/result['job_id']
        write(path/'status.json',{'state':'running','container_id':'unrelated'})
        engine=Mock();engine.inspect.return_value={'Config':{'Labels':{}},'State':{'Running':True}}
        perform(engine,self.root/'queue',self.root/'queue','image',result['job_id'],os.getuid(),os.getgid(),lambda:None)
        self.assertFalse(any(args.args and args.args[0]=='DELETE' for args in engine.request.call_args_list))

    def test_real_agent_tool_loop_reads_error_repairs_runs_and_obtains_artifact(self):
        from decision.agent_loop import run
        from decision.agent_task import Task
        from decision.chat_runtime import execute
        from decision.chat_activity import Activity
        from decision.chat_libraries import response_message
        self.upload('pred.tsv','year\tsite\ttrait\toffspring_id\tprediction\n2024\tYaL\tPH_6500\tP1\t260\n')
        self.upload('checks.csv','year,site,variety,PH_6500\n2024,YaL,C0,250\n')
        inputs=[{'name':'pred.tsv','source':'attachment','file':'pred.tsv'},{'name':'checks.csv','source':'attachment','file':'checks.csv'}]
        call_number=[0]
        def call(tool,args):return {'role':'assistant','tool_calls':[{'id':uuid.uuid4().hex,'type':'function','function':{'name':tool,'arguments':json.dumps(args,ensure_ascii=False)}}]}
        def model(*args):
            step=call_number[0];call_number[0]+=1
            if step==0:return call('plan_task',{'mode':'code','goal':'绘制对照图','steps':['读取数据','实际运行绘图','读取均值表后解释']})
            if step==1:return call('run_code',dict(title='绘图尝试',language='python',code="raise ValueError('unknown plotting column')",inputs=inputs,expected_outputs=['候选与对照.png']))
            if step in (2,4):return call('code_status',{'job_id':self.state['code_jobs'][-1]['job_id']})
            if step==3:return call('run_code',dict(title='修正列名后绘图',language='python',code=PLOT_CODE,inputs=inputs,expected_outputs=['候选与对照.png','对照均值.tsv'],parent_job=self.state['code_jobs'][-1]['job_id']))
            if step==5:return call('read_code_output',{'job_id':self.state['code_jobs'][-1]['job_id'],'path':'对照均值.tsv'})
            return {'role':'assistant','content':'已生成候选柱形图及实测对照参考线，C0均值来自实际输出表。'}
        def executor(name,args):
            if name=='code_status' and read(self.root/'queue'/args['job_id']/'status.json').get('state')=='queued':self.perform(args['job_id'])
            return execute(self.root,self.state,self.base,name,args,{},[])
        activity=Activity(self.base,self.ident)
        try:
            task=Task('请绘制柱形图并比较对照均值',self.state,lambda:None)
            answer,trace=run([{'role':'user','content':task.question}],model,executor,lambda:None,task=task)
            self.assertTrue(task.satisfied());self.assertEqual(task.row['state'],'generated')
            self.assertEqual(len(self.state['code_jobs']),2)
            self.assertIn('unknown plotting column',json.dumps(trace))
            message=response_message(answer,trace);self.assertEqual(len(message['code_jobs']),2)
        finally:activity.finish()

class PublicDownloadTests(unittest.TestCase):
    def test_private_and_metadata_addresses_are_denied(self):
        from decision.public_data import public_url
        for address in ('127.0.0.1','10.0.0.1','169.254.169.254','::1'):
            with patch('socket.getaddrinfo',return_value=[(0,0,0,'',(address,443))]):
                with self.assertRaises(ValueError):public_url('https://public.example/data.csv')
    def test_credentials_in_url_are_denied(self):
        from decision.public_data import public_url
        with self.assertRaises(ValueError):public_url('https://user:password@example.com/data.csv')
    def test_resolved_public_ip_is_pinned(self):
        from decision.public_data import public_url
        with patch('socket.getaddrinfo',return_value=[(0,0,0,'',('8.8.8.8',443))]):self.assertEqual(public_url('https://example.com/a.csv?x=1'),('example.com','8.8.8.8','/a.csv','x=1'))

    def test_download_creates_auditable_snapshot_without_executing_content(self):
        from decision.public_data import fetch
        import io
        class Response(io.BytesIO):
            status=200
            def getheader(self,key,default=None):return {'Content-Length':'8','Content-Type':'text/csv'}.get(key,default)
        class Connection:
            def __init__(self,*args):pass
            def request(self,*args,**kwargs):pass
            def getresponse(self):return Response(b'x,y\n1,2\n')
            def close(self):pass
        with tempfile.TemporaryDirectory() as tmp,patch('decision.public_data.PinnedHTTPS',Connection),patch('socket.getaddrinfo',return_value=[(0,0,0,'',('8.8.8.8',443))]):
            state={'_session_id':'a'*32}
            result=fetch(state,Path(tmp),{'url':'https://example.com/data.csv'})
            path=Path(tmp)/result['relative']
            self.assertEqual(path.read_bytes(),b'x,y\n1,2\n');self.assertEqual(result['sha256'],digest(path));self.assertIn(result['download_id'],state['code_downloads'])

if __name__=='__main__':unittest.main()
