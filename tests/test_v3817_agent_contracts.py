"""Offline dialogue trajectories and operation gateway regressions.

These tests validate runtime behavior and actual disk outcomes with synthetic
cohorts. They are not a benchmark of a live model's language understanding.
"""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from decision import chat_runtime, chat_followup, chat_authorization
from decision.action_permissions import decision,can_propose
from decision.action_registry import REGISTRY,WRITES,ACTIONS,ROUTINE_OPERATIONS,SPECIAL_SCOPES
from decision.agent_task import Task
from decision.agent_loop import run
from decision.agent_tools import SPECS,validate
from decision.execution_intent import policy
from decision.chat_requests import outcome_for
import test_v382_prediction_options as coordinate_fixture
import test_v386_followup as followup_fixture
import test_v3816_question_recovery as typo_fixture


def call(name,args):
    return {'tool_calls':[{'id':'call','type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}


class RegistryTests(unittest.TestCase):
    def test_all_write_actions_have_one_confirmation_and_scope_definition(self):
        self.assertEqual(WRITES,{name for name,row in REGISTRY.items() if row['mutates']})
        self.assertTrue(WRITES<=set(ACTIONS)<=set(SPECS))
        self.assertEqual(WRITES,set(ROUTINE_OPERATIONS)|set(SPECIAL_SCOPES))
        self.assertFalse(set(ROUTINE_OPERATIONS)&set(SPECIAL_SCOPES))
    def test_tool_schema_and_dry_run_share_actual_gateway(self):
        self.assertIn('check_action',SPECS)
        validate('check_action',{'operation':'declare_coordinates','arguments':{}})
    def test_every_registered_confirmation_has_a_concrete_scope(self):
        samples={'cancel_code':{'job_id':'job'},'cancel_environment':{'environment_id':'env'},
                 'resume_analysis':{'name':'run'},'apply_dataset_manifest':{'file':'cohorts.json'}}
        for name,args in samples.items():
            self.assertIn(name,ACTIONS)
            self.assertTrue(chat_followup._scope({},name,args))


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.state={'_session_id':'a'*32}
        self.args={'batches':['train_350','pred_320'],'coordinate_version':'B73 RefGen v3'}
    def check(self,question,name='declare_coordinates',args=None):
        p=policy(question)
        return decision(self.base,self.state,question,name,args or self.args,read_only=p['read_only'],denied=p['denied_tools'])
    def test_natural_coordinate_fact_requests_confirmation_instead_of_false_denial(self):
        for q in ('两批vcf文件都是B73 RefGen v3','两个批次的SNP坐标已确认是B73 v3','该批坐标基于B73 RefGen v3'):
            with self.subTest(q=q):self.assertEqual(self.check(q)['decision'],'confirm')
    def test_session_toggle_does_not_turn_fact_or_uncertain_version_into_write(self):
        chat_authorization.set_enabled(self.base,self.state['_session_id'],True)
        self.assertEqual(self.check('两批vcf文件都是B73 RefGen v3')['decision'],'confirm')
        for q in ('两批可能是B73 v3','都是B73 v3吗？','如果这批是B73 v3','例如两批都是B73 v3','“两批都是B73 v3”'):
            with self.subTest(q=q):self.assertEqual(self.check(q)['decision'],'deny')
    def test_explicit_prohibitions_still_override_session_toggle(self):
        chat_authorization.set_enabled(self.base,self.state['_session_id'],True)
        for q in ('两批都是B73 v3，但不要写入','只读核对B73 v3','请写入B73 v3坐标，禁止写入'):
            with self.subTest(q=q):self.assertEqual(self.check(q)['decision'],'deny')
    def test_wrong_proposed_version_cannot_be_confirmed(self):
        self.assertEqual(self.check('两批vcf都是B73 v3',args={**self.args,'coordinate_version':'v4'})['decision'],'deny')
    def test_mixed_explanation_question_does_not_veto_separate_coordinate_command(self):
        q='请为train_350和pred_320写入B73 v3坐标声明。另外，如何解释先验匹配率？不启动分析。'
        self.assertEqual(self.check(q)['decision'],'allow')
        self.assertFalse(policy(q)['analysis_requested'])
    def test_explanatory_question_alone_stays_read_only(self):
        self.assertEqual(self.check('如何为train_350声明B73 v3坐标？')['decision'],'deny')
    def test_pure_metadata_fact_is_not_executable_task_preparation(self):
        task=Task('两批vcf文件都是B73 RefGen v3',self.state,lambda:None)
        with self.assertRaises(ValueError):task.prepare_call('declare_coordinates',self.args)
        self.assertEqual(task.prepare_call('declare_coordinates',self.args,for_confirmation=True),self.args)
    def test_readonly_preflight_has_no_write_or_task_side_effect(self):
        from decision.action_preflight import check
        self.state['_active_user_request']='两批vcf文件都是B73 RefGen v3'
        before=copy.deepcopy(self.state)
        result=check(self.base,self.state,{'operation':'declare_coordinates','arguments':self.args})
        self.assertEqual(result['decision'],'confirm');self.assertFalse(result['executed'])
        self.assertEqual(self.state,before);self.assertFalse(list(self.base.rglob('upload_audit.json')))
    def test_preflight_distinguishes_missing_parameters_unsupported_and_missing_goal(self):
        from decision.action_preflight import check
        missing=check(self.base,self.state,{'operation':'run_code','arguments':{'title':'demo'}})
        self.assertEqual(missing['decision'],'needs_parameters');self.assertIn('code',missing['missing_fields'])
        self.assertEqual(check(self.base,self.state,{'operation':'nonexistent'})['decision'],'unsupported')
        self.assertEqual(check(self.base,self.state,{'operation':'declare_coordinates','arguments':self.args})['decision'],'needs_goal')
    def test_runtime_exposes_dry_run_not_arbitrary_service_editing(self):
        self.state['_active_user_request']='两批vcf文件都是B73 RefGen v3'
        result=chat_runtime.execute(self.base,self.state,self.base,'check_action',{'operation':'declare_coordinates','arguments':self.args},{},[])
        self.assertEqual(result['decision'],'confirm');self.assertFalse(result['executed'])


class NaturalReplyTests(unittest.TestCase):
    def setUp(self):
        self.fixture=followup_fixture.FollowupTests('test_clarification_resumes_original_scope')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.f=self.fixture
    def test_natural_confirmation_executes_the_validated_snapshot_once(self):
        _,pending=self.f.propose()
        with patch('decision.chat_runtime.execute',return_value={'job_id':'j'*32,'state':'queued'}) as execute:
            answer,_=self.f.turn('确认执行')
            self.f.turn(chat_followup.APPROVE+' '+pending['followup_id'])
        execute.assert_called_once();self.assertIn('已受理',answer)
        self.assertEqual(execute.call_args.args[4],self.f.action)
    def test_short_continue_only_approves_one_existing_concrete_proposal(self):
        self.f.propose()
        with patch('decision.chat_runtime.execute',return_value={'job_id':'j'*32,'state':'queued'}) as execute:self.f.turn('继续')
        execute.assert_called_once()
    def test_natural_decline_never_executes(self):
        self.f.propose()
        with patch('decision.chat_runtime.execute') as execute:answer,_=self.f.turn('不同意')
        execute.assert_not_called();self.assertIn('已跳过',answer)
    def test_side_question_does_not_delete_pending_concrete_action(self):
        _,old=self.f.propose()
        result,effective=chat_followup.handle(self.f.root,self.f.state,self.f.root,'这个步骤会改动原始数据吗？',lambda _:None,Mock(),None)
        self.assertIsNone(result);self.assertIsNone(effective)
        self.assertEqual(self.f.state[chat_followup.KEY]['id'],old['followup_id'])
    def test_explicit_topic_change_still_invalidates_stale_confirmation(self):
        self.f.propose()
        chat_followup.handle(self.f.root,self.f.state,self.f.root,'我们换个问题。',lambda _:None,Mock(),None)
        self.assertNotIn(chat_followup.KEY,self.f.state)
    def test_natural_field_answer_restores_original_task_and_restrictions(self):
        goal='请只核对已有批次，不登记、不运行分析。'
        task=Task(goal,self.f.state,lambda:None,read_only=True)
        _,old=chat_followup.request(self.f.root,self.f.state,self.f.root,goal,task,{'question':'核对哪一批？','reason':'存在两个批次'})
        result,effective=chat_followup.handle(self.f.root,self.f.state,self.f.root,'train_350',lambda _:None,Mock(),None)
        self.assertIsNone(result);self.assertIn(goal,effective);self.assertIn('train_350',effective)
        self.assertEqual(self.f.state['_resume_task']['id'],old.get('task_id',task.row['id']))
        self.assertFalse(policy(effective)['analysis_requested'])
    def test_question_is_never_consumed_as_field_value(self):
        task=Task('请核对批次',self.f.state,lambda:None)
        chat_followup.request(self.f.root,self.f.state,self.f.root,'请核对批次',task,{'question':'哪个批次？','reason':'存在多个批次'})
        result,effective=chat_followup.handle(self.f.root,self.f.state,self.f.root,'为什么需要选择批次？',lambda _:None,Mock(),None)
        self.assertIsNone(result);self.assertIsNone(effective);self.assertIn(chat_followup.KEY,self.f.state)
    def test_existing_form_protocol_is_not_wrapped_twice(self):
        goal='继续核对数据';task=Task(goal,self.f.state,lambda:None)
        _,old=chat_followup.request(self.f.root,self.f.state,self.f.root,goal,task,{'question':'哪个批次？','reason':'有两个批次'})
        _,effective=chat_followup.handle(self.f.root,self.f.state,self.f.root,'补充信息：'+old['followup_id']+'：train_350',lambda _:None,Mock(),None)
        self.assertEqual(effective,goal+'\n\n用户补充信息：train_350')
    def test_natural_filename_reply_resumes_actual_readonly_turn(self):
        f=typo_fixture.Selection('test_actual_followup_corrects_filename_and_resumes_same_goal');f.setUp();self.addCleanup(f.tearDown)
        def persist(state):(f.base/f.ident/'state.json').write_text(json.dumps(state))
        with patch('decision.chat_runtime._chat_request',side_effect=AssertionError('filename preflight must not call model')):
            chat_runtime.turn(f.root,f.state,f.base,'请只检查刚上传的trian.vcf，暂不登记或运行分析',{},[],persist)
        responses=iter([call('read_input',{'file':'train.vcf'}),{'content':'已读取实际文件，未登记或训练。'}])
        with patch('decision.chat_runtime._chat_request',side_effect=lambda *_a,**_k:next(responses)):
            answer,trace=chat_runtime.turn(f.root,f.state,f.base,'train.vcf',{},[],persist)
        self.assertIn('已读取',answer);self.assertTrue(f.state['chat_task']['resumed'])
        self.assertFalse(any(t['tool'] in ('register','analyze') for t in trace))


class RuntimeApprovalTests(unittest.TestCase):
    def setUp(self):
        self.fixture=coordinate_fixture.CoordinateDeclarationTests('test_conversation_updates_existing_disk_receipts_and_rechecks')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups);self.f=self.fixture
    def test_fact_to_automatic_confirmation_to_real_disk_receipt(self):
        f=self.f;q='两批vcf文件都是B73 RefGen v3'
        args={'batches':[f.train,f.prediction],'coordinate_version':'B73 RefGen v3'}
        task=Task(q,f.state,lambda:None,catalog=f.tags)
        with patch('decision.workspace.submit_plan') as submit:
            answer,trace=run([],lambda *_:call('declare_coordinates',args),Mock(side_effect=AssertionError('must await confirmation')),lambda:None,task=task,
                authorize=lambda name,values:decision(f.root,f.state,q,name,values),
                ask_user=lambda values:chat_followup.request(f.root,f.state,f.root,q,task,values))
            self.assertIn('需要你确认',answer);self.assertEqual(outcome_for(trace)[0],'waiting_information')
            self.assertFalse(any(t['result'].get('error') or t['result'].get('blocked') for t in trace))
            self.assertTrue(all(json.loads(p.read_text())['coordinate_version'] is None for p in f.audit_paths))
            with patch('decision.chat_runtime._chat_request',side_effect=AssertionError('confirmation is deterministic')):
                final,receipt=chat_runtime.turn(f.root,f.state,f.root,'确认',{},[],lambda _:None)
            submit.assert_not_called()
        self.assertIn('复核',final);self.assertTrue(all(json.loads(p.read_text())['coordinate_version']=='v3' for p in f.audit_paths))
        self.assertEqual(len(receipt[0]['result']['coordinate_receipts']),2)
    def test_automatic_confirmation_stops_later_mutations_in_same_model_batch(self):
        f=self.f;q='两批vcf文件都是B73 RefGen v3';args={'batches':[f.train,f.prediction],'coordinate_version':'v3'}
        task=Task(q,f.state,lambda:None,catalog=f.tags);execute=Mock()
        reply=call('declare_coordinates',args);reply['tool_calls']+=call('attach_data',{'name':'unrelated'})['tool_calls']
        run([],lambda *_:reply,execute,lambda:None,task=task,
            authorize=lambda name,values:decision(f.root,f.state,q,name,values),
            ask_user=lambda values:chat_followup.request(f.root,f.state,f.root,q,task,values))
        execute.assert_not_called();self.assertEqual(f.state['pending_followup']['operation'],'declare_coordinates')
    def test_pending_model_scope_accepts_natural_vcf_version_reply(self):
        f=self.f;f.state['model_supplement_request']=f.args
        with patch('decision.chat_runtime._chat_request',side_effect=AssertionError('typed source-version continuation')):
            answer,trace=chat_runtime.turn(f.root,f.state,f.root,'两批vcf文件都是B73 RefGen v3',{},[],lambda _:None)
        self.assertIn('已核实',answer)
        self.assertTrue(all(json.loads(p.read_text())['coordinate_version']=='v3' for p in f.audit_paths))
    def test_explicit_readonly_never_gets_coordinate_confirmation(self):
        f=self.f;q='只读核对两批VCF是不是B73 v3，不要写入'
        self.assertFalse(can_propose(q,'declare_coordinates',{'batches':[f.train],'coordinate_version':'v3'}))
        self.assertTrue(all(json.loads(p.read_text())['coordinate_version'] is None for p in f.audit_paths))
