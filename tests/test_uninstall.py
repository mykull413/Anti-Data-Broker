"""Uninstall.cmd: it asks first, undoes this copy's setup, and deletes the records only when asked."""

import io
from unittest import mock

from anti_data_broker import dashboard, install, mailboxes, storage, tbridge, winsys
from .support import FdbCase


class UninstallTests(FdbCase):

    def run_remove(self, answers, **kwargs):
        storage.save(self.state)
        out = io.StringIO()
        with mock.patch('builtins.input', side_effect=answers), mock.patch('sys.stdout', out), \
                mock.patch.object(winsys, 'remove_tasks', return_value=['Anti Data Broker (daily)']) as tasks, \
                mock.patch.object(winsys, 'remove_shortcut', return_value=True), mock.patch.object(tbridge, 'unregister', return_value=True), \
                mock.patch.object(mailboxes, 'forget_all', return_value=0), mock.patch.object(dashboard, 'stop_running', return_value=True), \
                mock.patch.object(winsys, 'secret_file', return_value=storage.home() / 'app-password.dpapi'):
            code = install.remove(**kwargs)
        return code, out.getvalue(), tasks

    def test_saying_no_changes_nothing(self):
        code, said, tasks = self.run_remove(['n'], ask_first=True)
        self.assertEqual(code, 1)
        self.assertIn('Nothing was changed', said)
        tasks.assert_not_called()
        self.assertTrue((storage.home() / 'state.json').is_file())

    def test_it_undoes_the_setup_and_keeps_the_records_unless_asked(self):
        (storage.home() / 'app-password.dpapi').write_text('x', encoding='utf-8')
        code, said, tasks = self.run_remove(['y', 'n'], ask_first=True)
        self.assertEqual(code, 0)
        tasks.assert_called_once()
        for words in ('Stopped the dashboard', 'Removed the task', 'Removed the desktop shortcut', 'Deleted the saved app password',
                      'Thunderbird no longer starts this program', 'still in'):
            self.assertIn(words, said)
        self.assertFalse((storage.home() / 'app-password.dpapi').exists())
        self.assertTrue((storage.home() / 'state.json').is_file())

    def test_asked_it_deletes_the_records_too(self):
        code, said, tasks = self.run_remove(['y', 'y'], ask_first=True)
        self.assertEqual(code, 0)
        self.assertIn('Deleted ', said)
        self.assertFalse((storage.home() / 'state.json').exists())
        self.assertIn('delete the folder', said)

    def test_setup_remove_never_asks_and_keeps_the_records(self):
        code, said, tasks = self.run_remove([])
        self.assertEqual(code, 0)
        self.assertTrue((storage.home() / 'state.json').is_file())
