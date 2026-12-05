import copy
import fcntl
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import Mock,patch

from decision import chat_runtime,execution_scope_review as scopes,run_history,run_context
from decision.analysis_options import CONFIRM,review


class ScopeRecovery(unittest.TestCase):
    def setUp(self):
        from test_v382_prediction_options import PredictionOptionsTests
        self.cohort=PredictionOptionsTests.cohort.__get__(self);PredictionOptionsTests.setUp(self)
        from pipeline.workflow import STAGE_ORDER
        self.old={**self.args,'workflow_scope':'complete','purpose':'analyze',
                  'requested_stages':['09_decision_report'],'excluded_stages':list(STAGE_ORDER[:-1]),
                  'request':'这是预测集的亲缘关系文件，可以根据现有结果重新返回决策报告吗\n\n用户补充信息：授权\n本次使用已登记数据。'}
    def turn(self,text):return chat_runtime.turn(self.root,self.state,self.root,text,{},[],lambda _:None)
    def test_exact_report_only_conflict_is_routed_before_planning_or_submission(self):
        with patch('decision.workspace.create_plan') as planner,patch('decision.workspace.submit_plan') as submit:
            result=chat_runtime.execute(self.root,self.state,self.root,'analyze',self.old,{},[])
        planner.assert_not_called();submit.assert_not_called();self.assertIn('scope_offer',result)
        self.assertEqual(self.state[scopes.KEY]['args']['excluded_stages'],self.old['excluded_stages'])
        self.assertNotIn('pending_model_selection',self.state)
    def test_legacy_available_models_button_detects_incompatible_execution_scope(self):
        self.state['pending_model_selection']={'id':'a'*32,'args':self.old,'offer':{}}
        with patch('decision.workspace.submit_plan') as submit:
            answer,trace=self.turn(CONFIRM+' '+'a'*32)
        submit.assert_not_called();self.assertIn('scope_offer',trace[0]['result'])
        self.assertIn(scopes.REPORT,answer);self.assertIn(scopes.NEW,answer)
    def test_preflight_does_not_offer_model_execution_for_report_only_tasks(self):
        chosen,result=review(self.root,self.state,self.root,self.old)
        self.assertFalse(chosen);self.assertIn('scope_offer',result)
        self.assertNotIn('analysis_offer',result)
    def test_new_analysis_is_explicit_full_scope_with_independent_recompute_identity(self):
        from pipeline.workflow import STAGE_ORDER
        result=scopes.offer(self.root,self.state,self.root,self.old)
        original=copy.deepcopy(self.old)
        with patch('decision.chat_runtime.execute',return_value={'submitted':'new-eight-model-run','scope':{}}) as submit:
            answer,trace=self.turn(scopes.NEW+' '+result['scope_offer'])
        args=submit.call_args.args[4]
        self.assertEqual(args['requested_stages'],list(STAGE_ORDER));self.assertEqual(args['excluded_stages'],[])
        self.assertTrue(args['recompute']);self.assertEqual(args['purpose'],'predict')
        self.assertEqual(args['auxiliary_policy'],original['auxiliary_policy'])
        self.assertNotEqual(args['request'],original['request']);self.assertIsNone(scopes.problem(args))
        self.assertEqual(self.old,original);self.assertNotIn(scopes.KEY,self.state)
        self.assertIn('new-eight-model-run',answer)
    def test_cancel_and_expired_scope_choices_never_submit(self):
        result=scopes.offer(self.root,self.state,self.root,self.old)
        with patch('decision.workspace.submit_plan') as submit:
            self.turn(scopes.CANCEL+' '+result['scope_offer'])
            answer,_=self.turn(scopes.NEW+' '+result['scope_offer'])
        submit.assert_not_called();self.assertIn('失效',answer)
    def test_normal_single_stage_dependencies_remain_enforced(self):
        from decision.task_scope import resolve
        with self.assertRaisesRegex(ValueError,'明确排除'):
            resolve(['08_prediction'],['01_genotype_qc'])
        args={**self.args,'requested_stages':['01_genotype_qc'],'excluded_stages':[]}
        self.assertIsNone(scopes.problem(args))
    def test_model_confirmation_binds_the_execution_scope(self):
        _,result=review(self.root,self.state,self.root,self.args,confirm_all=True)
        pending=self.state['pending_model_selection']
        self.assertIn('execution_scope',pending['offer'])
        changed={**self.args,'workflow_scope':'complete'}
        chosen,response=review(self.root,self.state,self.root,changed,confirmation=pending['offer'])
        self.assertFalse(chosen);self.assertIn('analysis_offer',response)


class History(unittest.TestCase):
    def setUp(self):
        from test_v36 import Workspace
        self.upload=Workspace.upload.__get__(self)
        Workspace.setUp(self)
        self.addCleanup(self.env.stop);self.addCleanup(self.temp.cleanup)
        self.second=self.root/'runs/new-eight';shutil.copytree(self.target,self.second)
        self.state['runs']=[self.target.name,self.second.name]
        old=['G','GE','GXE','RKHS','GD','DOM'];new=[*old,'GP','FULL']
        for folder,models in ((self.target,old),(self.second,new)):
            settings=json.loads((folder/'selection.json').read_text());settings['model_variants']=models
            (folder/'selection.json').write_text(json.dumps(settings));(folder/'config.json').write_text(json.dumps({'models':models}))
        self.args={'train':'T','predictions':['P'],'traits':['YD_6500'],'models':new}
    def test_versions_distinguish_configured_and_generated_models_and_snapshot_coordinates(self):
        for name in ('T','P'):
            path=self.root/'00_input/phenotype'/name/'upload_audit.json';row=json.loads(path.read_text());row['coordinate_version']='v3';path.write_text(json.dumps(row))
        entry=run_history.record(self.root,self.state,self.second.name,self.args,parent=self.target.name)
        again=run_history.record(self.root,self.state,self.second.name,{**self.args,'models':['G']})
        self.assertEqual(entry,again)
        rows={r['name']:r for r in run_context.catalog(self.root,self.state)['runs']}
        self.assertIn('配置6模型',rows[self.target.name]['label']);self.assertIn('配置8模型',rows[self.second.name]['label'])
        self.assertEqual(rows[self.second.name]['generated_models'],['G'])
        self.assertEqual(rows[self.second.name]['coordinate_versions']['P'],'v3')
        self.assertEqual(rows[self.target.name]['coordinate_versions']['P'],'未记录')
    def test_scientific_identity_names_change_when_model_scope_changes(self):
        from pipeline.selection import run_id
        old=json.loads((self.target/'selection.json').read_text());new=json.loads((self.second/'selection.json').read_text())
        self.assertNotEqual(run_id(old),run_id(new))
    def test_new_model_request_does_not_reuse_the_selected_six_model_run(self):
        self.state['chat_task']={'contract':self.args}
        result=run_context.ensure(self.root,self.state)
        self.assertEqual(result['run'],self.second.name)
        # Explicitly managing the old result remains possible despite the new task scope.
        self.assertEqual(run_history.owned(self.root,self.state,self.target.name)['name'],self.target.name)
    def test_legacy_model_configuration_can_be_checked_against_actual_predictions(self):
        settings=json.loads((self.target/'selection.json').read_text());settings.pop('model_variants')
        (self.target/'selection.json').write_text(json.dumps(settings));(self.target/'config.json').write_text('{}')
        self.state['chat_task']={'contract':{**self.args,'models':['G']}}
        result=run_context.ensure(self.root,self.state)
        self.assertEqual(result['run'],self.target.name)
    def test_trash_and_restore_preserve_original_inputs_other_runs_and_result_bytes(self):
        raw=self.root/'00_input/phenotype/P/phenotype_raw.tsv';inputs=raw.read_bytes()
        prediction=self.target/'results/08_prediction/predictions/predictions_all.tsv';before=prediction.read_bytes()
        attachment=copy.deepcopy(self.state['files'])
        receipt=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        self.assertFalse(self.target.exists());self.assertTrue(self.second.exists());self.assertEqual(raw.read_bytes(),inputs)
        self.assertEqual(self.state['files'],attachment);self.assertNotIn(self.target.name,self.state['runs'])
        self.assertEqual(run_history.trash_catalog(self.root,self.state)['total'],1)
        self.assertNotIn(self.target.name,[r['name'] for r in run_context.catalog(self.root,self.state)['runs']])
        run_history.restore(self.root,self.state,self.base,{'trash_id':receipt['trash_id']})
        self.assertEqual(prediction.read_bytes(),before);self.assertEqual(self.state['run'],self.target.name)
        self.assertEqual(run_history.trash_catalog(self.root,self.state)['total'],0)
    def test_active_and_shared_runs_cannot_be_removed(self):
        with patch('decision.job_control.inspect_job',return_value={'active':True}):
            with self.assertRaisesRegex(ValueError,'仍在计算'):run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        other=self.base/('2'*32)/'state.json';other.parent.mkdir(parents=True);other.write_text(json.dumps({'runs':[self.target.name]}))
        with self.assertRaisesRegex(ValueError,'其他会话'):run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        self.assertTrue(self.target.exists())
    def test_restore_checks_ownership_and_never_overwrites_recreated_directory(self):
        result=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        with self.assertRaisesRegex(ValueError,'本会话'):
            run_history.restore(self.root,{**self.state,'_session_id':'2'*32},self.base,{'trash_id':result['trash_id']})
        self.target.mkdir()
        with self.assertRaisesRegex(ValueError,'已被占用'):run_history.restore(self.root,self.state,self.base,{'trash_id':result['trash_id']})
    def make_legacy_launcher(self):
        launcher=self.root/'runs/legacy-launcher';launcher.mkdir()
        (launcher/'ui_job.json').write_text(json.dumps({'pid':0,'command':[]}))
        settings=json.loads((self.target/'selection.json').read_text())
        (launcher/'launcher.log').write_text(json.dumps({'root':str(self.target),'selection':settings}))
        return launcher
    def test_legacy_launcher_and_actual_output_move_and_restore_together(self):
        launcher=self.make_legacy_launcher()
        result=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        self.assertFalse(launcher.exists());self.assertFalse(self.target.exists())
        run_history.restore(self.root,self.state,self.base,{'trash_id':result['trash_id']})
        self.assertTrue(launcher.is_dir());self.assertTrue(self.target.is_dir())
    def test_failed_multi_directory_move_rolls_back_without_losing_the_run(self):
        import os
        launcher=self.make_legacy_launcher();replace=os.replace
        def fail(source,destination):
            if Path(source)==launcher:raise PermissionError('fixture denied second move')
            return replace(source,destination)
        before=copy.deepcopy(self.state)
        with patch('decision.run_history.os.replace',side_effect=fail):
            with self.assertRaises(PermissionError):run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        self.assertTrue(self.target.is_dir());self.assertTrue(launcher.is_dir());self.assertEqual(self.state,before)
    def test_rename_and_delete_permissions_are_specific_not_a_method_question(self):
        from decision.chat_followup import permitted
        self.assertFalse(permitted('我可以删除旧结果吗？','trash_run',{'name':self.target.name}))
        self.assertFalse(permitted('请修复删除功能','trash_run',{'name':self.target.name}))
        self.assertTrue(permitted('请删除所选旧运行结果','trash_run',{'name':self.target.name}))
        self.assertTrue(permitted('不要重新训练模型，请删除所选旧运行结果','trash_run',{'name':self.target.name}))
        self.assertFalse(permitted('请不要删除所选旧运行结果','trash_run',{'name':self.target.name}))
        run_history.rename(self.root,self.state,self.base,{'name':self.target.name,'title':'旧版六模型'})
        self.assertTrue(any('旧版六模型' in row['label'] for row in run_context.catalog(self.root,self.state)['runs']))
    def test_ui_mutation_cannot_overwrite_an_inflight_chat_request(self):
        folder=self.base/self.ident;folder.mkdir(parents=True,exist_ok=True)
        with (folder/'activity.lock').open('a+') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError,'当前对话请求'):
                run_history.ui_mutation(self.root,self.state,self.base,self.ident,run_history.trash,{'name':self.target.name})
        self.assertTrue(self.target.exists())
    def test_report_revision_reuses_predictions_without_retraining(self):
        self.second.rename(self.root/'unrelated')
        self.state['runs']=[self.target.name]
        original=(self.target/'results/09_decision_report/decision_report.md').read_bytes()
        prediction=self.target/'results/08_prediction/predictions/predictions_all.tsv';before=prediction.read_bytes()
        def execute(name,args):return chat_runtime.execute(self.root,self.state,self.base,name,args,{},[])
        with patch('subprocess.Popen',side_effect=AssertionError('must not train')):
            result=scopes.revise_existing(self.root,self.state,self.base,{'train':'T','predictions':['P'],'traits':['YD_6500']},execute)
        self.assertTrue((self.target/result['report']).is_file())
        self.assertEqual(prediction.read_bytes(),before)
        self.assertEqual((self.target/'results/09_decision_report/decision_report.md').read_bytes(),original)
        self.assertEqual(result['source_models'],['G'])


class CoordinateScopeResume(unittest.TestCase):
    def setUp(self):
        from test_v382_prediction_options import CoordinateDeclarationTests
        self.cohort=CoordinateDeclarationTests.cohort.__get__(self);CoordinateDeclarationTests.setUp(self)
    def test_coordinate_recheck_quarantines_the_old_report_only_offer(self):
        from pipeline.workflow import STAGE_ORDER
        args={**self.args,'requested_stages':['09_decision_report'],'excluded_stages':list(STAGE_ORDER[:-1]),
              'workflow_scope':'complete','request':'这是预测集的亲缘关系文件，可以根据现有结果重新返回决策报告吗'}
        self.state['model_supplement_request']=args
        answer,trace=chat_runtime.turn(self.root,self.state,self.root,'坐标版本为v3',{},[],lambda _:None)
        self.assertTrue(all(row['verified_from_disk'] for row in trace[0]['result']['coordinate_receipts']))
        self.assertIn('scope_offer',trace[1]['result']);self.assertNotIn('analysis_offer',trace[1]['result'])
        self.assertNotIn('pending_model_selection',self.state)
        self.assertEqual(self.state[scopes.KEY]['args']['requested_stages'],['09_decision_report'])
        self.assertIn(scopes.NEW,answer);self.assertIn(scopes.REPORT,answer)

if __name__=='__main__':unittest.main()
