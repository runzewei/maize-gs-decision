import gzip
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from decision import chat_runtime
from decision.analysis_options import CONFIRM, SUPPLEMENT, review
from decision.dataset_dialogue import resolve_alias
from decision.execution_intent import REGISTRATION_TOOLS, policy
from decision.workspace import validate_plan
from pipeline.selection import inventory, validate


class PredictionOptionsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = {'_session_id': '1' * 32}
        prefix = 's' + '1' * 16 + '_'
        self.train = prefix + 'train_350'
        self.prediction = prefix + 'pred_150'
        self.tags = [
            {'batch': self.train, 'display_batch': 'train_350', 'dataset_role': 'train', 'train_batches': [], 'traits': ['YD_6500', 'PH_6500']},
            {'batch': self.prediction, 'display_batch': 'pred_150', 'dataset_role': 'predict', 'train_batches': [self.train], 'traits': ['YD_5000']},
            {'batch': prefix + self.prediction, 'display_batch': self.prediction, 'dataset_role': 'predict', 'train_batches': [self.train], 'traits': []},
        ]
        self.training_path = self.cohort(self.train, True, True, True)
        self.prediction_path = self.cohort(self.prediction, False, True, True)
        config = self.root / 'pipeline/scripts/08_prediction/config/config.json'
        config.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'source' / config.relative_to(self.root), config)
        for module in ('dataset_manifest', 'dataset_dialogue', 'chat_submission'):
            patcher = patch(f'decision.{module}.rows', return_value=self.tags)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.args = {'train': 'train_350', 'predictions': ['pred_150'], 'traits': ['YD_6500', 'PH_6500'],
                     'models': ['G', 'GE', 'GD'], 'auxiliary_policy': 'observed_only',
                     'request': '复用已有登记，运行完整分析，按 YD_6500 排序。'}

    def cohort(self, name, train, low, weather):
        vcf = self.root / '00_input/genotype/offspring_common' / name / 'genotype.vcf.gz'
        vcf.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(vcf, 'wt') as stream:
            stream.write('1\t1\t.\tA\tG\n')
        path = self.root / '00_input/phenotype' / name / 'phenotype_raw.tsv'
        path.parent.mkdir(parents=True, exist_ok=True)
        traits = (['YD_6500', 'PH_6500'] if train else []) + (['YD_5000'] if low else ['KWE_5000'])
        lines = ['\t'.join(['batch', 'site', 'offspring_id', *traits])]
        for index in range(14):
            lines.append('\t'.join([name, 'A', str(index), *[str(index + shift) for shift in range(len(traits))]]))
        path.write_text('\n'.join(lines) + '\n')
        (path.parent / 'upload_audit.json').write_text(json.dumps({
            'batch': name, 'role': 'train' if train else 'predict',
            'train_batch': None if train else self.train,
            'weather_mode': 'observed' if weather else 'genotype_only',
        }))
        if weather:
            dated = self.root / '00_input/environment/daily' / name / 'weather_A.csv'
            dated.parent.mkdir(parents=True, exist_ok=True)
            dated.write_text('weather fixture')
        return path

    def test_training_targets_without_prediction_observations(self):
        checked = validate(inventory(self.root), self.train, [self.prediction], self.args['traits'])
        self.assertEqual(checked['traits'], self.args['traits'])
        picked, result = review(self.root, self.state, self.root, {**self.args, 'models': ['G']})
        self.assertEqual(picked['models_by_trait'], {'YD_6500': ['G'], 'PH_6500': ['G']})
        self.assertEqual(result['evaluation_gaps'][self.prediction], self.args['traits'])

    def test_exact_internal_id_does_not_resolve_to_duplicate(self):
        self.assertEqual(resolve_alias(self.root, self.state, self.prediction), self.prediction)
        self.assertEqual(resolve_alias(self.root, self.state, 'pred_150'), self.prediction)
        guards = policy('请使用已登记的 train_350 对 pred_150 运行完整分析。')
        self.assertTrue(REGISTRATION_TOOLS <= set(guards['denied_tools']))

    def test_missing_weather_and_low_density_is_per_trait(self):
        self.cohort(self.prediction, False, False, False)
        picked, result = review(self.root, self.state, self.root, self.args)
        self.assertFalse(picked)
        self.assertIn('缺少可用天气', str(result))
        self.assertIn('缺少可用辅助观测 YD_5000', str(result))
        offer = self.state['pending_model_selection']['offer']
        self.assertEqual(offer['scope']['models_by_trait'], {'YD_6500': ['G'], 'PH_6500': ['G']})

    def test_confirm_exact_matrix_and_command_with_no_llm(self):
        from decision.dashboard import command
        captured = []
        def submit(root, plan, cohorts, selected):
            checked, stages = validate_plan(cohorts, plan)
            argv = command(root, checked, stages=stages)
            captured.append((checked, stages, json.loads(argv[argv.index('--models-by-trait') + 1])))
            return 'synthetic-job', 314
        with patch('decision.workspace.submit_plan', side_effect=submit), patch('decision.chat_runtime._chat_request') as llm:
            (self.root / 'runs/synthetic-job').mkdir(parents=True)
            result = chat_runtime.execute(self.root, self.state, self.root, 'analyze', self.args, {}, [])
            self.assertTrue(result['analysis_offer'])
            self.assertFalse(captured)
            answer, trace = chat_runtime.turn(self.root, self.state, self.root,
                                              CONFIRM + ' ' + result['analysis_offer'], {}, [], lambda state: None)
            self.assertIn('synthetic-job', answer)
            self.assertIn('缺少目标实测值', answer)
            self.assertEqual(trace[0]['result']['pid'], 314)
            chat_runtime.turn(self.root, self.state, self.root, CONFIRM + ' ' + result['analysis_offer'], {}, [], lambda state: None)
        llm.assert_not_called()
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(captured[0][1]), 9)
        self.assertEqual(captured[0][2], {'YD_6500': ['G','GE','GD'], 'PH_6500': ['G','GE']})
        self.assertEqual(captured[0][0]['prediction_batches'], [self.prediction])

    def test_changed_input_requires_new_confirmation(self):
        result = chat_runtime.execute(self.root, self.state, self.root, 'analyze', self.args, {}, [])
        self.cohort(self.prediction, False, False, False)
        with patch('decision.workspace.submit_plan') as submit:
            answer, _ = chat_runtime.turn(self.root, self.state, self.root,
                                          CONFIRM + ' ' + result['analysis_offer'], {}, [], lambda state: None)
        submit.assert_not_called()
        self.assertIn('发生变化', answer)
        self.assertNotEqual(result['analysis_offer'], self.state['pending_model_selection']['id'])

    def test_supplement_choice_does_not_submit(self):
        result = chat_runtime.execute(self.root, self.state, self.root, 'analyze', self.args, {}, [])
        with patch('decision.workspace.submit_plan') as submit:
            answer, _ = chat_runtime.turn(self.root, self.state, self.root,
                                          SUPPLEMENT + ' ' + result['analysis_offer'], {}, [], lambda state: None)
        self.assertIn('已登记批次', answer)
        self.assertNotIn('pending_model_selection', self.state)
        submit.assert_not_called()

    def test_after_supplementing_recheck_original_scope_before_submit(self):
        result = chat_runtime.execute(self.root, self.state, self.root, 'analyze', self.args, {}, [])
        chat_runtime.turn(self.root, self.state, self.root, SUPPLEMENT + ' ' + result['analysis_offer'],
                          {}, [], lambda state: None)
        with patch('decision.workspace.submit_plan') as submit:
            _, trace = chat_runtime.turn(self.root, self.state, self.root, '重新检查模型条件',
                                         {}, [], lambda state: None)
        self.assertTrue(trace[0]['result']['analysis_offer'])
        self.assertEqual(self.state['pending_model_selection']['args']['traits'], self.args['traits'])
        submit.assert_not_called()

    def test_implicit_selection_prefers_registered_prediction(self):
        from decision.chat_submission import resolve_request
        args, blockers = resolve_request(self.root, self.state, {'request': '使用已登记数据运行完整分析'}, inventory(self.root))
        self.assertEqual(blockers, [])
        self.assertEqual(args['predictions'], [self.prediction])

    def test_explicit_no_weather_settings_reach_launch_command(self):
        from decision.dashboard import command
        from decision.workspace import create_plan
        args = {**self.args, 'models': ['G'], 'request': '运行完整分析，不使用天气'}
        choices, result = review(self.root, self.state, self.root, args)
        self.assertEqual(result['weather_mode'], 'genotype_only')
        selected = {**choices, 'train': self.train, 'predictions': [self.prediction],
                    'workflow_scope': 'complete'}
        cohorts = inventory(self.root)
        plan = create_plan(self.root, args['request'], cohorts, selected)
        checked, stages = validate_plan(cohorts, plan)
        self.assertIn('--no-weather', command(self.root, checked, stages=stages))

    def test_explicit_registered_chat_stops_at_offer_without_provider(self):
        from decision.chat_requests import outcome_for
        question = ('使用已登记的 train_350 训练，对 pred_150 运行完整分析。'
                    '目标性状为 YD_6500、PH_6500。比较 G、GE 和 GD。按 YD_6500 排序。')
        with patch('decision.dataset_identity.reconcile'), patch('decision.batch_inputs.command', return_value=None), \
             patch('decision.chat_runtime._chat_request') as llm, patch('decision.workspace.submit_plan') as submit:
            answer, trace = chat_runtime.turn(self.root, self.state, self.root, question, {}, [],
                                              lambda state: None)
        self.assertEqual(llm.call_count, 0)
        submit.assert_not_called()
        self.assertIn('运行可用组合', answer)
        self.assertEqual(outcome_for(trace)[0], 'waiting_information')
        self.assertEqual(self.state['pending_model_selection']['args']['predictions'], [self.prediction])
        self.assertEqual(self.state['pending_model_selection']['args']['traits'], ['YD_6500', 'PH_6500'])

    def test_continue_legacy_contract_preserves_nine_stages_and_real_ids(self):
        from decision.chat_requests import outcome_for
        from pipeline.workflow import STAGE_ORDER
        question = ('使用已登记的 train_350 训练，对 pred_150 运行完整九阶段分析。'
                    '目标性状为 YD_6500、PH_6500。比较 G、GE 和 GD。按 YD_6500 排序。')
        duplicate = self.tags[-1]['batch']
        self.state['_resume_task'] = {
            'id': 'a' * 32, 'mode': 'analyze', 'state': 'failed', 'steps': [],
            'contract': {'train': self.train, 'predictions': [duplicate, self.prediction],
                         'traits': ['train_350', 'pred_150', 'YD_6500', 'PH_6500'],
                         'models': ['G', 'GE', 'GD'], 'workflow_scope': 'complete',
                         'requested_stages': [*STAGE_ORDER[7:], *STAGE_ORDER[:7]]},
        }
        with patch('decision.dataset_identity.reconcile'), patch('decision.batch_inputs.command', return_value=None), \
             patch('decision.chat_runtime._chat_request') as llm, patch('decision.workspace.submit_plan') as submit:
            answer, trace = chat_runtime.turn(self.root, self.state, self.root, question, {}, [],
                                              lambda state: None)
        self.assertEqual(llm.call_count, 0)
        submit.assert_not_called()
        self.assertIn('运行可用组合', answer)
        self.assertEqual(outcome_for(trace)[0], 'waiting_information')
        args = self.state['pending_model_selection']['args']
        self.assertEqual(args['predictions'], [self.prediction])
        self.assertEqual(args['traits'], ['YD_6500', 'PH_6500'])
        self.assertEqual(args['requested_stages'], list(STAGE_ORDER))

    def test_new_nine_stage_request_and_explicit_range(self):
        from decision.agent_contract import infer
        from decision.execution_intent import requested
        from pipeline.workflow import STAGE_ORDER
        for text in ('运行完整九阶段分析，输出决策报告', '运行完整9个阶段分析'):
            self.assertTrue(requested(text))
            self.assertEqual(infer(text)['workflow_scope'], 'complete')
            self.assertEqual(infer(text)['requested_stages'], list(STAGE_ORDER))
        self.assertEqual(infer('运行从 1 到 3 阶段')['requested_stages'], list(STAGE_ORDER[:3]))


class CoordinateDeclarationTests(unittest.TestCase):
    cohort = PredictionOptionsTests.cohort
    def setUp(self):
        PredictionOptionsTests.setUp(self)
        self.prior = self.root / '00_input/prior/mapping/prior_snps_window_10000.tsv'
        self.prior.parent.mkdir(parents=True)
        self.prior.write_text('CHROM\tPOS\tREF\tALT\nchr1\t1\tG\tA\n')
        self.audit_paths = [path.with_name('upload_audit.json')
                            for path in (self.training_path, self.prediction_path)]
        for batch, path in zip((self.train, self.prediction), self.audit_paths):
            row = json.loads(path.read_text())
            row.update(analysis_mode='chip', reference_version='unverified', marker_namespace='fixture',
                       coordinate_version=None, coordinate_evidence='', coordinate_status='unknown')
            path.write_text(json.dumps(row))
            genotype = self.root / '00_input/genotype/offspring_common' / batch / 'genotype.vcf.gz'
            with gzip.open(genotype, 'at') as stream:
                stream.write('1\t2\t.\tC\tT\n')

    def declare(self, question=None):
        return chat_runtime.turn(
            self.root, self.state, self.root,
            question or ('已确认 train_350 和 pred_150 的 SNP 坐标均基于 B73 v3。'
                         '请为这两个已登记批次补充坐标版本声明，'
                         '核对先验位点文件是否也是 B73 v3，并重新检查 GP 和 FULL 是否可运行。'),
            {}, [], lambda state: None,
        )

    def test_conversation_updates_existing_disk_receipts_and_rechecks(self):
        from decision.chat_requests import outcome_for
        from decision.registration_review import snapshot
        _, result = review(self.root, self.state, self.root, {**self.args, 'models': ['G', 'GP', 'FULL']})
        prior_offer = result['analysis_offer']
        paths = [self.training_path, self.prediction_path, self.prior]
        files = {path: path.read_bytes() for path in paths}
        with patch('decision.chat_runtime._chat_request') as llm, patch('decision.workspace.submit_plan') as submit:
            answer, trace = self.declare()
            _, replay = self.declare()
        llm.assert_not_called()
        submit.assert_not_called()
        self.assertIn('已写入并复核', answer)
        self.assertIn('先验表在预测配置中声明为 **B73 v3**', answer)
        self.assertEqual(outcome_for(trace)[0], 'finished')
        receipts = trace[0]['result']['coordinate_receipts']
        self.assertEqual({row['batch'] for row in receipts}, {self.train, self.prediction})
        self.assertTrue(all(row['verified_from_disk'] for row in receipts))
        self.assertTrue(all(row['state'] == 'already_declared' for row in replay[0]['result']['coordinate_receipts']))
        for path in paths:
            self.assertEqual(path.read_bytes(), files[path])
        for path in self.audit_paths:
            audit = json.loads(path.read_text())
            self.assertEqual(audit['coordinate_version'], 'v3')
            self.assertEqual(audit['coordinate_status'], 'source_declared')
            self.assertEqual(audit['reference_version'], 'unverified')
        report = trace[1]['result']
        self.assertEqual(report['prior']['matched_markers'], 1)
        conditions = {row['model']: row['by_trait'] for row in report['models']}
        self.assertTrue(conditions['GP']['YD_6500']['eligible'])
        self.assertTrue(conditions['FULL']['YD_6500']['eligible'])
        self.assertFalse(conditions['FULL']['PH_6500']['eligible'])
        self.assertNotEqual(report['analysis_offer'], prior_offer)
        verified = snapshot(self.root, self.state, [self.train, self.prediction])
        self.assertTrue(all(row['coordinate_version'] == 'v3' for row in verified['batches']))

    def test_configured_prior_version_conflict_is_separate_from_write(self):
        config = self.root / 'pipeline/scripts/08_prediction/config/config.json'
        content = json.loads(config.read_text())
        content['prior_reference_version'] = 'v4'
        config.write_text(json.dumps(content))
        answer, trace = self.declare('为 train_350 和 pred_150 写入 B73 RefGen v3 坐标版本声明并核对先验及 GP 和 FULL。')
        self.assertIn('B73 v4', answer)
        self.assertIn('先验版本v4与数据坐标v3不同', answer)
        self.assertTrue(all(row['verified_from_disk'] for row in trace[0]['result']['coordinate_receipts']))
        self.assertFalse(trace[1]['result']['prior']['eligible'])

    def test_conflict_or_missing_registration_never_partially_updates(self):
        _, trace = self.declare('为 train_350 和 ' + self.tags[2]['batch'] + ' 写入 B73 v3 坐标版本声明。')
        self.assertIn('error', trace[0]['result'])
        self.assertIsNone(json.loads(self.audit_paths[0].read_text())['coordinate_version'])
        row = json.loads(self.audit_paths[1].read_text())
        row['coordinate_version'] = 'v4'
        self.audit_paths[1].write_text(json.dumps(row))
        answer, trace = self.declare()
        self.assertIn('已声明 B73 v4', answer)
        self.assertIn('error', trace[0]['result'])
        self.assertIsNone(json.loads(self.audit_paths[0].read_text())['coordinate_version'])

    def test_write_failure_reverts_other_target(self):
        from decision import coordinate_declarations
        original = [path.read_bytes() for path in self.audit_paths]
        write = coordinate_declarations._replace
        def fail_prediction(path, content):
            if path == self.audit_paths[1]:
                raise PermissionError('fixture permission failure')
            write(path, content)
        with patch.object(coordinate_declarations, '_replace', side_effect=fail_prediction):
            _, trace = self.declare()
        self.assertIn('error', trace[0]['result'])
        self.assertEqual([path.read_bytes() for path in self.audit_paths], original)

    def test_method_and_readonly_requests_cannot_write(self):
        from decision.coordinate_declarations import parse
        for text in (
            '如何为 train_350 和 pred_150 写入 B73 v3 坐标版本声明？',
            '只读核对 train_350 的坐标，暂不写入 B73 v3 坐标版本声明。',
            '请核对 train_350 的 B73 v3 坐标版本声明是否已写入。',
            '如果条件满足，就为 train_350 写入 B73 v3 坐标版本声明。',
            '「请为 train_350 写入 B73 v3 坐标版本声明」是什么意思？',
        ):
            self.assertIsNone(parse(text), text)
