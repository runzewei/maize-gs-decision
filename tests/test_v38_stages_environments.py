import ast,contextlib,hashlib,io,json,os,sys,tarfile,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from decision.code_common import read,write
from decision import environment_jobs as env
from decision import environment_builder as builder
from decision.execution_intent import policy
from decision.task_scope import infer,resolve,input_requirements
from decision.agent_tools import validate

IMAGE='sha256:'+'1'*64;CHILD='sha256:'+'2'*64

class StageTests(unittest.TestCase):
    def test_complete_analysis_has_no_duplicate_stage_after_skill_expansion(self):
        from pipeline.workflow import ANALYSES,resolve_analyses,STAGE_ORDER
        self.assertEqual(resolve_analyses(list(ANALYSES)),list(STAGE_ORDER))
    def test_execution_questions_and_stage_scopes(self):
        for q,stage in [('请只运行基因型质控。','01_genotype_qc'),('请只运行GWAS分析。','07_gwas'),('请仅运行表型质控。','04_phenotype_qc'),('请单独运行环境质控。','05_environment_qc')]:
            self.assertTrue(policy(q)['analysis_requested'],q);self.assertEqual(infer(q)['requested_stages'],[stage])
        self.assertEqual(resolve(['07_gwas']),['01_genotype_qc','04_phenotype_qc','07_gwas'])
        with self.assertRaisesRegex(ValueError,'排除'):resolve(['07_gwas'],['01_genotype_qc'])
    def test_scope_is_shared_with_schema_and_receipts(self):
        from decision.agent_contract import missing
        args={'request':'请仅运行GWAS','requested_stages':['07_gwas'],'excluded_stages':['08_prediction']}
        validate('analyze',args)
        self.assertFalse(missing(args,args))
        actual={**args,'resolved_stages':resolve(['07_gwas'])}
        self.assertFalse(missing(args,actual,execution=True))
        actual['resolved_stages'].append('08_prediction')
        self.assertTrue(missing(args,actual,execution=True))
    def test_method_existing_results_and_source_do_not_train(self):
        self.assertTrue(policy('如何做GWAS分析？')['read_only'])
        p=policy('请使用已有预测结果绘图')
        self.assertTrue(p['code_requested']);self.assertFalse(p['analysis_requested']);self.assertIn('analyze',p['denied_tools'])
        self.assertTrue(policy('可以提供你刚才实际运行的脚本文件吗？')['source_requested'])
    def test_only_qc_plan_no_traits_no_prediction_no_second_llm_call(self):
        from decision.workspace import create_plan
        cohort={'T':{'traits':[],'sites':['X'],'weather_pattern':None,'weather_mode':'genotype_only','role':'train',
                      'reference_version':'unverified','analysis_mode':'chip','marker_namespace':'test'}}
        selected={'train':'T','traits':[],'predictions':[],'requested_stages':['01_genotype_qc']}
        with patch('decision.plan_graph.start') as model:
            plan=create_plan(SOURCE,'请只运行基因型质控',cohort,selected)
        model.assert_not_called();self.assertFalse(plan['workspace_blockers']);self.assertEqual(plan['resolved_stages'],['01_genotype_qc'])
    def test_minimal_stage_input_requirements(self):
        self.assertEqual(input_requirements(['01_genotype_qc']),{'genotype':True,'phenotype':False,'weather':False})
        self.assertEqual(input_requirements(resolve(['07_gwas'])),{'genotype':True,'phenotype':True,'weather':False})
        self.assertEqual(input_requirements(['05_environment_qc']),{'genotype':False,'phenotype':False,'weather':True})
    def test_actual_runner_preflight_qc_accepts_no_phenotype_or_weather(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('v38_runner',SOURCE/'run.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);geno=base/'00_input/genotype/offspring_common/T/genotype.vcf.gz';geno.parent.mkdir(parents=True);geno.write_bytes(b'vcf')
            selection={'batches':['T'],'analysis_mode':'chip','reference_version':'unverified','sites':{'T':['X']},'weather_patterns':{'T':None},'weather_mode':'observed'}
            with patch.object(module.shutil,'which',return_value='/installed/tool'):
                self.assertEqual(module.preflight(['01_genotype_qc'],selection,base),[])
    def test_real_genotype_only_registration_becomes_selectable_without_trait_values(self):
        from decision.uploads import register_cohort
        from pipeline.selection import inventory,validate
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf'
            vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2\n1\t10\trs1\tA\tC\t.\tPASS\t.\tGT\t0/0\t0/1\n')
            record=register_cohort(root,'qc_train','train',vcf,None,[],[],analysis_mode='chip',marker_namespace='demo',reference_version='unverified',weather_mode='genotype_only',analysis_only=True)
            self.assertTrue(record['analysis_only']);cohorts=inventory(root);self.assertEqual(cohorts['qc_train']['traits'],[])
            self.assertEqual(validate(cohorts,'qc_train',[],[],require_prediction=False,require_traits=False)['train_batch'],'qc_train')
            with self.assertRaises(ValueError):validate(cohorts,'qc_train',[],[],require_prediction=False,require_traits=True)
    def test_declared_pdf_is_not_satisfied_by_png_only(self):
        from decision.agent_task import Task
        task=Task('请绘图并返回PNG和PDF',{},lambda:None)
        task.observe('run_code',{'job_id':'a'*32,'state':'completed','artifacts':[{'path':'plot.png'}],'script_sha256':'abc'})
        self.assertTrue(any('pdf' in x.lower() for x in task.missing()))
        task.observe('code_status',{'job_id':'a'*32,'state':'completed','artifacts':[{'path':'plot.png'},{'path':'plot.pdf'}],'script_sha256':'abc'})
        self.assertTrue(task.satisfied())

class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name);self.state={'_session_id':'a'*32}
        self.env=patch.dict(os.environ,GS_CODE_QUEUE=str(self.path/'queue'));self.env.start()
        write(self.path/'queue/health.json',{'state':'ready','heartbeat':time.time(),'image':IMAGE,'environment_preparation':True})
    def tearDown(self):self.env.stop();self.tmp.cleanup()
    def prepare(self,packages=None,**kwargs):return env.prepare(self.state,{'title':'绘图环境','packages':packages or [],**kwargs})
    def ready(self,ident):
        class Docker:
            def request(self,*args,**kwargs):return {'Id':CHILD}
        path,_=env.owned(self.state,ident)
        with patch.object(builder,'manifest_from_image',return_value={'python':'3.10.0','resolved_versions':{'pyfiglet':'1.0.2'}}):
            builder.perform(Docker(),path,IMAGE,os.getuid(),os.getgid())
        return env.status(self.state,{'environment_id':ident})
    def test_structured_installer_rejects_injection_urls_options_and_versions(self):
        for p in [{'name':'numpy;touch /tmp/pwn'},{'name':'https://evil/x.whl'},{'name':'--index-url'},{'name':'numpy','version':'1;id'},{'name':'numpy','import_name':'os;id'},{'name':'x','manager':'shell'}]:
            with self.assertRaises(ValueError):env.normalize([p])
    def test_build_context_contains_only_fixed_recipe_and_packages(self):
        data=builder.context({'base_image':IMAGE,'packages':[{'name':'numpy','manager':'conda','version':'1.26.4'}]})
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            self.assertEqual(t.getnames(),['Dockerfile','packages.json','install.py'])
            recipe=t.extractfile('Dockerfile').read().decode()
            self.assertIn('FROM '+IMAGE,recipe);self.assertNotIn('/workspace',recipe)
            self.assertNotIn('numpy',recipe);ast.parse(t.extractfile('install.py').read())
    def test_queue_deduplicates_and_records_verified_child_image(self):
        first=self.prepare();again=self.prepare()
        self.assertEqual(first['environment_id'],again['environment_id']);self.assertTrue(again['reused'])
        ready=self.ready(first['environment_id']);self.assertEqual(ready['state'],'ready')
        self.assertEqual(env.selected(self.state,first['environment_id'])['image_id'],CHILD)
        self.assertEqual(self.prepare()['environment_id'],first['environment_id'])
    def test_cross_session_and_changed_manifest_are_rejected(self):
        result=self.prepare();ident=result['environment_id'];self.ready(ident)
        with self.assertRaisesRegex(ValueError,'当前会话'):env.selected({'_session_id':'b'*32},ident)
        path,_=env.owned(self.state,ident);(path/'manifest.json').write_text('{}')
        with self.assertRaises(ValueError):env.selected(self.state,ident)
    def test_pending_environment_cannot_be_used_for_script(self):
        ident=self.prepare()['environment_id']
        with self.assertRaisesRegex(ValueError,'尚未准备'):env.selected(self.state,ident)
    def test_builder_failure_is_concrete_and_not_a_ready_receipt(self):
        ident=self.prepare()['environment_id'];path,_=env.owned(self.state,ident)
        class Docker:
            def request(self,*args,**kwargs):raise RuntimeError('404')
        with patch.object(builder,'build',side_effect=RuntimeError('DNS failed: pypi.org')):
            builder.perform(Docker(),path,IMAGE,os.getuid(),os.getgid())
        result=env.status(self.state,{'environment_id':ident})
        self.assertEqual(result['state'],'failed');self.assertIn('DNS failed',result['error'])
    def test_failed_background_job_is_not_misreported_as_still_running(self):
        from decision.agent_task import Task
        task=Task('请安装seaborn包',{},lambda:None);queued=self.prepare();task.observe('prepare_environment',queued)
        task.observe('environment_status',{'environment_id':queued['environment_id'],'state':'failed','error':'Install failed','log':'Could not resolve pypi.org'})
        answer,record=task.finish('结束')
        self.assertEqual(record['result']['state'],'failed');self.assertIn('Could not resolve pypi.org',answer)
    def test_installer_and_readonly_permission_and_schema(self):
        p=policy('可以帮我安装绘图依赖吗？');self.assertTrue(p['environment_requested']);self.assertFalse(p['read_only'])
        self.assertIn('prepare_environment',policy('只解释如何安装，不要执行')['denied_tools'])
        self.assertIn('prepare_environment',policy('请绘图，但不要安装软件')['denied_tools'])
        validate('prepare_environment',{'title':'包','packages':[{'name':'scikit-learn','import_name':'sklearn','manager':'pip','version':'1.5.0'}]})
    def test_environment_success_does_not_finish_a_plot_task(self):
        from decision.agent_task import Task
        result=self.ready(self.prepare()['environment_id'])
        code=Task('请编写并执行绘图脚本',{},lambda:None)
        code.observe('environment_status',result)
        self.assertFalse(code.satisfied())
        task=Task('请安装seaborn包',{},lambda:None)
        self.assertEqual(task.mode,'environment');task.observe('environment_status',result)
        _,receipt=task.finish('环境完成')
        self.assertEqual(receipt['result']['state'],'environment_ready')
    def test_queued_environment_pauses_with_same_identity(self):
        from decision.agent_task import Task
        task=Task('请安装seaborn包',{},lambda:None);result=self.prepare()
        task.observe('prepare_environment',result)
        _,receipt=task.finish('已完成')
        self.assertEqual(receipt['result']['state'],'paused')
        self.assertIn(result['environment_id'],receipt['result']['environment_jobs'])
    def test_background_dependency_wait_requires_real_terminal_status(self):
        from decision.background_continue import waiting,ready
        ident=self.prepare()['environment_id'];targets=waiting({'environment_jobs':{ident:{'state':'queued'}}})
        self.assertFalse(ready(self.state,targets));self.ready(ident);self.assertTrue(ready(self.state,targets))
    def test_new_question_prevents_old_automatic_continuation(self):
        from decision.background_continue import monitor
        ident=self.prepare()['environment_id'];self.ready(ident)
        base=self.path/'conversations';session=base/self.state['_session_id'];request='c'*32;path=session/'requests'/request
        write(path/'request.json',{'state':'paused'})
        write(path/'background-input.json',{'created_epoch':time.time(),'config':{},'targets':{'environments':[ident],'scripts':[]}})
        write(session/'request-current.json',{'id':'d'*32})
        with patch('decision.background_continue.enqueue') as enqueue:monitor(self.path,base,self.state['_session_id'],request)
        enqueue.assert_not_called();self.assertFalse((path/'background-input.json').exists())
    def test_ready_environment_automatically_resumes_original_request(self):
        from decision.background_continue import monitor
        ident=self.prepare()['environment_id'];self.ready(ident)
        base=self.path/'conversations';session=base/self.state['_session_id'];request='c'*32;path=session/'requests'/request
        write(path/'request.json',{'state':'paused'})
        write(path/'background-input.json',{'created_epoch':time.time(),'config':{},'targets':{'environments':[ident],'scripts':[]}})
        write(session/'state.json',self.state);write(session/'request-current.json',{'id':request})
        with patch('decision.background_continue.enqueue') as enqueue:monitor(self.path,base,self.state['_session_id'],request)
        self.assertTrue(enqueue.call_args.kwargs['automatic']);self.assertEqual(enqueue.call_args.kwargs['resume_request'],request)
    def test_code_uses_environment_in_signature_and_request(self):
        from decision.code_jobs import submit
        ident=self.prepare()['environment_id'];self.ready(ident)
        args={'title':'环境运行','language':'python','code':'print(1)','inputs':[],'expected_outputs':['x.txt'],'environment_id':ident}
        with patch('decision.code_jobs.status',return_value={'state':'queued'}):submit(self.path,self.state,self.path,args)
        request=next(read(p) for p in (self.path/'queue').glob('*/request.json'))
        self.assertEqual(request['environment']['image_id'],CHILD)

if __name__=='__main__':unittest.main()
