"""Answered method questions, repeated uploads and independent reruns."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from decision import chat_authorization, chat_followup, chat_runtime
from decision.agent_loop import run
from decision.agent_task import Task
from decision.chat_files import store_upload
from decision.dataset_manifest import rows, registration_attachments
from decision.execution_intent import policy
from decision.registration_review import snapshot
from test_v386_followup import tool
from test_v387_registration_auth import HapMapRegistration


class PredictionFollowup(HapMapRegistration):
    def prepare_prediction(self):
        registered = self.execute('register', self.args)['registered']['batch']
        self.pred = self.add_file('g2', self.genotype.name, self.genotype.read_text().replace('S1', 'P1').replace('S2', 'P2'))
        self.low = self.add_file('p2', 'phenotype_raw_test_v1_low.tsv',
            'batch\tsite\toffspring_id\tfemale_id\tmale_id\tYD_5000\tPH_5000\tEH_5000\n' +
            ''.join(f'P\t{site}\tP1\tF3\tM3\t9\t20\t10\nP\t{site}\tP2\tF4\tM4\t8\t18\t9\n'
                    for site in ('AnY','XiX','YaL')))
        w = [self.add_file('pw'+str(i), 'weather_2024_'+site+'.csv', self.weather[0].read_text().replace('20230501', '20240501'))
             for i, site in enumerate(('AnY','XiX','YaL'))]
        self.args = {**self.args, 'batch': 'test_2024_hmp', 'role': 'predict', 'genotype': 'g2',
                     'phenotype': 'p2', 'train_batch': registered, 'sample_year': 2024,
                     'weather_files': [p.name for p in w]}
        self.request['arguments'] = self.args
        self.goal = ('我想上传预测集数据并登记，应该怎么操作？\n\n用户补充信息：'
                     '批次名为test_2024_hmp；材料类型hybrid；基因型按亲本推算；低密度表型确认按辅助并入')
        return registered

    def test_answered_procedure_registers_prediction_with_unknown_high_density(self):
        train = self.prepare_prediction()
        self.assertFalse(policy(self.goal)['read_only'])
        chat_authorization.set_enabled(self.base, self.sid, True)
        answer, result = self.propose(auto_execute=self.execute, answered=True)
        self.assertIn('登记完成', answer, result)
        audit = result['result']['registered']
        self.assertEqual(audit['train_batch'], train)
        self.assertEqual(audit['traits'], self.traits)
        self.assertEqual(audit['samples'], 2)
        self.assertEqual(audit['sites'], ['AnY','XiX','YaL'])
        normalized = self.root / '00_input/phenotype' / audit['batch'] / 'phenotype_raw.tsv'
        self.assertIn('YD_5000', normalized.read_text())
        self.assertEqual(audit['phenotype_import']['fields']['YD_6500']['numeric'], 0)
        status = snapshot(self.root, self.state, ['test_2024_hmp'])
        self.assertTrue(status['registration_evidence'][0]['verified_from_disk'])
        self.assertEqual(len(rows(self.root, self.sid)), 2)

    def test_original_form_answer_rechecks_intent_and_preserves_request(self):
        self.prepare_prediction()
        original = '我想上传预测集并登记，应该怎么操作？'
        task = Task(original, self.state, lambda:None, read_only=True)
        _, pending = chat_followup.request(self.root,self.state,self.base,original,task,
                                          {'question':'请提供批次名和材料类型。','reason':'还缺少登记信息。'})
        (answer, effective) = chat_followup.handle(self.root,self.state,self.base,
            '补充信息：'+pending['followup_id']+'：批次test_2024_hmp，hybrid，parent_derived',
            lambda _:None, Mock(), None)
        self.assertIsNone(answer)
        self.assertIn(original, effective)
        self.assertFalse(policy(effective)['read_only'])
        resumed = Task(effective,self.state,lambda:None,read_only=False)
        resumed.declare({'goal':'登记预测集','mode':'register','steps':['核对附件','登记预测集']})
        self.assertEqual(resumed.mode, 'register')

    def test_enabled_authorization_completes_remaining_work_in_same_loop(self):
        self.prepare_prediction()
        chat_authorization.set_enabled(self.base,self.sid,True)
        replies = iter([
            {'tool_calls':[tool('ask_user', self.request, 'register')]},
            {'tool_calls':[tool('supplement_batch', {'batch':'test_2024_hmp','kind':'auxiliary','file':'p2',
                            'auxiliary_traits':['YD_5000','PH_5000','EH_5000'],'targets':self.traits}, 'auxiliary')]},
            {'tool_calls':[tool('registration_status', {'batches':['test_2024_hmp']}, 'receipt')]} ,
            {'content':'预测集登记完成，已核对回执。'},
        ])
        task = Task(self.goal,self.state,lambda:None,read_only=False)
        perform = Mock(wraps=self.execute)
        answer, trace = run([],lambda *_:next(replies),perform,lambda:None,task=task,
            ask_user=lambda args:chat_followup.request(self.root,self.state,self.base,self.goal,task,args,
                                                      auto_execute=perform,answered=True))
        self.assertIn('登记完成',answer)
        self.assertEqual([r['tool'] for r in trace[:3]],['register','supplement_batch','registration_status'])
        self.assertNotIn('error',trace[1]['result'])
        self.assertTrue(trace[2]['result']['registration_evidence'][0]['verified_from_disk'])

    def test_repeat_full_upload_reuses_registered_batch_and_weather(self):
        first = self.execute('register',self.args)
        again = {}
        for key, path in [('genotype',self.genotype),('phenotype',self.phenotype)]:
            stream=io.BytesIO(path.read_bytes());stream.name=path.name
            again[key]=store_upload(stream,self.base,self.sid,self.state)
        w=[]
        for path in self.weather:
            stream=io.BytesIO(path.read_bytes());stream.name=path.name
            w.append(store_upload(stream,self.base,self.sid,self.state))
        result=self.execute('register',{**self.args,**again,'weather_files':w})
        self.assertTrue(result['reused'])
        self.assertEqual(result['registered'],first['registered']['batch'])
        self.assertFalse(result.get('needs_information'),result)
        self.assertEqual(len(rows(self.root,self.sid)),1)

    def test_continue_uses_answered_goal_instead_of_consumed_form_command(self):
        from decision.chat_requests import enqueue, read, write
        effective='我想登记预测集，应该怎么操作？\n\n用户补充信息：批次test_2024_hmp，hybrid'
        old_id='a'*32
        old={'id':old_id,'question':'补充信息：'+'b'*32+'：批次test_2024_hmp',
             'state':'failed','effective_question':'补充信息：'+'b'*32+'：批次test_2024_hmp'}
        folder=self.base/self.sid
        process=Mock(pid=9876)
        for checkpoint in ({'effective_question':effective,'task':{}}, {'task':{'request':effective}}):
            write(folder/'requests'/old_id/'checkpoint.json',checkpoint)
            with patch('decision.chat_requests.requests',return_value=[old]), \
                 patch('decision.chat_requests.snapshot',return_value={'active':False}), \
                 patch('decision.conversations.get_session',return_value={}), \
                 patch('decision.conversations.save_session'), \
                 patch('decision.chat_requests.subprocess.Popen',return_value=process), \
                 patch('decision.job_control.process_start_ticks',return_value=1):
                ident=enqueue(self.root,self.base,self.sid,'继续此请求',{},resume_request=old_id)
            saved=read(folder/'requests'/ident/'input.json')
            self.assertEqual(saved['question'],effective)
            self.assertFalse(policy(saved['question'])['read_only'])

    def test_new_weather_is_not_silently_ignored_when_reusing(self):
        self.execute('register',self.args)
        self.weather[0].write_text(self.weather[0].read_text().replace('20230501','20230502'))
        result=self.execute('register',self.args)
        self.assertIn('天气不同',str(result))
        self.assertNotIn('reused',result)


class PermissionAndVersions(unittest.TestCase):
    def test_explicit_restrictions_survive_followup(self):
        for original in ['只读核对，不要登记。应该怎么操作？','我想登记，但先不要执行。应该怎么操作？',
                         '假设用户想登记，应该怎么操作？']:
            question=original+'\n\n用户补充信息：批次名test_2024_hmp，hybrid'
            self.assertFalse(chat_followup.permitted(question,'register',{}),question)
        question='我想登记预测集，不要训练模型，应该怎么操作？\n\n用户补充信息：批次test_2024_hmp，hybrid'
        self.assertTrue(chat_followup.permitted(question,'register',{}))
        self.assertIn('analyze',policy(question)['denied_tools'])

    def test_new_question_is_not_action_consent(self):
        q='我想登记预测集，应该怎么操作？\n\n用户补充信息：批次名是什么意思？'
        self.assertTrue(policy(q)['read_only'])
        self.assertFalse(chat_followup.permitted(q,'register',{}))

    def test_every_reupload_keeps_separate_bytes_and_other_session_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder);state={'files':{},'_session_id':'1'*32}
            def upload(content,sid):
                stream=io.BytesIO(content);stream.name='genotype.hmp.txt'
                ident=store_upload(stream,base,sid,state)
                return ident,base/state['files'][ident]['relative']
            a,pa=upload(b'first','1'*32);b,pb=upload(b'first','1'*32);c,pc=upload(b'changed','1'*32)
            d,pd=upload(b'first','2'*32)
            self.assertEqual(len({a,b,c,d}),4)
            self.assertNotEqual(pa.parent,pb.parent)
            self.assertEqual(pa.read_bytes(),b'first')
            self.assertEqual(pc.read_bytes(),b'changed')
            with self.assertRaisesRegex(ValueError,'不在当前会话目录'):
                registration_attachments(state,base,{'genotype':d})
            state['files'].pop(c);state['files'].pop(d)
            resolved=registration_attachments(state,base,{'genotype':'genotype.hmp.txt'})
            self.assertEqual(resolved['genotype'],b)

    def test_long_valid_question_is_displayed_instead_of_failing(self):
        state={};question='请核对资料'
        task=Task(question,state,lambda:None)
        with tempfile.TemporaryDirectory() as folder:
            _,result=chat_followup.request(Path(folder),state,Path(folder),question,task,
                {'question':'请确认数据说明。'*70,'reason':'涉及不同地点和性状。'*80})
        self.assertEqual(result['question'],'请确认数据说明。'*70)
        self.assertIn('followup_id',result)

    def test_task_preserves_explicit_rerun_for_direct_submission_path(self):
        args={'request':'复用已有登记，重新运行分析。','train':'train','predictions':['pred'],'traits':['YD_6500']}
        task=Task(args['request'],{},lambda:None)
        prepared=task.prepare_call('analyze',args)
        self.assertTrue(prepared['recompute'])
        self.assertTrue(prepared['recompute_reason'])
        ordinary=Task('请运行分析。',{},lambda:None)
        with self.assertRaisesRegex(ValueError,'尚未明确要求独立重跑'):
            ordinary.prepare_call('analyze',{**args,'recompute':True})

    def test_actual_analysis_submission_passes_rerun_intent_and_stable_task_id(self):
        from test_v382_prediction_options import PredictionOptionsTests
        fixture=PredictionOptionsTests()
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        args={**fixture.args,'models':['G'],'request':'复用已有登记，重新运行完整分析。'}
        task=Task(args['request'],fixture.state,lambda:None)
        task.save()
        args=task.prepare_call('analyze',args)
        captured=[]
        def submit(root,plan,cohorts,selected,**options):
            captured.append(options)
            (root/'runs/new-repeat').mkdir(parents=True,exist_ok=True)
            return 'new-repeat',314
        with patch('decision.workspace.submit_plan',side_effect=submit):
            result=chat_runtime.execute(fixture.root,fixture.state,fixture.root,'analyze',args,{},[])
        self.assertEqual(result['submitted'],'new-repeat',result)
        self.assertTrue(captured[0]['recompute'])
        self.assertEqual(captured[0]['run_instance'],'repeat_'+task.row['id'])
        self.assertEqual(result['scope']['traits'],args['traits'])

    def test_completed_rerun_retry_associates_existing_results(self):
        from decision.chat_run_instances import specification
        from decision.task_identity import DuplicateTask
        selection={'train_batch':'train','prediction_batches':['pred'],'traits':['YD_6500']}
        with patch('decision.dashboard.command',side_effect=lambda *a,**kw:['--run-instance',kw['run_instance']]), \
             patch('decision.dashboard.read_json',return_value={'fingerprint':'same'}), \
             patch('decision.task_identity.fingerprint',return_value=('same',{})), \
             patch('decision.task_identity.status',return_value='completed'):
            with self.assertRaises(DuplicateTask) as caught:
                specification(Path('/project'),selection,['08_prediction'],force=True,run_instance='repeat_task1')
        self.assertEqual(caught.exception.status,'completed')

    def test_rerun_spec_preserves_old_directory_and_uses_stable_retry_instance(self):
        from decision.chat_run_instances import specification
        selection={'train_batch':'train','prediction_batches':['pred'],'traits':['YD_6500']}
        with patch('decision.dashboard.command',side_effect=lambda root,selection,**kw: ['--force','--run-instance',kw['run_instance']] if kw['force'] else []):
            a,old=specification(Path('/project'),selection,['08_prediction'])
            b,new=specification(Path('/project'),selection,['08_prediction'],force=True,run_instance='repeat_task1')
            _,retry=specification(Path('/project'),selection,['08_prediction'],force=True,run_instance='repeat_task1')
        self.assertNotEqual(old,new)
        self.assertEqual(new,retry)
        self.assertIn('repeat_task1',new.name)
        self.assertNotIn('--force',a)


if __name__ == '__main__':
    unittest.main()
