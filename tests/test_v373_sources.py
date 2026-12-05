import hashlib,json,os,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch,Mock
import sys
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from decision.code_common import read,write
from decision.code_jobs import read_script,list_jobs,verified_script

QUESTION='可以提供你生成的自定义脚本文件吗'

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.session='a'*32
        self.env=patch.dict(os.environ,GS_CODE_QUEUE=str(self.root/'queue'),GS_CONVERSATION_DIR=str(self.root/'conversations'));self.env.start()
        self.state={'_session_id':self.session,'files':{}};self.original='# 原始脚本\r\nprint("A&B", 1 < 2)\r\n'.encode()
        self.ident=self.make_job(self.original)
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def make_job(self,data,language='python',session=None,created=None):
        ident=uuid.uuid4().hex;path=self.root/'queue'/ident;(path/'code').mkdir(parents=True)
        (path/'code'/('script.py' if language=='python' else 'script.R')).write_bytes(data)
        write(path/'request.json',{'id':ident,'session_id':session or self.session,'language':language,'title':'预测Top20与对照比较',
              'script_sha256':hashlib.sha256(data).hexdigest(),'created_epoch':created or time.time(),'inputs':[],'expected_outputs':['old.png']})
        write(path/'status.json',{'state':'completed','exit_code':0,'artifacts':[]})
        return ident

    def test_original_python_bytes_hash_and_filename_are_preserved_without_running(self):
        with patch('subprocess.Popen') as execute:
            result=read_script(self.state,{'job_id':self.ident})
            request,path,data,name=verified_script(self.state,self.ident)
        execute.assert_not_called();self.assertEqual(data,self.original)
        self.assertEqual(result['script_source']['sha256'],hashlib.sha256(data).hexdigest())
        self.assertTrue(name.endswith('.py'));self.assertNotIn(self.ident,name)
        self.assertFalse(result['truncated']);self.assertEqual(result['script_source']['execution_state'],'completed')

    def test_r_source_is_available_with_executor_offline(self):
        ident=self.make_job(b'plot(1:4)\n',language='r')
        result=read_script(self.state,{'job_id':ident})
        self.assertTrue(result['script_source']['filename'].endswith('.R'));self.assertEqual(result['code'],'plot(1:4)\n')

    def test_source_is_paginated_but_download_is_always_full_file(self):
        result=read_script(self.state,{'job_id':self.ident,'offset':3,'limit':5})
        self.assertTrue(result['truncated']);self.assertEqual(result['next_offset'],8)
        self.assertEqual(result['script_source']['bytes'],len(self.original))
        self.assertEqual(verified_script(self.state,self.ident)[2],self.original)

    def test_cross_session_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'当前会话'):read_script({'_session_id':'b'*32},{'job_id':self.ident})

    def test_missing_modified_or_linked_source_is_not_regenerated(self):
        path=self.root/'queue'/self.ident/'code/script.py'
        path.write_bytes(b'different')
        with self.assertRaisesRegex(ValueError,'校验'):read_script(self.state,{'job_id':self.ident})
        path.unlink()
        with self.assertRaisesRegex(ValueError,'缺失'):read_script(self.state,{'job_id':self.ident})
        external=self.root/'external.py';external.write_bytes(self.original);path.symlink_to(external)
        with self.assertRaisesRegex(ValueError,'路径'):read_script(self.state,{'job_id':self.ident})

    def test_history_listing_is_session_scoped_and_handles_lost_frontend_state(self):
        self.make_job(b'print(2)',session='b'*32)
        newer=self.make_job(b'print(3)',created=time.time()+1)
        result=list_jobs(self.state,{'limit':1})
        self.assertEqual(result['total'],2);self.assertEqual(result['jobs'][0]['job_id'],newer);self.assertTrue(result['more'])
        self.assertEqual(list_jobs(self.state,{'offset':1,'limit':1})['jobs'][0]['job_id'],self.ident)

    def test_exact_question_is_readonly_file_delivery_not_new_code_execution(self):
        from decision.execution_intent import policy
        from decision.agent_task import Task
        for question in [QUESTION,'把你刚才实际运行的脚本发给我','下载本次脚本','Please give me the script you used.']:
            p=policy(question);self.assertTrue(p['source_requested']);self.assertTrue(p['read_only']);self.assertFalse(p['code_requested'])
            task=Task(question,{},lambda:None,read_only=p['read_only'],denied_tools=p['denied_tools'])
            task.declare({'mode':'results','goal':'交付原脚本','steps':['定位','读取并下载']})
            answer,result=task.finish('这里是旧结果的统计说明。')
            self.assertNotEqual(result['result']['state'],'delivered');self.assertIn('原脚本',answer)

    def test_method_question_and_new_execution_are_not_confused_with_source_delivery(self):
        from decision.execution_intent import source_requested,code_requested
        for question in ['如何编写Python脚本？','请编写并运行绘图脚本','提供一个计算相关性的脚本示例']:
            self.assertFalse(source_requested(question))
        self.assertTrue(code_requested('请编写并运行绘图脚本'))

    def test_old_failed_source_request_can_resume_and_deliver_without_code_job(self):
        from decision.agent_task import Task
        state={**self.state,'_resume_task':{'id':'c'*32,'mode':'conversation','state':'failed','contract':{},'steps':[],
                                         'receipts':[{'kind':'code','state':'generated','job_id':self.ident,'artifacts':[{'path':'old.png'}]}]}}
        task=Task(QUESTION,state,lambda:None,read_only=True)
        self.assertEqual(task.mode,'results');self.assertFalse(task.satisfied())
        task.observe('read_code_script',read_script(state,{'job_id':self.ident}),{'job_id':self.ident})
        _,result=task.finish('已提供原脚本。')
        self.assertEqual(result['result']['state'],'delivered');self.assertEqual(result['result']['receipt']['kind'],'script_source')

    def test_reply_attaches_script_download_without_replaying_old_graphs(self):
        from decision.chat_libraries import response_message
        metadata=read_script(self.state,{'job_id':self.ident})
        trace=[{'tool':'inventory','result':{'code_jobs':[{'job_id':self.ident}]}},
               {'tool':'code_status','result':{'job_id':self.ident,'state':'completed'}},
               {'tool':'read_code_script','result':metadata},
               {'tool':'task_result','result':{'mode':'results','state':'delivered','delivery_requirement':'script_source'}}]
        result=response_message('已提供脚本。',trace)
        self.assertNotIn('code_jobs',result);self.assertEqual(result['script_sources'][0]['job_id'],self.ident)

    def test_inventory_alone_never_attaches_all_historical_job_figures(self):
        from decision.chat_libraries import response_message
        result=response_message('你好。',[{'tool':'inventory','result':{'code_jobs':[{'job_id':self.ident}]}}])
        self.assertNotIn('code_jobs',result)

    def test_original_script_download_survives_saved_session_roundtrip(self):
        from decision.conversations import new_session,save_session,get_session
        ident=new_session(self.root,'chat_v2');state={'_session_id':ident}
        job=self.make_job(self.original,session=ident);source=read_script(state,{'job_id':job})['script_source']
        source['code']='not stored in chat metadata';source['api_key']='not stored'
        save_session(self.root,'chat_v2',ident,[{'role':'assistant','content':'原脚本下载',
                     'task_status':{'mode':'results','state':'delivered','delivery_requirement':'script_source'},'script_sources':[source]}])
        message=get_session(self.root,'chat_v2',ident)['messages'][0]
        self.assertEqual(message['task_status']['delivery_requirement'],'script_source')
        self.assertEqual(message['script_sources'][0]['job_id'],job)
        self.assertEqual(message['script_sources'][0]['sha256'],hashlib.sha256(self.original).hexdigest())
        self.assertNotIn('code',message['script_sources'][0]);self.assertNotIn('api_key',message['script_sources'][0])

    def test_complete_model_tool_loop_delivers_original_file_with_no_execution(self):
        from decision import chat_runtime as runtime
        from decision.chat_activity import Activity
        from decision.chat_libraries import response_message
        from decision.chat_requests import outcome_for
        base=self.root/'conversations/chat_v2';real_execute=runtime.execute;called=[];n=[0]
        def model(messages,config,**kwargs):
            step=n[0];n[0]+=1
            if step<2:
                tool='list_code_jobs' if step==0 else 'read_code_script';args={} if step==0 else {'job_id':self.ident}
                return {'tool_calls':[{'id':uuid.uuid4().hex,'type':'function','function':{'name':tool,'arguments':json.dumps(args)}}]}
            return {'content':'已提供当时实际运行的Python原脚本，直接下载即可。'}
        def execute(root,state,base,name,args,config,history):
            called.append(name)
            if name=='inventory':return {'cohorts':{},'code_jobs':[{'job_id':self.ident,'title':'对照比较','state':'completed'}]}
            if name=='capabilities':return {}
            return real_execute(root,state,base,name,args,config,history)
        activity=Activity(base,self.session)
        try:
            with patch.object(runtime,'_chat_request',side_effect=model),patch.object(runtime,'execute',side_effect=execute),patch('subprocess.Popen') as runner:
                answer,trace=runtime.turn(self.root,self.state,base,QUESTION,{'model':'fixture'},[],lambda _:None)
            runner.assert_not_called();self.assertNotIn('run_code',called);self.assertNotIn('read_code_output',called)
            self.assertEqual(outcome_for(trace)[0],'finished');self.assertEqual(self.state['chat_task']['state'],'delivered')
            message=response_message(answer,trace);self.assertTrue(message['script_sources']);self.assertNotIn('code_jobs',message)
            self.assertEqual(verified_script(self.state,self.ident)[2],self.original)
        finally:activity.finish()

if __name__=='__main__':unittest.main()
