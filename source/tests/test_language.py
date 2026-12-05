"""Language and plan-explanation contracts without scientific runtime dependencies."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decision.agent import ask
from decision.dashboard import STAGES
from decision.language import reply_language
from decision.planner import draft


class LanguageContracts(unittest.TestCase):
    def test_english_request_produces_english_review_plan(self):
        cohorts = {'2023': {'role': 'train', 'traits': ['YD_6500'], 'sites': ['YaL']},
                   '2023_candidates': {'role': 'predict', 'traits': ['YD_6500']}}
        plan, issues = draft('Train on 2023, predict YD_6500 for 2023_candidates and rank 20 offspring',
                             cohorts, list(STAGES), language='zh')
        self.assertEqual(plan['language'], 'en')
        self.assertEqual(plan['top_n'], 20)
        self.assertIn('### Materials', plan['explanation'])
        self.assertIn('manual', plan['explanation'].lower())
        self.assertNotIn('请指定', '\n'.join(issues))

    def test_llm_explanation_receives_validated_plan(self):
        cohorts = {'2023': {'role': 'train', 'traits': ['YD_6500']},
                   'candidates': {'role': 'predict', 'traits': ['YD_6500']}}
        config = {'base_url': 'https://example.invalid', 'model': 'test', 'api_key': 'secret'}
        response = ('{"train_batch":"2023","prediction_batches":["candidates"],'
                    '"traits":["YD_6500"],"selection_trait":"YD_6500",'
                    '"top_n":20,"from_stage":"01_genotype_qc","to_stage":"09_decision_report",'
                    '"threads":8,"title":"Test"}')
        explanation = 'Materials and methods: registered data only. ' * 4
        with patch('decision.planner._chat_request', side_effect=[response, explanation]) as mocked:
            plan, _ = draft('Train on 2023 and predict candidates YD_6500', cohorts, list(STAGES), config)
        self.assertEqual(mocked.call_count, 2)
        self.assertIn('registered data only', plan['explanation'])
        self.assertNotIn('example.invalid', plan['explanation'])

    def test_evidence_uses_question_language_without_api(self):
        self.assertEqual(reply_language('What is the run status?', 'zh'), 'en')
        with tempfile.TemporaryDirectory() as directory:
            answer = ask('What is the run status?', root=Path(directory))['answer']
        self.assertIn('No run records yet', answer)
        self.assertNotIn('尚无运行记录', answer)

    def test_compound_evidence_reads_genes_environment_and_selected_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'selection.json').write_text('{"train_batch":"2023","reference_version":"v3"}')
            gene = root/'results/08_prediction/explanation/gene_annotation/candidate_gene_summary.tsv'
            gene.parent.mkdir(parents=True)
            gene.write_text('trait\tmodel\tcomponent\tgene_id\tmax_abs_effect\ttop_snp_count\nYD_6500\tDOM\tA\tGRMZM2G001\t0.5\t1\n')
            shap = root/'results/08_prediction/explanation/2024_v1/YaL/YaL_environment_SHAP.tsv'
            shap.parent.mkdir(parents=True)
            shap.write_text('site\toffspring_id\tS5_rh_mean\nYaL\tA1\t3.2\n')
            strategy = root/'results/08_prediction/selection/cv_selected_strategy.tsv'
            strategy.parent.mkdir(parents=True)
            strategy.write_text('batch\tsite\tmodel\tbackend\tcv_mean_site_pearson\trule\n2024_v1\tYaL\tDOM\tbglr\t0.6\tCV\n')
            answer = ask('关键基因、环境因子和最优模型是什么？', root=root)['answer']
            self.assertIn('GRMZM2G001', answer)
            self.assertIn('S5_rh_mean', answer)
            self.assertIn('DOM', answer)


if __name__ == '__main__':
    unittest.main()
