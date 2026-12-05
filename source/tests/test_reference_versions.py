import gzip
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from decision.biomart import enrich, packaged_crosswalk, read_delimited, normalize_coordinates, PACKAGED_BIOMART
from pipeline.reference import missing, paths
from pipeline.selection import validate
from scripts.build_reference_functional_tables import build


class ReferenceVersionTests(unittest.TestCase):
    def test_packaged_biomart_and_integer_coordinates(self):
        table = read_delimited(PACKAGED_BIOMART)
        self.assertGreater(len(table), 40000)
        self.assertIn('Gene stable ID', table)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mart.txt'
            path.write_text('Gene stable ID\tChromosome/scaffold name\tGene start (bp)\n'
                            'Zm1\t4.0\t179858033.0\n', encoding='utf-8')
            loaded = normalize_coordinates(read_delimited(path).rename(columns={
                'Chromosome/scaffold name': 'biomart_chromosome',
                'Gene start (bp)': 'biomart_start_bp'}))
            self.assertEqual(loaded.loc[0, 'biomart_chromosome'], '4')
            self.assertEqual(loaded.loc[0, 'biomart_start_bp'], '179858033')

    def test_reference_paths_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIn('B73v4', str(paths(root, 'v4')['fasta']))
            self.assertIn('B73v5', str(paths(root, 'v5')['gff3']))
            self.assertEqual(len(missing(root, 'v4')), 4)

    def test_train_and_prediction_versions_must_match(self):
        cohorts = {'train': {'traits':['YD_6500'], 'sites':['A'], 'reference_version':'v4', 'weather_pattern':'x'},
                   'predict': {'traits':['YD_6500'], 'sites':['A'], 'reference_version':'v5', 'weather_pattern':'x'}}
        with self.assertRaisesRegex(ValueError, '参考基因组版本不一致'):
            validate(cohorts, 'train', ['predict'], ['YD_6500'])

    def test_packaged_crosswalk_keeps_ambiguity(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'B73v3_to_B73v5.tsv').write_text(
                'old_a\tnew_a\nold_b\tnew_b,new_c\nold_c\tnew_d\nold_d\tnew_d\n', encoding='utf-8')
            mapping, ambiguous = packaged_crosswalk('v3', base)
            self.assertEqual(mapping.to_dict('records'), [{'source_gene_id':'old_a', 'biomart_gene_id':'new_a'}])
            self.assertEqual(ambiguous, {'old_b', 'old_c', 'old_d'})
            candidates = pd.DataFrame({'gene_id':['old_a', 'old_b']})
            biomart = pd.DataFrame({'Gene stable ID':['new_a'], 'Chromosome/scaffold name':['1'],
                                    'Gene start (bp)':['1'], 'Gene end (bp)':['2'], 'Gene name':['a'],
                                    'Strand':['+'], 'Gene description':['desc'], 'Gene type':['coding']})
            joined = enrich(candidates, pd.DataFrame(), biomart, 'NAM-5.0', mapping, 'v3', ambiguous)
            self.assertEqual(joined.loc[0, 'biomart_match_status'], 'id_crosswalk')
            self.assertEqual(joined.loc[1, 'biomart_match_status'], 'ambiguous_crosswalk')

    def test_eggnog_protein_to_gene_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            gff = base / 'genes.gff3.gz'
            with gzip.open(gff, 'wt') as stream:
                stream.write('1\t.\tgene\t1\t100\t.\t+\t.\tID=gene:Zm00001d000001\n')
            annotation = base / 'a.emapper.annotations'
            annotation.write_text(
                '#query\tGOs\tKEGG_ko\tKEGG_Pathway\n'
                'Zm00001d000001_P001\tGO:0000001\tko:K00001\tko00010\n'
                'Zm00001d000001_P002\tGO:0000002\tK00002\tmap00020\n', encoding='utf-8')
            stats = build('v4', annotation, gff, base / 'out')
            self.assertEqual(stats['matched_protein_rows'], 2)
            self.assertEqual(stats['go_genes'], 1)
            self.assertIn('GO:0000002', (base / 'out/GENE2GO_RefGen_v4.tsv').read_text())
            self.assertIn('ko00010', (base / 'out/GENE2KEGG_RefGen_v4.tsv').read_text())

    def test_v3_eggnog_names_and_accession_genes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'genes.gff3').write_text(
                '1\t.\tgene\t1\t100\t.\t+\t.\tID=gene:GRMZM2G000001\n'
                '1\t.\tgene\t200\t300\t.\t+\t.\tID=gene:AF466202.2_FG007\n', encoding='utf-8')
            (base / 'a.emapper.annotations').write_text(
                '#query\tGOs\tKEGG_ko\tKEGG_Pathway\n'
                'GRMZM2G000001\tGO:0003674\tko:K00001\tko00010,map00010\n'
                'AF466202.2_FG007\tGO:0003674\t-\t-\n', encoding='utf-8')
            (base / 'go-basic.obo').write_text(
                '[Term]\nid: GO:0003674\nname: molecular_function\n'
                'namespace: molecular_function\n', encoding='utf-8')
            (base / 'KEGG_ID_TO_NAME.tsv').write_text(
                'ko00010\tGlycolysis / Gluconeogenesis\n', encoding='utf-8')
            stats = build('v3', base / 'a.emapper.annotations', base / 'genes.gff3',
                          base / 'out', base / 'go-basic.obo', base / 'KEGG_ID_TO_NAME.tsv')
            self.assertEqual(stats['mapping_rate'], 1)
            self.assertEqual(stats['go_genes'], 2)
            self.assertEqual(stats['kegg_genes'], 1)
            self.assertIn('GO:0003674\tmolecular_function\tMF',
                          (base / 'out/GENE2GO_RefGen_v3.tsv').read_text())
            self.assertIn('ko00010\tGlycolysis / Gluconeogenesis',
                          (base / 'out/GENE2KEGG_RefGen_v3.tsv').read_text())


if __name__ == '__main__':
    unittest.main()
