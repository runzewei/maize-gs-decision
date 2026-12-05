"""The reported mixed prediction/evaluation/source request must remain executable."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from decision import chat_runtime,chat_followup,execution_intent,run_context
from decision.agent_task import Task
from decision.agent_loop import run
from test_v386_followup import tool

QUESTION='''请继续之前的预测与评价任务，复用已登记的 train_2023_hmp 和 test_2024_hmp。
将刚上传的 phenotype_raw_test_v1.tsv 绑定为 test_2024_hmp 的独立评估真实值，保留原有天气和低密度辅助表型，KWE_5000不参与。6500真实值仅用于评价，不加入训练、特征构建或模型选择，也不重复登记基因型。
先检查是否已有完整预测结果：有则直接评价；没有则沿用此前确认的模型和参数，完成 YD_6500、PH_6500、EH_6500 的预测后再评价。
按地点、性状和实际运行模型，输出有效配对数、Pearson相关系数、RMSE、MAE、R²及预测—实测散点图，并提供数据表和原脚本下载。若缺少必要信息，请具体提问，保留已完成步骤继续处理。'''


class MixedIntent(unittest.TestCase):
    def test_exact_reported_request_is_execution_not_old_source_delivery(self):
        policy=execution_intent.policy(QUESTION)
        self.assertFalse(policy['source_requested'],policy)
        self.assertTrue(policy['analysis_requested'],policy)
        self.assertFalse(policy['read_only'],policy)
        self.assertNotIn('analyze',policy['denied_tools'])
        self.assertTrue(chat_followup.permitted(QUESTION,'analyze',{}))
        self.assertFalse(Task(QUESTION,{},lambda:None).requires_source)
    def test_mixed_paraphrases_and_source_only_requests_are_distinct(self):
        for question in ['请继续之前的预测并把原脚本给我','请完成预测后提供原脚本',
                         '请先运行分析，然后提供本次脚本','给我原脚本并重新训练模型',
                         '请运行完整分析并提供原脚本','没有结果则完成预测，再提供原脚本']:
            self.assertFalse(execution_intent.source_requested(question),question)
        for question in ['把上次执行预测分析的脚本发我','请提供之前用于预测的原脚本',
                         '下载本次脚本','把刚才实际运行的脚本给我，并解释结果']:
            self.assertTrue(execution_intent.source_requested(question),question)
    def test_bad_legacy_source_checkpoint_is_reclassified_on_resume(self):
        state={'_resume_task':{'id':'a'*32,'mode':'results','state':'waiting_information',
                              'contract':{},'receipts':[],'steps':[], 'delivery_requirement':'script_source'}}
        policy=execution_intent.policy(QUESTION)
        task=Task(QUESTION,state,lambda:None,read_only=policy['read_only'],denied_tools=policy['denied_tools'])
        self.assertEqual(task.mode,'analyze');self.assertFalse(task.requires_source)
        self.assertNotIn('delivery_requirement',task.row)
        task.declare({'mode':'analyze','goal':'继续预测与评价','steps':['查找已有运行','没有结果时提交分析']})
    def test_no_run_read_does_not_interrupt_explicit_analysis(self):
        state={};task=Task('请运行完整分析并提供原脚本',state,lambda:None)
        replies=iter([
            {'tool_calls':[tool('list_results',{'limit':100},'lookup')]},
            {'tool_calls':[tool('analyze',{'request':'请运行完整分析','train':'T','predictions':['P'],'traits':['YD_6500']},'submit')]},
            {'content':'已提交后台计算，尚未完成。'},
        ])
        def execute(name,args):
            if name=='list_results':return {'run_state':'not_found','files':[],'total':0,'next_action':'analyze_if_requested'}
            return {'submitted':'real-receipt','scope':{'train':'T','predictions':['P'],'traits':['YD_6500'],
                    'workflow_scope':'complete','resolved_stages':list(__import__('pipeline.workflow',fromlist=['STAGE_ORDER']).STAGE_ORDER)}}
        _,trace=run([],lambda *_:next(replies),execute,lambda:None,task=task)
        self.assertTrue(any(row['result'].get('submitted') for row in trace),trace)
        self.assertFalse(any(row['result'].get('error') for row in trace))


class Discovery(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.base=self.root/'conversations/chat_v2';self.sid='1'*32
        env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.base.parent)})
        env.start();self.addCleanup(env.stop)
        self.state={'_session_id':self.sid,'files':{}}
        self.train='s'+'1'*16+'_train';self.pred='s'+'1'*16+'_pred'
        self.tags=[{'batch':self.train,'display_batch':'train','dataset_role':'train','train_batches':[],'traits':['YD_6500']},
                   {'batch':self.pred,'display_batch':'pred','dataset_role':'predict','train_batches':[self.train],'traits':['YD_6500']}]
        for module in ('dataset_manifest','dataset_dialogue'):
            p=patch('decision.'+module+'.rows',return_value=self.tags);p.start();self.addCleanup(p.stop)
    def make_run(self,name,train=None,pred=None):
        target=self.root/'runs'/name;target.mkdir(parents=True)
        (target/'selection.json').write_text(json.dumps({'train_batch':train or self.train,'prediction_batches':[pred or self.pred],
                                                        'traits':['YD_6500']}))
        file=target/'results/08_prediction/prediction.tsv';file.parent.mkdir(parents=True);file.write_text('prediction\n1\n')
        return target
    def call(self,name,args):
        return chat_runtime.execute(self.root,self.state,self.base,name,args,{},[])
    def test_no_submission_is_normal_empty_state_not_missing_user_information(self):
        result=self.call('list_results',{'prefix':'','limit':100})
        self.assertEqual(result['run_state'],'not_found');self.assertEqual(result['files'],[])
        self.assertNotIn('needs_information',result);self.assertEqual(result['next_action'],'analyze_if_requested')
    def test_unique_matching_run_is_discovered_and_associated_without_name(self):
        self.make_run('known')
        result=self.call('list_results',{'limit':100})
        self.assertEqual(self.state['run'],'known')
        self.assertTrue(any(row['path'].endswith('prediction.tsv') for row in result['files']))
        self.assertIn('known',self.state['runs'])
    def test_multiple_runs_have_readable_choices_and_read_only_selection(self):
        self.make_run('one');self.make_run('two')
        result=self.call('list_results',{})
        self.assertEqual(result['run_state'],'selection_needed')
        choices=self.call('list_runs',{})['runs'];self.assertEqual(len(choices),2)
        with patch('decision.workspace.submit_plan') as submit:
            selected=self.call('select_run',{'name':choices[0]['display_name']})
        submit.assert_not_called();self.assertEqual(selected['selected_run'],choices[0]['name'])
    def test_other_session_run_and_path_escape_are_rejected(self):
        self.make_run('other','s'+'2'*16+'_T','s'+'2'*16+'_P')
        self.assertEqual(self.call('list_runs',{})['total'],0)
        for name in ('other','../other'):
            with self.assertRaisesRegex(ValueError,'不属于|不存在'):
                self.call('select_run',{'name':name})
    def test_current_task_batches_are_used_to_find_matching_run(self):
        self.make_run('same');self.make_run('different',pred='s'+'1'*16+'_otherpred')
        self.state['chat_task']={'contract':{'train':self.train,'predictions':[self.pred],'traits':['YD_6500']}}
        self.assertEqual(self.call('list_runs',{})['total'],1)
        self.assertEqual(run_context.ensure(self.root,self.state)['run'],'same')
    def test_stale_selected_run_does_not_override_current_prediction_batch(self):
        self.make_run('stale',pred='s'+'1'*16+'_otherpred');self.make_run('current')
        self.state.update(run='stale',chat_task={'contract':{'train':self.train,'predictions':[self.pred],'traits':['YD_6500']}})
        result=run_context.ensure(self.root,self.state)
        self.assertEqual(result['run'],'current');self.assertEqual(self.state['previous_run_selection'],'stale')
    def test_explicit_batch_aliases_resolve_to_current_session_identity(self):
        self.make_run('same')
        result=self.call('list_runs',{'train':'train','predictions':['pred'],'traits':['YD_6500']})
        self.assertEqual(result['total'],1);self.assertEqual(result['filters']['train'],self.train)
    def test_result_source_can_be_retrieved_after_auto_association(self):
        self.make_run('known');self.call('list_results',{})
        from decision.code_jobs import source
        path,record=source(self.root,self.state,self.base,{'source':'result','run':'known','path':'results/08_prediction/prediction.tsv'})
        self.assertTrue(path.is_file());self.assertEqual(record['run'],'known')
    def test_read_only_run_selection_does_not_require_execution_permission(self):
        self.make_run('known')
        task=Task('请提供上次的原脚本',self.state,lambda:None,read_only=True)
        args={'question':'查看这个已有运行。','reason':'只读定位。','operation':'select_run','arguments':{'name':'known'}}
        _,result=chat_followup.request(self.root,self.state,self.base,'请提供上次的原脚本',task,args,auto_execute=self.call)
        self.assertEqual(result['executed'],'select_run')
        self.assertEqual(self.state['run'],'known')
        self.assertNotIn(chat_followup.KEY,self.state)

if __name__=='__main__':unittest.main()
