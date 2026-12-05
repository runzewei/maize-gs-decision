"""Completed GWAS results retain site and trait identity through annotation."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

try:
    import pandas as pd
except ImportError:
    pd = None


@unittest.skipUnless(pd is not None, 'pandas is required')
class GwasSiteEvidenceTest(unittest.TestCase):
    def test_bonferroni_hits_do_not_leak_between_sites(self):
        script = Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/09_annotate_genes.py'
        spec = importlib.util.spec_from_file_location('maize_gwas_site_test', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root/'results/08_prediction/explanation/gene_annotation'
            output.mkdir(parents=True)
            source = root/'results/07_gwas/associations/2024_v1/YaL/YD_6500'
            source.mkdir(parents=True)
            (source/'FarmCPU.tsv').write_text(
                'SNP\tP_value\nchr1:100\t0.001\nchr1:200\t0.01\nchr1:300\t0.8\n')
            mapped = {
                'chr1:100': [{'gene_id':'g1','gene_name':'Flowering','relation':'intragenic','distance_bp':0}],
                'chr1:200': [{'gene_id':'g2','gene_name':'Other','relation':'upstream','distance_bp':100}],
                'chr1:300': [{'gene_id':'g3','gene_name':'Background','relation':'intragenic','distance_bp':0}],
            }
            counts = module.write_gwas_site_evidence(
                root, output, [{'Batch':'2024_v1','Location':'YaL','Trait':'YD_6500','Model':'FarmCPU'}],
                mapped, {'g1':{'GO:1'},'g2':{'GO:1'},'g3':{'GO:2'}}, {},
                {'GO:1':'flowering'}, {}, {}, 10000, 1)
            self.assertEqual(counts['gwas_tests'], 1)
            hits = pd.read_csv(output/'gwas_site_snp_gene_annotation.tsv', sep='\t')
            self.assertEqual(set(hits.marker), {'chr1:100','chr1:200'})
            self.assertEqual(set(hits.site), {'YaL'})
            genes = pd.read_csv(output/'gwas_site_gene_summary.tsv', sep='\t')
            self.assertEqual(set(genes.gene_id), {'g1','g2'})
            go = pd.read_csv(output/'gwas_site_go_enrichment.tsv', sep='\t')
            self.assertEqual(go.iloc[0].term_name, 'flowering')


if __name__ == '__main__':
    unittest.main()
