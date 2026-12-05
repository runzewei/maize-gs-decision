"""Private workspace must preserve uploads when source is upgraded."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from deployment.local_server.prepare_workspace import prepare


class LocalWorkspace(unittest.TestCase):
    def test_private_inputs_and_runs_survive_source_upgrade(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'source.zip'
            seed = root / 'seed'
            index = root / 'index'
            papers = root / 'papers'
            model = root / 'model'
            for folder in (seed, index, papers, model):
                folder.mkdir()
            (seed / 'training.tsv').write_text('sample\nA\n')
            (seed / 'reference').mkdir()
            (seed / 'reference' / 'B73_RefGen_v3.fa').write_text('>1\nAC\n')
            (index / 'metadata.json').write_text('{}')
            with ZipFile(archive, 'w') as zipfile:
                zipfile.writestr('run.py', 'VERSION = 1\n')
            home = root / 'gs_alice'
            prepare(home, archive, seed, index, papers, model)
            app = home / 'app'
            (app / '00_input' / 'private.vcf').write_text('private')
            (app / 'runs' / 'task.txt').write_text('result')
            with ZipFile(archive, 'w') as zipfile:
                zipfile.writestr('run.py', 'VERSION = 2\n')
            prepare(home, archive, seed, index, papers, model)
            self.assertIn('VERSION = 2', (app / 'run.py').read_text())
            self.assertEqual((app / '00_input' / 'private.vcf').read_text(), 'private')
            self.assertEqual((app / 'runs' / 'task.txt').read_text(), 'result')
            self.assertTrue((app / 'knowledge' / 'papers').is_symlink())
            self.assertTrue((app / '00_input' / 'reference').is_symlink())
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)


if __name__ == '__main__':
    unittest.main()
