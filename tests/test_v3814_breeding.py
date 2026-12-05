"""Direction-aware scientific decisions and recovery of malformed model calls."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from decision.breeding_objectives import policies,architecture
from decision.ranking import rank_all,cv_scores,save_rankings
from decision.agent_loop import run
from decision.agent_tools import validate,ToolArgumentsError

TRAITS=['YD_6500','PH_6500','EH_6500']


def prediction():
    values={'YD_6500':[500,600,700,800,900],'PH_6500':[150,210,240,270,330],'EH_6500':[60,100,70,90,120]}
    return pd.DataFrame([dict(batch='P',site='S',density=6500,trait=t,offspring_id=f'00{i}',female_id='F'+str(i%2),male_id='M',model=m,backend='k',prediction=x,observed=np.nan)
                        for t,xs in values.items() for m in ['G','DOM'] for i,x in enumerate(xs)])


def metrics():
    return pd.DataFrame([dict(batch='T',site='S',trait=t,model=m,backend='k',job='repeat_01',evaluation_set='common',pearson=r)
                         for t in TRAITS for m,r in [('G',.8),('DOM',.4)]])


def rule():
    return policies(Path('.'),TRAITS,{'decision_objectives':{'PH_6500':{'direction':'target_range','target_range':[210,270],'unit':'cm'},'EH_6500':{'direction':'lower','unit':'cm'}}})


def call(name,args,n='a'):
    return {'id':n,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}


class BreedingMath(unittest.TestCase):
    def test_yield_up_ear_down_height_interval(self):
        ranked,best,_,_=rank_all(prediction(),metrics(),'T',TRAITS,objectives=rule())
        g=best[best.model=='G']
        self.assertEqual(g[g.trait=='YD_6500'].iloc[0].offspring_id,'004')
        self.assertEqual(g[g.trait=='EH_6500'].iloc[0].offspring_id,'000')
        h=g[g.trait=='PH_6500'];self.assertEqual(list(h.head(3).offspring_id),['001','002','003'])
        self.assertEqual(h.head(3).objective_tie_rank.nunique(),1)
        self.assertEqual(set(h.head(3).objective_tie_size),{3})
    def test_default_missing_height_interval_does_not_block_yield_or_recommend_tallest(self):
        ranked,best,_,status=rank_all(prediction(),metrics(),'T',TRAITS)
        self.assertNotIn('PH_6500',set(best.trait));self.assertIn('YD_6500',set(best.trait))
        self.assertTrue(ranked[ranked.trait=='PH_6500']['rank'].isna().all())
        self.assertEqual(status[status.trait=='PH_6500'].iloc[0].objective_status,'needs_target_range')
    def test_test_truth_never_changes_model_or_candidate_order(self):
        p=prediction();a=rank_all(p,metrics(),'T',TRAITS,objectives=rule())
        p.observed=np.arange(len(p))*999
        external=metrics().assign(batch='P',pearson=.99,model='DOM')
        b=rank_all(p,pd.concat([metrics(),external]),'T',TRAITS,objectives=rule())
        self.assertEqual(list(a[1].offspring_id),list(b[1].offspring_id))
        self.assertEqual(list(a[2].model),list(b[2].model))
    def test_duplicate_candidates_rejected_instead_of_cartesian_ratio_or_double_parent_votes(self):
        p=prediction()
        with self.assertRaisesRegex(ValueError,'重复'):rank_all(pd.concat([p,p.iloc[[0]]]),metrics(),'T',TRAITS)
    def test_training_repeated_predictions_are_not_candidate_duplicates(self):
        p=prediction();cv=p.iloc[[0]].assign(batch='T',job='repeat_01')
        ranked,*_=rank_all(pd.concat([p,cv,cv.assign(job='repeat_02')]),metrics(),'T',TRAITS)
        self.assertNotIn('T',set(ranked.batch))
    def test_nonfinite_and_nonpositive_height_excluded(self):
        p=prediction().astype({'prediction':float});p.loc[(p.trait=='EH_6500')&(p.offspring_id=='000'),'prediction']=-1
        p.loc[(p.trait=='YD_6500')&(p.offspring_id=='004'),'prediction']=np.inf
        ranked,best,_,_=rank_all(p,metrics(),'T',TRAITS)
        self.assertTrue((ranked.prediction.replace([np.inf,-np.inf],np.nan).notna()).all())
        self.assertNotIn('000',set(best[best.trait=='EH_6500'].offspring_id))
    def test_ratio_pairing_respects_model_site_density_and_id(self):
        p=prediction();p.loc[(p.model=='G')&(p.trait=='EH_6500')&(p.offspring_id=='002'),'site']='else'
        z=architecture(p,rule());row=z[(z.model=='G')&(z.site=='S')&(z.offspring_id=='002')].iloc[0]
        self.assertTrue(np.isnan(row.EH_PH))
        good=z[(z.model=='DOM')&(z.offspring_id=='002')].iloc[0];self.assertAlmostEqual(good.EH_PH,70/240)
    def test_unknown_and_conflicting_units_not_silently_divided(self):
        z=architecture(prediction(),policies(Path('.'),TRAITS));self.assertTrue(z.EH_PH.isna().all())
        r=rule();r['EH_6500']['unit']='mm'
        self.assertTrue(architecture(prediction(),r,True).EH_PH.isna().all())
        self.assertTrue(architecture(prediction(),policies(Path('.'),TRAITS),True).EH_PH.notna().all())
    def test_zero_height_and_ear_above_plant_invalid_ratio(self):
        p=prediction();p.loc[p.trait=='PH_6500','prediction']=0
        self.assertTrue(architecture(p,rule()).EH_PH.isna().all())
    def test_interval_must_have_unit_and_finite_ordered_bounds(self):
        for bounds,unit in [([1,1],'cm'),([False,2],'cm'),([1,float('inf')],'cm'),([1,2],'未登记')]:
            with self.assertRaises(ValueError):policies(Path('.'),TRAITS,{'decision_objectives':{'PH_6500':dict(direction='target_range',target_range=bounds,unit=unit)}})
    def test_cv_common_cells_and_equal_site_weight(self):
        m=metrics();extra=m[m.model=='G'].assign(site='other',pearson=-.99)
        scores,n=cv_scores(pd.concat([m,extra]),'T','YD_6500')
        self.assertEqual(n,1);self.assertAlmostEqual(scores.loc[('G','k')],.8)
    def test_duplicate_cv_cells_rejected(self):
        m=metrics()
        with self.assertRaisesRegex(ValueError,'重复'):cv_scores(pd.concat([m,m.iloc[[0]]]),'T','YD_6500')
    def test_no_common_validation_not_pretended_comparable(self):
        m=metrics();m.loc[m.model=='G','site']='other';s,n=cv_scores(m,'T','YD_6500')
        self.assertTrue(s.empty);self.assertEqual(n,0)
    def test_top_n_rejects_boolean_zero_float(self):
        for k in [True,0,1.5,101]:
            with self.assertRaises(ValueError):rank_all(prediction(),metrics(),'T',TRAITS,k)
    def test_parent_evidence_uses_trait_direction(self):
        from decision.parent_evidence import summarize
        p=prediction();p=p[p.model=='G'];s=summarize(p,objectives=rule())
        ear=s[(s.trait=='EH_6500')&(s.role=='female')&(s.parent=='F0')].iloc[0]
        self.assertEqual(ear.selected_count,1)


class ReportRevision(unittest.TestCase):
    def upload(self,rows):
        from test_v36 import Workspace
        return Workspace.upload(self,rows)
    def setUp(self):
        from test_v36 import Workspace
        Workspace.setUp(self)
    def tearDown(self):
        self.env.stop();self.temp.cleanup()
    def test_actual_report_revision_is_idempotent_and_preserves_every_original_byte(self):
        from decision.breeding_reports import generate
        before={str(p.relative_to(self.target)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.target.rglob('*') if p.is_file()}
        with patch('subprocess.Popen',side_effect=AssertionError('report must not start training')):
            r=generate(self.root,self.state,self.base,{'run':self.target.name})
            again=generate(self.root,self.state,self.base,{'run':self.target.name})
        self.assertTrue(again['reused']);self.assertEqual(r['revision_id'],again['revision_id'])
        self.assertTrue((self.target/r['report']).is_file())
        for rel,sha in before.items():self.assertEqual(hashlib.sha256((self.target/rel).read_bytes()).hexdigest(),sha,rel)
        candidate=pd.read_csv((self.target/r['report']).parent/'candidate_rankings.tsv',sep='\t',dtype={'offspring_id':str})
        self.assertEqual(candidate.offspring_id.nunique(),20)
    def test_changed_direction_creates_different_report_folder_without_retraining(self):
        from decision.breeding_reports import generate
        a=generate(self.root,self.state,self.base,{'run':self.target.name})
        b=generate(self.root,self.state,self.base,{'run':self.target.name,'objectives':{'YD_6500':{'direction':'lower'}}})
        self.assertNotEqual(a['revision_id'],b['revision_id']);self.assertTrue((self.target/a['report']).is_file())
    def test_interpretation_reads_selected_revision_without_old_rankings(self):
        from decision.breeding_reports import generate
        from decision.integrated_evidence import collect
        r=generate(self.root,self.state,self.base,{'run':self.target.name})
        context=collect(self.target,'推荐候选',revision=r['report'])
        names=[r['file'] for r in context['read_files']]
        self.assertIn(r['report'],names)
        self.assertNotIn('results/09_decision_report/decision_report.md',names)
        self.assertNotIn('results/08_prediction/selection/best_crosses.tsv',names)
        self.assertIn(str(Path(r['report']).parent/'candidate_rankings.tsv'),names)

    def test_other_session_run_cannot_be_generated(self):
        from decision.breeding_reports import generate
        with self.assertRaisesRegex(ValueError,'本会话'):generate(self.root,self.state,self.base,{'run':'not-mine'})
    def test_missing_predictions_gives_specific_nonfatal_reason(self):
        from decision.breeding_reports import generate
        (self.target/'results/08_prediction/predictions/predictions_all.tsv').unlink()
        result=generate(self.root,self.state,self.base,{'run':self.target.name})
        self.assertIn('predictions_all.tsv',str(result));self.assertNotIn('report',result)


class ArgumentRepair(unittest.TestCase):
    def test_missing_code_is_model_error_and_corrected_call_executes_once(self):
        args={'title':'报告','language':'python','inputs':[],'expected_outputs':['out.txt']}
        fixed={**args,'code':"open('/output/out.txt','w').write('ok')"}
        messages=[];responses=iter([{'tool_calls':[call('run_code',args)]},{'content':'出错了'},
                                  {'tool_calls':[call('run_code',fixed,'b')]},{'content':'已完成'}])
        with patch('decision.agent_loop.time.monotonic',return_value=0):
            execute=__import__('unittest.mock',fromlist=['Mock']).Mock(return_value={'job_id':'a'*32,'state':'completed','artifacts':[{'path':'out.txt'}]})
            answer,trace=run(messages,lambda *_:next(responses),execute,lambda:None)
        execute.assert_called_once_with('run_code',fixed)
        errors=[r['result'] for r in trace if r['tool']=='run_code' and r['result'].get('schema_error')]
        self.assertTrue(errors);self.assertFalse(errors[0]['executed']);self.assertTrue(errors[0]['recovered'])
    def test_empty_code_never_enters_executor(self):
        with self.assertRaises(ToolArgumentsError):validate('run_code',dict(title='x',language='python',code=' ',inputs=[],expected_outputs=[]))
    def test_repeated_missing_code_is_bounded_and_explains_exact_field(self):
        args={'title':'x','language':'python','inputs':[],'expected_outputs':['out.txt']}
        responses=iter([{'tool_calls':[call('run_code',args,str(i))]} for i in range(4)])
        with patch('decision.agent_loop.time.monotonic',return_value=0):
            execute=__import__('unittest.mock',fromlist=['Mock']).Mock()
            answer,trace=run([],lambda *_:next(responses),execute,lambda:None)
        execute.assert_not_called();self.assertIn('code',answer);self.assertIn('未执行',answer)


class FollowupAndRawIdentity(unittest.TestCase):
    def test_report_confirmation_has_a_real_scope_not_a_missing_audit_id(self):
        from decision.chat_followup import _scope
        self.assertIn('不重训',_scope({'run':'ours'},'generate_breeding_report',{}))
    def test_raw_prediction_numeric_batch_and_padded_ids_remain_strings(self):
        import importlib.util,sys
        script=Path(__file__).resolve().parents[1]/'source/pipeline/scripts/08_prediction/core.py'
        sys.path.insert(0,str(script.parent))
        spec=importlib.util.spec_from_file_location('v3814_core_identity',script);core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);dest=root/'results/08_prediction/predictions';dest.mkdir(parents=True)
            (dest/'predictions_all.tsv').write_text('batch\tsite\toffspring_id\tfemale_id\tmale_id\n2023\t01\t0001\t001\t002\n')
            f=core.predictions({'root':str(root),'out':str(root/'results/08_prediction')})
            self.assertEqual(f.iloc[0].batch,'2023');self.assertEqual(f.iloc[0].offspring_id,'0001')
    def test_separator_in_ids_cannot_create_false_common_evaluation_pairs(self):
        import importlib.util,sys
        script=Path(__file__).resolve().parents[1]/'source/pipeline/scripts/08_prediction/core.py'
        sys.path.insert(0,str(script.parent))
        spec=importlib.util.spec_from_file_location('v3814_core_pairing',script);core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
        rows=[]
        for model in ['G','DOM']:
            for i in range(3):rows.append(dict(batch='2024',site='S',environment='X',offspring_id=str(i),job='full_2023',trait='YD_6500',density=6500,model=model,backend='k',observed=i+1.,prediction=i+1.))
            env,child=('A|B','C') if model=='G' else ('A','B|C')
            rows.append(dict(batch='2024',site='S',environment=env,offspring_id=child,job='full_2023',trait='YD_6500',density=6500,model=model,backend='k',observed=99.,prediction=99.))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);dest=root/'results/08_prediction';(dest/'predictions').mkdir(parents=True)
            pd.DataFrame(rows).to_csv(dest/'predictions/predictions_all.tsv',sep='\t',index=False)
            core.evaluate({'out':str(dest),'train_batch':'2023'})
            m=pd.read_csv(dest/'evaluation/metrics.tsv',sep='\t');common=m[(m.evaluation_set=='common')&(m.site=='pooled')]
            self.assertEqual(set(common.n),{3})

    def test_height_subset_uses_full_population_not_truncated_yield_top_n(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);dest=root/'results/08_prediction';(dest/'predictions').mkdir(parents=True);(dest/'evaluation').mkdir()
            prediction().to_csv(dest/'predictions/predictions_all.tsv',sep='\t',index=False)
            metrics().to_csv(dest/'evaluation/metrics.tsv',sep='\t',index=False)
            settings={'train_batch':'T','prediction_batches':['P'],'traits':TRAITS,'decision_objectives':{
                'PH_6500':{'direction':'target_range','target_range':[149,151],'unit':'cm'},
                'EH_6500':{'direction':'lower','unit':'cm'}}}
            (root/'selection.json').write_text(json.dumps(settings))
            save_rankings(root,top_n=1)
            best=pd.read_csv(dest/'selection/best_crosses.tsv',sep='\t',dtype={'offspring_id':str})
            subset=pd.read_csv(dest/'selection/height_interval_yield_candidates.tsv',sep='\t',dtype={'offspring_id':str})
            self.assertEqual(list(best[best.trait=='YD_6500'].offspring_id),['004'])
            self.assertEqual(list(subset.offspring_id),['000'])

if __name__=='__main__':unittest.main()
