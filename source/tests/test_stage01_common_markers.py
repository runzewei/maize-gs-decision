"""Exercise stage 01 with custom training panels and transactional failures."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'pipeline/scripts/01_genotype_qc/01_apply_train_marker_mask.py'


def vcf(path, positions):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, 'wt') as stream:
        stream.write('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tsample\n')
        for pos in positions:
            call = '1/1' if pos % 2 == 0 else '0/0'
            stream.write(f'1\t{pos}\ts{pos}\tA\tG\t.\tPASS\t.\tGT\t{call}\n')


class CommonMarkerTests(unittest.TestCase):
    def run_case(self, root, prediction):
        vcf(root / 'qc.vcf.gz', [1, 2, 3])
        vcf(root / 'inputs/train/genotype.vcf.gz', [1, 2, 3])
        vcf(root / 'inputs/predict/genotype.vcf.gz', prediction)
        return subprocess.run([
            sys.executable, str(SCRIPT), '--filtered-train', str(root / 'qc.vcf.gz'),
            '--input-root', str(root / 'inputs'), '--output-root', str(root / 'output'),
            '--train-batch', 'train', '--batches', 'train', 'predict',
        ], capture_output=True, text=True)

    def test_custom_panel_uses_exact_common_markers(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            result = self.run_case(root, [2, 3, 4])
            self.assertEqual(result.returncode, 0, result.stderr)
            for batch in ['train', 'predict']:
                with gzip.open(root / f'output/{batch}.filtered.vcf.gz', 'rt') as stream:
                    positions = [line.split('\t')[1] for line in stream if not line.startswith('#')]
                self.assertEqual(positions, ['2', '3'])
            audit = json.loads((root / 'output/filter_summary.json').read_text())['marker_alignment']
            self.assertEqual(audit['training_qc_markers'], 3)
            self.assertEqual(audit['common_markers'], 2)
            self.assertEqual(audit['excluded_nonshared_training_markers'], 1)

    def test_duplicate_selected_marker_fails_before_publication(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            result = self.run_case(root, [2, 2, 3])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Duplicate retained marker', result.stderr)
            self.assertFalse((root / 'output/filter_summary.json').exists())
            self.assertFalse((root / 'output/train.filtered.vcf.gz').exists())

    def test_prediction_reordered_without_changing_variant_records(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            result = self.run_case(root, [3, 4, 2])
            self.assertEqual(result.returncode, 0, result.stderr)
            with gzip.open(root / 'inputs/predict/genotype.vcf.gz', 'rt') as stream:
                original = {line.split('\t')[1]: line for line in stream if not line.startswith('#')}
            with gzip.open(root / 'output/predict.filtered.vcf.gz', 'rt') as stream:
                actual = [line for line in stream if not line.startswith('#')]
            self.assertEqual(actual, [original['2'], original['3']])
            audit = json.loads((root / 'output/filter_summary.json').read_text())
            self.assertTrue(audit['cohorts']['predict']['reordered_to_training'])
            self.assertFalse(audit['cohorts']['train']['reordered_to_training'])
            self.assertFalse(list((root / 'output').rglob('*.sqlite')))

    def test_empty_intersection_fails(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            result = self.run_case(root, [4, 5])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('精确共同 SNP', result.stderr)
            self.assertFalse((root / 'output/filter_summary.json').exists())


if __name__ == '__main__':
    unittest.main()
