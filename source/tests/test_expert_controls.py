"""Exercise both actual Streamlit launch surfaces and the CLI snapshot boundary."""
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest
from decision.field_controls import store,load_record,snapshot
from decision.submission import specification,problems
from pipeline.selection import validate
from pipeline.workflow import resolve_analyses
from tests.test_workspace import COHORTS,SELECTED

ROOT=Path(__file__).resolve().parents[1]
RAW='\ufeffyear,batch,site,offspring_id,female_id,male_id,YD_6500\n2023,2023,S1,c1,SD609,SD609,800\n2023,2023,S1,c2,XY335,XY335,900\n'

class ExpertControls(unittest.TestCase):
    def workspace(self,root):
        for relative in ('decision/ui.css','pipeline/scripts/08_prediction/config/config.json','config/traits.json'):
            dest=root/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/relative,dest)
    def record(self,root):
        return store(root,pd.read_csv(BytesIO(RAW.encode())),['pred'],True)
    def app(self,root,expert):
        code=(ROOT/'decision/app.py').read_text().replace('ROOT = Path(__file__).resolve().parents[1]',f'ROOT = Path({str(root)!r})')
        app=AppTest.from_string(code,default_timeout=15)
        app.session_state['workspace_page']='运行设置';app.session_state['expert_setup_mode']=expert
        return app
    def contexts(self,stack,root):
        stack.enter_context(patch('pipeline.selection.inventory',return_value=COHORTS))
        stack.enter_context(patch('decision.workspace_ui.inventory',return_value=COHORTS))
        stack.enter_context(patch.dict('os.environ',{'GS_CONVERSATION_DIR':str(root/'chats'),'GS_WEB_AUTH_MODE':'local'}))
    def test_both_real_interfaces_show_prelaunch_uploader_and_expert_readiness(self):
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);self.workspace(root);self.contexts(stack,root)
            app=self.app(root,True).run();self.assertFalse(app.exception)
            self.assertIn('对照实测表型 CSV/TSV',[e.proto.label for e in app.get('file_uploader')])
            self.assertTrue(app.button(key='expert_run_start').disabled)
            self.assertTrue(any('尚未选择预测批次' in e.value for e in app.warning))
            app.multiselect(key='run_predictions').select('pred').run();self.assertFalse(app.exception)
            self.assertFalse(app.button(key='expert_run_start').disabled)
            self.assertEqual(app.radio(key='run_mode').value,'complete')
            self.assertTrue(any('06_heritability' in e.value for e in app.code))
            app.toggle(key='expert_setup_mode').set_value(False).run();self.assertFalse(app.exception)
            self.assertIn('对照实测表型 CSV/TSV',[e.proto.label for e in app.get('file_uploader')])
    def test_expert_uploaded_controls_filter_and_launch_reach_snapshot(self):
        from decision.dashboard import _launch_registered
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);self.workspace(root);self.contexts(stack,root)
            def upload(*args,**kwargs):return BytesIO(RAW.encode()) if kwargs.get('key')=='shared_control_file' else None
            stack.enter_context(patch('streamlit.file_uploader',side_effect=upload))
            stack.enter_context(patch('decision.task_identity.fingerprint',return_value=('identity',{'stages':[]})))
            stack.enter_context(patch('decision.task_identity.matches',return_value=[]))
            def child(args,**kwargs):
                target=root/'runs'/next(p.name for p in (root/'runs').iterdir() if p.is_dir())
                self.assertTrue((target/'field_checks.tsv').is_file())
                self.assertIn('--controls-id',args)
                table=pd.read_csv(target/'field_checks.tsv',sep='\t')
                self.assertEqual(set(table.check_name),{'SD609'})
                return SimpleNamespace(pid=12345)
            stack.enter_context(patch('decision.dashboard.subprocess.Popen',side_effect=child))
            stack.enter_context(patch('decision.job_control.process_start_ticks',return_value=1))
            app=self.app(root,True);app.session_state['run_predictions']=['pred']
            app.run();self.assertFalse(app.exception);self.assertTrue(app.button(key='expert_run_start').disabled)
            app.checkbox(key='shared_control_scale').check().run();self.assertFalse(app.exception)
            self.assertFalse(app.button(key='expert_run_start').disabled)
            app.multiselect(key='shared_control_names').unselect('XY335').run()
            app.button(key='expert_run_start').click().run();self.assertFalse(app.exception)
            self.assertTrue(any('任务已提交' in e.value for e in app.success))
    def test_normal_submit_also_passes_same_controls_id_and_run_directory(self):
        from decision.workspace import create_plan,submit_plan
        with TemporaryDirectory() as tmp:
            root=Path(tmp);self.workspace(root);record=self.record(root)
            selected={**SELECTED,'traits':['YD_6500'],'field_controls':record}
            plan=create_plan(root,'预测YD_6500',COHORTS,selected)
            selection=validate(COHORTS,'train',['pred'],['YD_6500']);selection['selection_trait']='YD_6500'
            args,target=specification(root,selection,plan['resolved_stages'],record)
            def launched(root,target,args,*unused,**kwargs):target.mkdir(parents=True);return 123
            with patch('decision.workspace.launch',side_effect=launched) as launch:
                name,_=submit_plan(root,plan,COHORTS,selected)
            self.assertEqual(launch.call_args.args[2],args);self.assertEqual(name,target.name)
            self.assertEqual(launch.call_args.kwargs['controls'],record)
    def test_cli_recreates_same_directory_and_snapshots_before_any_stage(self):
        import run
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);self.workspace(root);record=self.record(root)
            selection=validate(COHORTS,'train',['pred'],['YD_6500']);selection['selection_trait']='YD_6500'
            args,target=specification(root,selection,resolve_analyses(['prediction']),record)
            self.assertIn('--controls-id',args)
            stack.enter_context(patch.object(run,'ROOT',root))
            stack.enter_context(patch.object(run,'inventory',return_value=COHORTS))
            stack.enter_context(patch.object(run,'preflight',return_value=[]))
            stack.enter_context(patch.object(run,'signature',return_value='test-stage-signature'))
            stack.enter_context(patch.object(run,'outputs_ready',return_value=True))
            def child(*unused,**kwargs):
                self.assertTrue((target/'field_checks.tsv').is_file())
                self.assertEqual(json.loads((target/'selection.json').read_text())['field_controls'],record)
                return SimpleNamespace(stdout=[],wait=lambda:0)
            stack.enter_context(patch.object(run.subprocess,'Popen',side_effect=child))
            stack.enter_context(patch('sys.argv',args[1:]))
            self.assertEqual(run.main(),0)
            self.assertTrue((target/'field_checks_settings.json').is_file())
    def test_record_corruption_and_replacing_existing_run_are_rejected(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);record=self.record(root)
            self.assertEqual(load_record(root,record['id']),record)
            with self.assertRaises(ValueError):load_record(root,'../bad')
            target=root/'run';target.mkdir();snapshot(root,target,record)
            other=store(root,pd.DataFrame([dict(year=2023,site='S1',check_name='other',YD_6500=999)]),['pred'],True)
            with self.assertRaisesRegex(ValueError,'另一份对照'):snapshot(root,target,other)
            (root/'00_input/field_controls'/record['id']/'settings.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'校验失败'):load_record(root,record['id'])
    def test_run_requirements_explain_each_blocker(self):
        stages=resolve_analyses(['prediction'])
        self.assertTrue(any('预测批次' in v for v in problems(stages,[],['YD_6500'])))
        self.assertTrue(any('对照' in v for v in problems(['03_population_pca'],['pred'],[],{'id':'a'})))
        self.assertEqual(problems(stages,['pred'],['YD_6500']),[])

if __name__=='__main__':unittest.main()
