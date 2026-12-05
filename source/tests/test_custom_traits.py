import csv
import json
import tempfile
import unittest
from pathlib import Path
from decision.uploads import register_cohort, phenotype_fields, WEATHER_COLUMNS
from decision.traits import register_definition, describe
from pipeline.selection import inventory


class CustomTraitsTests(unittest.TestCase):
    def fixtures(self, root):
        vcf = root/'source.vcf'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\ta\tb\tc\td\te\n'
                       '1\t1\ts1\tA\tT\t.\t.\t.\tGT\t0/0\t0/1\t1/1\t0/0\t0/1\n')
        pheno = root/'phenotype.tsv'
        pheno.write_text('offspring_id\tsite\tfemale_id\tmale_id\tTKW\tFlowering_days\tASI_7500\n'+
                         ''.join(f'{s}\tS1\tF\tM\t{i+1}\t{i+60}\t{i+2}\n' for i,s in enumerate('abcde')))
        weather = root/'weather_2026_S1.csv'
        fields = ['YYYYMMDD']+sorted(WEATHER_COLUMNS-{'YYYYMMDD'})
        weather.write_text(','.join(fields)+'\n'+','.join(['20260101']+['1']*(len(fields)-1))+'\n')
        return vcf, pheno, weather

    def test_auto_register_discover_and_inherit_custom_traits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vcf, pheno, weather = self.fixtures(root)
            self.assertEqual(phenotype_fields(pheno), ['TKW','Flowering_days','ASI_7500'])
            register_cohort(root, '2026_train', 'train', vcf, pheno, [weather], [])
            cohorts = inventory(root)
            self.assertEqual(cohorts['2026_train']['traits'], ['ASI_7500','Flowering_days','TKW'])
            prediction = root/'prediction.vcf'
            prediction.write_text(vcf.read_text().replace('\ta\tb\tc\td\te\n', '\tf\tg\th\ti\tj\n'))
            register_cohort(root, '2026_predict', 'predict', prediction, None, [], [], train_batch='2026_train')
            self.assertEqual(inventory(root)['2026_predict']['traits'], cohorts['2026_train']['traits'])
            with (root/'00_input/phenotype/2026_predict/phenotype_raw.tsv').open() as stream:
                self.assertEqual(next(csv.DictReader(stream, delimiter='\t'))['TKW'], 'NA')

    def test_custom_full_names_and_optional_density(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            register_definition(root, 'TKW', unit='g', method='实测', direction='higher', name_zh='千粒重')
            self.assertEqual(describe('TKW', root)['name_zh'], '千粒重')
            self.assertIsNone(describe('TKW', root)['density'])
            self.assertEqual(describe('ASI_7500', root)['density'], 7500)
            with self.assertRaises(ValueError):
                register_definition(root, 'site', unit='g', method='', direction='higher')

    def test_metadata_and_categorical_columns_are_not_auto_traits(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'data.tsv'
            source.write_text('year\tbatch\tsite\toffspring_id\tgroup\tTKW\n2026\tx\tS1\ta\tcontrol\t30\n')
            self.assertEqual(phenotype_fields(source), ['TKW'])


if __name__ == '__main__':
    unittest.main()
