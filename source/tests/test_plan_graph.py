"""The planning graph must persist review gates without ever launching a job."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decision.plan_graph import start, resume, inspect


COHORTS = {
    '2023': {'role': 'train', 'traits': ['YD_6500'], 'sites': ['YaL'],
             'reference_version': 'v3', 'weather_pattern': 'weather_2023'},
    '2024': {'role': 'predict', 'traits': ['YD_6500'], 'sites': ['YaL'],
             'reference_version': 'v3', 'aligned_train_batch': '2023',
             'weather_pattern': 'weather_2024'},
}
REQUEST = '用 2023 训练，预测 2024 的 YD_6500，推荐前 20 名'


class PlanningGraphTest(unittest.TestCase):
    def test_each_step_is_reviewed_and_survives_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            thread = start(root, REQUEST, COHORTS, ['01_genotype_qc', '08_prediction'], None, 'zh', None)
            for number in range(1, 5):
                state = inspect(root, thread)
                self.assertTrue(state['awaiting_review'])
                self.assertEqual(len(state['steps']), number)
                self.assertFalse(state['finished'])
                resume(root, thread, True, None)
            final = inspect(root, thread)
            self.assertTrue(final['finished'])
            self.assertEqual(final['plan']['train_batch'], '2023')
            self.assertEqual(final['plan']['prediction_batches'], ['2024'])
            self.assertEqual((root/'.maizegs_conversations/planner_steps.sqlite3').stat().st_mode & 0o777, 0o600)

    def test_rejection_stops_before_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            thread = start(root, REQUEST, COHORTS, ['01_genotype_qc'], None, 'zh', None)
            resume(root, thread, False, None)
            self.assertTrue(inspect(root, thread)['cancelled'])
            self.assertIsNone(inspect(root, thread)['plan'])

    def test_invalid_model_tool_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {'base_url': 'https://example.invalid', 'model': 'test', 'api_key': 'secret'}
            with patch('decision.plan_graph._chat_request', return_value='{"tool":"run_shell"}'):
                thread = start(Path(directory), REQUEST, COHORTS, ['01_genotype_qc'], None, 'zh', config)
            state = inspect(Path(directory), thread)
            self.assertEqual(state['steps'][0]['tool'], 'cohort_inventory')
            self.assertNotIn('secret', str(state))
            self.assertNotIn(b'secret', (Path(directory)/'.maizegs_conversations/planner_steps.sqlite3').read_bytes())


if __name__ == '__main__':
    unittest.main()
