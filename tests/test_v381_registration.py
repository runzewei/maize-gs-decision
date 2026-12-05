import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from decision.agent_task import Task


class ReceiptTests(unittest.TestCase):
    def task(self,state=None):
        t=Task('登记 train_350 和 pred_150',state if state is not None else {},lambda:None)
        t.declare({'mode':'register','goal':'登记两批','steps':['登记两批'],
                   'contract':{'batches':['train_350','pred_150']}})
        return t

    def test_labels_added_after_task_start_resolve_to_actual_receipts(self):
        state={};t=self.task(state)
        state['dataset_plan']={'datasets':[{'batch':'s123_'+n,'display_batch':n} for n in ('train_350','pred_150')]}
        for name in ('train_350','pred_150'):
            t.observe('register',{'registered':{'batch':'s123_'+name,'samples':350 if name=='train_350' else 150}}, {'batch':name})
        self.assertTrue(t.satisfied(),t.missing())
        answer,record=t.finish('登记完成')
        self.assertEqual(record['result']['state'],'registered')
        self.assertEqual(len(record['result']['receipt']['registrations']),2)
        self.assertIn('350个样本',answer)
        self.assertNotIn('尚未取得',answer)

    def test_unknown_name_same_sample_count_is_not_a_receipt(self):
        t=self.task()
        t.observe('register',{'registered':{'batch':'unrelated','samples':350}},{'batch':'other'})
        self.assertFalse(t.satisfied())

    def test_partial_success_is_not_full_completion(self):
        t=self.task();t.observe('register',{'registered':'train_350'},{'batch':'train_350'})
        self.assertIn('pred_150',str(t.missing()))
        self.assertNotIn('train_350',str(t.missing()))

    def test_needs_information_is_not_a_success_receipt(self):
        t=self.task()
        t.observe('register',{'registered':'train_350','needs_information':['天气尚未核实']},{'batch':'train_350'})
        self.assertFalse(t.satisfied());self.assertEqual(t.receipts,[])

    def test_success_clears_only_same_batch_label_failure(self):
        t=self.task()
        t.observe('label_dataset',{'error':'missing target'},{'batch':'pred_150'})
        t.observe('label_dataset',{'error':'another batch error'},{'batch':'other'})
        t.observe('register',{'registered':'pred_150'},{'batch':'pred_150'})
        self.assertNotIn('label_dataset:pred_150',t.failures)
        self.assertIn('label_dataset:other',t.failures)
        self.assertTrue(t.row['steps'][0]['recovered'])

    def test_legacy_success_steps_recover_only_with_current_inventory(self):
        original=self.task()
        original.observe('register',{'registered':'train_350'},{'batch':'train_350'})
        old=copy.deepcopy(original.row);old.pop('receipts',None)
        for registered,expected in [(('train_350',),True),((),False)]:
            t=Task('继续',{'_resume_task':old},lambda:None,registered_batches=registered)
            self.assertEqual(any(r['batch']=='train_350' for r in t.receipts),expected)

    def test_changed_inputs_do_not_restore_old_receipts(self):
        original=self.task();original.observe('register',{'registered':'train_350'},{'batch':'train_350'})
        t=Task('继续',{'_resume_task':original.row,'_resume_inputs_changed':True},lambda:None,registered_batches=['train_350'])
        self.assertFalse(t.receipts)

    def test_registration_ui_outcome_is_success_without_analysis(self):
        from decision.chat_requests import outcome_for
        self.assertEqual(outcome_for([{'tool':'task_result','result':{'mode':'register','state':'registered'}}]),
                         ('finished','批次登记已核实完成，尚未提交科学计算'))

    def test_excluded_kwe_and_prediction_alias(self):
        from decision.agent_contract import infer
        scope=infer('登记 train_350 和 pred_150。KWE_5000不用做预测，是独立性状。YD_6500、PH_6500、EH_6500为目标')
        self.assertNotIn('KWE_5000',scope['traits'])
        self.assertEqual(scope['batches'],['train_350','pred_150'])

    def test_error_has_real_exception_and_script_location(self):
        t=self.task()
        result={'error':'当前步骤未完成','diagnostic':{'technical':'ValueError: 目标性状缺少 YD_6500',
                   'frames':[{'file':'dataset_manifest.py','line':41,'function':'compile_manifest'}],
                   'next_step':'核对目标与观测用途'}}
        t.observe('label_dataset',result,{'batch':'pred_150'})
        text,record=t.finish('')
        self.assertIn('ValueError: 目标性状缺少 YD_6500',text)
        self.assertIn('dataset_manifest.py:41',text)
        self.assertIn('diagnostic',record['result']['steps'][-1]['result'])

    def test_direct_query_does_not_call_model_or_register(self):
        from decision.chat_runtime import turn
        evidence={'batches':[{'batch':'T','name':'训练集','role':'train','samples':2,'sites':['X'],
                             'registered':True,'registration_state':'已核实登记完成'}],
                  'registration_evidence':[{'batch':'T','verified_from_disk':True,'audit_sha256':'abc','kind':'registration','state':'registered'}]}
        with tempfile.TemporaryDirectory() as tmp,patch('decision.dataset_identity.reconcile',return_value=[]),patch('decision.batch_inputs.command',return_value=None),patch('decision.registration_review.snapshot',return_value=evidence),patch('decision.dataset_manifest.rows',return_value=[]),patch('decision.chat_runtime._chat_request') as llm,patch('decision.uploads.register_cohort') as reg:
            answer,trace=turn(Path(tmp),{},Path(tmp),'查看登记状态',{},[],lambda state:None)
        llm.assert_not_called();reg.assert_not_called()
        self.assertIn('已核实登记完成',answer)
        self.assertEqual(trace[-1]['result']['state'],'registered')

    def test_provider_tool_failure_preserves_actual_diagnostic(self):
        from decision.agent_loop import run
        t=self.task()
        replies=iter([{'tool_calls':[{'id':'bad','function':{'name':'register','arguments':json.dumps({'batch':'pred_150','role':'predict','genotype':'g','weather_mode':'genotype_only'})}}]},
                      {'content':'无法完成'},{'content':'无法完成'},{'content':'无法完成'}])
        def execute(name,args):raise ValueError('表型缺少 YD_6500 列，请选择已观测低密度列')
        answer,trace=run([],lambda *a:next(replies),execute,lambda:None,task=t)
        self.assertIn('ValueError: 表型缺少 YD_6500',answer)
        self.assertIn('diagnostic',next(r for r in trace if r['tool']=='register')['result'])


class DiskReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        from decision.uploads import register_cohort
        vcf=self.root/'input.vcf'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2\n1\t10\trs1\tA\tC\t.\tPASS\t.\tGT\t0/0\t0/1\n')
        phenotype=self.root/'phenotype.tsv'
        phenotype.write_text('batch\tsite\toffspring_id\tfemale_id\tmale_id\tYD_6500\nT\tX\tS1\tF\tM\t10\nT\tX\tS2\tF\tM\t11\n')
        register_cohort(self.root,'T','train',vcf,phenotype,[],['YD_6500'],analysis_mode='chip',marker_namespace='demo',reference_version='unverified',weather_mode='genotype_only')
        self.tags=[{'batch':'T','display_batch':'训练集','dataset_role':'train','sample_count':2,'train_batches':[]}]
    def tearDown(self):self.tmp.cleanup()
    def review(self,batches=None):
        from decision.registration_review import snapshot
        with patch('decision.dataset_manifest.rows',return_value=self.tags):return snapshot(self.root,{},batches)
    def test_actual_registered_files_create_verified_receipt(self):
        before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result=self.review()
        self.assertTrue(result['batches'][0]['registered'])
        self.assertTrue(result['registration_evidence'][0]['verified_from_disk'])
        self.assertEqual(len(result['registration_evidence'][0]['audit_sha256']),64)
        self.assertNotIn('needs_information',result)
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.assertIn('独立 match.tsv 未导入',result['batches'][0]['pedigree_note'])
    def test_corrupt_or_missing_audit_cannot_report_success(self):
        audit=self.root/'00_input/phenotype/T/upload_audit.json';audit.write_text('[]')
        result=self.review()
        self.assertFalse(result['registration_evidence'])
        self.assertIn('应为对象',str(result['needs_information']))
    def test_scope_cannot_read_another_session_batch(self):
        with self.assertRaisesRegex(ValueError,'当前会话'):self.review(['another'])


if __name__=='__main__':unittest.main()
