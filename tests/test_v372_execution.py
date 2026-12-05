import csv,json,os,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import sys
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))

USER_REQUEST='复用当前已完成任务的预测结果，与已上传的耐密对照表比较。按共同的年份、地点和性状分别绘图：候选材料取预测值前20名画蓝色柱，每个对照品种的非缺失实测均值画不同颜色虚线，标注品种及记录数。分析 YD_6500、PH_6500、EH_6500，保留原单位。请实际编写并运行脚本，返回 PNG、PDF、候选数据表、对照均值表和结果解释，不重新训练模型。'

def dsml(name,args,root='tool_calls'):
    parameters=''.join('<｜DSML｜parameter name="'+key+'" string="'+('true' if isinstance(value,str) else 'false')+'">'+(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False))+'</｜DSML｜parameter>' for key,value in args.items())
    return '<｜DSML｜'+root+'><｜DSML｜invoke name="'+name+'">'+parameters+'</｜DSML｜invoke></｜DSML｜'+root+'>'

def native(name,args):
    return {'role':'assistant','tool_calls':[{'id':'call_'+uuid.uuid4().hex,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}

class AuthorizationTests(unittest.TestCase):
    def test_exact_user_request_executes_code_and_forbids_retraining(self):
        from decision.execution_intent import policy
        result=policy(USER_REQUEST)
        self.assertTrue(result['code_requested']);self.assertFalse(result['read_only'])
        self.assertNotIn('run_code',result['denied_tools']);self.assertIn('analyze',result['denied_tools'])

    def test_execution_and_explanation_variants(self):
        from decision.execution_intent import policy
        for text in ['请实际编写并运行脚本，返回图和解释','请执行绘图脚本','用现有结果绘图解释，不重训',
                     '请问能否帮我绘图并导出PDF？','生成柱状图并解释结果','不运行模型，绘图解释结果',
                     'Please plot the results and explain them. Do not retrain the model.']:
            with self.subTest(text=text):
                result=policy(text);self.assertTrue(result['code_requested']);self.assertFalse(result['read_only'])
                self.assertNotIn('run_code',result['denied_tools'])

    def test_method_questions_and_explicit_no_execution_remain_restricted(self):
        from decision.execution_intent import policy
        for text in ['如何画图？','怎么运行R脚本？','如何解释这个图？','只提供R脚本，不执行',
                     '不要运行脚本，只解释结果','不要绘图，只解释结果','How to plot results?',
                     "Please provide the code, don't run the script."]:
            with self.subTest(text=text):
                result=policy(text);self.assertFalse(result['code_requested'])
                self.assertTrue(result['read_only'] or 'run_code' in result['denied_tools'])

    def test_derived_audit_table_does_not_authorize_registration(self):
        from decision.execution_intent import policy
        result=policy('只核对样本名称并输出差异表，不修改登记')
        self.assertTrue(result['code_requested']);self.assertFalse(result['read_only'])
        self.assertIn('register',result['denied_tools']);self.assertNotIn('run_code',result['denied_tools'])

    def test_old_misclassified_checkpoint_is_rechecked_on_resume(self):
        from decision.agent_task import Task
        from decision.execution_intent import policy
        for old_mode in ('conversation','inspect','results','code'):
            state={'_resume_task':{'id':'a'*32,'mode':old_mode,'state':'failed','contract':{},'steps':[],'receipts':[]}}
            permission=policy(USER_REQUEST)
            task=Task(USER_REQUEST,state,lambda:None,read_only=permission['read_only'],denied_tools=permission['denied_tools'])
            self.assertEqual(task.mode,'code');self.assertFalse(task.read_only)
            task.declare({'mode':'code','goal':'生成图表','steps':['运行脚本']})
            self.assertIn('analyze',task.denied_tools)

    def test_no_execution_resume_does_not_get_code_permission(self):
        from decision.agent_task import Task
        from decision.execution_intent import policy
        permission=policy('不要运行脚本，只解释结果')
        task=Task('不要运行脚本，只解释结果',{},lambda:None,read_only=permission['read_only'],denied_tools=permission['denied_tools'])
        with self.assertRaises(ValueError):task.declare({'mode':'code','goal':'图','steps':[]})

class ProtocolTests(unittest.TestCase):
    def test_full_batch_from_screenshot_keeps_paging_types(self):
        from decision.tool_protocol import parse_dsml
        fragments=[dsml('read_input',{'file':'checks_phenotype_clean_v2.csv','kind':'phenotype','offset':offset,'limit':100}) for offset in (45,145,245,345)]
        content='<｜DSML｜tool_calls>'+''.join(fragment.split('>',1)[1].rsplit('</',1)[0] for fragment in fragments)+'</｜DSML｜tool_calls>'
        calls=parse_dsml(content);self.assertEqual(len(calls),4)
        self.assertEqual([json.loads(row['function']['arguments'])['offset'] for row in calls],[45,145,245,345])

    def test_code_and_json_values_are_lossless(self):
        from decision.tool_protocol import parse_dsml
        args={'title':'生成图表','language':'python','code':'if 1 < 2:\n    print("A&B")\n',
              'inputs':[],'expected_outputs':['a.png'],'timeout_seconds':60}
        for root in ('tool_calls','function_calls'):
            self.assertEqual(json.loads(parse_dsml(dsml('run_code',args,root))[0]['function']['arguments']),args)

    def test_direct_json_and_ascii_marker_are_supported(self):
        from decision.tool_protocol import parse_dsml
        text='<|DSML|function_calls><|DSML|invoke name="code_status">{"job_id":"abc","wait_seconds":5}</|DSML|invoke></|DSML|function_calls>'
        self.assertEqual(json.loads(parse_dsml(text)[0]['function']['arguments'])['wait_seconds'],5)

    def test_malformed_unknown_or_mixed_batch_executes_nothing(self):
        from decision.tool_protocol import parse_dsml,ProtocolError
        good=dsml('inventory',{})
        bad=[good[:-10],'说明：'+good,'```xml\n'+good+'\n```',dsml('shell',{'command':'anything'}),
             dsml('read_input',{'limit':1200}),good.replace('</｜DSML｜invoke>','<bad/></｜DSML｜invoke>'),
             dsml('read_input',{'file':dsml('inventory',{}),'limit':5}),
             '<｜DSML｜tool_calls><｜DSML｜invoke name="read_input">{"file":"a","file":"b"}</｜DSML｜invoke></｜DSML｜tool_calls>',
             '<｜DSML｜tool_calls><｜DSML｜invoke name="read_input">{"limit":NaN}</｜DSML｜invoke></｜DSML｜tool_calls>']
        for text in bad:
            with self.subTest(text=text[:80]),self.assertRaises(ProtocolError):parse_dsml(text)

    def test_protocol_repairs_within_one_request(self):
        from decision.agent_loop import run
        called=[];turns=[]
        def model(messages,tools):
            turns.append(tools)
            if len(turns)==1:return {'content':dsml('inventory',{})[:-8]}
            if len(turns)==2:return {'content':json.dumps({'tool':'inventory','args':{}})}
            return {'content':'已取得真实工作区清单。'}
        answer,trace=run([],model,lambda name,args:(called.append(name) or {'files':[]}),lambda:None)
        self.assertEqual(called,['inventory']);self.assertNotIn('DSML',answer)
        self.assertIsNone(turns[1]);self.assertEqual(len(turns),3)

    def test_recovered_calls_cannot_bypass_readonly_guard(self):
        from decision.agent_loop import run
        args={'title':'x','language':'python','code':'print(1)','inputs':[],'expected_outputs':['a.png']}
        response=iter([{'content':dsml('run_code',args)},{'content':'仅说明，没有执行。'}])
        with patch('builtins.print'):
            execute=__import__('unittest.mock',fromlist=['Mock']).Mock()
            answer,trace=run([],lambda *_:next(response),execute,lambda:None,read_only=True)
        execute.assert_not_called();self.assertTrue(any(r['result'].get('blocked') for r in trace))

    def test_final_synthesis_never_displays_dsml(self):
        from decision.agent_loop import run
        responses=iter([{'content':'{incomplete'}, {'content':dsml('inventory',{})}])
        answer,trace=run([],lambda *_:next(responses),lambda *_:{},lambda:None)
        self.assertNotIn('DSML',answer);self.assertTrue(any(r['result'].get('error') for r in trace))

DRAW_ALL_CODE = r"""import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
p=pd.read_csv('/inputs/pred.tsv',sep='\t')
c=pd.read_csv('/inputs/checks.csv');c=c[c.year==2024]
all_top=[];all_ref=[]
for trait in ['YD_6500','PH_6500','EH_6500']:
    fig,axes=plt.subplots(1,3,figsize=(14,5))
    for ax,site in zip(axes,['AnY','XiX','YaL']):
        top=p[(p.site==site)&(p.trait==trait)].nlargest(20,'prediction').copy()
        ref=c[c.site==site].groupby('female_id')[trait].agg(['mean','count']).reset_index()
        ax.bar(top.offspring_id,top.prediction,color='#4E79A7')
        for row in ref.itertuples():ax.axhline(row.mean,linestyle='--',label=f'{row.female_id} (n={row.count})')
        ax.set_title(f'2024 | {site} | {trait}');ax.set_ylim(bottom=0);ax.legend()
        ref['site']=site;ref['trait']=trait;all_ref.append(ref);all_top.append(top)
    fig.tight_layout();fig.savefig(f'/output/{trait}_bar.png',dpi=100);fig.savefig(f'/output/{trait}_bar.pdf');plt.close(fig)
pd.concat(all_top).to_csv('/output/candidate_top20.tsv',sep='\t',index=False)
pd.concat(all_ref).to_csv('/output/check_reference_means.tsv',sep='\t',index=False)
"""

class FullTurnTests(unittest.TestCase):
    def test_original_request_plans_runs_real_python_and_returns_verified_plot(self):
        from decision import chat_runtime as runtime
        from decision.chat_activity import Activity
        from decision.code_common import write,read,digest
        from decision.code_manager import perform
        from test_v37 import LocalDockerFixture
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'conversations/chat_v2';ident='a'*32;state={'_session_id':ident,'files':{}}
            def upload(name,text):
                path=base/ident/'files'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
                state['files'][name]={'name':name,'relative':str(path.relative_to(base))};return path
            a=upload('pred.tsv','site\ttrait\toffspring_id\tprediction\n'+''.join(f'{site}\t{trait}\tP{i}\t{260+i}\n' for site in ('AnY','XiX','YaL') for trait in ('YD_6500','PH_6500','EH_6500') for i in range(2)))
            b=upload('checks.csv','year,site,female_id,male_id,YD_6500,PH_6500,EH_6500\n'+''.join(f'2024,{site},C0,C0,{v},{v},{v}\n' for site in ('AnY','XiX','YaL') for v in (250,270)))
            original=[digest(a),digest(b)];queue=root/'queue';inputs=[{'name':name,'source':'attachment','file':name} for name in ('pred.tsv','checks.csv')]
            write(queue/'health.json',{'state':'ready','heartbeat':time.time()})
            model_calls=[];tools_called=[];real_execute=runtime.execute
            def model(messages,config,**kwargs):
                step=len(model_calls);model_calls.append(messages)
                if step==0:return {'content':dsml('plan_task',{'mode':'code','goal':'实际绘图并解释','steps':['读取','运行','解释']})}
                if step==1:return native('read_input',{'file':'checks.csv','kind':'phenotype','limit':5})
                if step==2:return {'content':dsml('run_code',{'title':'候选与对照','language':'python','code':DRAW_ALL_CODE,'inputs':inputs,'expected_outputs':[f'{trait}_bar.{ext}' for trait in ('YD_6500','PH_6500','EH_6500') for ext in ('png','pdf')]+['check_reference_means.tsv','candidate_top20.tsv']})}
                if step==3:return {'content':dsml('code_status',{'job_id':state['code_jobs'][-1]['job_id']})}
                if step==4:return native('read_code_output',{'job_id':state['code_jobs'][-1]['job_id'],'path':'check_reference_means.tsv'})
                return {'content':'已生成测试图表；对照均值260，n=2，来自实际输出表。'}
            def execute(root_,state_,base_,name,args,config,history):
                tools_called.append(name)
                if name=='inventory':return {'cohorts':{},'files':list(state['files'])}
                if name=='capabilities':return {'code':True}
                if name=='code_status' and read(queue/args['job_id']/'status.json').get('state')=='queued':
                    fixture=root/'docker-fixture';fixture.mkdir();engine=LocalDockerFixture(fixture)
                    perform(engine,queue,queue,'test',args['job_id'],os.getuid(),os.getgid(),lambda:None)
                return real_execute(root_,state_,base_,name,args,config,history)
            with patch.dict(os.environ,{'GS_CODE_QUEUE':str(queue),'GS_CONVERSATION_DIR':str(base.parent)}):
                activity=Activity(base,ident)
                try:
                    with patch.object(runtime,'_chat_request',side_effect=model),patch.object(runtime,'execute',side_effect=execute):
                        answer,trace=runtime.turn(root,state,base,USER_REQUEST,{'model':'fixture'},[],lambda _:None)
                    self.assertEqual(state['chat_task']['mode'],'code');self.assertEqual(state['chat_task']['state'],'generated')
                    self.assertEqual(len(state['code_jobs']),1);self.assertNotIn('analyze',tools_called)
                    self.assertEqual(original,[digest(a),digest(b)])
                    result=read(queue/state['code_jobs'][0]['job_id']/'status.json')
                    self.assertEqual(result['state'],'completed');self.assertEqual(len(result['artifacts']),8)
                    self.assertIn('260',answer);self.assertNotIn('DSML',answer)
                finally:activity.finish()

if __name__=='__main__':unittest.main()
