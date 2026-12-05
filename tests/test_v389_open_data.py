"""Integration tests for open data, independent truth, code inputs and permissions."""
import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from decision import data_assets, chat_runtime, chat_authorization
from decision.agent_tools import validate
from decision.agent_task import Task
from decision.agent_loop import run
from decision.action_permissions import decision
from decision.code_jobs import source
from decision.evaluation_script import evaluate
from test_v386_followup import tool


class OpenData(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.base=self.root/'conversations/chat_v2'
        self.sid='9'*32;self.state={'_session_id':self.sid,'files':{}}
    def file(self,name,contents):
        from decision.chat_files import store_upload
        stream=io.BytesIO(contents.encode() if isinstance(contents,str) else contents);stream.name=name
        return store_upload(stream,self.base,self.sid,self.state)
    def call(self,name,args):
        validate(name,args)
        return chat_runtime.execute(self.root,self.state,self.base,name,args,{},[])
    def test_arbitrary_binary_and_free_metadata_without_genotype_or_analysis(self):
        ident=self.file('rna-matrix.h5',b'\x89HDF\x00\x01test')
        args={'name':'转录组原始矩阵','file':ident,'role':'我的自定义多组学','usage':'store_only',
              'tags':['RNA-seq','暂不分析'],'metadata':{'测序平台':'平台A','自定义分组':{'A':[1,2]},'备注':True}}
        with patch('decision.workspace.submit_plan') as submit,patch('decision.code_jobs.submit') as code:
            result=self.call('attach_data',args)
        submit.assert_not_called();code.assert_not_called()
        row=result['data_asset'];self.assertEqual(row['metadata'],args['metadata'])
        self.assertIsNone(row['batch']);self.assertFalse(row['analysis_started'])
        self.assertEqual(data_assets.owned(self.state,self.base,row['data_id'])[1].read_bytes(),b'\x89HDF\x00\x01test')
    def test_unknown_supplement_kind_saves_and_does_not_require_science_schema(self):
        result=self.call('attach_data',{'name':'试验备注','role':'任何类型','metadata':{'设备':'无人机','日期':'2024-08-01'}})
        self.assertTrue(result['data_saved'])
        self.assertEqual(self.call('read_input',{'data_id':result['data_asset']['data_id']})['data_asset']['role'],'任何类型')
    def test_versions_idempotency_and_original_survive_new_binding(self):
        ident=self.file('phenotype.tsv','sample\t任意列\nA\t1\n')
        first=self.call('attach_data',{'name':'自定义数据','file':ident,'tags':['v1']})['data_asset']
        second=self.call('attach_data',{'name':'自定义数据','file':ident,'tags':['v2']})['data_asset']
        self.assertEqual(second['version'],2);self.assertEqual(second['parent_version'],first['data_id'])
        again=self.call('attach_data',{'name':'自定义数据','file':ident,'tags':['v2']})
        self.assertTrue(again['reused']);self.assertEqual(len(data_assets.catalog(self.state,self.base)['assets']),2)
        self.assertTrue((self.base/self.state['files'][ident]['relative']).is_file())
    def test_append_arbitrary_columns_into_new_view_and_chain(self):
        first=self.call('attach_data',{'name':'材料备注','file':self.file('a.tsv','sample\t备注\nA\t田间\nB\t温室\n')})['data_asset']
        incoming=self.file('b.csv','编号,自定义处理,代谢物\nB,低氮,5\nA,高氮,7\n')
        merged=self.call('merge_data',{'name':'合并结果','base_data_id':first['data_id'],'file':incoming,
                         'keys':{'sample':'编号'},'columns':['自定义处理','代谢物']})['data_asset']
        headers,records=data_assets.table(data_assets.owned(self.state,self.base,merged['data_id'])[1])
        self.assertEqual(records[0]['自定义处理'],'高氮');self.assertEqual(records[1]['代谢物'],'5')
        self.assertNotIn('代谢物',data_assets.table(data_assets.owned(self.state,self.base,first['data_id'])[1])[0])
        self.assertEqual(merged['usage'],'store_only')
    def test_duplicate_keys_unmatched_and_conflicts_do_not_publish_bad_view(self):
        base=self.call('attach_data',{'name':'基础','file':self.file('a.tsv','id\tvalue\nA\t1\n')})['data_asset']
        before=len(data_assets.catalog(self.state,self.base)['assets'])
        incoming=self.file('b.tsv','id\tvalue\nA\t2\n')
        args={'name':'合并','base_data_id':base['data_id'],'file':incoming,'keys':{'id':'id'},'columns':['value']}
        self.assertIn('needs_information',self.call('merge_data',args))
        args['file']=self.file('c.tsv','id\tvalue\nB\t3\n')
        self.assertIn('needs_information',self.call('merge_data',args))
        args['file']=self.file('d.tsv','id\tvalue\nA\t2\nA\t3\n')
        with self.assertRaisesRegex(ValueError,'重复'):
            self.call('merge_data',args)
        self.assertEqual(len(data_assets.catalog(self.state,self.base)['assets']),before)
    def test_evaluation_classification_survives_merge(self):
        row=self.call('attach_data',{'name':'真值','usage':'evaluation','file':self.file('a.tsv','id\ty\nA\t1\n')})['data_asset']
        new=self.call('merge_data',{'name':'真值附加说明','base_data_id':row['data_id'],'usage':'analysis_input',
             'file':self.file('b.tsv','id\t备注\nA\t备注\n'),'keys':{'id':'id'},'columns':['备注']})
        self.assertEqual(new['data_asset']['usage'],'evaluation')
    def test_other_sessions_and_tampered_files_are_rejected(self):
        row=self.call('attach_data',{'name':'数据','file':self.file('x.txt','one')})['data_asset']
        with self.assertRaisesRegex(ValueError,'不属于当前会话'):
            data_assets.owned({'_session_id':'8'*32},self.base,row['data_id'])
        path=data_assets.owned(self.state,self.base,row['data_id'])[1];path.write_text('changed')
        with self.assertRaisesRegex(ValueError,'校验'):
            source(self.root,self.state,self.base,{'source':'dataset','data_id':row['data_id']})
    def test_data_receipt_satisfies_data_task_with_multiple_expected_names(self):
        task=Task('保存两份数据，暂不分析',self.state,lambda:None)
        task.declare({'mode':'data','goal':'保存两份数据','steps':['保存A','保存B'],'contract':{'data_names':['A','B']}})
        for name in ['A','B']:
            args={'name':name,'metadata':{'任意':'标签'}}
            result=self.call('attach_data',args);task.observe('attach_data',result,args)
            self.assertEqual(task.satisfied(),name=='B')
        _,receipt=task.finish('两份已保存，尚未分析')
        self.assertEqual(receipt['result']['state'],'finished')
    def test_dataset_script_input_uses_verified_copy_after_original_removed(self):
        original=self.file('matrix.tsv','sample\tx\nA\t1\n')
        row=self.call('attach_data',{'name':'matrix','file':original})['data_asset']
        (self.base/self.state['files'][original]['relative']).unlink();self.state['files'].pop(original)
        path,metadata=source(self.root,self.state,self.base,{'source':'dataset','data_id':row['data_id']})
        self.assertTrue(path.is_file());self.assertEqual(metadata['usage'],'store_only')
    def test_routine_scope_is_used_for_current_action_and_bans_survive(self):
        chat_authorization.set_enabled(self.base,self.sid,True)
        self.assertEqual(decision(self.base,self.state,'请绑定数据并解释用途','attach_data',{'name':'RNA'},read_only=True)['decision'],'allow')
        self.assertEqual(decision(self.base,self.state,'只读核对，不要保存','attach_data',{'name':'RNA'},read_only=True)['decision'],'deny')
        self.assertFalse(chat_authorization.covers(self.base,self.state,'请执行脚本','run_code',{}))
        chat_authorization.set_scope(self.base,self.sid,'code',True)
        self.assertTrue(chat_authorization.covers(self.base,self.state,'请执行脚本','run_code',{}))
        self.assertFalse(chat_authorization.covers(self.base,self.state,'只给我脚本，不要执行代码','run_code',{}))
        self.assertFalse(chat_authorization.scopes(self.base,'8'*32)['code'])
    def test_same_hapmap_batch_accepts_truth_and_omics_without_new_registration(self):
        from test_v387_registration_auth import HapMapRegistration
        fixture=HapMapRegistration();fixture.setUp();self.addCleanup(fixture.doCleanups)
        training=fixture.execute('register',fixture.args)['registered']['batch']
        # Reuse the real train/prediction setup including low-density data.
        from test_v388_followup_uploads import PredictionFollowup
        pred=PredictionFollowup();pred.setUp();self.addCleanup(pred.doCleanups);pred.prepare_prediction()
        prediction=pred.execute('register',pred.args)['registered']['batch']
        before=(pred.root/'00_input/phenotype'/prediction/'phenotype_raw.tsv').read_bytes()
        ident=pred.add_file('truth','truth.tsv','offspring_id\tsite\tYD_6500\nP1\tAnY\t123\n')
        args={'batch':'test_2024_hmp','kind':'evaluation','name':'6500真实值','file':'truth','keys':['offspring_id','site']}
        result=chat_runtime.execute(pred.root,pred.state,pred.base,'supplement_batch',args,{},[])
        self.assertEqual(result['data_asset']['usage'],'evaluation')
        self.assertEqual(result['data_asset']['batch'],prediction)
        self.assertEqual((pred.root/'00_input/phenotype'/prediction/'phenotype_raw.tsv').read_bytes(),before)
        other=chat_runtime.execute(pred.root,pred.state,pred.base,'supplement_batch',
             {'batch':'test_2024_hmp','kind':'任意组学','file':'truth','metadata':{'仅记录':True}}, {},[])
        self.assertEqual(other['data_asset']['usage'],'store_only')
        from decision.dataset_manifest import rows
        self.assertEqual(len(rows(pred.root,pred.sid)),2)


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.inputs=self.root/'inputs';self.inputs.mkdir();self.out=self.root/'out'
        (self.inputs/'prediction.tsv').write_text('batch\tsite\toffspring_id\ttrait\tmodel\tprediction\n'+
            ''.join(f'P\tA\tS{i}\tYD_6500\tG\t{value}\n' for i,value in enumerate([6,7,8])))
        (self.inputs/'truth.tsv').write_text('site\toffspring_id\tYD_6500\nA\tS0\t1\nA\tS1\t2\nA\tS2\t3\n')
        self.config={'prediction_file':'prediction.tsv','truth_file':'truth.tsv','batch':'P','truth_columns':{'YD_6500':'YD_6500'},'sample_year':2024}
    def test_real_metrics_and_figures_without_training_r2_is_not_r_squared(self):
        result=evaluate(self.config,self.inputs,self.out)
        with (self.out/'evaluation_metrics.tsv').open() as stream:row=next(csv.DictReader(stream,delimiter='\t'))
        self.assertEqual(row['n'],'3');self.assertAlmostEqual(float(row['pearson_r']),1)
        self.assertAlmostEqual(float(row['rmse']),5);self.assertAlmostEqual(float(row['mae']),5)
        self.assertAlmostEqual(float(row['r2']),-36.5)
        self.assertFalse(result['training_performed']);self.assertTrue((self.out/'evaluation_scatter.png').is_file())
        self.assertTrue((self.out/'evaluation_scatter.pdf').is_file())
    def test_duplicates_wrong_year_and_zero_pairs_do_not_claim_success(self):
        original=(self.inputs/'truth.tsv').read_text()
        (self.inputs/'truth.tsv').write_text(original+'A\tS0\t5\n')
        with self.assertRaisesRegex(ValueError,'Duplicate truth'):
            evaluate(self.config,self.inputs,self.out)
        (self.inputs/'truth.tsv').write_text('site\toffspring_id\tyear\tYD_6500\nA\tS0\t2023\t1\n')
        with self.assertRaisesRegex(ValueError,'years differ'):
            evaluate(self.config,self.inputs,self.out)
        (self.inputs/'truth.tsv').write_text('site\toffspring_id\tYD_6500\nB\tS0\t1\n')
        with self.assertRaisesRegex(ValueError,'No finite matched'):
            evaluate(self.config,self.inputs,self.out)
    def test_missing_truth_uses_only_valid_pairs_and_reports_counts(self):
        (self.inputs/'truth.tsv').write_text('site\toffspring_id\tYD_6500\nA\tS0\t1\nA\tS1\tNA\n')
        result=evaluate(self.config,self.inputs,self.out)
        self.assertEqual(result['coverage'][0]['paired_finite_rows'],1)
        self.assertEqual(result['coverage'][0]['unmatched_prediction_keys'],1)


class OpenFormats(unittest.TestCase):
    setUp=OpenData.setUp
    file=OpenData.file
    call=OpenData.call
    def test_archive_import_keeps_arbitrary_files_without_executing(self):
        import zipfile
        from decision.archive_upload import expand_zip
        stream=io.BytesIO();stream.name='omics.zip'
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('omics/rna.h5',b'HDF bytes')
            archive.writestr('notes/run.py','raise RuntimeError("must not execute")')
        ids=expand_zip(stream,self.base,self.sid,self.state)
        self.assertEqual(len(ids),2)
        self.assertEqual({r['name'] for r in self.state['files'].values()},{'rna.h5','run.py'})
    def test_generic_artifact_formats_and_paths_are_verified(self):
        from decision.code_common import artifacts
        output=self.root/'output';output.mkdir();(output/'model.rds').write_bytes(b'binary model')
        (output/'matrix.h5').write_bytes(b'hdf5 matrix')
        self.assertEqual({r['path'] for r in artifacts(output)},{'model.rds','matrix.h5'})
        (output/'linked').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError,'链接'):
            artifacts(output)
    def test_confirmation_can_advance_unknown_data_with_no_execution_grant(self):
        from decision import chat_followup
        ident=self.file('omics.h5',b'HDF')
        question='这些数据能做什么？合适的话帮我继续。'
        task=Task(question,self.state,lambda:None,read_only=True)
        proposed={'name':'omics','file':ident,'usage':'store_only','role':'蛋白组'}
        answer,request=chat_followup.request(self.root,self.state,self.base,question,task,
             {'question':'是否保存并标注这份数据？','reason':'将建立独立数据版本，不启动分析。',
              'operation':'attach_data','arguments':proposed})
        ((answer,trace),effective)=chat_followup.handle(self.root,self.state,self.base,
            chat_followup.APPROVE+' '+request['followup_id'],lambda _:None,self.call,None)
        self.assertTrue(trace[0]['result']['data_saved'])
        self.assertEqual(len(data_assets.catalog(self.state,self.base)['assets']),1)
    def test_operation_gateway_does_not_remove_stop_and_resume_capabilities(self):
        for name in ('cancel_code','cancel_environment','resume_analysis','apply_dataset_manifest'):
            self.assertEqual(decision(self.base,self.state,'请继续执行这项操作',name,{},read_only=False)['decision'],'allow')
    def test_gateway_recovers_advisory_read_only_for_routine_data_request(self):
        chat_authorization.set_enabled(self.base,self.sid,True)
        question='请保存这些自定义标签，并解释字段含义'
        args={'name':'标签','metadata':{'任意':[1,2,3]}}
        task=Task(question,self.state,lambda:None,read_only=True)
        replies=iter([{'tool_calls':[tool('attach_data',args,'save')]},{'content':'标签已保存，没有启动分析。'}])
        _,trace=run([],lambda *_:next(replies),self.call,lambda:None,read_only=True,task=task,
                    authorize=lambda name,args:decision(self.base,self.state,question,name,args,read_only=True))
        self.assertTrue(trace[0]['result']['data_saved'])
        self.assertEqual(task.mode,'data')

    def test_actual_evaluation_job_end_to_end_preserves_scientific_inputs(self):
        import os,time,uuid
        from test_v388_followup_uploads import PredictionFollowup
        from test_v37 import LocalDockerFixture
        from decision.code_common import write
        from decision.code_jobs import status
        from decision.code_manager import perform
        fixture=PredictionFollowup();fixture.setUp();self.addCleanup(fixture.doCleanups);fixture.prepare_prediction()
        batch=fixture.execute('register',fixture.args)['registered']['batch']
        original=fixture.root/'00_input/phenotype'/batch/'phenotype_raw.tsv'
        before=original.read_bytes()
        fixture.add_file('truth','truth.tsv','offspring_id\tsite\tYD_6500\nP1\tAnY\t1\nP2\tAnY\t2\n')
        data=data_assets.save(fixture.root,fixture.state,fixture.base,{'batch':'test_2024_hmp','name':'6500 truth','file':'truth','usage':'evaluation'})['data_asset']
        runfolder=fixture.root/'runs/prediction-run';runfolder.mkdir(parents=True)
        (runfolder/'selection.json').write_text('{}')
        predfile=runfolder/'results/08_prediction/prediction.tsv';predfile.parent.mkdir(parents=True)
        predfile.write_text('batch\tsite\toffspring_id\ttrait\tmodel\tprediction\n'+
                          f'{batch}\tAnY\tP1\tYD_6500\tG\t2\n{batch}\tAnY\tP2\tYD_6500\tG\t3\n')
        fixture.state['run']='prediction-run';fixture.state['runs']=['prediction-run']
        queue=fixture.root/'queue'
        with patch.dict(os.environ,{'GS_CODE_QUEUE':str(queue)}):
            write(queue/'health.json',{'state':'ready','heartbeat':time.time()})
            result=chat_runtime.execute(fixture.root,fixture.state,fixture.base,'evaluate_predictions',
                {'data_id':data['data_id'],'run':'prediction-run','path':'results/08_prediction/prediction.tsv',
                 'truth_columns':{'YD_6500':'YD_6500'}}, {},[])
            enginefolder=fixture.root/('engine-'+uuid.uuid4().hex);enginefolder.mkdir()
            engine=LocalDockerFixture(enginefolder)
            perform(engine,queue,queue,'fixture',result['job_id'],os.getuid(),os.getgid(),lambda:None)
            done=status(fixture.root,fixture.state,fixture.base,{'job_id':result['job_id']})
        self.assertEqual(done['state'],'completed',done)
        self.assertEqual(done['exit_code'],0)
        output=queue/result['job_id']/'output'
        with (output/'evaluation_metrics.tsv').open() as stream:metric=next(csv.DictReader(stream,delimiter='\t'))
        self.assertEqual(metric['n'],'2');self.assertEqual(float(metric['rmse']),1)
        self.assertEqual(original.read_bytes(),before)
        self.assertEqual(len(done['artifacts']),5)
        audit=json.loads((output/'evaluation_audit.json').read_text())
        self.assertTrue(audit['evaluation_only']);self.assertFalse(audit['training_performed'])
        self.assertEqual(audit['provenance']['truth_sha256'],data['sha256'])

    def test_processed_data_can_be_bound_without_uploading_it_again(self):
        original=self.call('attach_data',{'name':'原始矩阵','file':self.file('x.h5',b'binary matrix')})['data_asset']
        result=self.call('attach_data',{'name':'派生矩阵','source':{'name':'input.h5','source':'dataset','data_id':original['data_id']},
                        'role':'任意派生数据','tags':['已处理']})
        row=result['data_asset']
        self.assertEqual(row['sha256'],original['sha256'])
        self.assertEqual(row['provenance']['source']['data_id'],original['data_id'])
        self.assertNotEqual(row['relative'],original['relative'])
    def test_store_only_does_not_authorize_analysis_or_evaluation(self):
        for name in ('analyze','resume_analysis','evaluate_predictions'):
            self.assertEqual(decision(self.base,self.state,'请只保存这些数据，暂不分析',name,{})['decision'],'deny')
        self.assertEqual(decision(self.base,self.state,'请只保存这些数据，暂不分析','attach_data',{'name':'data'})['decision'],'allow')

if __name__=='__main__':unittest.main()
