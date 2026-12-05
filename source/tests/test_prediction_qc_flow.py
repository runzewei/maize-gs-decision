"""Prediction uses QC outputs and keeps external target labels out of imputation."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

MODULE = Path(__file__).resolve().parents[1] / 'pipeline/scripts/08_prediction'
sys.path.insert(0, str(MODULE))
import core


class PredictionQcFlowTest(unittest.TestCase):
    def test_qc_paths_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            batch = '2023'
            vcf = root / f'results/01_genotype_qc/common_filtered/{batch}.filtered.vcf.gz'
            phenotype = root / f'results/04_phenotype_qc/processed/{batch}.observed.tsv'
            for file in (vcf, phenotype,
                         root / 'results/01_genotype_qc/common_filtered/filter_summary.json',
                         root / 'results/04_phenotype_qc/tables/imputation_summary.tsv',
                         root / 'results/05_environment_qc/tables/environment_file_audit.tsv'):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('ok')
            (root / '00_input/environment/daily/2023').mkdir(parents=True)
            weather = root / '00_input/environment/daily/2023/weather_{site}.csv'
            config = {'root':str(root),'out':str(root/'results/08_prediction'),
                      'input_policy':'qc_outputs_v1',
                      'batches':{batch:{'vcf':str(vcf),'phenotype':str(phenotype),'weather_pattern':str(weather)}}}
            core.validate_input_paths(config)
            config['batches'][batch]['vcf'] = str(root/'00_input/raw.vcf.gz')
            with self.assertRaisesRegex(ValueError, '质控结果'):
                core.validate_input_paths(config)

    def test_auxiliary_imputer_is_train_only_and_target_blind(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rng = np.random.default_rng(12)
            n = 32
            genotype = rng.binomial(2, .4, size=(n, 24)).astype(float)
            low = genotype[:, 0] + rng.normal(0, .1, n)
            low[[2, 6, 25, 30]] = np.nan
            high = rng.normal(size=n)
            ph = pd.DataFrame({'YD_5000':low,'YD_6500':high,'PH_5000':rng.normal(size=n)})
            d = {'M':genotype,'idx':np.arange(n),'E':rng.normal(size=(n, 4)),'ph':ph}
            config = {'root':str(root),'out':str(root/'results/08_prediction'),'train_batch':'2023','seed':42}
            state = core.train_auxiliary_imputer(config, {'2023':d}, np.arange(24), 'YD_6500', 'repeat_01')
            first = core.complete_auxiliary(d,np.arange(n),state)['ph']['YD_5000'].to_numpy()
            changed = dict(d,ph=ph.assign(YD_6500=rng.normal(size=n)*1000))
            second = core.complete_auxiliary(changed,np.arange(n),state)['ph']['YD_5000'].to_numpy()
            np.testing.assert_array_equal(first,second)
            self.assertTrue(np.isfinite(first[[2,6,25,30]]).all())
            np.testing.assert_array_equal(first[np.isfinite(low)],low[np.isfinite(low)])
            self.assertEqual(state['train_missing'],2)


if __name__ == '__main__':
    unittest.main()
