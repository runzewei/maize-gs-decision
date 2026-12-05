"""Chip ingestion needs no FASTA, but still enforces identity and fixed coding."""
import csv
import gzip
import json
import tempfile
import unittest
import importlib.util
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from pipeline.hapmap import HEADER, convert
from pipeline.chip_policy import configure_prediction, guard_stages
from pipeline.selection import inventory, validate
from decision.uploads import register_cohort, check_chip_alignment, WEATHER_COLUMNS


class ChipModeTests(unittest.TestCase):
    def hapmap(self, root, name='train.hmp.txt', samples='abcde', alleles='G/A', strand='+', marker='s1', pos='3497'):
        target = root/name
        target.write_text('\t'.join(HEADER+tuple(samples))+'\n'+
                          '\t'.join((marker,alleles,'1',pos,strand,'NA','NA','NA','NA','NA','NA','GG','AG','AA','--','GG'))+'\n')
        return target

    def tables(self, root):
        phenotype = root/'phenotype.tsv'
        phenotype.write_text('offspring_id\tsite\tfemale_id\tmale_id\tTKW\n'+
                             ''.join(f'{sample}\tS1\tF\tM\t{index+30}\n' for index,sample in enumerate('abcde')))
        weather = root/'weather_2023_S1.csv'
        columns = ['YYYYMMDD']+sorted(WEATHER_COLUMNS-{'YYYYMMDD'})
        weather.write_text(','.join(columns)+'\n'+','.join(['20230101']+['1']*(len(columns)-1))+'\n')
        return phenotype, weather

    def register_train(self, root):
        source = self.hapmap(root)
        pheno, weather = self.tables(root)
        return register_cohort(root,'2023_train','train',source,pheno,[weather],[],
                               analysis_mode='chip',marker_namespace='lab_chip_set_1',genotype_origin='parent_derived')

    def test_no_fasta_no_external_command_fixed_alleles_and_missing(self):
        for alleles in ('G/A','A/G'):
            with self.subTest(alleles=alleles), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);source=self.hapmap(root,alleles=alleles,strand='-')
                with patch('pipeline.hapmap.subprocess.run',side_effect=AssertionError('must not index FASTA')):
                    audit=convert(source,root/'out.vcf.gz',None,'unverified',analysis_mode='chip')
                with gzip.open(root/'out.vcf.gz','rt') as stream:
                    lines=stream.readlines()
                record=lines[-1].strip().split('\t')
                self.assertEqual(record[3:5],['A','G'])
                self.assertEqual(record[9:],['1/1','0/1','0/0','./.','1/1'])
                self.assertIn('PR',record[7].split(';'))
                self.assertEqual(audit['reference_status'],'unverified')
                self.assertEqual(audit['heterozygous_calls'],1)

    def test_register_and_align_parent_derived_batches_without_any_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);audit=self.register_train(root)
            self.assertEqual(audit['genotype_origin'],'parent_derived')
            candidate=self.hapmap(root,'predict.hmp.txt','fghij',alleles='A/G')
            audit=register_cohort(root,'2023_predict','predict',candidate,None,[],[],train_batch='2023_train',
                                   analysis_mode='chip',marker_namespace='lab_chip_set_1',genotype_origin='parent_derived')
            self.assertEqual(audit['chip_identity_matches'],1)
            cohorts=inventory(root)
            selection=validate(cohorts,'2023_train',['2023_predict'],['TKW'])
            self.assertEqual(selection['reference_version'],'unverified')
            self.assertEqual(selection['genotype_origins']['2023_train'],'parent_derived')
            with gzip.open(root/'00_input/genotype/offspring_common/2023_predict/genotype.vcf.gz','rt') as stream:
                self.assertIn('##INFO=<ID=PR,',stream.read())

    def test_wrong_namespace_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.register_train(root)
            source=self.hapmap(root,'predict.hmp.txt','fghij')
            with self.assertRaisesRegex(ValueError,'来源标识'):
                register_cohort(root,'2023_predict','predict',source,None,[],[],train_batch='2023_train',
                                analysis_mode='chip',marker_namespace='different_chip')
            self.assertFalse((root/'00_input/genotype/offspring_common/2023_predict').exists())

    def test_identity_strand_coordinate_and_allele_conflicts_refused(self):
        for changes in ({'marker':'other_id'},{'pos':'3498'},{'alleles':'T/C'},{'strand':'-'}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                source=self.hapmap(root);(root/'train').mkdir()
                convert(source,root/'train/v.vcf.gz',None,'unverified',analysis_mode='chip')
                (root/'candidate').mkdir()
                candidate=self.hapmap(root,'candidate.hmp.txt',**changes)
                if changes.get('alleles'):
                    candidate.write_text(candidate.read_text().replace('\tGG','\tTT').replace('\tAG','\tTC').replace('\tAA','\tCC'))
                convert(candidate,root/'candidate/v.vcf.gz',None,'unverified',analysis_mode='chip')
                with self.assertRaises(ValueError):
                    check_chip_alignment(root/'candidate/marker_dictionary.tsv',root/'train/marker_dictionary.tsv')

    def test_policy_blocks_coordinate_stages_and_disables_priors(self):
        selection={'analysis_mode':'chip','marker_namespace':'lab_chip_set_1'}
        for stage in ('02_genotype_statistics','07_gwas'):
            with self.assertRaises(ValueError):guard_stages(selection,['01_genotype_qc',stage])
        guard_stages(selection,['01_genotype_qc','03_population_pca','08_prediction'])
        config={'models':['G','GE','GD','GP','FULL','DOM'],'prior_weights':'secret','prior_variants':'secret','annotation':{'gff3':'secret'}}
        configure_prediction(config,selection)
        self.assertEqual(config['models'],['G','GE','GD','DOM'])
        self.assertIsNone(config['prior_weights']);self.assertIsNone(config['prior_variants'])
        self.assertEqual(config['annotation'],{})

    def test_evidence_does_not_read_gene_tables_for_unverified_chip_run(self):
        from decision.agent import _evidence
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'selection.json').write_text(json.dumps({'analysis_mode':'chip','train_batch':'2023_train'}))
            text,sources=_evidence('GO富集有哪些显著结果',root,intent='go')
            self.assertIn('未执行',text)
            self.assertEqual(sources,['selection.json'])

    def test_preflight_and_fingerprint_do_not_require_or_hash_reference_resources(self):
        import run
        from decision.task_identity import fingerprint
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.register_train(root)
            candidate=self.hapmap(root,'predict.hmp.txt','fghij')
            register_cohort(root,'2023_predict','predict',candidate,None,[],[],train_batch='2023_train',
                            analysis_mode='chip',marker_namespace='lab_chip_set_1')
            selection=validate(inventory(root),'2023_train',['2023_predict'],['TKW'])
            selection['selection_trait']='TKW'
            config=root/'pipeline/scripts/08_prediction/config/config.json'
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({'backend':'none','models':['G','GP','FULL'],'batches':{}}))
            stages=['01_genotype_qc','04_phenotype_qc','05_environment_qc','08_prediction','09_decision_report']
            with patch.object(run,'ROOT',root), patch('run.shutil.which',return_value='/tool'):
                self.assertEqual(run.preflight(stages,selection),[])
                self.assertTrue(run.preflight(['07_gwas'],selection))
            _, payload=fingerprint(root,selection,stages,1)
            self.assertEqual(payload['references'],{})
            self.assertNotIn('prior',payload)
            self.assertEqual(payload['parameters']['models'],['G'])

    @unittest.skipUnless(importlib.util.find_spec('pandas') is not None, 'pandas required for annotation entry point')
    def test_annotation_entrypoint_skips_without_any_genome_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=root/'config.json'
            config.write_text(json.dumps({'analysis_mode':'chip'}))
            script=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/09_annotate_genes.py'
            result=subprocess.run([sys.executable,str(script),str(root),'--config',str(config)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            status=root/'results/08_prediction/explanation/gene_annotation/annotation_status.json'
            record=json.loads(status.read_text())
            self.assertEqual(record['reference_status'],'unverified')
            self.assertEqual(record['status'],'skipped')


if __name__ == '__main__':unittest.main()
