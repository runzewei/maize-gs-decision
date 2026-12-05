"""Offline regression: real numerical decisions and local authored-script execution."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from decision import control_breeding as e
from decision.code_common import read,write,digest
from decision import dependency_recovery as recovery

TRAITS=['YD_6500','PH_6500','EH_6500']
IMAGE='sha256:'+'1'*64
CHILD='sha256:'+'2'*64


def predictions():
    data={'YD_6500':[800,750,850,700,900], 'PH_6500':[230,200,180,270,240], 'EH_6500':[80,75,50,110,95]}
    return pd.DataFrame([dict(batch='P',year='2024',site='S',density=6500,trait=t,offspring_id='00'+str(i),
        model='G',backend='k',prediction=value,observed=np.nan,female_id='F'+str(i%2),male_id='M')
        for t,values in data.items() for i,value in enumerate(values)])


def strategies():return pd.DataFrame([dict(batch='P',site='S',density=6500,trait=t,model='G',backend='k') for t in TRAITS])


def controls():
    rows=[]
    for name,n,yd,ph,eh in [('A',2,600,220,80),('B',10,800,240,100)]:
        for rep in range(n):
            for t,value in zip(TRAITS,[yd,ph,eh]):rows.append(dict(batch='P',year='2024',site='S',density=6500,trait=t,
                check_name=name,value=value,unit='kg/mu' if t.startswith('YD') else 'cm',replicate=str(rep),source='observed',comparison_mode='matched'))
    return pd.DataFrame(rows)


def policy():return dict(reference='equal_mean',check_names=[],same_scale_confirmed=True,
    units={'YD_6500':'kg/mu','PH_6500':'cm','EH_6500':'cm'},yield_margin_percent=0,top_n=20,
    bounds=[dict(batch='P',year='2024',site='S',density=6500,PH_6500=[200,260],EH_6500=[70,100])])


class Math(unittest.TestCase):
    def decide(self,p=None,rule=None):
        p=predictions() if p is None else p;r=rule or policy()
        means,refs=e.summarize(controls(),p[e.CELL].drop_duplicates(),TRAITS,r)
        return e.decide(p,strategies(),refs,r,TRAITS)[0]
    def test_cultivars_equal_weight_not_replication_weight(self):
        m,r=e.summarize(controls(),predictions()[e.CELL].drop_duplicates(),TRAITS,policy())
        self.assertEqual(r[r.trait=='YD_6500'].iloc[0].reference_value,700)
        self.assertEqual(list(m[m.trait=='YD_6500']['count']),[2,10])
    def test_summary_preserves_reported_n_without_pseudoreplication(self):
        c=controls().groupby(e.CELL+['trait','check_name','unit'],as_index=False).agg(value=('value','mean'),n=('value','size'))
        c['record_type']='summary';c['sd']=0
        m,r=e.summarize(c,predictions()[e.CELL].drop_duplicates(),TRAITS,policy())
        self.assertEqual(list(m[m.trait=='YD_6500']['count']),[2,10]);self.assertTrue(m['std'].eq(0).all())
        self.assertEqual(r[r.trait=='YD_6500'].iloc[0].reference_value,700)
    def test_mixed_summary_and_replicates_rejected(self):
        c=controls();c['record_type']='replicate';c.loc[0,'record_type']='summary';c['n']=2
        with self.assertRaisesRegex(ValueError,'不能混合'):e.summarize(c,predictions()[e.CELL].drop_duplicates(),TRAITS,policy())
    def test_named_ck_uses_same_actual_cultivar_vector(self):
        r={**policy(),'reference':'single','check_names':['A']}
        _,s=e.summarize(controls(),predictions()[e.CELL].drop_duplicates(),TRAITS,r)
        self.assertEqual(dict(zip(s.trait,s.reference_value)),dict(YD_6500=600,PH_6500=220,EH_6500=80))
    def test_lower_only_within_range_not_dwarf_or_too_high(self):
        z=self.decide();self.assertEqual(set(z[z.passed].offspring_id),{'000','001','004'})
        self.assertEqual(z[z.offspring_id=='002'].iloc[0].decision_reason,'PH_outside_range')
        self.assertEqual(z[z.offspring_id=='003'].iloc[0].decision_reason,'PH_outside_range')
    def test_yield_priority_default_and_optional_pareto_priority_are_explicit(self):
        p=predictions()
        for child,values in [('001',[750,250,90]),('002',[710,200,70])]:
            for t,value in zip(TRAITS,values):p.loc[(p.offspring_id==child)&(p.trait==t),'prediction']=value
        a=self.decide(p);b=self.decide(p,{**policy(),'ranking':'pareto_first'})
        self.assertEqual(list(a[a.passed].offspring_id),['004','000','001','002'])
        self.assertEqual(list(b[b.passed].offspring_id),['004','000','002','001'])
    def test_yield_must_meet_check(self):
        p=predictions();p.loc[p.offspring_id=='000','prediction']=p.loc[p.offspring_id=='000','prediction']
        p.loc[(p.offspring_id=='000')&(p.trait=='YD_6500'),'prediction']=699
        self.assertFalse(self.decide(p).set_index('offspring_id').loc['000','passed'])
    def test_empty_candidate_set_is_preserved_without_relaxation(self):
        r=policy();r['yield_margin_percent']=100
        self.assertEqual(int(self.decide(rule=r).passed.sum()),0)
    def test_pareto_matches_brute_force_random_and_ties(self):
        rng=np.random.default_rng(42);a=rng.integers(-3,5,size=(400,3))
        brute=np.array([not np.any(np.all(a>=r,axis=1)&np.any(a>r,axis=1)) for r in a])
        np.testing.assert_array_equal(e.pareto_flags(a),brute)
    def test_boundaries_are_inclusive(self):self.assertTrue(self.decide().set_index('offspring_id').loc['001','passed'])
    def test_missing_ear_is_not_imputed_or_counted_pass(self):
        p=predictions();p=p[~((p.offspring_id=='000')&(p.trait=='EH_6500'))]
        z=self.decide(p).set_index('offspring_id');self.assertFalse(z.loc['000','evaluable']);self.assertFalse(z.loc['000','passed'])
    def test_conflicting_pedigree_is_rejected(self):
        p=predictions();p.loc[(p.offspring_id=='000')&(p.trait=='EH_6500'),'female_id']='OTHER'
        with self.assertRaisesRegex(ValueError,'冲突'):self.decide(p)
    def test_missing_or_conflicting_units_require_specific_answer(self):
        for units in [{},{'YD_6500':'kg/mu','PH_6500':'mm','EH_6500':'cm'}]:
            with self.assertRaisesRegex(ValueError,'单位'):e.summarize(controls(),predictions()[e.CELL].drop_duplicates(),TRAITS,{**policy(),'units':units})
    def test_missing_check_in_one_trait_is_not_replaced_by_different_ck(self):
        c=controls();c=c[~((c.check_name=='A')&(c.trait=='EH_6500'))]
        with self.assertRaisesRegex(ValueError,'同一组对照'):e.summarize(c,predictions()[e.CELL].drop_duplicates(),TRAITS,policy())
    def test_year_site_density_never_fall_back_to_other_condition(self):
        for key,value in [('year','2023'),('site','ELSE'),('density',5000)]:
            c=controls();c[key]=value
            with self.assertRaisesRegex(ValueError,'缺少指定对照'):e.summarize(c,predictions()[e.CELL].drop_duplicates(),TRAITS,policy())
    def test_invalid_or_incomplete_bounds_block(self):
        for value in [[0,260],[200,200],[200,float('inf')],[True,260]]:
            r=policy();r['bounds'][0]['PH_6500']=value
            with self.assertRaises(ValueError):self.decide(rule=r)
        r=policy();r['bounds'][0]['year']='2023'
        with self.assertRaisesRegex(ValueError,'完整对应'):self.decide(rule=r)
    def test_unknown_policy_not_silently_accepted(self):
        with self.assertRaisesRegex(ValueError,'未知字段'):self.decide(rule={**policy(),'magic_weight':.5})
    def test_truth_never_changes_predictions_or_strategy(self):
        a=self.decide();p=predictions();p.observed=np.arange(len(p))*100000
        b=self.decide(p);pd.testing.assert_frame_equal(a,b)
    def test_ambiguous_or_missing_cv_strategy_never_chooses_by_test(self):
        p=predictions();_,refs=e.summarize(controls(),p[e.CELL].drop_duplicates(),TRAITS,policy())
        for s in [strategies().iloc[:2],pd.concat([strategies(),strategies().iloc[[0]]])]:
            with self.assertRaisesRegex(ValueError,'策略缺失或不唯一'):e.decide(p,s,refs,policy(),TRAITS)
    def test_parent_denominator_is_unique_offspring_and_sites_equal(self):
        z=self.decide();second=z.copy();second.site='X';second.passed=False
        parents=e.parent_summary(pd.concat([z,second]));m=parents[parents.role=='male'].iloc[0]
        self.assertEqual(m.unique_offspring,5);self.assertAlmostEqual(m.equal_site_pass_rate,.3);self.assertEqual(m.passing_offspring,3)
        self.assertTrue(parents[parents.role=='female'].evidence.eq('limited_n_lt_5').all())
    def test_missing_parent_data_has_no_false_recommendation(self):
        z=self.decide();z.female_id='UNRECORDED';z.male_id=''
        self.assertTrue(e.parent_summary(z).empty)
    def test_ear_above_height_not_physiologically_eligible(self):
        p=predictions();p.loc[(p.offspring_id=='000')&(p.trait=='EH_6500'),'prediction']=300
        self.assertFalse(self.decide(p).set_index('offspring_id').loc['000','evaluable'])


class ReportService(unittest.TestCase):
    def setUp(self):
        from test_v36 import Workspace,write_table
        Workspace.setUp(self);self.addCleanup(self.env.stop);self.addCleanup(self.temp.cleanup)
        settings=json.loads((self.target/'selection.json').read_text());settings['traits']=TRAITS
        (self.target/'selection.json').write_text(json.dumps(settings))
        write_table(self.target/'results/08_prediction/predictions/predictions_all.tsv',predictions().to_dict('records'))
        write_table(self.target/'results/08_prediction/selection/cv_selected_strategy.tsv',strategies().to_dict('records'))
        controls().to_csv(self.target/'field_checks.tsv',sep='\t',index=False)
    def upload(self,rows):
        from test_v36 import Workspace
        return Workspace.upload(self,rows)
    def test_saved_summary_asset_keeps_n_and_does_not_require_new_genotype(self):
        from decision.data_assets import save
        from decision.control_breeding_service import preview
        c=controls().groupby(['year','site','trait','check_name','unit'],as_index=False).agg(mean=('value','mean'),n=('value','size'))
        path=self.base/self.ident/'ck_summary.tsv';path.parent.mkdir(parents=True,exist_ok=True);c.to_csv(path,sep='\t',index=False)
        asset=save(self.root,self.state,self.base,dict(name='CK summaries',usage='store_only'),prepared=path)['data_asset']
        result=preview(self.root,self.state,self.base,{'run':self.target.name,'control_data_id':asset['data_id'],'control_policy':policy()})
        self.assertIn('cultivar_means',result,result)
        rows=[r for r in result['cultivar_means'] if r['trait']=='YD_6500']
        self.assertEqual(sorted(r['count'] for r in rows),[2,10])
    def test_preview_is_readonly_and_does_not_confirm_agronomic_bounds(self):
        from decision.control_breeding_service import preview
        before={str(p):sha(p) for p in self.target.rglob('*') if p.is_file()}
        r=preview(self.root,self.state,self.base,{'run':self.target.name,'control_policy':{k:v for k,v in policy().items() if k!='bounds'}})
        self.assertIn('control_summary',r);self.assertIsNone(r['draft_policy']['bounds'][0]['PH_6500'])
        self.assertEqual(before,{str(p):sha(p) for p in self.target.rglob('*') if p.is_file()})
    def test_actual_joint_report_immutable_idempotent_and_selected_view(self):
        from decision.breeding_reports import generate
        before={str(p):sha(p) for p in self.target.rglob('*') if p.is_file()}
        args={'run':self.target.name,'control_policy':policy()}
        with patch('subprocess.Popen',side_effect=AssertionError('must not train')):
            a=generate(self.root,self.state,self.base,args);b=generate(self.root,self.state,self.base,args)
        self.assertTrue(b['reused']);self.assertEqual(a['revision_id'],b['revision_id']);self.assertEqual(a['candidate_rows'],3)
        for p,h in before.items():self.assertEqual(sha(p),h,p)
        out=(self.target/a['report']).parent
        self.assertTrue((out/'confirmed_rule.json').is_file());self.assertTrue(list(out.glob('*.png')))
        from decision.integrated_evidence import collect
        reads=collect(self.target,'田间对照亲本推荐',a['report'])['read_files']
        self.assertIn(a['report'],[r['file'] for r in reads]);self.assertNotIn('results/09_decision_report/decision_report.md',[r['file'] for r in reads])
    def test_changed_bounds_new_folder_original_kept(self):
        from decision.breeding_reports import generate
        a=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        r=policy();r['bounds'][0]['PH_6500']=[220,260]
        b=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':r})
        self.assertNotEqual(a['revision_id'],b['revision_id']);self.assertEqual(b['candidate_rows'],2)
    def test_unknown_run_cannot_access_other_session(self):
        from decision.control_breeding_service import preview
        r=preview(self.root,self.state,self.base,{'run':'not-ours','control_policy':policy()});self.assertIn('本会话',str(r))
    def test_bad_range_returns_specific_clarification_not_generic_operation_failed(self):
        from decision.breeding_reports import generate
        r=policy();r['bounds']=[]
        result=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':r})
        self.assertIn('合理区间',str(result));self.assertFalse(result['report_generated']);self.assertNotIn('error',result)
    def truth_asset(self,changed=False):
        from decision.data_assets import save
        data=predictions().pivot(index=['offspring_id','site','year'],columns='trait',values='prediction').reset_index()
        if changed:data.loc[data.offspring_id=='000','YD_6500']=650
        path=self.base/self.ident/'truth.tsv';path.parent.mkdir(parents=True,exist_ok=True);data.to_csv(path,sep='\t',index=False)
        return save(self.root,self.state,self.base,dict(name='independent_truth',batch='P',usage='evaluation'),prepared=path)['data_asset']['data_id']
    def test_display_run_name_resolves_same_frozen_rule_for_truth_validation(self):
        from decision.breeding_reports import generate
        from decision.parent_validation_service import generate as validate
        from decision.run_context import catalog
        a=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        rows=catalog(self.root,self.state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
        display=next(r['display_name'] for r in rows if r['name']==self.target.name)
        ident=self.truth_asset();result=validate(self.root,self.state,self.base,{'run':display,'data_id':ident})
        self.assertEqual(result['status'],'generated',result);self.assertEqual(result['source_revision'],a['revision_id'])
    def test_true_parent_recommendation_uses_identical_frozen_control_rule(self):
        from decision.breeding_reports import generate
        from decision.parent_validation_service import generate as validate
        a=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        ident=self.truth_asset(changed=True)
        result=validate(self.root,self.state,self.base,{'run':self.target.name,'data_id':ident})
        self.assertEqual(result['status'],'generated',result);self.assertEqual(result['source_revision'],a['revision_id'])
        out=(self.target/result['report']).parent
        original=(self.target/a['report']).parent
        self.assertEqual(sha(original/'confirmed_rule.json'),sha(out/'confirmed_rule.json'))
        truth=pd.read_csv(out/'truth_candidates.tsv',sep='\t',dtype={'offspring_id':str})
        self.assertEqual(set(truth.offspring_id),{'001','004'})
        metrics=pd.read_csv(out/'recommendation_metrics.tsv',sep='\t').iloc[0]
        self.assertEqual(metrics.true_positive,2);self.assertEqual(metrics.false_positive,1)
        again=validate(self.root,self.state,self.base,{'run':self.target.name,'data_id':ident});self.assertTrue(again['reused'])
    def test_missing_prediction_does_not_erase_existing_true_trait(self):
        from decision.breeding_reports import generate
        from decision.parent_validation_service import generate as validate
        pred=self.target/'results/08_prediction/predictions/predictions_all.tsv'
        p=predictions();p=p[~((p.offspring_id=='000')&(p.trait=='EH_6500'))];p.to_csv(pred,sep='\t',index=False)
        generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        ident=self.truth_asset();result=validate(self.root,self.state,self.base,{'run':self.target.name,'data_id':ident})
        out=(self.target/result['report']).parent
        truth=pd.read_csv(out/'truth_candidates.tsv',sep='\t',dtype={'offspring_id':str})
        self.assertIn('000',set(truth.offspring_id));self.assertEqual(result['coverage']['common_cells'],4)
    def test_truth_only_outputs_true_joint_recommendations_not_description_or_prediction(self):
        from decision.breeding_reports import generate
        from decision.parent_validation_service import generate as validate
        generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        ident=self.truth_asset();result=validate(self.root,self.state,self.base,{'run':self.target.name,'data_id':ident,'mode':'truth_only'})
        out=(self.target/result['report']).parent;self.assertEqual(result['mode'],'truth_only')
        self.assertTrue((out/'parent_recommendations.tsv').is_file());self.assertFalse((out/'predicted_candidates.tsv').exists());self.assertFalse((out/'recommendation_metrics.tsv').exists())
    def test_tampered_report_is_not_reused(self):
        from decision.breeding_reports import generate
        args={'run':self.target.name,'control_policy':policy()};a=generate(self.root,self.state,self.base,args)
        (self.target/a['report']).write_text('changed')
        with self.assertRaisesRegex(ValueError,'校验失败'):generate(self.root,self.state,self.base,args)
    def test_new_control_revision_invalidates_old_validation_view_without_deleting_report(self):
        from decision.breeding_reports import generate
        from decision.parent_validation_service import generate as validate,load_view
        a=generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':policy()})
        ident=self.truth_asset();v=validate(self.root,self.state,self.base,{'run':self.target.name,'data_id':ident})
        r=policy();r['bounds'][0]['PH_6500']=[220,260]
        generate(self.root,self.state,self.base,{'run':self.target.name,'control_policy':r})
        self.assertIsNone(load_view(self.state,self.target.name,self.base));self.assertTrue((self.target/v['report']).is_file())
    def test_rule_review_required_even_when_routine_scope_enabled(self):
        from decision.action_permissions import decision
        from decision.chat_authorization import set_enabled,covers
        set_enabled(self.base,self.ident,True)
        args={'run':self.target.name,'control_policy':policy()}
        d=decision(self.base,self.state,'根据田间对照生成联合育种报告','generate_breeding_report',args)
        self.assertEqual(d['decision'],'confirm');self.assertFalse(covers(self.base,self.state,'请生成报告','generate_breeding_report',args))


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.queue=self.root/'queue';self.queue.mkdir()
        self.base=self.root/'conversations/chat_v2';self.state={'_session_id':'a'*32,'_active_user_request':'请读取Excel并绘图','files':{}}
        self.owner=(os.getuid(),os.getgid());self.ident='b'*32;self.job=self.queue/self.ident;self.job.mkdir()
        self.request=dict(id=self.ident,session_id='a'*32,language='python',dependency_policy={'version':1,'enabled':True,'allowed_modules':['openpyxl'],'max_repairs':1})
        self.failure={'state':'failed','failure_phase':'execute','error':'missing'}
        (self.job/'stderr.txt').write_text('Traceback (most recent call last):\nModuleNotFoundError: No module named \'openpyxl\'\n')
    def schedule(self):return recovery.schedule(self.queue,self.job,self.request,self.failure,IMAGE,self.owner)
    def ready(self):
        self.schedule();env=self.queue/'environments'/self.failure['dependency_recovery']['environment_id']
        from decision import environment_builder as b
        with patch.object(b,'build',return_value=CHILD),patch.object(b,'manifest_from_image',return_value={'python':'3.11','requested_packages':[recovery.PACKAGES['openpyxl']],'resolved_versions':{'openpyxl':'3.1.5'}}):
            from unittest.mock import Mock
            docker=Mock();docker.request.side_effect=RuntimeError('not cached');b.perform(docker,env,IMAGE,*self.owner)
        self.assertEqual(read(env/'status.json')['state'],'ready');return env
    def test_submission_scope_capture_and_explicit_deny(self):
        from decision.chat_authorization import set_scope
        set_scope(self.base,self.state['_session_id'],'environment',True)
        self.assertTrue(recovery.submission_policy(self.state,self.base)['enabled'])
        self.assertFalse(recovery.submission_policy({**self.state,'_active_user_request':'请绘图，不要安装软件包'},self.base)['enabled'])
    def test_unknown_module_or_forged_plain_text_not_installed(self):
        for text in ["No module named 'openpyxl'","Traceback (most recent call last):\nModuleNotFoundError: No module named 'malware'"]:
            self.assertIsNone(recovery.missing_module(text))
    def test_disabled_consent_never_installs(self):
        self.request['dependency_policy']['enabled']=False;self.assertFalse(self.schedule());self.assertFalse((self.queue/'environments').exists())
    def test_archive_environment_request_and_wait_state(self):
        self.assertTrue(self.schedule());s=read(self.job/'status.json');self.assertEqual(s['state'],'waiting_environment')
        self.assertTrue((self.job/'attempts/01_missing_dependency/stderr.txt').is_file())
        env=self.queue/'environments'/s['dependency_recovery']['environment_id'];self.assertEqual(read(env/'request.json')['policy_version'],1)
        self.assertEqual(env.stat().st_uid,os.getuid());self.assertFalse(self.schedule())
    def test_install_verified_once_resume_has_same_original_request(self):
        env=self.ready();original=copy.deepcopy(self.request)
        s=read(self.job/'status.json');effective=recovery.advance(self.queue,self.job,self.request,s,self.owner)
        self.assertEqual(self.request,original);self.assertEqual(effective['environment']['image_id'],CHILD);self.assertEqual(s['dependency_recovery']['state'],'retrying')
    def test_cancelled_build_returns_specific_phase_without_second_install(self):
        self.schedule();s=read(self.job/'status.json');env=self.queue/'environments'/s['dependency_recovery']['environment_id'];write(env/'status.json',{'state':'cancelled'})
        self.assertIsNone(recovery.advance(self.queue,self.job,self.request,s,self.owner));self.assertEqual(read(self.job/'status.json')['failure_phase'],'dependency_install');self.assertFalse(self.schedule())
    def test_cancel_waiting_script_prevents_retry(self):
        from decision.code_manager import perform
        self.schedule();write(self.job/'cancel.json',{'requested':True})
        perform(None,self.queue,self.queue,IMAGE,self.ident,*self.owner,lambda:None)
        self.assertEqual(read(self.job/'status.json')['state'],'cancelled')
    def test_manifest_corruption_blocks_retry(self):
        env=self.ready();(env/'manifest.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'回执校验'):recovery.advance(self.queue,self.job,self.request,read(self.job/'status.json'),self.owner)
    def test_cross_session_environment_not_reused(self):
        self.schedule();first=self.failure['dependency_recovery']['environment_id']
        self.failure={'state':'failed','failure_phase':'execute'};self.request['session_id']='c'*32;self.schedule()
        self.assertNotEqual(first,self.failure['dependency_recovery']['environment_id'])
    def test_complete_excel_read_repair_same_script_and_inputs_outputs_validated(self):
        from decision.code_jobs import submit,status
        from decision.code_manager import perform
        from decision.chat_authorization import set_scope
        from test_v37 import LocalDockerFixture
        set_scope(self.base,self.state['_session_id'],'environment',True)
        folder=self.base/self.state['_session_id']/'files';folder.mkdir(parents=True)
        excel=folder/'controls.xlsx';pd.DataFrame({'CK':['A','B'],'YD':[700,750]}).to_excel(excel,index=False)
        self.state['files']={'file':{'name':'controls.xlsx','relative':str(excel.relative_to(self.base))}}
        code="import pandas as pd\nimport matplotlib.pyplot as plt\ndf=pd.read_excel('/inputs/controls.xlsx')\ndf.to_csv('/output/control.tsv',sep='\\t',index=False)\nplt.bar(df.CK,df.YD)\nplt.savefig('/output/control.png')\n"
        health={'state':'ready','heartbeat':__import__('time').time(),'image':IMAGE,'environment_preparation':True};write(self.queue/'health.json',health)
        block="import sys,importlib.abc\nclass Block(importlib.abc.MetaPathFinder):\n def find_spec(self,name,path=None,target=None):\n  if name=='openpyxl':raise ModuleNotFoundError(\"No module named 'openpyxl'\")\nsys.meta_path.insert(0,Block())\n"
        class MissingExcel(LocalDockerFixture):
            def capture(me,*args,**kwargs):
                read0=Path.read_text;script=me.code/'script.py'
                def substitute(path,*a,**k):return (block if path==script else '')+read0(path,*a,**k)
                with patch.object(Path,'read_text',substitute):return super().capture(*args,**kwargs)
        with patch.dict(os.environ,{'GS_CODE_QUEUE':str(self.queue)}):
            r=submit(self.root,self.state,self.base,dict(title='read workbook',language='python',code=code,inputs=[{'name':'controls.xlsx','source':'attachment','file':'file'}],expected_outputs=['control.tsv','control.png']))
            job=self.queue/r['job_id'];before=sha(job/'request.json');script_sha=sha(job/'code/script.py');input_sha=sha(job/'inputs/controls.xlsx')
            transport=self.root/'first';transport.mkdir();states=[]
            def record_status(path,value,owner=None):
                if path==job/'status.json':states.append(value.get('state'))
                write(path,value,owner)
            with patch('decision.code_manager.write',side_effect=record_status):
                perform(MissingExcel(transport),self.queue,self.queue,IMAGE,r['job_id'],*self.owner,lambda:None)
            self.assertNotIn('failed',states,'repairable dependency failure must not be published as terminal before installing')
            s=read(job/'status.json');self.assertEqual(s['state'],'waiting_environment',s)
            env=self.queue/'environments'/s['dependency_recovery']['environment_id'];write(env/'manifest.json',{'resolved_versions':{'openpyxl':'3.1.5'}})
            write(env/'status.json',{'state':'ready','image_id':CHILD,'manifest_sha256':sha(env/'manifest.json')})
            transport=self.root/'second';transport.mkdir();perform(LocalDockerFixture(transport),self.queue,self.queue,IMAGE,r['job_id'],*self.owner,lambda:None)
            actual=status(self.root,self.state,self.base,{'job_id':r['job_id']});self.assertEqual(actual['state'],'completed',actual)
            self.assertEqual(actual['dependency_recovery']['state'],'recovered');self.assertEqual(len(actual['artifacts']),2)
            self.assertEqual(sha(job/'request.json'),before);self.assertEqual(sha(job/'code/script.py'),script_sha);self.assertEqual(sha(job/'inputs/controls.xlsx'),input_sha)
            self.assertTrue((job/'output/control.png').read_bytes().startswith(b'\x89PNG'))
