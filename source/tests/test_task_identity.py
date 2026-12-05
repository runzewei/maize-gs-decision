import gzip
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from decision.task_identity import digest_file, fingerprint, matches, status
from decision.traits import describe, label, save_for_run, register_definition
from pipeline.reference import available, paths


class TaskIdentityTests(unittest.TestCase):
    def fixture(self, root):
        files={'00_input/genotype/offspring_common/2026_train/genotype.vcf.gz':b'VCF data',
               '00_input/phenotype/2026_train/phenotype_raw.tsv':b'batch\tsite\toffspring_id\tYD_6500\n2026_train\tS1\ta\t1\n',
               '00_input/environment/daily/2026_train/weather_S1.csv':b'weather data',
               '00_input/reference/B73_RefGen_v3.fa':b'FASTA data',
               'pipeline/scripts/08_prediction/config/config.json':json.dumps({'seed':1,'models':['G'],'batches':{}}).encode(),
               'run.py':b'run source'}
        for name,content in files.items():
            path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(content)
        return {'train_batch':'2026_train','prediction_batches':[],'batches':['2026_train'],'traits':['YD_6500'],'selection_trait':'YD_6500',
                'sites':{'2026_train':['S1']},'weather_patterns':{'2026_train':'{root}/00_input/environment/daily/2026_train/weather_{site}.csv'},'reference_version':'v3'}

    def test_content_not_path_and_gzip_timestamp_identifies_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);a=root/'a.gz';b=root/'renamed.gz'
            a.write_bytes(gzip.compress(b'same data',mtime=1));b.write_bytes(gzip.compress(b'same data',mtime=2))
            self.assertEqual(digest_file(a,root/'cache',decompress=True),digest_file(b,root/'cache',decompress=True))
            first=digest_file(a,root/'cache')
            stat=a.stat();a.write_bytes(b'changed!!');os.utime(a,ns=(stat.st_atime_ns,stat.st_mtime_ns))
            self.assertNotEqual(first,digest_file(a,root/'cache'))

    def test_reference_config_code_and_thread_changes_invalidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);selection=self.fixture(root);stages=['01_genotype_qc']
            original=fingerprint(root,selection,stages,8)[0]
            self.assertEqual(original,fingerprint(root,selection,stages,8)[0])
            self.assertNotEqual(original,fingerprint(root,selection,stages,4)[0])
            (root/'00_input/reference/B73_RefGen_v3.fa').write_text('reference changed')
            changed=fingerprint(root,selection,stages,8)[0]
            self.assertNotEqual(original,changed)
            (root/'run.py').write_text('code changed')
            self.assertNotEqual(changed,fingerprint(root,selection,stages,8)[0])

    def test_result_integrity_and_workspace_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'runs/test';state=folder/'results/.state';state.mkdir(parents=True)
            (folder/'task_fingerprint.json').write_text(json.dumps({'fingerprint':'abc'}))
            (state/'07_gwas.json').write_text(json.dumps({'status':'completed'}))
            with patch('decision.job_control.inspect_job',return_value={'active':False}):
                self.assertEqual(status(folder,['07_gwas']),'interrupted')
                sentinel=folder/'results/07_gwas/tables/run_manifest_all.tsv'
                sentinel.parent.mkdir(parents=True);sentinel.write_text('valid result')
                self.assertEqual(status(folder,['07_gwas']),'completed')
                self.assertEqual(len(matches(root,'abc',['07_gwas'])),1)
                self.assertEqual(matches(root,'different',['07_gwas']),[])
            with patch('decision.job_control.inspect_job',return_value={'active':True}):
                self.assertEqual(status(folder,['07_gwas']),'running')

    def test_reference_options_require_all_resources_and_units_not_inferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.assertEqual(available(root),[])
            for path in paths(root,'v3').values():
                path.parent.mkdir(parents=True,exist_ok=True);path.write_text('present')
            self.assertEqual(available(root),['v3'])
            self.assertEqual(describe('YD_6500',root)['unit'],'未登记')
            target=root/'runs/job';target.mkdir(parents=True)
            save_for_run(root,target,['YD_6500'])
            self.assertIn('6500', label('YD_6500',root=root))
            self.assertTrue((target/'trait_dictionary.json').is_file())
            register_definition(root,'YD_6500',unit='kg/ha',method='field record',direction='higher')
            self.assertEqual(describe('YD_6500',root)['unit'],'kg/ha')
            self.assertEqual(json.loads((target/'trait_dictionary.json').read_text())['traits'][0]['unit'],'未登记')
            with self.assertRaises(ValueError):
                register_definition(root,'PH_6500',unit='cm',method='',direction='target_range',target_range=[300,200])

    def test_duplicate_submission_rejected_before_second_process_and_force_preserves_old_run(self):
        from decision.dashboard import command, launch
        from decision.task_identity import DuplicateTask
        from pipeline.selection import run_id
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);selection=self.fixture(root)
            target=root/'runs'/run_id(selection)
            args=command(root,selection,stages=['07_gwas'])
            with patch('decision.dashboard.subprocess.Popen') as process:
                process.return_value.pid=99999999
                with patch('decision.job_control.inspect_job',return_value={'active':True}):
                    launch(root,target,args,8,title='first display name')
                    with self.assertRaises(DuplicateTask):
                        launch(root,target,args,8,title='different name',top_n=50)
                self.assertEqual(process.call_count,1)
                original=(target/'task_fingerprint.json').read_bytes()
                new_target=target.with_name(target.name+'__retry1')
                new_args=command(root,selection,stages=['07_gwas'],force=True,run_instance='retry1')
                with patch('decision.job_control.inspect_job',return_value={'active':False}):
                    launch(root,new_target,new_args,8,recompute_reason='verify another run')
                self.assertEqual((target/'task_fingerprint.json').read_bytes(),original)
                self.assertEqual(json.loads((new_target/'task_fingerprint.json').read_text())['recompute_reason'],'verify another run')


if __name__ == '__main__': unittest.main()
