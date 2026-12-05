"""Conversation history stays scoped to one workspace and one assistant surface."""
import tempfile
import unittest
from pathlib import Path

from decision.conversations import get_session, list_sessions, new_session, delete_session, save_session


class ConversationsTests(unittest.TestCase):
    def test_new_chat_and_plan_draft_are_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = list_sessions(root, 'planner')[0]['id']
            save_session(root, 'planner', first, [{'role':'user','content':'用 2023 训练'},
                                                   {'role':'assistant','content':'计划草案'}],
                         draft_plan={'train_batch':'2023'})
            second = new_session(root, 'planner')
            self.assertEqual(get_session(root, 'planner', second)['messages'], [])
            self.assertEqual(get_session(root, 'planner', first)['draft_plan']['train_batch'], '2023')
            self.assertEqual(get_session(root, 'planner', first)['title'], '用 2023 训练')
            knowledge = list_sessions(root, 'knowledge')[0]
            self.assertEqual(knowledge['messages'], [])
            saved = root / '.maizegs_conversations/planner.json'
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)

    def test_namespace_rejects_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                list_sessions(Path(directory), '../other')

    def test_delete_selected_conversation_keeps_other_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = list_sessions(root, 'knowledge')[0]['id']
            save_session(root, 'knowledge', first, [{'role': 'user', 'content': '文献问题'}])
            second = new_session(root, 'knowledge')
            planner = list_sessions(root, 'planner')[0]['id']
            remaining = delete_session(root, 'knowledge', first)
            self.assertEqual(remaining, second)
            self.assertEqual(len(list_sessions(root, 'knowledge')), 1)
            self.assertEqual(list_sessions(root, 'planner')[0]['id'], planner)
            replacement = delete_session(root, 'knowledge', second)
            self.assertNotEqual(replacement, second)


if __name__ == '__main__':
    unittest.main()
