import contextlib
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from urllib.error import URLError
from unittest.mock import patch

from decision import agent, code_jobs
from decision.agent_task import Task
from decision.chat_diagnostics import diagnostic
from decision.execution_intent import policy
from decision.python_plot_runner import main as run_script

QUESTION = '请修复上面的失败脚本，同时亲本推荐的材料作为横坐标，对照材料作为标识'

class RepairTests(unittest.TestCase):
    def test_execution_and_receipt(self):
        self.assertTrue(policy(QUESTION)['code_requested'])
        self.assertFalse(policy('为什么上面的脚本执行失败？')['code_requested'])
        task = Task(QUESTION, {}, lambda: None)
        self.assertEqual(task.mode, 'code')
        with self.assertRaisesRegex(ValueError, 'parent_job'):
            task.prepare_call('run_code', {})
        task.observe('code_status', {'job_id':'old', 'state':'completed','artifacts':[{'path':'old.png'}]}, {'job_id':'old'})
        self.assertTrue(task.missing())
        task.observe('run_code', {'job_id':'new','state':'queued'}, {'parent_job':'old'})
        task.observe('code_status', {'job_id':'new','state':'completed','artifacts':[{'path':'new.png'}]}, {'job_id':'new'})
        self.assertFalse(task.missing())

    def test_dns(self):
        error = URLError(socket.gaierror(socket.EAI_AGAIN,'temporary'))
        self.assertEqual(diagnostic(error)['code'], 'DNS_TEMPORARY')
        with patch.object(agent,'_provider_request',side_effect=[error,'ok']) as send, patch('time.sleep'):
            self.assertEqual(agent._chat_request([]), 'ok')
            self.assertEqual(send.call_count, 2)
        with patch.object(agent,'_provider_request',side_effect=error) as send, patch('time.sleep'):
            with self.assertRaises(URLError): agent._chat_request([])
            self.assertEqual(send.call_count, 3)

    def test_plot_schema(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'sample.py'
            path.write_text("import pandas as pd\ns = pd.Series({'variety_max_n': 3})\nprint(s['variety_max_control_n'])")
            output = io.StringIO()
            with contextlib.redirect_stderr(output), self.assertRaises(KeyError):
                run_script(str(path))
            self.assertIn('可用标签（最多60项）：variety_max_n', output.getvalue())

    def test_paths(self):
        for name in ('a.tsv','./a.tsv','/output/a.tsv'):
            self.assertEqual(code_jobs.output_relative(name), 'a.tsv')
        for name in ('/code/script.py','/output/../inputs/a.tsv','/output//etc/passwd'):
            with self.assertRaises(ValueError): code_jobs.output_relative(name)

    def test_parent_snapshot(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'GS_CODE_QUEUE':d}), patch.object(code_jobs,'environment',return_value={'available':True}), patch.object(code_jobs,'status',side_effect=lambda root,state,base,args:args), patch('decision.dependency_recovery.submission_policy',return_value={}):
            job = 'a'*32
            p = Path(d)/job
            (p/'inputs').mkdir(parents=True)
            original = p/'inputs'/'control.csv'
            original.write_text('mean\n3\n')
            entry = {'name':original.name,'sha256':code_jobs.digest(original),'bytes':original.stat().st_size}
            (p/'request.json').write_text(json.dumps({'id':job,'session_id':'s','inputs':[entry]}))
            (p/'status.json').write_text('{"state":"failed"}')
            state = {'_session_id':'s'}
            args = dict(language='python', code='print(1)', expected_outputs=['a.tsv'], parent_job=job, title='repair', inputs=[])
            result = code_jobs.submit(Path(d),state,Path(d),args)
            new = Path(d)/result['job_id']
            self.assertEqual((new/'inputs'/original.name).read_bytes(),original.read_bytes())
            self.assertEqual(json.loads((new/'request.json').read_text())['parent_job'],job)
            original.write_text('changed')
            with self.assertRaisesRegex(ValueError,'快照'): code_jobs.submit(Path(d),state,Path(d),args)

    def test_stage02_gt_counts(self):
        import csv
        import runpy
        import shutil
        import subprocess
        stage = Path(__file__).resolve().parents[1]/'source/pipeline/scripts/02_genotype_statistics'
        summarize = runpy.run_path(str(stage/'02_summarize_vcf.py'))['main']
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            vcf = root/'demo.vcf'
            vcf.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\tC\n'
                           '1\t1\t.\tA\tG\t.\t.\t.\tGT\t0/0\t0/1\t1/1\n'
                           '1\t2\t.\tC\tT\t.\t.\t.\tGT\t./.\t./.\t0/1\n'
                           '1\t3\t.\tG\tT\t.\t.\t.\tGT\t./.\t./.\t./.\n')
            with contextlib.redirect_stdout(io.StringIO()): summarize(vcf,'demo',root)
            with (root/'demo.markers.tsv').open() as f:
                rates = [float(r['MR']) for r in csv.DictReader(f, delimiter='\t')]
            self.assertEqual(rates,[0,2/3])
            self.assertEqual(json.loads((root/'demo.summary.json').read_text())['biallelic_sites_all_missing'],1)
            with (root/'demo.samples.tsv').open() as f:
                self.assertEqual({int(r['n_markers']) for r in csv.DictReader(f,delimiter='\t')},{3})
            if shutil.which('Rscript'):
                subprocess.run(['Rscript',str(stage/'02_plot_genotype_statistics.R'),d,d],check=True,
                               env={**os.environ,'GS_BATCHES':'demo'})
                with (root/'batch_metric_summary.tsv').open() as f:
                    row = next(csv.DictReader(f,delimiter='\t'))
                self.assertEqual(int(row['n_markers_MR_positive']),2)
                self.assertEqual(float(row['max_marker_MR']),1)
                self.assertTrue((root/'marker_metric_distributions.pdf').stat().st_size)
