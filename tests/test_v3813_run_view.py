import copy
import errno
import fcntl
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from decision import chat_runtime,run_context,run_history,run_view


class RunViewTests(unittest.TestCase):
    def setUp(self):
        from test_v3812_scope_history import History
        History.setUp(self)
    def test_discovery_finds_new_run_even_if_interrupted_chat_did_not_save_its_name(self):
        self.state['runs']=[self.target.name]
        records=run_context.catalog(self.root,self.state,{'models':[]})['runs']
        self.assertEqual({r['name'] for r in records},{self.target.name,self.second.name})
        self.assertTrue(all(r['directory']==str((self.root/'runs'/r['name']).resolve()) for r in records))
    def test_persistent_selection_overrides_stale_default_for_read_only_queries(self):
        run_context.select(self.root,self.state,self.second.name)
        stale={**self.state,'run':self.target.name,'chat_task':{'mode':'conversation','contract':{}}}
        result=chat_runtime.execute(self.root,stale,self.base,'list_results',{'limit':10},{},[])
        self.assertEqual(result['run'],self.second.name)
        self.assertEqual(result['run_directory'],str(self.second))
    def test_explicit_new_analysis_scope_still_does_not_reuse_old_six_model_view(self):
        run_context.select(self.root,self.state,self.target.name)
        self.state['chat_task']={'mode':'analyze','contract':self.args}
        result=run_context.ensure(self.root,self.state)
        self.assertEqual(result['run'],self.second.name)
        self.assertEqual(run_view.read(self.state)['name'],self.target.name)
    def test_sidebar_change_during_a_reply_does_not_mix_two_run_sources(self):
        backend=copy.deepcopy(self.state);backend['_request_view']=self.target.name
        backend['chat_task']={'mode':'conversation','contract':{}}
        ui_state=copy.deepcopy(backend)
        run_context.select(self.root,ui_state,self.second.name)
        self.assertEqual(run_view.read(backend)['name'],self.second.name)
        self.assertEqual(run_context.ensure(self.root,backend)['run'],self.target.name)
        backend.pop('_request_view')
        self.assertEqual(run_context.ensure(self.root,backend)['run'],self.second.name)
    def test_sequence_is_stable_after_an_older_run_is_removed_and_restored(self):
        initial={r['name']:r['sequence'] for r in run_context.catalog(self.root,self.state)['runs']}
        receipt=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        remaining=run_context.catalog(self.root,self.state)['runs']
        self.assertEqual(remaining[0]['sequence'],initial[self.second.name])
        run_history.restore(self.root,self.state,self.base,{'trash_id':receipt['trash_id']})
        self.assertEqual({r['name']:r['sequence'] for r in run_context.catalog(self.root,self.state)['runs']},initial)
    def test_historical_foreign_link_is_visible_but_never_treated_as_owned(self):
        settings=json.loads((self.target/'selection.json').read_text())
        settings.update(train_batch='s'+'2'*16+'_T',prediction_batches=['s'+'2'*16+'_P'])
        (self.target/'selection.json').write_text(json.dumps(settings))
        rows={r['name']:r for r in run_context.catalog(self.root,self.state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']}
        self.assertEqual(rows[self.target.name]['ownership'],'linked_other')
        self.assertIn('历史关联',rows[self.target.name]['label'])
        with self.assertRaisesRegex(ValueError,'历史关联'):run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        run_history.unlink(self.root,self.state,self.base,{'name':self.target.name})
        self.assertTrue(self.target.exists());self.assertTrue(self.second.exists())
        self.assertNotIn(self.target.name,[r['name'] for r in run_context.catalog(self.root,self.state)['runs']])
        run_history.relink(self.root,self.state,self.base,{'name':self.target.name})
        self.assertTrue(any(r['name']==self.target.name for r in run_context.catalog(self.root,self.state)['runs']))
    def test_provenance_and_actual_batch_conflict_is_explicit(self):
        (self.target/'run_version.json').write_text(json.dumps({'session':self.ident,'run':self.target.name,'models':['G']}))
        settings=json.loads((self.target/'selection.json').read_text());settings['train_batch']='s'+'2'*16+'_T'
        (self.target/'selection.json').write_text(json.dumps(settings))
        rows=run_context.catalog(self.root,self.state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
        self.assertEqual(next(r for r in rows if r['name']==self.target.name)['ownership'],'conflicting_link')
    def test_docker_style_separate_runs_mount_uses_same_mount_for_recycle(self):
        volume=self.root/'data-volume';volume.mkdir();(self.root/'runs').rename(volume/'runs')
        (self.root/'runs').symlink_to(volume/'runs',target_is_directory=True)
        runs=(volume/'runs').resolve();replace=os.replace
        def mount_boundary(source,destination):
            src=Path(source).resolve();dst=Path(destination).resolve()
            if src.is_relative_to(runs)!=dst.is_relative_to(runs):raise OSError(errno.EXDEV,'Invalid cross-device link')
            return replace(source,destination)
        before=(self.target/'results/08_prediction/predictions/predictions_all.tsv').read_bytes()
        with patch('decision.run_history.os.replace',side_effect=mount_boundary):
            receipt=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
            self.assertTrue((runs/'.maizegs-trash'/receipt['trash_id']/'receipt.json').is_file())
            run_history.restore(self.root,self.state,self.base,{'trash_id':receipt['trash_id']})
        self.assertEqual((self.target/'results/08_prediction/predictions/predictions_all.tsv').read_bytes(),before)
        self.assertFalse((self.root/'run_trash').exists())
    def test_failed_move_has_a_persistent_specific_notice(self):
        before=copy.deepcopy(self.state)
        with patch('decision.run_history.os.replace',side_effect=lambda source,target: (_ for _ in ()).throw(OSError(errno.EXDEV,'fixture cross-device failure')) if Path(source)==self.target else os.rename(source,target)):
            with self.assertRaises(OSError):run_history.ui_mutation(self.root,self.state,self.base,self.ident,run_history.trash,{'name':self.target.name})
        notice=run_history.read(self.base/self.ident/'run_notice.json')
        self.assertFalse(notice['success']);self.assertIn('cross-device',notice['message'])
        self.assertTrue(self.target.exists());self.assertEqual(self.state,before)
    def test_stale_activity_file_without_live_lock_does_not_block_trash(self):
        folder=self.base/self.ident;folder.mkdir(parents=True,exist_ok=True)
        (folder/'activity.json').write_text(json.dumps({'state':'running','pid':99999999,'tid':99999999,'heartbeat':0}))
        result=run_history.ui_mutation(self.root,self.state,self.base,self.ident,run_history.trash,{'name':self.target.name})
        notice=run_history.read(folder/'run_notice.json')
        self.assertTrue(notice['success']);self.assertIn('回收站',notice['message'])
        self.assertTrue(result['trash_id'])
    def test_live_request_lock_has_a_persistent_explanation_not_silent_failure(self):
        folder=self.base/self.ident;folder.mkdir(parents=True,exist_ok=True)
        with (folder/'activity.lock').open('a+') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(ValueError):run_history.ui_mutation(self.root,self.state,self.base,self.ident,run_history.trash,{'name':self.target.name})
        notice=run_history.read(folder/'run_notice.json')
        self.assertFalse(notice['success']);self.assertIn('科学计算',notice['message'])
    def test_legacy_recycle_directory_remains_restorable(self):
        receipt=run_history.trash(self.root,self.state,self.base,{'name':self.target.name})
        old=self.root/'run_trash'/receipt['trash_id'];old.parent.mkdir()
        (run_history._trash_root(self.root)/receipt['trash_id']).rename(old)
        self.assertEqual(run_history.trash_catalog(self.root,self.state)['total'],1)
        run_history.restore(self.root,self.state,self.base,{'trash_id':receipt['trash_id']})
        self.assertTrue(self.target.exists())
    def test_partial_run_status_does_not_claim_predictions_exist_from_just_config(self):
        path=self.second/'results/08_prediction/predictions/predictions_all.tsv';path.unlink()
        states=self.second/'results/.state';states.mkdir(parents=True)
        (states/'08_prediction.json').write_text(json.dumps({'status':'failed'}))
        rows={r['name']:r for r in run_context.catalog(self.root,self.state)['runs']}
        self.assertEqual(rows[self.second.name]['generated_models'],[])
        self.assertEqual(rows[self.second.name]['run_status'],'失败或中断')
        self.assertEqual(len(rows[self.second.name]['models']),8)
    def test_hmp_coordinate_question_is_not_a_write_command(self):
        from decision.coordinate_declarations import parse,handle
        question='是因为是hmp格式的数据，因此不能声明坐标版本吗'
        self.assertIsNone(parse(question));self.assertIsNone(handle(self.root,self.state,self.base,question))
        self.assertIsNone(parse('我能不能为这两批数据声明坐标版本？'))
        self.assertIsNotNone(parse('请为 train_2023_hmp 和 test_2024_hmp 声明 B73 v3 坐标版本'))

if __name__=='__main__':unittest.main()
