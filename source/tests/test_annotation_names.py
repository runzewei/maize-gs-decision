"""eggNOG table names should reach GO/KEGG enrichment labels."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

try:
    import pandas as pd
except ImportError:
    pd = None

SCRIPT = Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/09_annotate_genes.py'


@unittest.skipUnless(pd is not None, 'pandas is required for annotation-table parsing')
class AnnotationNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('maize_annotation_names_test', SCRIPT)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_source_names_flow_to_plot_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            go = root/'go.tsv'
            go.write_text('GeneID\tTermID\tTermName\tOntology\n'
                          'g1\tGO:0006417\tregulation of translation\tBP\n', encoding='utf-8')
            kegg = root/'kegg.tsv'
            kegg.write_text('GeneID\tKO\tPathwayID\tPathwayName\n'
                             'g1\tK13648\tko00520\tAmino sugar and nucleotide sugar metabolism\n'
                             'g1\tK13648\tko01100\tMetabolic pathways\n', encoding='utf-8')
            go_names, kegg_names = {}, {}
            ko_pathways = {}
            go_map = self.module.read_functional_map(go, 'GO', go_names)
            kegg_map = self.module.read_functional_map(kegg, 'KEGG', kegg_names, ko_pathways)
            self.assertEqual(go_map['g1'], {'GO:0006417'})
            self.assertEqual(kegg_map['g1'], {'K13648', 'ko00520', 'ko01100'})
            self.assertEqual(go_names['GO:0006417'], 'regulation of translation')
            self.assertEqual(kegg_names['ko00520'], 'Amino sugar and nucleotide sugar metabolism')
            self.assertEqual(len(ko_pathways['K13648']), 2)
            go_result = self.module.decorate_enrichment_terms(pd.DataFrame({'term':['GO:0006417']}), 'GO', go_names)
            kegg_result = self.module.decorate_enrichment_terms(
                pd.DataFrame({'term':['K13648','ko00520']}), 'KEGG', kegg_names, ko_pathways)
            self.assertEqual(go_result.loc[0,'term_display'], 'GO:0006417 | regulation of translation')
            self.assertEqual(kegg_result.loc[1,'term_display'],
                             'ko00520 | Amino sugar and nucleotide sugar metabolism')
            self.assertIn('ko00520: Amino sugar and nucleotide sugar metabolism',
                          kegg_result.loc[0,'linked_pathways'])
            self.assertIn('ko01100: Metabolic pathways', kegg_result.loc[0,'term_display'])
            self.assertEqual(kegg_result.loc[0,'term_name'], '')
            self.assertNotIn('名称未提供', ''.join(go_result['term_display'])+''.join(kegg_result['term_display']))
