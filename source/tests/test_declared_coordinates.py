import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from decision.uploads import register_cohort
from pipeline.selection import inventory,validate
from pipeline.chip_policy import guard_stages,coordinate_reference,configure_prediction
from tests import test_chip_mode as fixtures


class DeclaredCoordinateTests(unittest.TestCase):
    def test_chip_v3_declaration_does_not_recode_alleles_and_is_inherited(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);helper=fixtures.ChipModeTests();source=helper.hapmap(root)
            pheno,weather=helper.tables(root)
            audit=register_cohort(root,'train','train',source,pheno,[weather],[],sample_year=2023,
                                   analysis_mode='chip',marker_namespace='lab',coordinate_version='v3',
                                   coordinate_evidence='同来源芯片2019/2020已发表方法注明B73v3')
            self.assertEqual(audit['coordinate_status'],'source_declared')
            self.assertEqual(audit['reference_status'],'unverified')
            candidate=helper.hapmap(root,'pred.hmp.txt','fghij')
            result=register_cohort(root,'pred','predict',candidate,None,[],[],train_batch='train',sample_year=2024,
                                    weather_mode='historical_scenario',analysis_mode='chip',marker_namespace='lab')
            self.assertEqual(result['coordinate_version'],'v3')
            selected=validate(inventory(root),'train',['pred'],['TKW'])
            self.assertEqual(coordinate_reference(selected),'v3')
            guard_stages(selected,['01_genotype_qc','02_genotype_statistics','07_gwas','08_prediction'])
            config={'models':['G','GP','FULL']}
            configure_prediction(config,selected)
            self.assertEqual(config['coordinate_status'],'source_declared')
            self.assertEqual(config['models'],['G','GP','FULL'])
            with self.assertRaisesRegex(ValueError,'坐标版本声明与训练批次不同'):
                register_cohort(root,'wrong','predict',candidate,None,[],[],train_batch='train',sample_year=2024,
                                analysis_mode='chip',marker_namespace='lab',coordinate_version='v4',coordinate_evidence='different')

    def test_no_source_statement_does_not_unlock_coordinate_analyses(self):
        for info in ({'analysis_mode':'chip'},{'analysis_mode':'chip','coordinate_version':'v3','coordinate_evidence':''}):
            self.assertIsNone(coordinate_reference(info))
            with self.assertRaises(ValueError):guard_stages(info,['07_gwas'])

    @unittest.skipUnless(importlib.util.find_spec('pandas') is not None,'pandas required for annotation entry point')
    def test_annotation_uses_declared_positions_and_records_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=root/'config.json'
            config.write_text(json.dumps({'analysis_mode':'chip','coordinate_version':'v3','coordinate_evidence':'source statement','train_batch':'train'}))
            gff=root/'tiny.gff3';gff.write_text('##gff-version 3\n1\tfixture\tgene\t1\t20\t.\t+\t.\tID=gene:g1;Name=G1\n')
            effects=root/'results/08_prediction/explanation/top_additive_snp_effects.tsv';effects.parent.mkdir(parents=True)
            effects.write_text('trait\tmodel\tcomponent\tmarker\tdosage_effect\nTKW\tG\tA\t1:10:G:A\t1.2\n')
            script=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/09_annotate_genes.py'
            result=subprocess.run([sys.executable,str(script),str(root),'--config',str(config),'--gff',str(gff)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            status=json.loads((effects.parent/'gene_annotation/annotation_status.json').read_text())
            self.assertEqual(status['status'],'completed')
            self.assertEqual(status['coordinate_status'],'source_declared')
            self.assertEqual(status['allele_reference_status'],'unanchored_chip_coding')
            self.assertEqual(status['coordinate_version'],'v3')


if __name__=='__main__':unittest.main()
