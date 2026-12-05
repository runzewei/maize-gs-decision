"""Paired, frozen-rule decisions from true offspring phenotype; no fitting."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from decision.parent_validation import pair,scored,compare,rule_valid,render_report


def predictions():
    return pd.DataFrame([dict(batch='P',site='A',year='2024',offspring_id=f'{i:03}',female_id='F'+str(i//3),male_id='M'+str(i%2),trait='YD_6500',model='G',backend='k',prediction=str(i+1)) for i in range(6)])


def truth(reverse=False):
    return pd.DataFrame([dict(site='A',year='2024',offspring_id=f'{i:03}',YD_6500=str(6-i if reverse else i+1)) for i in range(6)])


def rule():return rule_valid({'kind':'per_trait','objectives':{'YD_6500':{'direction':'higher'}},'top_n':2,'parent_top_n':1})


def analyze(p=None,t=None,r=None,mode='compare'):
    paired,audit=pair(p if p is not None else predictions(),t if t is not None else truth(),'P',{'YD_6500':'YD_6500'},sample_year=2024)
    scores,trans,coverage,detail=scored(paired,r or rule())
    return compare(scores,r or rule(),mode),audit,trans,coverage


class Decisions(unittest.TestCase):
    def test_identical_truth_reproduces_candidate_and_parent_recommendations(self):
        tables,*_=analyze();m=tables['recommendation_metrics']
        self.assertEqual(set(m.precision),{1.});self.assertEqual(set(m.recall),{1.})
        self.assertEqual(set(tables['parent_differences'].rank_difference),{0})
    def test_opposite_truth_detects_wrong_parent_recommendation(self):
        tables,*_=analyze(t=truth(True));m=tables['recommendation_metrics'];mom=m[(m.level=='parent')&(m.role=='female')].iloc[0]
        self.assertEqual(mom.overlap,0);self.assertEqual(mom.recall,0)
        diff=tables['parent_differences'];self.assertIn('truth_only',set(diff.recommendation_status));self.assertIn('prediction_only',set(diff.recommendation_status))
    def test_mixed_batch_full_prediction_file_selects_target_before_year_validation(self):
        p=pd.concat([predictions(),predictions().assign(batch='T',year='2023')],ignore_index=True)
        tables,audit,*_=analyze(p=p)
        self.assertEqual(audit['ignored_prediction_rows_other_batches'],6)
        self.assertEqual(tables['recommendation_metrics'].iloc[0]['n'],6)
    def test_no_target_batch_is_explicit_not_silently_other_run(self):
        with self.assertRaisesRegex(ValueError,'没有所选批次'):analyze(p=predictions().assign(batch='T'))
    def test_truth_batch_alias_never_expands_prediction_scope(self):
        p=pd.concat([predictions(),predictions().assign(batch='T',year='2023')],ignore_index=True)
        z,a=pair(p,truth().assign(batch='T'),'P',{'YD_6500':'YD_6500'},sample_year=2024,truth_aliases=['T'])
        self.assertEqual(set(z.batch),{'P'});self.assertEqual(a['ignored_prediction_rows_other_batches'],6)
    def test_missing_truth_is_not_low_score_and_matched_denominator_is_shared(self):
        t=truth();t.loc[t.offspring_id=='005','YD_6500']='NA'
        tables,audit,_,coverage=analyze(t=t)
        self.assertEqual(coverage[0]['paired_available'],5)
        candidates=tables['candidate_recommendations'];paired=candidates[candidates.scope.isin(['prediction_paired','truth_paired'])]
        self.assertNotIn('005',set(paired.offspring_id));self.assertIn('005',set(candidates[candidates.scope=='prediction_full'].offspring_id))
    def test_truth_only_has_no_prediction_list_or_comparison(self):
        tables,*_=analyze(mode='truth_only')
        self.assertEqual(set(tables['candidate_recommendations'].scope),{'truth_full'})
        self.assertNotIn('prediction_score',tables['candidate_recommendations']);self.assertTrue(tables['recommendation_metrics'].empty)
        with tempfile.TemporaryDirectory() as tmp:
            render_report(tmp,tables,rule(),{'coverage':[]},'truth_only')
            self.assertFalse((Path(tmp)/'recommendation_metrics.tsv').exists());self.assertTrue((Path(tmp)/'truth_parent_recommendations.png').exists())
    def test_duplicate_truth_or_repeated_predictions_do_not_multiply_evidence(self):
        for p,t in [(predictions(),pd.concat([truth(),truth().iloc[[0]]])),(pd.concat([predictions(),predictions().iloc[[0]].assign(job='repeat_02')]),truth())]:
            with self.assertRaisesRegex(ValueError,'重复'):analyze(p=p,t=t)
    def test_wrong_year_and_conflicting_pedigree_are_specific(self):
        with self.assertRaisesRegex(ValueError,'年份'):analyze(t=truth().assign(year='2023'))
        with self.assertRaisesRegex(ValueError,'冲突亲本'):
            pair(predictions(),truth().assign(female_id='WRONG',male_id='M'),'P',{'YD_6500':'YD_6500'})
    def test_unknown_parent_mapping_requires_real_correspondence(self):
        with self.assertRaisesRegex(ValueError,'缺少核实'):
            analyze(p=predictions().assign(female_id='UNRECORDED'))
    def test_ids_with_leading_zero_and_site_specificity_preserved(self):
        t=truth();t.loc[t.offspring_id=='005','site']='B'
        tables,*_=analyze(t=t)
        self.assertEqual(set(tables['candidate_recommendations'].offspring_id),{f'{i:03}' for i in range(6)})
        self.assertEqual(tables['recommendation_metrics'].iloc[0]['n'],5)
    def test_self_parent_deduplicated_in_any_parent_view(self):
        p=predictions().assign(female_id='SAME',male_id='SAME');tables,*_=analyze(p=p)
        anyp=tables['parent_recommendations'];row=anyp[(anyp.role=='any')&(anyp.scope=='truth_full')].iloc[0]
        self.assertEqual(row.offspring_count,6);self.assertEqual(row.selected_count,2)
    def test_fraction_and_top_n_are_distinct_frozen_rules(self):
        r=rule();r.update(selection_kind='fraction',selection_fraction=.5)
        tables,*_=analyze(r=r);c=tables['candidate_recommendations'];self.assertEqual(c[(c.scope=='truth_full')&c.selected].shape[0],3)
    def test_constant_scores_do_not_claim_valid_rank_correlation(self):
        tables,_,_,coverage=analyze(p=predictions().assign(prediction='1'),t=truth().assign(YD_6500='1'))
        self.assertEqual(coverage[0]['prediction_unique_scores'],1)
        self.assertTrue(np.isnan(tables['recommendation_metrics'].iloc[0].spearman))
    def test_multiple_backends_are_not_mixed(self):
        p=pd.concat([predictions(),predictions().assign(backend='other')]);tables,*_=analyze(p=p)
        self.assertEqual(set(tables['recommendation_metrics'].backend),{'k','other'})


class CompositeMath(unittest.TestCase):
    def test_site_intervals_are_frozen_instead_of_reestimated_from_truth(self):
        p=predictions().assign(trait='PH_6500',prediction='230');t=truth().assign(PH_6500='270')
        z,_=pair(p,t,'P',{'PH_6500':'PH_6500'})
        r=rule_valid({'kind':'per_trait','objectives':{'PH_6500':{'direction':'target_range','unit':'cm','target_ranges_by_site':{'A':[220,240]}}}})
        s,*_=scored(z,r);self.assertEqual(set(s.truth_score),{-30.})
        r['objectives']['PH_6500']['target_ranges_by_site']={'B':[220,240]}
        with self.assertRaisesRegex(ValueError,'缺少地点'):scored(z,r)
    def test_conflicting_height_units_and_mixed_density_are_not_silently_combined(self):
        for specs in [
            [dict(trait='PH_6500',unit='cm'),dict(trait='EH_6500',unit='m'),dict(trait='EH_PH_6500')],
            [dict(trait='YD_6500'),dict(trait='YD_5000')]]:
            n=len(specs)
            for s in specs:s.update(direction='higher',weight=1/n,normalization='prediction_minmax')
            with self.assertRaises(ValueError):rule_valid({'kind':'composite','components':specs})
    def test_true_values_use_prediction_scale_not_their_own_minmax(self):
        r=rule_valid({'kind':'composite','components':[{'trait':'YD_6500','direction':'higher','weight':1.,'normalization':'prediction_minmax'}],'top_n':2})
        paired,_=pair(predictions(),truth().assign(YD_6500=[str(i+100) for i in range(6)]),'P',{'YD_6500':'YD_6500'})
        s,trans,_,_=scored(paired,r)
        self.assertEqual(trans[0]['utility_bounds'],[1.,6.]);self.assertGreater(s.truth_score.min(),1.)
    def test_composite_missing_weight_range_or_nonunit_weight_sum_not_guessed(self):
        for s in [dict(trait='PH_6500',direction='target_range',weight=1.,normalization='prediction_minmax'),dict(trait='YD_6500',direction='higher',weight=.5,normalization='prediction_minmax')]:
            with self.assertRaises(ValueError):rule_valid({'kind':'composite','components':[s]})
    def test_ear_ratio_needs_matching_valid_ph_and_confirmed_units(self):
        p=pd.concat([predictions().assign(trait='EH_6500',prediction='100'),predictions().assign(trait='PH_6500',prediction='250')],ignore_index=True)
        t=truth().assign(EH_6500='90',PH_6500='250')
        z,_=pair(p,t,'P',{'PH_6500':'PH_6500','EH_6500':'EH_6500'})
        r=rule_valid({'kind':'per_trait','objectives':{'EH_PH_6500':{'direction':'lower'}},'height_units_equal':True})
        scores,*_=scored(z,r);self.assertAlmostEqual(scores.iloc[0].truth_score,-.36)
        r['height_units_equal']=False
        with self.assertRaisesRegex(ValueError,'同单位'):scored(z,r)
    def test_equal_site_aggregation_requires_full_site_coverage(self):
        p=pd.concat([predictions(),predictions().assign(site='B')]);t=pd.concat([truth(),truth().assign(site='B')]);t=t[~((t.site=='B')&(t.offspring_id=='005'))]
        r=rule();r.update(aggregation='equal_sites',sites=['A','B'])
        tables,*_=analyze(p=p,t=t,r=r)
        c=tables['candidate_recommendations'];full=c[(c.site=='ALL_EQUAL')&(c.scope=='truth_full')]
        self.assertNotIn('005',set(full.offspring_id))


class Service(unittest.TestCase):
    def test_chat_tool_dispatch_and_checkpoint_restore_actual_report(self):
        from decision.chat_activity import Activity
        from decision import request_events
        from decision.chat_runtime import execute
        activity=Activity(self.base,self.ident)
        try:
            request_events.initialize(self.root,self.state,self.base)
            args={'data_id':self.data['data_id'],'run':self.target.name,'mode':'truth_only'}
            a=execute(self.root,self.state,self.base,'compare_parent_recommendations',args,{},[])
            self.state.pop('parent_validation',None)
            b=execute(self.root,self.state,self.base,'compare_parent_recommendations',args,{},[])
            self.assertEqual(a['report'],b['report']);self.assertEqual(self.state['parent_validation']['mode'],'truth_only')
        finally:activity.finish()
    def upload(self,rows):
        from test_v36 import Workspace
        return Workspace.upload(self,rows)
    def setUp(self):
        from test_v36 import Workspace
        Workspace.setUp(self)
        from decision.chat_files import store_upload
        from decision.data_assets import save
        (self.target/'results/08_prediction/selection/breeding_objectives.json').write_text(json.dumps({'objectives':{'YD_6500':{'direction':'higher','status':'ready','unit':'g'}}}))
        parent={r['offspring_id']:r for r in self.parents}
        stream=io.BytesIO(('batch\tsite\toffspring_id\tfemale_id\tmale_id\tYD_6500\n'+''.join('raw_2024\t'+site+'\tP'+str(i)+'\t'+parent['P'+str(i)]['female_id']+'\t'+parent['P'+str(i)]['male_id']+'\t'+str(700+i)+'\n' for site in ['YaL','AnY'] for i in range(320))).encode());stream.name='truth.tsv'
        key=store_upload(stream,self.base,self.ident,self.state)
        self.data=save(self.root,self.state,self.base,{'name':'真实值','file':key,'batch':'P','usage':'evaluation'})['data_asset']
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def test_actual_formal_report_outputs_both_parent_lists_and_preserves_sources(self):
        from decision.parent_validation_service import generate
        before={str(p.relative_to(self.target)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.target.rglob('*') if p.is_file()}
        with patch('subprocess.Popen',side_effect=AssertionError('must not train')):
            result=generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':self.target.name})
        self.assertEqual(result['report_kind'],'parent_recommendation_validation')
        folder=(self.target/result['report']).parent
        self.assertTrue((folder/'parent_differences.tsv').is_file());self.assertTrue((folder/'truth_measurements.tsv').is_file())
        for rel,sha in before.items():self.assertEqual(hashlib.sha256((self.target/rel).read_bytes()).hexdigest(),sha)
        again=generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':self.target.name});self.assertTrue(again['reused'])
    def test_truth_only_is_another_version_with_only_observed_recommendations(self):
        from decision.parent_validation_service import generate
        r=generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':self.target.name,'mode':'truth_only'})
        self.assertTrue((self.target/r['report']).is_file());self.assertFalse((self.target/r['report']).with_name('parent_differences.tsv').exists())
    def test_wrong_run_and_missing_original_composite_rule_ask_specific_question(self):
        from decision.parent_validation_service import generate
        with self.assertRaisesRegex(ValueError,'本会话'):generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':'other'})
        r=generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':self.target.name,'require_composite':True})
        self.assertIn('综合评分',str(r['needs_information']));self.assertNotIn('report',r)
    def test_no_original_rule_does_not_turn_same_recommendation_into_new_procedure(self):
        from decision.parent_validation_service import generate
        (self.target/'results/08_prediction/selection/breeding_objectives.json').unlink()
        r=generate(self.root,self.state,self.base,{'data_id':self.data['data_id'],'run':self.target.name})
        self.assertNotIn('report',r);self.assertIn('原脚本',str(r['needs_information']))
    def test_routine_permission_and_schema_entrypoint_available(self):
        from decision.agent_tools import validate
        from decision.action_permissions import decision
        from decision.request_events import ENTRYPOINTS
        validate('compare_parent_recommendations',{'data_id':self.data['data_id']})
        self.assertIn('compare_parent_recommendations',ENTRYPOINTS)
        self.assertEqual(decision(self.base,self.state,'请用真实表型推荐亲本并比较','compare_parent_recommendations',{'mode':'compare'},read_only=False)['decision'],'allow')


class GoalAndPlot(unittest.TestCase):
    def test_latest_truth_only_narrowing_is_applied_before_permission_check(self):
        from decision.agent_loop import run
        from decision.agent_task import Task
        from test_v3814_breeding import call
        question='只按真实表型推荐亲本，我自己对比，你不用对比了'
        task=Task(question,{},lambda:None)
        replies=iter([{'tool_calls':[call('compare_parent_recommendations',{'data_id':'a'*32,'mode':'compare'})]},{'content':'已生成真实值推荐'}])
        calls=[]
        def permission(name,args):
            self.assertEqual(args['mode'],'truth_only');return {'decision':'allow'}
        def execute(name,args):
            calls.append(args);return {'report':'results/parent_validation_report.md','report_kind':'parent_recommendation_validation','mode':args['mode']}
        with patch('decision.agent_loop.time.monotonic',return_value=0):
            answer,trace=run([],lambda *_:next(replies),execute,lambda:None,task=task,authorize=permission)
        self.assertEqual(len(calls),1);self.assertTrue(task.satisfied())
    def test_request_to_compare_after_real_recommendation_is_not_truth_only(self):
        from decision.parent_validation_intent import truth_only
        self.assertFalse(truth_only('只按真实表型推荐亲本并对比预测推荐是否一致'))
        self.assertTrue(truth_only('只评价真实值的结果，我自己对比，你不用对比了'))
    def test_description_or_standard_prediction_evaluation_does_not_complete_parent_goal(self):
        from decision.agent_task import Task
        task=Task('请按测试集真实表型重新推荐亲本，比较预测推荐与真实推荐是否一致',{},lambda:None)
        self.assertEqual(task.mode,'report')
        task.observe('code_status',{'job_id':'a'*32,'state':'completed','artifacts':[{'path':'boxplot.png'}]})
        self.assertFalse(task.satisfied())
        task.observe('compare_parent_recommendations',{'report':'results/parent_validation_report.md','report_kind':'parent_recommendation_validation','mode':'compare'})
        self.assertTrue(task.satisfied())
    def test_narrowed_truth_only_request_forces_mode(self):
        from decision.agent_task import Task
        task=Task('只按真实表型推荐亲本，我自己对比，你不用对比了',{},lambda:None)
        self.assertEqual(task.prepare_call('compare_parent_recommendations',{'data_id':'a'*32,'mode':'compare'})['mode'],'truth_only')
    def test_new_matplotlib_accepts_saved_legacy_labels_without_editing_script(self):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        from decision.python_plot_runner import install_boxplot_compat
        from matplotlib.axes import Axes
        original=Axes.boxplot
        try:
            install_boxplot_compat();fig,ax=plt.subplots();ax.boxplot([[1,2,3],[4,5,6]],labels=['A','B'])
            self.assertEqual([x.get_text() for x in ax.get_xticklabels()],['A','B']);plt.close(fig)
        finally:Axes.boxplot=original
    def test_generic_evaluation_filters_training_rows_before_year_check(self):
        from decision.evaluation_script import evaluate
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);prediction=pd.concat([predictions(),predictions().assign(batch='T',year='2023')]);prediction.to_csv(root/'p.tsv',sep='\t',index=False)
            truth().to_csv(root/'t.tsv',sep='\t',index=False)
            r=evaluate({'prediction_file':'p.tsv','truth_file':'t.tsv','batch':'P','sample_year':2024,'truth_columns':{'YD_6500':'YD_6500'}},root,root/'out')
            self.assertEqual(r['ignored_prediction_rows_other_batches'],6)


if __name__=='__main__':unittest.main()
