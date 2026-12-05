"""Phenotype strings become audited NA; identities and malformed rows stay strict."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from pipeline.phenotype_values import parse_phenotype
from decision.uploads import normalize_phenotype, phenotype_fields, register_cohort
from tests import test_custom_traits as custom_traits


class PhenotypeMissingTests(unittest.TestCase):
    def test_arbitrary_text_excel_errors_and_nonfinite_values_become_na(self):
        for value in ('#DIV/0!','#VALUE!','#N/A','未记录','abc','15cm','15%','--','',None,'NA','NaN','Inf','-Infinity','1e999'):
            with self.subTest(value=value):
                self.assertEqual(parse_phenotype(value)[0],'NA')
        for value, expected in [('0','0'),(' 0 ','0'),('-2.5','-2.5'),('1e-3','1e-3'),('1,234.5','1234.5')]:
            self.assertEqual(parse_phenotype(value),(expected,'numeric'))

    def table(self, root):
        source=root/'input.tsv'
        source.write_text('offspring_id\tsite\tfemale_id\tmale_id\tHWG_5000\tCustom_trait\tAllMissing_6500\tgroup\n'
                          'a\tS1\tF\tM\t#DIV/0!\t1\t--\tcontrol\n'
                          'b\tS1\tF\tM\t0\t未知字符串\t#VALUE!\ttreated\n'
                          'c\tS1\tF\tM\t2.5\t3\tNA\tcontrol\n'
                          'd\tS1\tF\tM\t未测\t4\t\ttreated\n'
                          'e\tS1\tF\tM\tInf\t5\tNaN\tcontrol\n')
        return source

    def test_discovery_keeps_partially_numeric_and_all_missing_density_traits(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=self.table(Path(tmp))
            self.assertEqual(phenotype_fields(source),['HWG_5000','Custom_trait','AllMissing_6500'])

    def test_normalization_preserves_zero_and_records_original_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.table(root);before=source.read_bytes();out=root/'normalized.tsv'
            traits=phenotype_fields(source)
            self.assertEqual(normalize_phenotype(source,out,'2026_train','train',traits,list('abcde')),['S1'])
            with out.open() as stream:rows=list(csv.DictReader(stream,delimiter='\t'))
            self.assertEqual([row['HWG_5000'] for row in rows],['NA','0','2.5','NA','NA'])
            self.assertEqual(rows[1]['Custom_trait'],'NA')
            self.assertTrue(all(row['AllMissing_6500']=='NA' for row in rows))
            self.assertEqual(source.read_bytes(),before)
            summary=json.loads((root/'phenotype_import_summary.json').read_text())
            self.assertEqual(summary['all_missing_traits'],['AllMissing_6500'])
            self.assertEqual(summary['coerced_values'],4)
            with (root/'phenotype_missing_values.tsv').open() as stream:audit=list(csv.DictReader(stream,delimiter='\t'))
            match=next(row for row in audit if row['trait']=='HWG_5000' and row['offspring_id']=='a')
            self.assertEqual(match['raw_value'],'#DIV/0!');self.assertEqual(match['row_in_input'],'2')

    def test_registration_saves_exact_uploaded_bytes_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            vcf, _, weather=custom_traits.CustomTraitsTests().fixtures(root)
            source=self.table(root)
            audit=register_cohort(root,'2026_train','train',vcf,source,[weather],[])
            folder=root/'00_input/phenotype/2026_train'
            self.assertEqual((folder/audit['original_phenotype']).read_bytes(),source.read_bytes())
            self.assertTrue((folder/'phenotype_missing_values.tsv').is_file())
            self.assertEqual(audit['phenotype_import']['coerced_values'],4)

    def test_all_selected_traits_missing_and_bad_identity_still_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.table(root)
            with self.assertRaisesRegex(ValueError,'全部缺失'):
                normalize_phenotype(source,root/'out.tsv','2026_train','train',['AllMissing_6500'],list('abcde'))
            # A missing/invalid sample identity is never converted to an NA observation.
            source.write_text(source.read_text().replace('a\tS1','outside\tS1'))
            with self.assertRaisesRegex(ValueError,'不在 VCF'):
                normalize_phenotype(source,root/'out.tsv','2026_train','train',['HWG_5000'],list('abcde'))

    def test_malformed_row_is_not_silently_coerced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.table(root)
            source.write_text(source.read_text()+'f\tS1\tF\tM\t1\t2\tNA\tcontrol\textra\n')
            with self.assertRaisesRegex(ValueError,'列数'):
                normalize_phenotype(source,root/'out.tsv','2026_train','train',['HWG_5000'],list('abcdef'))


if __name__ == '__main__':unittest.main()
