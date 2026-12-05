import fcntl
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from decision.retention import DAY, delete_run, delete_upload, upload_blockers, prune_runs, prune_uploads
from deployment.local_server.cleanup_workspaces import cleanup


class RetentionTests(unittest.TestCase):
    def test_manual_upload_delete_protects_runs_and_dependent_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / '00_input'
            for name, train in [('2023_train', None), ('2023_my', '2023_train')]:
                pheno = base / 'phenotype' / name
                geno = base / 'genotype/offspring_common' / name
                weather = base / 'environment/daily' / name
                for folder in (pheno, geno, weather): folder.mkdir(parents=True)
                (pheno / 'upload_audit.json').write_text(json.dumps({
                    'batch': name, 'source': 'user_upload', 'train_batch': train}))
            self.assertIn('2023_my', ';'.join(upload_blockers(root, '2023_train')))
            run = root / 'runs/task'
            run.mkdir(parents=True)
            (run / 'selection.json').write_text(json.dumps({'train_batch':'2023_train',
                                                              'prediction_batches':['2023_my']}))
            with self.assertRaisesRegex(ValueError, '已有运行'):
                delete_upload(root, '2023_my')
            delete_run(root, 'task')
            delete_upload(root, '2023_my')
            self.assertFalse((base / 'phenotype/2023_my').exists())
            delete_upload(root, '2023_train')
            self.assertFalse((base / 'genotype/offspring_common/2023_train').exists())

    def test_manual_upload_delete_rejects_seed_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pheno = root / '00_input/phenotype/2023_seed'
            pheno.mkdir(parents=True)
            (pheno / 'upload_audit.json').write_text(json.dumps({'batch':'2023_seed'}))
            with self.assertRaises(ValueError): delete_upload(root, '2023_seed')
            with self.assertRaises(ValueError): delete_upload(root, '../outside')

    def test_explicit_legacy_delete_removes_unmarked_input_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / '00_input'
            pheno = base / 'phenotype/2023_my'
            geno = base / 'genotype/offspring_common/2023_my'
            weather = base / 'environment/daily/2023_my'
            for folder in (pheno, geno, weather): folder.mkdir(parents=True)
            (pheno / 'phenotype_raw.tsv').write_text('batch\tsite\toffspring_id\n')
            (geno / 'genotype.vcf.gz').write_bytes(b'vcf')
            with self.assertRaises(ValueError): delete_upload(root, '2023_my')
            delete_upload(root, '2023_my', allow_unmarked=True)
            self.assertFalse(pheno.exists())
            self.assertFalse(geno.exists())
            self.assertFalse(weather.exists())

    def test_manual_delete_updates_run_list_and_rejects_active_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'runs' / 'run_a'
            folder.mkdir(parents=True)
            (folder / 'selection.json').write_text('{}')
            with (folder / '.run.lock').open('a+') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertFalse(delete_run(root, 'run_a'))
            self.assertTrue(delete_run(root, 'run_a'))
            self.assertFalse(folder.exists())
            with self.assertRaises(ValueError):
                delete_run(root, '../outside')

    def test_retention_preserves_recent_and_default_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('old', 'new'):
                folder = root / 'runs' / name
                folder.mkdir(parents=True)
                (folder / 'selection.json').write_text('{}')
            old = root / 'runs/old'
            age = time.time() - 35 * DAY
            os.utime(old / 'selection.json', (age, age))
            os.utime(old, (age, age))
            (root / 'results').mkdir()
            self.assertEqual(prune_runs(root, now=time.time(), dry_run=True), ['old'])
            self.assertTrue(old.exists())
            self.assertEqual(prune_runs(root, now=time.time()), ['old'])
            self.assertTrue((root / 'runs/new').exists())
            self.assertTrue((root / 'results').exists())

    def test_uploaded_batch_is_deleted_only_without_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = '2026_trial'
            paths = [root / '00_input/phenotype' / name,
                     root / '00_input/genotype/offspring_common' / name,
                     root / '00_input/environment/daily' / name]
            for path in paths:
                path.mkdir(parents=True)
            audit = paths[0] / 'upload_audit.json'
            audit.write_text(json.dumps({'batch': name, 'source': 'user_upload'}))
            age = time.time() - 35 * DAY
            os.utime(audit, (age, age))
            run = root / 'runs/task'
            run.mkdir(parents=True)
            (run / 'selection.json').write_text(json.dumps({'batches':[name]}))
            self.assertEqual(prune_uploads(root), [])
            delete_run(root, 'task')
            self.assertEqual(prune_uploads(root, dry_run=True), [name])
            self.assertTrue(audit.exists())
            self.assertEqual(prune_uploads(root), [name])
            self.assertFalse(any(path.exists() for path in paths))

    def test_server_cleanup_scopes_to_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            users = Path(tmp)
            home = users / 'gs_alice' / 'app' / 'runs' / 'old'
            home.mkdir(parents=True)
            marker = home / 'selection.json'
            marker.write_text('{}')
            age = time.time() - 40 * DAY
            os.utime(marker, (age, age))
            os.utime(home, (age, age))
            ignored = users / 'other' / 'app' / 'runs' / 'old'
            ignored.mkdir(parents=True)
            (ignored / 'selection.json').write_text('{}')
            result = cleanup(users, dry_run=True)
            self.assertEqual(result['gs_alice']['runs'], ['old'])
            self.assertTrue(ignored.exists())


if __name__ == '__main__':
    unittest.main()
