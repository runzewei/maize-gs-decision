"""Exercise the isolated script entry point with both Excel packages hidden."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from decision import python_plot_runner

class ExcelRuntimeTests(unittest.TestCase):
    def test_preinstalled_engine_preferred(self):
        from importlib.util import find_spec
        before = find_spec('openpyxl')
        if not before or '.zip/' in before.origin:
            self.skipTest('No preinstalled openpyxl')
        original = list(sys.path)
        try:
            python_plot_runner.enable_excel_runtime()
            self.assertEqual(find_spec('openpyxl').origin, before.origin)
        finally:
            sys.path[:] = original

    def test_job_reads_workbook_without_installed_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = Path(python_plot_runner.__file__).parent
            for filename in ('python_plot_runner.py','excel_runtime.zip'):
                shutil.copy2(source/filename,root/filename)
            # Simulate /code as an isolated job with no installed Excel packages.
            (root/'launch.py').write_text("""
from importlib.machinery import PathFinder
from importlib.util import find_spec
from pathlib import Path
import sys
root = Path(__file__).resolve().parent
class Finder:
    @classmethod
    def find_spec(cls, fullname, path=None, target=None):
        if fullname in {'openpyxl', 'et_xmlfile'}:
            paths = [p for p in sys.path if p.endswith('excel_runtime.zip')]
            return PathFinder.find_spec(fullname, paths)
        return PathFinder.find_spec(fullname, path)
sys.meta_path[sys.meta_path.index(PathFinder)] = Finder
assert find_spec('openpyxl') is None and find_spec('et_xmlfile') is None
sys.path.insert(0, str(root))
from python_plot_runner import main
main(str(root/'script.py'))
""")
            (root/'script.py').write_text("""
import openpyxl, et_xmlfile, pandas as pd
from pathlib import Path
for module in (openpyxl, et_xmlfile):
    assert 'excel_runtime.zip' in module.__file__, module.__file__
p = Path('control_means.xlsx')
wb = openpyxl.Workbook()
wb.active.append(['YaL','PH_6500',248.5])
wb.save(p)
raw = pd.read_excel(p, header=None, dtype=str)
assert raw.iloc[0].tolist() == ['YaL','PH_6500','248.5']
raw.to_csv('checked.tsv', sep='\\t', index=False, header=False)
""")
            subprocess.run([sys.executable,'-I',str(root/'launch.py')],cwd=root,
                           env={**os.environ,'MPLCONFIGDIR':str(root/'mpl')},check=True)
            self.assertEqual((root/'checked.tsv').read_text().strip(),'YaL\tPH_6500\t248.5')
