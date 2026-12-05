"""Run prediction stages on synthetic QC outputs with no external target labels."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd


SOURCE = Path(__file__).resolve().parents[1] / 'source'
MODULE = SOURCE / 'pipeline/scripts/08_prediction'


def main():
    fixture = MODULE / 'tests/smoke_test.py'
    fixture_setup = fixture.read_text().split("for step in ('01_prepare_data.py'", 1)[0]
    with tempfile.TemporaryDirectory(prefix='maizegs-no-targets-') as folder:
        root = Path(folder)
        original_args = sys.argv
        try:
            sys.argv = [str(fixture), str(root)]
            namespace = {'__file__': str(fixture)}
            exec(compile(fixture_setup, str(fixture), 'exec'), namespace)
        finally:
            sys.argv = original_args
        config = namespace['c']
        config.update(models=['G', 'GD'], traits=['YD_6500', 'PH_6500'],
                      models_by_trait={'YD_6500': ['G', 'GD'], 'PH_6500': ['G']},
                      weather_mode='genotype_only', auxiliary_policy='observed_only',
                      prior_variants=None)
        for batch, metadata in config['batches'].items():
            frame = pd.read_csv(metadata['phenotype'], sep='\t')
            if batch == config['train_batch']:
                frame['PH_6500'] = frame['YD_6500'] * 4 + 30
            else:
                # The prediction table contains auxiliary observations only.
                frame = frame.drop(columns='YD_6500')
            frame.to_csv(metadata['phenotype'], sep='\t', index=False)
        (root/'config.json').write_text(json.dumps(config))
        (root/'selection.json').write_text(json.dumps({
            key: config[key] for key in ('train_batch', 'prediction_batches', 'traits')
        }))
        env = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
        for step in ('01_prepare_data.py', '02_split_2023_cv.py', '03_train_models.py',
                     '04_predict.py', '05_evaluate.py', '06_selection.py', '07_plot_results.py',
                     '08_explain.py'):
            subprocess.run([sys.executable, str(MODULE / step), folder,
                            '--config', str(root/'config.json')], env=env, check=True)
        output = root / 'results/08_prediction'
        predictions = pd.read_csv(output/'predictions/predictions_all.tsv', sep='\t')
        external = predictions[predictions.batch != config['train_batch']]
        assert len(external) == 539 and np.isfinite(external.prediction).all()
        assert external.observed.isna().all()
        assert set(zip(external.trait, external.model)) == {
            ('YD_6500', 'G'), ('YD_6500', 'GD'), ('PH_6500', 'G')
        }
        assert pd.read_csv(output/'evaluation/external_prediction_metrics.tsv', sep='\t').empty
        assert not pd.read_csv(output/'evaluation/train_cv_metrics.tsv', sep='\t').empty
        print('PASS: 539 finite external predictions across the 3 approved combinations, empty external evaluation, valid training CV.')


if __name__ == '__main__':
    main()
