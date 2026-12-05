from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import json
import unittest
import pandas as pd
from decision.field_controls import read_table,normalize,store,snapshot
from decision.parent_evidence import compare_checks
from pipeline.hapmap import convert,literal_vcf_to_hapmap
from pipeline.genotype_audit import compare_exports

class Inputs(unittest.TestCase):
    def test_excel_bom_csv_uses_real_year_header(self):
        raw='\ufeffyear,batch,site,offspring_id,female_id,male_id,YD_6500\n2023,2023,S,check,SD609,SD609,800\n'
        frame=read_table(BytesIO(raw.encode()))
        self.assertEqual(frame.iloc[0]['year'],'2023')
        self.assertEqual(len(normalize(frame,['pred'],True)),1)
    def test_numeric_year_header_whitespace_and_blank_rows(self):
        raw=' year , site ,check_name,YD_6500\n2023.0,S,SD609,800\n,,,\n'
        frame=read_table(BytesIO(raw.encode()))
        self.assertEqual(frame.iloc[0]['year'],'2023');self.assertEqual(len(frame),1)
    def test_no_year_batch_historical_is_allowed_and_marked(self):
        frame=pd.DataFrame([dict(site='S',check_name='SD609',offspring_id='control',YD_6500=800)])
        c=normalize(frame,['pred'],True,comparison_mode='historical')
        self.assertEqual(c.iloc[0].year,'');self.assertEqual(c.iloc[0].comparison_mode,'historical')
        f=pd.DataFrame([dict(batch='pred',year='2024',site='S',density=6500,trait='YD_6500',offspring_id='candidate',prediction=900,observed=float('nan'),unit=c.iloc[0].unit)])
        result=compare_checks(f,c)
        self.assertEqual(len(result),1);self.assertEqual(result.iloc[0].difference,100)
        self.assertEqual(result.iloc[0].comparison_mode,'historical')
        with self.assertRaisesRegex(ValueError,'同年比较'):normalize(frame,['pred'],True)
    def test_historical_report_remains_exploratory(self):
        from tests.test_controls_multitrait import ControlsAndTraits
        from decision.report import main
        with TemporaryDirectory() as tmp:
            root=Path(tmp);helper=ControlsAndTraits();helper.make_run(root)
            frame=helper.controls().drop(columns=['year','batch'])
            record=store(root,frame,['pred'],True,comparison_mode='historical');snapshot(root,root,record)
            main(root)
            report=(root/'results/09_decision_report/decision_report.md').read_text()
            self.assertIn('历史基准比较',report);self.assertIn('不控制年际环境差异',report)
    def test_hapmap_and_literal_vcf_registration_both_work_without_fasta(self):
        from tests.test_chip_mode import ChipModeTests
        from decision.uploads import register_cohort
        with TemporaryDirectory() as tmp:
            root=Path(tmp);fixture=ChipModeTests();source=fixture.hapmap(root)
            pheno,weather=fixture.tables(root)
            register_cohort(root,'train','train',source,pheno,[weather],[],genotype_format='hapmap',analysis_mode='chip',marker_namespace='same',coordinate_version='v3',coordinate_evidence='user-provided source coordinates')
            candidate=fixture.hapmap(root,'candidate.hmp.txt','fghij')
            folder=root/'converted';folder.mkdir();vcf=folder/'candidate.vcf.gz'
            convert(candidate,vcf,None,'unverified',analysis_mode='chip')
            audit=register_cohort(root,'pred','predict',vcf,None,[],[],train_batch='train',genotype_format='vcf',analysis_mode='chip',marker_namespace='same')
            self.assertEqual(audit['samples'],5)
            self.assertEqual(audit['chip_identity_matches'],1)
            self.assertEqual(audit['coordinate_version'],'v3')
            self.assertTrue((root/'00_input/genotype/offspring_common/pred/original_uploaded.vcf').is_file())
    def test_literal_vcf_to_hapmap_keeps_gt_alleles(self):
        from tests.test_controls_multitrait import GenotypeAudit
        with TemporaryDirectory() as tmp:
            root=Path(tmp);v,h,_,_=GenotypeAudit().fixture(root)
            out=root/'restored.hmp.txt';literal_vcf_to_hapmap(v,out)
            self.assertTrue(compare_exports(v,out)['equivalent_unphased_genotypes'])

if __name__=='__main__':unittest.main()
