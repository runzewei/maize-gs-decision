"""Check that rejected lines are evaluated as a lower tail, not all called bad."""
import importlib.util
import sys
import unittest
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parents[1] / 'pipeline/scripts/08_prediction'


class TailMetrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPT_DIR))
        spec = importlib.util.spec_from_file_location('maize_prediction_metrics', SCRIPT_DIR/'core.py')
        cls.core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.core)

    def test_bottom_tail_and_nonselected_median(self):
        observed = np.arange(1, 11, dtype=float)
        predicted = observed.copy()
        result = self.core.metric(observed, predicted, np.array([f'line{i}' for i in range(10)]))
        self.assertEqual(result['top20_recall'], 1)
        self.assertEqual(result['bottom20_recall'], 1)
        self.assertEqual(result['selected_top20_observed_median'], 9.5)
        self.assertEqual(result['non_top20_observed_median'], 4.5)
        self.assertNotEqual(result['non_top20_observed_median'], 1.5)


if __name__ == '__main__':
    unittest.main()
