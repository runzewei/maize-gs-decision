"""Plot selection preserves non-significant results and KEGG pathway labels."""
import unittest
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

from decision.enrichment_plot import select_plot_terms


class EnrichmentPlotSelection(unittest.TestCase):
    def test_annotation_script_finds_plotter_outside_project_directory(self):
        script = Path(__file__).resolve().parents[1] / 'pipeline/scripts/08_prediction/09_annotate_genes.py'
        command = (
            'import runpy; '
            f'runpy.run_path({str(script)!r}, run_name="annotation_import_test"); '
            'from decision.enrichment_plot import plot_bytes'
        )
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run([sys.executable, '-c', command], cwd=cwd,
                                    env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_go_keeps_best_nominal_terms_when_none_pass_fdr(self):
        frame = pd.DataFrame({
            'term_id': ['GO:0000001', 'GO:0000002'],
            'term_name': ['first term', 'second term'],
            'p_value': [.02, .01], 'fdr_bh': [.4, .3],
            'foreground_hits': [2, 3], 'foreground_annotated': [20, 20],
        })
        selected = select_plot_terms(frame, 'GO')
        self.assertEqual(selected['term_id'].tolist(), ['GO:0000002', 'GO:0000001'])

    def test_kegg_plots_pathways_and_keeps_ko_in_table(self):
        frame = pd.DataFrame({
            'term_id': ['K13051', 'ko00190'],
            'term_name': ['', 'Oxidative phosphorylation'],
            'p_value': [.001, .03], 'fdr_bh': [.2, .06],
            'foreground_hits': [2, 7], 'foreground_annotated': [96, 96],
        })
        selected = select_plot_terms(frame, 'KEGG')
        self.assertEqual(selected['term_id'].tolist(), ['ko00190'])
        self.assertEqual(len(frame), 2)
