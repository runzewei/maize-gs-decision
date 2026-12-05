import json
import tempfile
import unittest
from pathlib import Path

from decision.dashboard import command
from decision.job_control import inspect_job, reconcile_interrupted, stop_job
from pipeline.selection import run_id, validate
from pipeline.workflow import resolve_analyses, resolve_stages
from run import outputs_ready


class WorkflowAndJobTests(unittest.TestCase):
    def test_independent_goals_include_only_required_qc(self):
        self.assertEqual(resolve_analyses(['gwas']),
                         ['01_genotype_qc', '04_phenotype_qc', '07_gwas'])
        self.assertEqual(resolve_analyses(['prediction']),
                         ['01_genotype_qc', '04_phenotype_qc', '05_environment_qc',
                          '08_prediction', '09_decision_report'])
        self.assertEqual(resolve_stages(['08_prediction']), resolve_analyses(['prediction'])[:-1])
        self.assertEqual(resolve_analyses(['population_structure', 'heritability']),
                         ['01_genotype_qc', '03_population_pca', '04_phenotype_qc', '06_heritability'])

    def test_gwas_needs_no_prediction_cohort(self):
        cohorts = {'train': {'role':'train', 'traits':['YD_6500'], 'reference_version':'v3',
                             'sites':['YaL'], 'weather_pattern':'weather_{site}.csv'}}
        selection = validate(cohorts, 'train', [], ['YD_6500'], require_prediction=False)
        selection['selection_trait'] = 'YD_6500'
        self.assertIn('_to_analysis_', run_id(selection))
        args = command(Path('/project'), selection, stages=resolve_analyses(['gwas']))
        self.assertEqual(args[args.index('--predict')+1], '')
        self.assertEqual(args[args.index('--stages')+1], '01_genotype_qc,04_phenotype_qc,07_gwas')
        with self.assertRaises(ValueError):
            validate(cohorts, 'train', [], ['YD_6500'])
        self.assertEqual(validate(cohorts, 'train', [], [], require_prediction=False,
                                  require_traits=False)['traits'], [])

    def test_stale_stage_is_marked_interrupted_and_unverified_pid_cannot_be_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root/'runs/job'
            state = folder/'results/.state'
            state.mkdir(parents=True)
            (folder/'selection.json').write_text('{}')
            (folder/'ui_job.json').write_text(json.dumps({'pid':99999999, 'command':['python',str(root/'run.py'),'run']}))
            stage = state/'08_prediction.json'
            stage.write_text(json.dumps({'status':'running'}))
            self.assertFalse(inspect_job(folder)['active'])
            self.assertTrue(reconcile_interrupted(folder))
            self.assertEqual(json.loads(stage.read_text())['status'], 'interrupted')
            with self.assertRaises(RuntimeError):
                stop_job(folder)

    def test_qc_resume_requires_every_selected_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = {'batches':['train', 'predict']}
            base = root/'results/04_phenotype_qc'
            (base/'processed').mkdir(parents=True)
            (base/'tables').mkdir()
            (base/'tables/imputation_summary.tsv').write_text('batch\tcount\n')
            (base/'processed/train.observed.tsv').write_text('batch\ntrain\n')
            self.assertFalse(outputs_ready('04_phenotype_qc', root, selection))
            (base/'processed/predict.observed.tsv').write_text('batch\npredict\n')
            self.assertTrue(outputs_ready('04_phenotype_qc', root, selection))


if __name__ == '__main__':
    unittest.main()
