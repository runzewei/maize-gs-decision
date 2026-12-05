import contextlib
import copy
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))

def write_table(path,rows,columns=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns or list(rows[0]),delimiter='\t');writer.writeheader();writer.writerows(rows)

class Workspace(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.base=self.root/'conversations/chat_v2'
        self.env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.base.parent)});self.env.start()
        from decision.dataset_dialogue import fresh_session
        self.ident=fresh_session(self.root)
        self.state={'files':{},'_session_id':self.ident,'run':'complete-run'}
        for name,n,role in [('T',4,'train'),('P',320,'predict')]:
            geno=self.root/f'00_input/genotype/offspring_common/{name}/genotype.vcf.gz';geno.parent.mkdir(parents=True)
            with gzip.open(geno,'wt') as stream:stream.write('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t'+'\t'.join(name+str(i) for i in range(n))+'\n')
            raw=[dict(year='2024',batch=name,site='YaL',offspring_id=name+str(i),female_id='UNRECORDED',male_id='UNRECORDED',YD_6500='NA') for i in range(n)]
            folder=self.root/'00_input/phenotype'/name;write_table(folder/'phenotype_raw.tsv',raw)
            (folder/'upload_audit.json').write_text(json.dumps(dict(role=role,train_batch='T' if name=='P' else None,weather_mode='genotype_only',reference_version='unverified',analysis_mode='chip',genotype_origin='measured',pedigree_known=False)))
        from decision.dataset_manifest import session_registry
        with session_registry(self.root,self.ident) as path:path.write_text(json.dumps([{'batch':'T','dataset_role':'train'},{'batch':'P','dataset_role':'test','train_batches':['T']}]))
        self.target=self.root/'runs/complete-run';self.target.mkdir(parents=True)
        shutil.copytree(self.root/'00_input',self.target/'00_input')
        settings=dict(train_batch='T',prediction_batches=['P'],batches=['T','P'],traits=['YD_6500'],selection_trait='YD_6500',weather_mode='genotype_only')
        (self.target/'selection.json').write_text(json.dumps(settings));(self.target/'config.json').write_text('{}')
        self.predictions=[dict(batch='P',site=site,trait='YD_6500',density=6500,offspring_id='P'+str(i),female_id='UNRECORDED',male_id='UNRECORDED',model='G',backend='kernel_ridge',prediction=700+i,observed='NA',rank=320-i,cv_score=.3) for site in ['YaL','AnY'] for i in range(320)]
        write_table(self.target/'results/08_prediction/predictions/predictions_all.tsv',self.predictions)
        write_table(self.target/'results/08_prediction/selection/best_crosses.tsv',self.predictions[-20:])
        write_table(self.target/'results/08_prediction/selection/cv_selected_strategy.tsv',[dict(batch='P',site=site,trait='YD_6500',model='G',backend='kernel_ridge',cv_score=.3) for site in ['YaL','AnY']])
        write_table(self.target/'results/08_prediction/evaluation/metrics.tsv',[dict(batch='T',evaluation_set='common',site='pooled',trait='YD_6500',density=6500,model='G',backend='kernel_ridge',n=4,pearson=.3,rmse=1,mae=1)])
        old=self.target/'results/09_decision_report/decision_report.md';old.parent.mkdir(parents=True);old.write_text('original report')
        self.parents=[dict(offspring_id='P'+str(i),female_id='F'+str(i%16),male_id='M'+str(i%23)) for i in reversed(range(320))]
        self.file=self.upload(self.parents)
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def upload(self,rows):
        path=self.base/self.ident/'files/match.tsv';write_table(path,rows)
        key=hashlib.sha256(path.read_bytes()).hexdigest()
        self.state['files']={key:{'name':'match.tsv','relative':str(path.relative_to(self.base)),'sha256':key}}
        return key
    def audit(self):
        from decision.pedigree_review import audit
        return audit(self.root,self.state,self.base,{'file':self.file,'batch':'P'})
    def test_full320_audit_is_exact_and_order_independent(self):
        result=self.audit()
        self.assertTrue(result['audit_passed']);self.assertEqual(result['matched'],320)
        self.assertEqual(result['genotype_samples'],320);self.assertEqual(result['pedigree_samples'],320)
    def test_one_duplicate_pair_is_not_a_conflicting_parent_assignment(self):
        self.file=self.upload(self.parents+[self.parents[0]])
        self.assertTrue(self.audit()['audit_passed'])
    def test_conflicting_parent_assignment_blocks_generation(self):
        self.file=self.upload(self.parents+[{**self.parents[0],'female_id':'WRONG'}])
        result=self.audit();self.assertFalse(result['audit_passed']);self.assertEqual(result['conflicting_offspring_count'],1)
    def test_same_count_with_different_id_is_rejected(self):
        self.file=self.upload([{**r,'offspring_id':'WRONG'} if n==0 else r for n,r in enumerate(self.parents)])
        result=self.audit();self.assertFalse(result['audit_passed']);self.assertEqual(result['missing_from_pedigree_count'],1);self.assertEqual(result['extra_in_pedigree_count'],1)
    def test_missing_parent_blocks(self):
        self.file=self.upload([{**r,'female_id':'NA'} if n==0 else r for n,r in enumerate(self.parents)])
        self.assertFalse(self.audit()['audit_passed'])
    def test_report_revision_uses_all_candidates_and_preserves_originals(self):
        from decision.pedigree_review import revise,digest
        from decision.parent_evidence import read
        result=self.audit()
        original=self.target/'results/09_decision_report/decision_report.md'
        predictions=self.target/'results/08_prediction/predictions/predictions_all.tsv';before=digest(predictions)
        with patch('subprocess.Popen',side_effect=AssertionError('must not train')):
            revision=revise(self.root,self.state,self.base,{'audit_id':result['audit_id']})
        self.assertEqual(original.read_text(),'original report');self.assertEqual(digest(predictions),before)
        self.assertTrue((self.target/revision['report']).is_file())
        parents=read((self.target/revision['report']).parent/'parent_combinations.tsv')
        self.assertEqual(parents.offspring_id.nunique(),320)
        self.assertNotIn('UNRECORDED',set(parents.female_id))
        self.assertIn('未重新训练模型',revision['message'])
        again=revise(self.root,self.state,self.base,{'audit_id':result['audit_id']})
        self.assertTrue(again['reused']);self.assertEqual(again['revision_id'],revision['revision_id'])
    def test_changes_after_audit_require_recheck(self):
        from decision.pedigree_review import revise
        result=self.audit()
        path=self.base/self.state['files'][self.file]['relative'];path.write_text(path.read_text()+'P999\tF\tM\n')
        with self.assertRaisesRegex(ValueError,'内容|变化'):revise(self.root,self.state,self.base,{'audit_id':result['audit_id']})
    def test_existing_known_parent_conflict_is_not_overwritten(self):
        from decision.pedigree_review import revise
        result=self.audit()
        path=self.target/'results/08_prediction/predictions/predictions_all.tsv'
        path.write_text(path.read_text().replace('UNRECORDED','FOTHER',1))
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'冲突'):revise(self.root,self.state,self.base,{'audit_id':result['audit_id']})
        self.assertEqual(path.read_bytes(),before)
    def test_cross_session_audit_receipt_cannot_be_used(self):
        from decision.pedigree_review import revise
        result=self.audit();other={**self.state,'pedigree_audits':{}}
        with self.assertRaisesRegex(ValueError,'本会话'):revise(self.root,other,self.base,{'audit_id':result['audit_id']})

    def test_audit_replay_recovers_receipt_metadata_after_worker_failure(self):
        from decision.chat_activity import Activity
        from decision import request_events as e
        from decision.chat_runtime import execute
        import decision.pedigree_review as review
        activity=Activity(self.base,self.ident)
        try:
            e.initialize(self.root,self.state,self.base)
            with patch.object(review,'audit',wraps=review.audit) as audit:
                first=execute(self.root,self.state,self.base,'audit_pedigree',{'file':self.file,'batch':'P'},{},[])
                self.state['pedigree_audits']={}
                second=execute(self.root,self.state,self.base,'audit_pedigree',{'file':self.file,'batch':'P'},{},[])
                self.assertEqual(audit.call_count,1)
                self.assertTrue(second['checkpoint_reused'])
                self.assertIn(first['audit_id'],self.state['pedigree_audits'])
        finally:activity.finish()

class ProgressTests(unittest.TestCase):
    def test_journal_contains_tool_scripts_and_sanitizes_sensitive_fields(self):
        from decision.chat_activity import Activity
        from decision import request_events as e
        from decision.request_monitor import collapsed
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);ident='a'*32;activity=Activity(base,ident)
            try:
                token=e.begin_tool('read_input',{'file':'F','api_key':'secret','reasoning_content':'private reasoning'})
                e.emit('model','模型返回',state='finished',reasoning_content='private reasoning')
                e.finish_tool(base,{'files':{}},base,'read_input',{'file':'F'},token,result={'message':'读取完成'})
                rows=collapsed(e.history(e.location()))
                tool=next(r for r in rows if r.get('tool')=='read_input' and r.get('kind')=='tool')
                self.assertEqual(tool['state'],'finished');self.assertIn('decision/agent_data.py:read_input',tool['entrypoints'])
                raw=json.dumps(rows);self.assertNotIn('private reasoning',raw);self.assertNotIn('secret',raw)
            finally:activity.finish()
    def test_pause_message_has_done_steps_and_resume_instruction(self):
        from decision.chat_activity import Activity
        from decision import request_events as e
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);activity=Activity(base,'a'*32)
            try:
                e.update_checkpoint(goal='核对亲本并写报告',observations=[{'tool':'audit_pedigree','state':'finished','result':{'matched':320,'message':'320个子代已匹配'}}])
                text=e.pause_summary('时间预算耗尽')
                self.assertIn('320个子代已匹配',text);self.assertIn('继续',text);self.assertIn('核对亲本并写报告',text)
            finally:activity.finish()
    def test_timeout_is_not_classified_as_success(self):
        from decision.chat_requests import outcome_for
        self.assertEqual(outcome_for([{'tool':'request_limit','result':{}}])[0],'paused')
        self.assertEqual(outcome_for([{'tool':'task_result','result':{'state':'waiting_information'}}])[0],'waiting_information')
    def test_all_tools_have_public_entrypoints(self):
        from decision.agent_tools import TOOLS
        from decision.request_events import ENTRYPOINTS
        names={r['function']['name'] for r in TOOLS}-{'plan_task'}
        self.assertTrue(names<=set(ENTRYPOINTS),names-set(ENTRYPOINTS))
    def test_report_requires_actual_file_receipt_and_readonly_cannot_declare_writes(self):
        from decision.agent_task import Task
        task=Task('修订报告',{},lambda:None)
        task.declare({'mode':'report','goal':'修订报告','steps':['核对','保存报告']})
        answer,receipt=task.finish('已经完成')
        self.assertEqual(receipt['result']['state'],'not_submitted');self.assertNotEqual(answer,'已经完成')
        query=Task('如何修订报告',{},lambda:None,read_only=True)
        with self.assertRaises(ValueError):query.declare({'mode':'report','goal':'修订','steps':[]})
    def test_transport_uses_remaining_budget(self):
        from decision.request_budget import install,reset,timeout,BudgetExhausted
        token=install(10,lambda:9.5)
        try:self.assertEqual(timeout(60),.5)
        finally:reset(token)
        token=install(10,lambda:11)
        try:
            with self.assertRaises(BudgetExhausted):timeout(60)
        finally:reset(token)

    def test_deadline_after_model_return_does_not_start_planned_operation(self):
        from decision.agent_loop import run
        now=[0];calls=[];executed=[]
        def model(*args):
            calls.append(1);now[0]=601
            return {'tool_calls':[{'function':{'name':'analyze','arguments':'{"request":"提交"}'}}]}
        answer,_=run([{'role':'user','content':'提交'}],model,lambda *args:executed.append(args),lambda:None,clock=lambda:now[0],max_seconds=600)
        self.assertEqual(len(calls),1);self.assertFalse(executed);self.assertIn('时间预算',answer)

    def test_actual_readonly_script_is_recorded_in_execution_timeline(self):
        from decision.chat_activity import Activity
        from decision import request_events as e
        from decision.request_monitor import collapsed
        from decision.script_audit import investigate
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);path=base/'test.tsv';path.write_text('offspring_id\tfemale_id\tmale_id\nP1\tF1\tM1\n')
            activity=Activity(base,'a'*32)
            try:
                investigate('查看表头',{'F':{'relative':'test.tsv','name':'test.tsv'}},lambda relative:base/relative,{},lambda *a,**k:'表头 = columns("F")')
                scripts=[r for r in collapsed(e.history(e.location())) if r['kind']=='script']
                self.assertEqual(len(scripts),1);self.assertEqual(scripts[0]['state'],'finished')
                self.assertIn('offspring_id',scripts[0]['observation']['表头']);self.assertIn('columns',scripts[0]['script'])
            finally:activity.finish()

    def test_completed_report_receipt_survives_replay_before_task_observe(self):
        from decision.agent_task import Task
        state={'_resume_task':{'id':'old','request':'修订报告','mode':'report','state':'paused',
               'goal':'修订报告','steps':[],'contract':{},'receipts':[]}}
        task=Task('修订报告',state,lambda:None)
        task.observe('revise_decision_report',{'report':'results/followup/reports/新版/decision_report.md',
                     'run':'R','revision_id':'version','cached':True,'checkpoint_reused':True})
        _,result=task.finish('已生成')
        self.assertEqual(result['result']['state'],'generated')
        self.assertEqual(result['result']['receipt']['run'],'R')

    def test_changed_input_invalidates_previous_observations_and_cache(self):
        from decision.chat_activity import Activity
        from decision import request_events as e
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'chat_v2';ident='a'*32
            uploaded=base/ident/'files/data.tsv';uploaded.parent.mkdir(parents=True);uploaded.write_text('before')
            state={'files':{'F':{'relative':str(uploaded.relative_to(base))}}}
            first=Activity(base,ident)
            try:
                e.initialize(root,state,base)
                e.update_checkpoint(observations=[{'tool':'inspect_data','state':'finished'}],cache={'old':{}})
                previous=e.location()
            finally:first.finish('paused')
            uploaded.write_text('after, with a different size')
            second=Activity(base,ident)
            try:
                checkpoint=e.initialize(root,state,base,previous)
                self.assertTrue(checkpoint['inputs_changed'])
                self.assertEqual(checkpoint['observations'],[])
                self.assertEqual(checkpoint['cache'],{})
            finally:second.finish()

    def test_api_timeout_returns_saved_progress_to_chat(self):
        from decision.chat_requests import write,read,execute_request
        from decision.dataset_dialogue import fresh_session
        from decision.conversations import get_session
        from decision import request_events as e
        def timeout(*args,**kwargs):
            e.update_checkpoint(observations=[{'tool':'audit_pedigree','state':'finished',
                                'result':{'matched':320,'audit_passed':True}}])
            raise TimeoutError('provider timed out')
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'GS_CONVERSATION_DIR':tmp+'/conversations'}):
            root=Path(tmp);base=root/'conversations/chat_v2';ident=fresh_session(root);rid=uuid.uuid4().hex
            path=base/ident/'requests'/rid
            write(path/'input.json',{'question':'核对后修订报告','config':{}})
            write(path/'request.json',{'id':rid,'question':'核对后修订报告','state':'queued'})
            with patch('decision.chat_runtime.turn',side_effect=timeout):execute_request(root,base,ident,rid)
            self.assertEqual(read(path/'request.json')['state'],'paused')
            answer=get_session(root,'chat_v2',ident)['messages'][-1]['content']
            self.assertIn('320',answer);self.assertIn('已完成',answer);self.assertIn('超时',answer)

class ContinuationTests(unittest.TestCase):
    def test_pause_intervening_question_and_resume_reuse_actual_completed_tool(self):
        from decision.dataset_dialogue import fresh_session
        from decision.chat_requests import write,execute_request,enqueue,read
        from decision.conversations import save_session,get_session
        from decision.agent_loop import run
        import decision.chat_runtime as runtime
        import decision.data_preflight as preflight
        class Process:
            pid=os.getpid()
            def wait(self):return 0
        def call(name,args):return {'role':'assistant','content':None,'tool_calls':[{'id':uuid.uuid4().hex,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'GS_CONVERSATION_DIR':tmp+'/conversations'}):
            root=Path(tmp);base=root/'conversations/chat_v2';ident=fresh_session(root)
            shutil.copytree(SOURCE/'pipeline',root/'pipeline',ignore=shutil.ignore_patterns('__pycache__'))
            first=uuid.uuid4().hex;folder=base/ident;path=folder/'requests'/first
            write(path/'input.json',{'question':'核对附件并解释结果','history':[],'config':{'model':'fake'}})
            write(path/'request.json',{'id':first,'question':'核对附件并解释结果','effective_question':'核对附件并解释结果','state':'queued'})
            save_session(root,'chat_v2',ident,[{'role':'user','content':'核对附件并解释结果'}])
            responses=[call('plan_task',{'mode':'inspect','goal':'核对附件并解释结果','steps':['核对附件','解释结果']}),call('inspect_data',{})]
            def first_model(*args,**kwargs):
                if responses:return responses.pop(0)
                time.sleep(.08);return {'role':'assistant','content':'解释'}
            def short_run(*args,**kwargs):kwargs['max_seconds']=.04;return run(*args,**kwargs)
            with patch.object(preflight,'audit_entries',wraps=preflight.audit_entries) as audit,patch.object(runtime,'_chat_request',side_effect=first_model),patch('decision.agent_loop.run',side_effect=short_run):
                execute_request(root,base,ident,first)
                self.assertEqual(audit.call_count,1)
                self.assertEqual(read(path/'request.json')['state'],'paused')
                text=get_session(root,'chat_v2',ident)['messages'][-1]['content']
                self.assertIn('已完成',text)
                # Asking something else does not implicitly resume the old goal.
                with patch('subprocess.Popen',return_value=Process()):other=enqueue(root,base,ident,'解释遗传力',{'model':'fake'})
                self.assertIsNone(read(folder/'requests'/other/'request.json')['resume_of'])
                with patch.object(runtime,'_chat_request',return_value={'role':'assistant','content':'这是一个新的普通问题。'}):execute_request(root,base,ident,other)
                with patch('subprocess.Popen',return_value=Process()):second=enqueue(root,base,ident,'继续',{'model':'fake'})
                self.assertEqual(read(folder/'requests'/second/'input.json')['question'],'核对附件并解释结果')
                replies=iter([call('inspect_data',{}),{'role':'assistant','content':'核对已复用，结果解释完成。'}])
                with patch.object(runtime,'_chat_request',side_effect=lambda *a,**k:next(replies)):execute_request(root,base,ident,second)
                self.assertEqual(audit.call_count,1)
                self.assertEqual(read(folder/'requests'/second/'request.json')['state'],'finished')
                checkpoint=read(folder/'requests'/second/'checkpoint.json')
                self.assertEqual(checkpoint['resumed_from'],first)
                self.assertTrue(any(r['state']=='reused' for r in checkpoint['observations']))

if __name__=='__main__':unittest.main()
