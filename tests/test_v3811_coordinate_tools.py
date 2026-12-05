"""Coordinate metadata must be writable without re-registering existing genotypes."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock,patch

from decision import chat_runtime,chat_followup,chat_authorization,coordinate_declarations as coordinates
from decision.agent_tools import SPECS,WRITES,validate
from decision.agent_task import Task
from decision.execution_intent import policy


class CoordinateTools(unittest.TestCase):
    def setUp(self):
        from test_v382_prediction_options import CoordinateDeclarationTests
        self.cohort=CoordinateDeclarationTests.cohort.__get__(self)
        CoordinateDeclarationTests.setUp(self)
        self.analysis_args=dict(self.args)
        self.args={'batches':['train_350','pred_150'],'coordinate_version':'B73 RefGen v3'}
        self.goal='请为已登记的 train_350 和 pred_150 写入 B73 RefGen v3 坐标版本声明，并核对先验是否匹配。'
    def execute(self,name,args):
        return chat_runtime.execute(self.root,self.state,self.root,name,args,{},[])
    def turn(self,text,history=()):
        return chat_runtime.turn(self.root,self.state,self.root,text,{},list(history),lambda _:None)
    def context(self):
        self.state['model_supplement_request']={**self.analysis_args,'train':self.train,'predictions':[self.prediction],
                                              'traits':['YD_6500'],'models':['G','GP','FULL']}
    def test_formal_tool_and_consent_schema_expose_coordinate_update(self):
        self.assertIn('declare_coordinates',SPECS);self.assertIn('declare_coordinates',WRITES)
        self.assertIn('declare_coordinates',chat_followup.ACTIONS)
        validate('declare_coordinates',self.args)
    def test_actual_tool_updates_audits_without_reregistering_or_mutating_inputs(self):
        source={p:p.read_bytes() for p in (self.training_path,self.prediction_path,self.prior)}
        with patch('decision.workspace.submit_plan') as submit,patch('decision.uploads.register_cohort') as register:
            result=self.execute('declare_coordinates',self.args)
            repeated=self.execute('declare_coordinates',self.args)
        register.assert_not_called();submit.assert_not_called()
        self.assertEqual(len(result['coordinate_receipts']),2)
        self.assertTrue(all(r['verified_from_disk'] and r['state']=='updated' for r in result['coordinate_receipts']))
        self.assertTrue(all(r['state']=='already_declared' for r in repeated['coordinate_receipts']))
        self.assertEqual({p:p.read_bytes() for p in source},source)
        self.assertTrue(all(json.loads(p.read_text())['coordinate_version']=='v3' for p in self.audit_paths))
    def test_short_answer_uses_pending_scope_and_rechecks_without_provider(self):
        self.context()
        with patch('decision.chat_runtime._chat_request') as provider,patch('decision.workspace.submit_plan') as submit:
            answer,trace=self.turn('坐标版本为v3')
        provider.assert_not_called();submit.assert_not_called()
        self.assertIn('已写入并复核',answer)
        self.assertEqual({r['batch'] for r in trace[0]['result']['coordinate_receipts']},{self.train,self.prediction})
        self.assertEqual(trace[1]['tool'],'analysis_readiness')
        self.assertIn('prior',trace[1]['result'])
    def test_b73_short_answer_and_plain_v3_with_coordinate_question(self):
        self.context()
        for text in ('B73 RefGen v3','v3'):
            expanded=coordinates.contextual_question(self.root,self.state,text,[{'role':'assistant','content':'请确认两批的SNP坐标版本。'}])
            self.assertIsNotNone(coordinates.parse(expanded),expanded)
            self.assertIn(self.train,expanded);self.assertIn(self.prediction,expanded)
    def test_followup_form_restores_original_scope_before_coordinate_write(self):
        task=Task('继续预测并检查坐标版本',self.state,lambda:None,catalog=self.tags)
        task.required={'train':self.train,'predictions':[self.prediction],'traits':['YD_6500']};task.save()
        _,pending=chat_followup.request(self.root,self.state,self.root,'继续预测并检查坐标版本',task,
                                       {'question':'SNP坐标版本是什么？','reason':'需要确定先验位点的坐标系统。'})
        with patch('decision.chat_runtime._chat_request') as provider:
            answer,trace=self.turn('补充信息：'+pending['followup_id']+'：B73 RefGen v3')
        provider.assert_not_called();self.assertIn('已写入并复核',answer)
        self.assertTrue(trace[0]['result']['coordinate_receipts'])
    def test_no_known_context_does_not_guess_target_batches(self):
        for text in ('v3','坐标版本为v3','B73 RefGen v3'):
            self.assertEqual(coordinates.contextual_question(self.root,self.state,text),text)
        self.context()
        self.assertEqual(coordinates.contextual_question(self.root,self.state,'v3'),'v3')
        history=[{'role':'assistant','content':'SNP坐标版本是什么？'},
                 {'role':'assistant','content':'你要安装哪个软件版本？'}]
        self.assertEqual(coordinates.contextual_question(self.root,self.state,'v3',history),'v3')
    def test_questions_quotes_and_explicit_readonly_remain_non_writes(self):
        self.context()
        for text in ('坐标版本为v3吗？','如何声明B73 RefGen v3坐标？','只读核对，坐标版本为v3',
                     '不要写入，坐标版本为v3','“坐标版本为v3”是什么意思？'):
            self.assertEqual(coordinates.contextual_question(self.root,self.state,text),text)
            self.assertFalse(chat_followup.permitted(text,'declare_coordinates',self.args),text)
    def test_tool_version_must_match_user_declaration_and_batch_scope(self):
        self.assertTrue(chat_followup.permitted(self.goal,'declare_coordinates',self.args))
        self.assertFalse(chat_followup.permitted(self.goal,'declare_coordinates',{**self.args,'coordinate_version':'v4'}))
        task=Task(self.goal,self.state,lambda:None,catalog=self.tags)
        with self.assertRaisesRegex(ValueError,'用户明确声明'):
            task.prepare_call('declare_coordinates',{**self.args,'coordinate_version':'v4'})
        with self.assertRaisesRegex(ValueError,'用户指定的批次'):
            task.prepare_call('declare_coordinates',{**self.args,'batches':[self.tags[2]['batch']]})
        self.assertFalse(policy(self.goal)['read_only'])
    def test_actual_tool_rejects_other_session_and_conflicting_versions_atomically(self):
        original=[p.read_bytes() for p in self.audit_paths]
        with self.assertRaises(ValueError):
            self.execute('declare_coordinates',{**self.args,'batches':['s'+'2'*16+'_pred_150']})
        self.assertEqual([p.read_bytes() for p in self.audit_paths],original)
        row=json.loads(self.audit_paths[1].read_text());row['coordinate_version']='v4'
        self.audit_paths[1].write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'已声明'):
            self.execute('declare_coordinates',self.args)
        self.assertEqual(self.audit_paths[0].read_bytes(),original[0])
    def test_session_consent_covers_metadata_update_and_preserves_explicit_denials(self):
        self.assertFalse(chat_authorization.covers(self.root,self.state,self.goal,'declare_coordinates',self.args))
        chat_authorization.set_enabled(self.root,self.state['_session_id'],True)
        goal='请为 train_350 和 pred_150 写入 B73 v3 坐标版本声明'
        self.assertTrue(chat_authorization.covers(self.root,self.state,goal,'declare_coordinates',self.args))
        self.assertFalse(chat_authorization.covers(self.root,self.state,'只读核对，'+goal,'declare_coordinates',self.args))
        task=Task(goal,self.state,lambda:None,read_only=True,catalog=self.tags)
        perform=Mock(wraps=self.execute)
        _,result=chat_followup.request(self.root,self.state,self.root,goal,task,
            {'question':'补充这两批的源坐标声明。','reason':'已有登记缺少坐标来源。','operation':'declare_coordinates','arguments':self.args},auto_execute=perform)
        self.assertEqual(result['executed'],'declare_coordinates');perform.assert_called_once()
        self.assertNotIn(chat_followup.KEY,self.state)
    def test_coordinate_receipt_invalidates_previous_readiness_without_resubmission(self):
        task=Task(self.goal,self.state,lambda:None,catalog=self.tags)
        result=self.execute('declare_coordinates',self.args)
        task.observe('declare_coordinates',result,self.args)
        self.assertTrue(task.row['readiness_stale']);self.assertEqual(task.revision,1)
        self.assertEqual({r['batch'] for r in task.receipts if r['kind']=='coordinate'},{self.train,self.prediction})
    def test_prior_version_conflict_remains_a_model_blocker_after_successful_write(self):
        config=self.root/'pipeline/scripts/08_prediction/config/config.json'
        settings=json.loads(config.read_text());settings['prior_reference_version']='v4';config.write_text(json.dumps(settings))
        self.context()
        answer,trace=self.turn('坐标版本为v3')
        self.assertTrue(all(r['verified_from_disk'] for r in trace[0]['result']['coordinate_receipts']))
        self.assertIn('先验版本v4与数据坐标v3不同',answer)
        self.assertFalse(trace[1]['result']['prior']['eligible'])
    def test_legacy_pending_scope_without_request_can_still_recheck(self):
        self.context();self.state['model_supplement_request'].pop('request')
        answer,trace=self.turn('坐标版本为v3')
        self.assertIn('prior',trace[1]['result']);self.assertNotIn('模型预检待处理',answer)
    def test_model_tool_loop_uses_typed_update_and_returns_real_receipts(self):
        from decision.agent_loop import run
        from decision.action_permissions import decision
        from test_v386_followup import tool
        task=Task(self.goal,self.state,lambda:None,catalog=self.tags)
        responses=iter(({'tool_calls':[tool('declare_coordinates',self.args,'metadata')]},
                        {'content':'已写入两批坐标声明，尚未提交分析。'}))
        _,trace=run([],lambda *_:next(responses),self.execute,lambda:None,task=task,
                    authorize=lambda name,args:decision(self.root,self.state,self.goal,name,args))
        self.assertFalse(any(row['result'].get('error') for row in trace),trace)
        receipt=next(row['result']['coordinate_receipts'] for row in trace if row['tool']=='declare_coordinates')
        self.assertTrue(all(row['verified_from_disk'] for row in receipt))

if __name__=='__main__':unittest.main()
