"""Goal-to-plan contracts and execution safeguards for the simple workbench."""
import copy
import gzip
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decision.workspace import (create_plan,validate_plan,submit_plan,context_hash,trait_intent,
                                eligible_predictions,detect_format,plan_card)

ROOT=Path(__file__).resolve().parents[1]
COHORTS={
 'train':{'role':'train','traits':['YD_5000','YD_6500','PH_6500','TKW'],'sites':['S1'],
          'reference_version':'v3','sample_year':2023,'weather_mode':'observed','weather_pattern':'weather_train'},
 'pred':{'role':'predict','traits':['YD_5000','YD_6500','PH_6500','TKW'],'sites':['S1'],
         'reference_version':'v3','sample_year':2024,'weather_mode':'historical_scenario','aligned_train_batch':'train','weather_pattern':'weather_pred'},
}
SELECTED={'train':'train','predictions':['pred'],'traits':[],'purpose':'predict','threads':8,'top_n':20}


class Workbench(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.root=Path(self.directory.name)
        (self.root/'config').mkdir()
        (self.root/'config/traits.json').write_bytes((ROOT/'config/traits.json').read_bytes())

    def tearDown(self):
        self.directory.cleanup()

    def test_plan_checks_are_automatic_and_do_not_launch(self):
        with patch('decision.workspace.launch') as launch:
            plan=create_plan(self.root,'预测6500密度的产量，推荐前10名',COHORTS,SELECTED)
        self.assertEqual(plan['traits'],['YD_6500'])
        self.assertEqual(plan['prediction_batches'],['pred'])
        self.assertEqual(plan['top_n'],10)
        self.assertEqual(len(plan['investigation']),4)
        self.assertFalse(plan['workspace_blockers'])
        self.assertIn('历史',dict(plan_card(COHORTS,plan))['天气假设'])
        launch.assert_not_called()

    def test_ambiguous_density_requires_choice(self):
        plan=create_plan(self.root,'预测产量',COHORTS,SELECTED)
        self.assertTrue(any('密度' in issue for issue in plan['workspace_blockers']))

    def test_custom_trait_selection_and_followup_reuses_reviewed_context(self):
        selected=dict(SELECTED,traits=['TKW'])
        first=create_plan(self.root,'预测TKW',COHORTS,selected)
        second=create_plan(self.root,'改成前5名',COHORTS,selected,previous=first)
        self.assertEqual(second['traits'],['TKW'])
        self.assertEqual(second['top_n'],5)
        self.assertFalse(second['workspace_blockers'])

    def test_explicit_exclusion_and_unknown_coordinates_are_enforced(self):
        selected=dict(SELECTED,traits=['YD_6500'])
        plan=create_plan(self.root,'不要GWAS，只预测YD_6500',COHORTS,selected)
        self.assertEqual(plan['analyses'],['prediction'])
        cohorts=copy.deepcopy(COHORTS)
        for row in cohorts.values():
            row.update(analysis_mode='chip',marker_namespace='same_chip',reference_version='unverified')
        plan=create_plan(self.root,'做YD_6500的GWAS',cohorts,selected)
        self.assertTrue(plan['workspace_blockers'])
        self.assertIn('参考',plan['workspace_blockers'][0])

    def test_submission_requires_current_review_and_uses_existing_launcher(self):
        plan=create_plan(self.root,'预测YD_6500',COHORTS,SELECTED)
        changed=dict(SELECTED,predictions=[])
        with patch('decision.workspace.launch') as launch:
            with self.assertRaisesRegex(ValueError,'已改变'):
                submit_plan(self.root,plan,COHORTS,changed)
            launch.assert_not_called()
        def start(root,target,args,*unused,**kwargs):
            target.mkdir(parents=True)
            return 123
        with patch('decision.workspace.launch',side_effect=start) as launch:
            name,pid=submit_plan(self.root,plan,COHORTS,SELECTED)
        self.assertEqual(pid,123)
        self.assertIn('--stages',launch.call_args.args[2])
        self.assertEqual(json.loads((self.root/'runs'/name/'reviewed_plan.json').read_text())['traits'],['YD_6500'])

    def test_missing_candidates_block_prediction_but_not_pca(self):
        selected=dict(SELECTED,predictions=[],purpose='analyze')
        pca=create_plan(self.root,'只做PCA',COHORTS,selected)
        self.assertFalse(pca['workspace_blockers'])
        prediction=create_plan(self.root,'预测YD_6500',COHORTS,selected)
        self.assertTrue(prediction['workspace_blockers'])

    def test_prediction_compatibility_checks_coordinate_evidence_and_binding(self):
        cohorts=copy.deepcopy(COHORTS)
        cohorts['pred']['aligned_train_batch']='another_train'
        self.assertEqual(eligible_predictions(cohorts,'train'),[])

    def test_content_detection_works_with_renamed_and_compressed_files(self):
        for data,expected in [(b'rs#\talleles\tchrom\tpos\tstrand\n','hapmap'),
                              (b'##fileformat=VCFv4.2\n','vcf')]:
            for content in (data,gzip.compress(data)):
                upload=BytesIO(content)
                self.assertEqual(detect_format(upload),expected)
                self.assertEqual(upload.tell(),0)
        with self.assertRaises(ValueError):
            detect_format(BytesIO(b'not genotype data'))


if __name__=='__main__':
    unittest.main()
