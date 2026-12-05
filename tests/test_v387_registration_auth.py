"""Regression tests for filename registration and session authorization."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from decision import chat_authorization, chat_followup, chat_runtime
from decision.agent_loop import run
from decision.agent_task import Task
from decision.chat_requests import outcome_for
from test_v386_followup import tool
from decision.dataset_manifest import rows
from decision.registration_review import snapshot
from decision.uploads import WEATHER_COLUMNS
from pipeline.hapmap import HEADER


class HapMapRegistration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        directory = self.root / 'conversations'
        directory.mkdir()
        env = patch.dict(os.environ, {'GS_CONVERSATION_DIR': str(directory)})
        env.start()
        self.addCleanup(env.stop)
        self.base = directory / 'chat_v2'
        self.sid = '1' * 32
        self.state = {'_session_id': self.sid, 'files': {}}
        self.traits = ['YD_6500', 'PH_6500', 'EH_6500']
        self.sites = ['PuC', 'XuY', 'YaL', 'YuL']
        self.genotype = self.add_file('g1', 'genotype.hmp.txt',
            '\t'.join([*HEADER, 'S1', 'S2']) + '\n' +
            '\t'.join(['rs1', 'A/C', '1', '17', '+', *(['NA'] * 6), 'AA', 'AC']) + '\n')
        self.phenotype = self.add_file('p1', 'phenotype_raw_train.tsv',
            '\t'.join(['batch', 'site', 'offspring_id', 'female_id', 'male_id', *self.traits]) + '\n' +
            ''.join(f'T\t{site}\tS1\tF1\tM1\t10\t21\t12\nT\t{site}\tS2\tF2\tM2\t20\t28\t16\n'
                    for site in self.sites))
        weather = ['YYYYMMDD', *sorted(WEATHER_COLUMNS - {'YYYYMMDD'})]
        self.weather = [
            self.add_file('w'+str(i), f'weather_2023_{site}.csv',
                          ','.join(weather) + '\n20230501,' + ','.join(['20'] * (len(weather)-1)) + '\n')
            for i, site in enumerate(self.sites)
        ]
        self.args = {'batch': 'train_2023_hmp', 'role': 'train', 'genotype': self.genotype.name,
                     'phenotype': self.phenotype.name, 'traits': self.traits,
                     'weather_mode': 'observed', 'weather_files': [p.name for p in self.weather],
                     'sample_year': 2023, 'genotype_origin': 'parent_derived',
                     'material_type': 'hybrid', 'train_batch': None}
        self.goal = '我想上传并登记这批训练数据，应该怎么做\n\n用户补充信息：批次名 train_2023_hmp'
        self.request = {'question': '要登记这些文件吗？', 'reason': '登记将保存批次。',
                        'operation': 'register', 'arguments': self.args}

    def add_file(self, key, name, content, sid=None):
        path = self.base / (sid or self.sid) / 'files' / key / name
        path.parent.mkdir(parents=True)
        path.write_text(content)
        self.state['files'][key] = {'name': name, 'relative': str(path.relative_to(self.base)),
                                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        return path

    def propose(self, **kwargs):
        task = Task(self.goal, self.state, lambda: None, read_only=True)
        return chat_followup.request(self.root, self.state, self.base, self.goal, task, self.request, **kwargs)

    def execute(self, name, args):
        return chat_runtime.execute(self.root, self.state, self.base, name, args, {}, [])

    def approve(self, proposal):
        return chat_runtime.turn(self.root, self.state, self.base,
                                 chat_followup.APPROVE + ' ' + proposal['followup_id'], {}, [], lambda _: None)

    def test_actual_hapmap_with_four_named_weather_inputs_and_receipt(self):
        _, proposal = self.propose()
        pending = self.state[chat_followup.KEY]['arguments']
        self.assertEqual(pending['genotype'], 'g1')
        self.assertEqual(pending['phenotype'], 'p1')
        self.assertEqual(pending['weather_files'], ['w0', 'w1', 'w2', 'w3'])
        answer, trace = self.approve(proposal)
        self.assertIn('登记完成', answer, trace)
        registered = trace[0]['result']['registered']
        self.assertEqual(registered['genotype_format'], 'hapmap')
        self.assertEqual(registered['sites'], sorted(self.sites))
        self.assertEqual(registered['samples'], 2)
        self.assertEqual(rows(self.root, self.sid)[0]['display_batch'], 'train_2023_hmp')
        receipt = snapshot(self.root, self.state, ['train_2023_hmp'])
        self.assertTrue(receipt['registration_evidence'][0]['verified_from_disk'])

    def test_unconsumed_legacy_proposal_with_filenames_still_registers(self):
        _, proposal = self.propose()
        self.state[chat_followup.KEY]['arguments'] = self.args.copy()
        answer, trace = self.approve(proposal)
        self.assertIn('登记完成', answer, trace)

    def test_duplicate_names_are_rejected_before_confirmation_but_exact_id_works(self):
        self.add_file('g2', self.genotype.name, 'alternate contents')
        with self.assertRaisesRegex(ValueError, '对应多个附件'):
            self.propose()
        self.assertNotIn(chat_followup.KEY, self.state)
        self.args['genotype'] = 'g1'
        _, proposal = self.propose()
        self.assertEqual(proposal['approval'], '登记批次数据')

    def test_duplicate_weather_is_not_published_under_a_guess(self):
        self.add_file('wx', self.weather[0].name, 'other weather')
        with self.assertRaisesRegex(ValueError, '天气文件.*对应多个附件'):
            self.propose()
        self.assertEqual(rows(self.root, self.sid), [])

    def test_cross_session_reference_is_rejected(self):
        self.add_file('g2', 'other.hmp.txt', self.genotype.read_text(), sid='2'*32)
        self.args['genotype'] = 'g2'
        with self.assertRaisesRegex(ValueError, '不在当前会话目录'):
            self.propose()
        self.assertEqual(rows(self.root, self.sid), [])

    def test_session_authorization_runs_the_resolved_action_once(self):
        self.assertFalse(chat_authorization.enabled(self.base, self.sid))
        chat_authorization.set_enabled(self.base, self.sid, True)
        self.assertFalse(chat_authorization.enabled(self.base, '2'*32))
        perform = Mock(wraps=self.execute)
        answer, result = self.propose(auto_execute=perform, answered=True)
        self.assertIn('登记完成', answer, result)
        self.assertEqual(result['executed'], 'register')
        perform.assert_called_once()
        self.assertEqual(perform.call_args.args[1]['genotype'], 'g1')
        self.assertNotIn(chat_followup.KEY, self.state)
        chat_authorization.set_enabled(self.base, self.sid, False)
        self.assertFalse(chat_authorization.enabled(self.base, self.sid))
        perform.reset_mock()
        _, result = self.propose(auto_execute=perform, answered=True)
        self.assertIn('followup_id', result)
        perform.assert_not_called()

    def test_session_authorization_does_not_execute_procedural_or_blocked_operations(self):
        chat_authorization.set_enabled(self.base, self.sid, True)
        perform = Mock()
        _, result = self.propose(auto_execute=perform, answered=False)
        self.assertIn('followup_id', result)
        perform.assert_not_called()
        self.assertFalse(chat_authorization.covers(
            self.base, self.state, '只查看并核对，不要登记', 'register', self.args, answered=True))
        for name in ('run_code', 'fetch_data', 'prepare_environment', 'cancel_code'):
            self.assertFalse(chat_authorization.covers(self.base, self.state, '请执行', name, {}))


    def test_auto_authorization_recovers_existing_read_only_tool_refusal(self):
        chat_authorization.set_enabled(self.base, self.sid, True)
        task = Task(self.goal, self.state, lambda: None, read_only=True)
        replies = iter((
            {'tool_calls': [tool('register', self.args, 'direct')]},
            {'tool_calls': [tool('ask_user', self.request, 'followup')]},
            {'content': '登记完成。'},
        ))
        perform = Mock(wraps=self.execute)
        answer, trace = run(
            [], lambda *_: next(replies), perform, lambda: None, read_only=True, task=task,
            ask_user=lambda args: chat_followup.request(
                self.root, self.state, self.base, self.goal, task, args,
                auto_execute=perform, answered=True),
        )
        self.assertIn('登记完成', answer)
        self.assertTrue(trace[0]['result']['recovered'])
        self.assertEqual(outcome_for(trace)[0], 'finished')
        perform.assert_called_once()
