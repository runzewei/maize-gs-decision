import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decision import chat_followup, chat_runtime
from decision.agent_loop import run
from decision.agent_task import Task
from decision.chat_requests import outcome_for


def tool(name, args, ident):
    return {'id': ident, 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)}}


class FollowupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = {'_session_id': '1' * 32}
        self.goal = '这些数据能做什么？合适的话帮我继续。'
        self.action = {
            'title': '样本统计', 'language': 'python', 'code': 'print(1)',
            'inputs': [], 'expected_outputs': ['summary.csv'],
        }
        self.request = {'reason': '需要生成可下载的样本统计表。',
                        'question': '是否同意在隔离环境运行统计脚本？',
                        'operation': 'run_code', 'arguments': self.action}

    def propose(self, request=None, goal=None):
        goal = goal or self.goal
        task = Task(goal, self.state, lambda: None, read_only=True)
        return chat_followup.request(self.root, self.state, self.root, goal, task, request or self.request)

    def turn(self, question):
        return chat_runtime.turn(self.root, self.state, self.root, question, {}, [], lambda _: None)

    def test_block_then_confirm_same_arguments_once(self):
        replies = iter([
            {'tool_calls': [tool('run_code', self.action, 'blocked')]},
            {'tool_calls': [tool('ask_user', self.request, 'ask'), tool('run_code', self.action, 'later')]},
        ])
        task = Task(self.goal, self.state, lambda: None, read_only=True)
        with patch('decision.chat_runtime.execute') as execute:
            _, trace = run([], lambda *_: next(replies), execute, lambda: None,
                           read_only=True, task=task,
                           ask_user=lambda args: chat_followup.request(self.root, self.state, self.root,
                                                                     self.goal, task, args))
            execute.assert_not_called()
            self.assertTrue(trace[0]['result']['permission_confirmation_available'])
            self.assertEqual(outcome_for(trace)[0], 'waiting_information')
            ident = trace[-1]['result']['followup_id']
            options = chat_followup.APPROVE + ' ' + ident
            execute.return_value = {'job_id': '2' * 32, 'state': 'queued'}
            with patch('decision.chat_runtime._chat_request') as model:
                answer, result = self.turn(options)
                rejected, _ = self.turn(options)
            model.assert_not_called()
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[3:5], ('run_code', self.action))
            self.assertIn('已受理', answer)
            self.assertIn('已失效', rejected)
            self.assertEqual(result[0]['result']['state'], 'queued')

    def test_declined_or_wrong_reply_never_runs(self):
        _, plan = self.propose()
        with patch('decision.chat_runtime.execute') as execute:
            self.turn(chat_followup.APPROVE + ' ' + 'f' * 32)
            self.assertIn(chat_followup.KEY, self.state)
            self.turn(chat_followup.DECLINE + ' ' + plan['followup_id'])
            self.turn(chat_followup.APPROVE + ' ' + plan['followup_id'])
        execute.assert_not_called()
        self.assertNotIn(chat_followup.KEY, self.state)

    def test_input_changes_invalidate_proposal(self):
        _, plan = self.propose()
        self.state['run'] = 'newly_selected'
        with patch('decision.chat_runtime.execute') as execute:
            answer, trace = self.turn(chat_followup.APPROVE + ' ' + plan['followup_id'])
        execute.assert_not_called()
        self.assertIn('已变动', answer)
        self.assertEqual(outcome_for(trace)[0], 'failed')

    def test_explicit_restrictions_do_not_offer_approval(self):
        with self.assertRaisesRegex(ValueError, '限制此操作'):
            self.propose(goal='只解释方法，不要运行脚本。')
        with self.assertRaisesRegex(ValueError, '限制此操作'):
            self.propose(goal='如何运行脚本？')
        with self.assertRaisesRegex(ValueError, '限制此操作'):
            self.propose({'reason': '预览尚缺。', 'question': '是否覆盖？', 'operation': 'supplement_batch',
                          'arguments': {'batch': 'test', 'kind': 'auxiliary', 'replace': True}})
        self.assertNotIn(chat_followup.KEY, self.state)

    def test_approval_requires_current_session_registered_batches(self):
        request = {'question': '是否启动分析？', 'reason': '已有候选分析。',
                   'operation': 'analyze', 'arguments': {'request': '运行分析', 'train': 'other_session', 'traits': ['YD_6500']}}
        with patch('pipeline.selection.inventory', return_value={'other_session': {}}), \
             patch('decision.chat_submission.rows', return_value=[]), \
             patch('decision.dataset_manifest.rows', return_value=[]), \
             patch('decision.dataset_dialogue.rows', return_value=[]):
            with self.assertRaisesRegex(ValueError, '登记状态'):
                self.propose(request)
        self.assertNotIn(chat_followup.KEY, self.state)

    def test_clarification_resumes_original_scope(self):
        original = '请核对登记结果，只查看已有批次。'
        task = Task(original, self.state, lambda: None, read_only=True)
        task.declare({'mode': 'inspect', 'goal': '核对已有登记', 'steps': ['选择批次']})
        _, follow = chat_followup.request(self.root, self.state, self.root, original, task, {
            'reason': '本会话有多个批次。', 'question': '要核对哪一批？'})
        def fake_execute(root, state, base, name, args, config, history):
            self.assertIn(name, ('inventory', 'capabilities'))
            return {'cohorts': {}}
        def fake_model(messages, *_args, **_kwargs):
            self.assertIn(original, messages[-2]['content'])
            self.assertIn('train_350', messages[-2]['content'])
            self.assertTrue(any('继承已完成步骤' in str(m['content']) for m in messages))
            return {'content': '收到，请求已恢复到批次核对。'}
        response = '补充信息：' + follow['followup_id'] + '：train_350'
        with patch('decision.chat_runtime.execute', side_effect=fake_execute), \
             patch('decision.chat_runtime._chat_request', side_effect=fake_model):
            answer, _ = self.turn(response)
        self.assertIn('请求已恢复', answer)
        self.assertTrue(self.state['chat_task']['resumed'])
        self.assertIsNone(self.state.get(chat_followup.KEY))

    def test_permission_error_is_diagnostic_not_request_for_more_consent(self):
        _, pending = self.propose()
        with patch('decision.chat_runtime.execute', side_effect=PermissionError('fixture cannot write')):
            answer, trace = self.turn(chat_followup.APPROVE + ' ' + pending['followup_id'])
        self.assertIn('维护人员', answer)
        self.assertEqual(trace[0]['result']['diagnostic']['code'], 'SERVER_ACCESS_DENIED')
        self.assertNotIn(chat_followup.KEY, self.state)

    def test_unrelated_new_turn_cannot_approve_old_proposal(self):
        _, pending = self.propose()
        with patch('decision.chat_runtime.execute') as execute:
            unrelated, effective = chat_followup.handle(
                self.root, self.state, self.root, '我们换个问题。', lambda _: None, execute, None)
            self.assertEqual((unrelated, effective), (None, None))
            answer, _ = self.turn(chat_followup.APPROVE + ' ' + pending['followup_id'])
        execute.assert_not_called()
        self.assertIn('已失效', answer)

    def test_analysis_proposal_shows_concrete_registered_scope(self):
        tags = [{'batch': 'train_350', 'dataset_role': 'train', 'train_batches': [], 'traits': ['YD_6500']},
                {'batch': 'pred_150', 'dataset_role': 'predict', 'train_batches': ['train_350']}]
        request = {'question': '是否启动分析？', 'reason': '所需批次已登记。',
                   'operation': 'analyze', 'arguments': {
                       'request': '运行分析', 'train': 'train_350', 'predictions': ['pred_150'],
                       'traits': ['YD_6500'], 'models': ['G'], 'workflow_scope': 'complete'}}
        with patch('pipeline.selection.inventory', return_value={name['batch']: {} for name in tags}), \
             patch('decision.dataset_manifest.rows', return_value=tags), \
             patch('decision.chat_submission.rows', return_value=tags), \
             patch('decision.dataset_dialogue.rows', return_value=tags):
            _, proposal = self.propose(request)
            scope = proposal['scope']
            for text in ('train_350', 'pred_150', 'YD_6500', '模型 G', 'complete'):
                self.assertIn(text, scope)
            with patch('decision.chat_runtime.execute', return_value={'submitted': 'run_1'}) as execute:
                reply, _ = self.turn(chat_followup.APPROVE)
            self.assertIn('run_1', reply)
            self.assertIn('已登记数据', execute.call_args.args[4]['request'])
