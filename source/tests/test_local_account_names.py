import unittest

from deployment.local_server.account_names import valid_account_name, unix_account_name


class LocalAccountNames(unittest.TestCase):
    def test_demo_and_namespaced_users(self):
        self.assertTrue(valid_account_name('test'))
        self.assertTrue(valid_account_name('gs_zhangsan'))
        for name in ('wangy', 'root', 'gs_', 'gs_Alice', 'gs_a/b'):
            self.assertFalse(valid_account_name(name))
        self.assertEqual(unix_account_name('test'), 'maizegs_demo')
        self.assertEqual(unix_account_name('gs_zhangsan'), 'gs_zhangsan')
        with self.assertRaises(ValueError):
            unix_account_name('root')
