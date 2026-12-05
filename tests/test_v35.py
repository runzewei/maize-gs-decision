import contextlib
import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import importlib.util
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
PACKAGE=SOURCE.parent

def module(name):
    spec=importlib.util.spec_from_file_location(name,PACKAGE/(name+'.py'))
    value=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value

class RuntimeTests(unittest.TestCase):
    def test_actual_cli_retains_typed_selection_and_destination(self):
        from decision.submission import specification
        from pipeline.selection import validate
        import run
        cohorts={name:{'role':role,'traits':['YD_6500'],'sites':['A'],'weather_pattern':None,'weather_mode':'genotype_only'}
                 for name,role in [('train','train'),('pred','predict')]}
        selection=validate(cohorts,'train',['pred'],['YD_6500'])
        selection.update(selection_trait='YD_6500',model_variants=['G','GD'],auxiliary_traits={'YD_6500':['YD_5000']},auxiliary_policy='observed_only')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            command,target=specification(root,selection,['08_prediction'])
            command[2]='check'
            capture=io.StringIO()
            with patch.object(run,'ROOT',root),patch.object(run,'inventory',return_value=cohorts),patch.object(run,'preflight',return_value=[]),patch.object(sys,'argv',command[1:]),contextlib.redirect_stdout(capture):
                self.assertEqual(run.main(),0)
            actual=json.loads(capture.getvalue())
            self.assertEqual(actual['root'],str(target))
            self.assertEqual(actual['selection'],selection)
            self.assertNotIn('07_gwas',actual['stages'])

    def test_resume_reuses_completed_stage_and_config(self):
        import run
        from decision.submission import specification
        from pipeline.selection import validate
        cohorts={name:{'role':role,'traits':['YD_6500'],'sites':['A'],'weather_pattern':None,'weather_mode':'genotype_only'}
                 for name,role in [('train','train'),('pred','predict')]}
        selection=validate(cohorts,'train',['pred'],['YD_6500'])
        selection.update(selection_trait='YD_6500',model_variants=['G'],auxiliary_traits={},auxiliary_policy='observed_or_imputed')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'00_input').mkdir()
            config=root/'pipeline/scripts/08_prediction/config/config.json';config.parent.mkdir(parents=True)
            config.write_text(json.dumps({'models':['G'],'batches':{}}))
            stage=root/'stage.py'
            stage.write_text("from pathlib import Path\nimport sys\np=Path(sys.argv[1])/'stage_count'\np.write_text(str(int(p.read_text())+1) if p.exists() else '1')\n")
            command,target=specification(root,selection,['01_genotype_qc'])
            with patch.object(run,'ROOT',root),patch.object(run,'inventory',return_value=cohorts),patch.object(run,'preflight',return_value=[]),patch.object(run,'configure_prediction'),patch.object(run,'STAGES',{'01_genotype_qc':[sys.executable,'stage.py']}),patch.object(run,'outputs_ready',side_effect=lambda stage,folder,selection:(folder/'stage_count').is_file()),contextlib.redirect_stdout(io.StringIO()):
                with patch.object(sys,'argv',command[1:]):self.assertEqual(run.main(),0)
                before=(target/'config.json').read_bytes()
                with patch.object(sys,'argv',[*command[1:],'--resume-config']):self.assertEqual(run.main(),0)
            self.assertEqual((target/'stage_count').read_text(),'1')
            self.assertEqual(before,(target/'config.json').read_bytes())

    def test_real_supervisor_saves_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=subprocess.run([sys.executable,str(SOURCE/'decision/job_runner.py'),'--run-dir',tmp,'--',sys.executable,'-c','raise SystemExit(3)'],capture_output=True)
            record=json.loads((Path(tmp)/'job_exit.json').read_text())
            self.assertEqual(result.returncode,3)
            self.assertEqual(record['exit_code'],3)

    def test_historical_split_directory_reads_real_stage_state(self):
        from decision.chat_panels import snapshot
        from decision.chat_files import resolve_run
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);owner=root/'runs/old-launch';output=root/'runs/old-output'
            owner.mkdir(parents=True);(output/'results/.state').mkdir(parents=True)
            selection={'train_batch':'T','traits':['YD_6500']}
            (output/'selection.json').write_text(json.dumps(selection))
            (owner/'launcher.log').write_text(json.dumps({'root':'/opt/app/runs/old-output','selection':selection}))
            (owner/'ui_job.json').write_text(json.dumps({'stages':['01_genotype_qc','07_gwas']}))
            (output/'results/.state/01_genotype_qc.json').write_text(json.dumps({'status':'completed','exit_code':0}))
            (output/'results/.state/07_gwas.json').write_text(json.dumps({'status':'running'}))
            self.assertEqual(resolve_run(root,'old-launch'),output)
            result=snapshot(root,'old-launch')
            self.assertEqual(result['completed'],1)
            self.assertEqual(result['stages'][1]['status'],'interrupted')
            self.assertTrue(result['launcher_log'])

    def test_exception_chain_preserves_original_cause(self):
        from decision.chat_diagnostics import save_failure
        class UIStop(BaseException):pass
        with tempfile.TemporaryDirectory() as tmp:
            try:
                try:raise ValueError('original error')
                except ValueError:raise UIStop()
            except BaseException as error:
                record=save_failure(tmp,'a'*32,error)
            self.assertEqual([e['type'] for e in record['exception_chain']],['UIStop','ValueError'])

    def test_names_are_readable_and_export_collision_free(self):
        from decision.chat_names import export_names,task_labels
        from decision.chat_files import zip_selection
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);names=['s1234567890abcdef_train_350_1_to_s1234567890abcdef_test_320_2_abcdef1234','s1234567890abcdef_train_350_1_to_s1234567890abcdef_test_320_2_123456abcd']
            for name in names:
                folder=root/'runs'/name;folder.mkdir(parents=True)
                (folder/'selection.json').write_text(json.dumps({'train_batch':'s1234567890abcdef_train_350_1','prediction_batches':['s1234567890abcdef_test_320_2'],'traits':['YD_6500']}))
            labels=task_labels(root,names)
            self.assertEqual(len(set(labels.values())),2)
            self.assertTrue(all('1234567890abcdef' not in v for v in labels.values()))
            target=root/'runs'/names[0]
            for rel in ['results/01_genotype_qc/tables/metrics.tsv','results/08_prediction/evaluation/metrics.tsv']:
                path=target/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('value\n1')
            mapping=export_names(['chat_methods.md','results/01_genotype_qc/tables/metrics.tsv','results/08_prediction/evaluation/metrics.tsv'])
            self.assertEqual(mapping['chat_methods.md'],'材料与方法_运行配置.md')
            with zipfile.ZipFile(io.BytesIO(zip_selection(target,[k for k in mapping if k.startswith('results')])) ) as archive:
                self.assertEqual(len(archive.namelist()),len(set(archive.namelist())))
                self.assertEqual(len(archive.namelist()),2)

    def test_real_request_worker_saves_answer_without_page_context(self):
        from decision.dataset_dialogue import fresh_session
        from decision.chat_requests import enqueue,snapshot
        from decision.conversations import get_session
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append(body)
                if body.get('tools') and len(body['tools'])==1:
                    message={'role':'assistant','content':None,'tool_calls':[{'id':'plan1','type':'function','function':{'name':'plan_task','arguments':json.dumps({'mode':'conversation','goal':'正常问答','steps':['回答']})}}]}
                else:message={'role':'assistant','content':'你好，已完成正常聊天。'}
                output=json.dumps({'choices':[{'message':message,'finish_reason':'stop'}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(output)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);base=root/'home/conversations/chat_v2'
                base.mkdir(parents=True)
                shutil.copytree(SOURCE/'pipeline',root/'pipeline',ignore=shutil.ignore_patterns('__pycache__'))
                env={'GS_CONVERSATION_DIR':str(base.parent),'PYTHONPATH':str(SOURCE)}
                with patch.dict(os.environ,env):
                    ident=fresh_session(root)
                    (base/ident).mkdir()
                    (base/ident/'state.json').write_text(json.dumps({'files':{},'_session_id':ident}))
                    rid=enqueue(root,base,ident,'你好',{'base_url':f'http://127.0.0.1:{server.server_port}','model':'test','api_key':'fake'})
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        record=snapshot(base,ident)
                        if record.get('state') in ('finished','failed'):break
                        time.sleep(.1)
                    messages=get_session(root,'chat_v2',ident)['messages']
                    self.assertEqual(record.get('state'),'finished',(record,json.loads((base/ident/'requests'/rid/'result.json').read_text())))
                    self.assertIn('已完成正常聊天',messages[-1]['content'])
                    self.assertEqual(len(seen),1)
                    self.assertEqual(seen[0].get('tool_choice'),'auto')
                    self.assertFalse((base/ident/'requests'/rid/'input.json').exists())
        finally:
            server.shutdown();server.server_close()

    def test_request_failure_is_written_to_chat_with_script_location(self):
        from decision.chat_requests import execute_request,write
        from decision.conversations import get_session
        from decision.dataset_dialogue import fresh_session
        import uuid
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'conversations/chat_v2';rid=uuid.uuid4().hex
            with patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(base.parent)}):
                ident=fresh_session(root);folder=base/ident;path=folder/'requests'/rid
                write(path/'input.json',{'question':'执行','config':{'api_key':'secret-not-to-show'}})
                write(path/'request.json',{'id':rid,'state':'queued'})
                with patch('decision.chat_runtime.turn',side_effect=AttributeError("'list' object has no attribute 'get'")):
                    execute_request(root,base,ident,rid)
                messages=get_session(root,'chat_v2',ident)['messages']
            self.assertIn('SCRIPT_TYPE_ERROR',messages[-1]['content'])
            self.assertIn('chat_requests.py',messages[-1]['content'])
            self.assertNotIn('secret-not-to-show',messages[-1]['content'])
            self.assertEqual(json.loads((path/'request.json').read_text())['state'],'failed')
            self.assertFalse((path/'input.json').exists())

    def test_diagnostics_separates_historical_pid_from_current_liveness(self):
        from decision.request_diagnostics import collect
        import uuid
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'chat_v2';ident=uuid.uuid4().hex
            folder=root/'runs/test';folder.mkdir(parents=True)
            (folder/'ui_job.json').write_text(json.dumps({'stages':['01_genotype_qc'],'pid':131,'command':[]}))
            record=collect(root,{'_session_id':ident,'run':'test','submission_status':{'pid':131,'state':'submitted'}},base)
            self.assertEqual(record['historical_submission_record']['pid'],131)
            self.assertFalse(record['computation']['job']['active'])
            self.assertFalse(record['failures'])
            self.assertEqual(record['computation']['status'],'not_completed')

    def test_supplement_rejects_nested_lists_before_any_mutation(self):
        from decision.batch_supplements import supplement
        for args in ([[]], {'batch':'test','kind':'weather','weather':[[{'file':'F','site':'A','year':2024}]]}):
            with self.assertRaises(ValueError) as error:supplement(Path('/nonexistent'),{},Path('/nonexistent'),args)
            self.assertIn('参数',str(error.exception))

    def test_export_preserves_data_resources_and_restore_script(self):
        import zipfile
        exporter=module('export_migration')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'work';root.mkdir()
            (root/'.maizegs-workspace.json').write_text('{}')
            (root/'.env').write_text('GS_DEV_PORT=18507\n')
            for relative in ['source/run.py','dev-data/runs/old/selection.json','dev-home/knowledge/document.txt']:
                path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('content')
            (root/'source/resource').symlink_to('/opt/bundle/bge-m3')
            output=Path(tmp)/'migration.zip'
            def command(args,**kwargs):
                return json.dumps({'services':{'app':{'image':'test-image'}}}).encode() if 'config' in args else ''
            with patch.object(sys,'argv',['export','--root',str(root),'--output',str(output)]),patch.object(exporter.subprocess,'check_output',side_effect=command),contextlib.redirect_stdout(io.StringIO()):exporter.main()
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read('maizegs-migrated/dev-home/knowledge/document.txt'),b'content')
                self.assertEqual(archive.read('maizegs-migrated/source/resource'),b'/opt/bundle/bge-m3')
                self.assertIn('maizegs-migrated/restore_migration.py',archive.namelist())
                self.assertIn('maizegs-migrated/dev-data/runs/old/selection.json',archive.namelist())

    def test_install_and_rollback_restore_original_scripts(self):
        installer=module('install')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shutil.copytree(PACKAGE/'source',root/'source',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            (root/'.maizegs-workspace.json').write_text('{}')
            shutil.copy2(PACKAGE/'tests/fixtures/previous_compose.txt',root/'compose.yaml')
            allowed=json.loads((PACKAGE/'UPDATE_FILES.json').read_text())
            # Use a recorded, supported old file and remove one newly added helper.
            old=PACKAGE/'tests/fixtures/previous_chat_app.txt'
            self.assertIn(installer.digest(old),allowed['decision/chat_app.py'])
            shutil.copy2(old,root/'source/decision/chat_app.py')
            (root/'source/decision/code_manager.py').unlink()
            with patch.object(installer,'ensure_idle'),patch.object(installer.subprocess,'run'),contextlib.redirect_stdout(io.StringIO()):installer.install(root)
            self.assertEqual((root/'source/decision/chat_app.py').read_bytes(),(SOURCE/'decision/chat_app.py').read_bytes())
            self.assertTrue((root/'source/decision/code_manager.py').is_file())
            with patch.dict(sys.modules,{'install':installer}):
                rollback=module('rollback')
            with patch.object(rollback,'ensure_idle'),patch.object(rollback.subprocess,'run'),contextlib.redirect_stdout(io.StringIO()):rollback.rollback(root)
            self.assertEqual((root/'source/decision/chat_app.py').read_bytes(),old.read_bytes())
            self.assertFalse((root/'source/decision/code_manager.py').exists())

if __name__=='__main__':unittest.main()
