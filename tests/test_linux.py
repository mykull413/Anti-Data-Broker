"""Linux, from the command line: app passwords from FDB_SMTP_PASS, cron for the daily run, and no Thunderbird add-on."""
import io
import os
from pathlib import Path
from unittest import mock

from anti_data_broker import commands, dashboard, errors, install, mailboxes, mailsetup, storage, tbridge, winsys

from tests.support import FdbCase

MAIN, OTHER = 'avery@example.com', 'other@example.com'


class LinuxTests(FdbCase):

    def setUp(self):
        super().setUp()
        storage.windows.return_value = False
        self.person()
        self.state['profile']['email2'] = OTHER

    def said(self, act, answers=()):
        with mock.patch('sys.stdout', io.StringIO()) as out, mock.patch.object(mailsetup.prompts, 'read_prompt', side_effect=[*answers, *[EOFError()] * 5]):
            act()
        return out.getvalue()

    def test_every_address_starts_with_an_app_password(self):
        self.assertEqual(mailboxes.default_way(MAIN), 'direct')
        self.assertEqual([how for how, _ in mailboxes.choices(MAIN)], ['direct'])
        for domain in ('yahoo.com', 'outlook.com', 'proton.me'):
            self.assertEqual(mailboxes.route(self.state, 'avery@' + domain), 'direct')

    def test_thunderbird_is_never_waited_for(self):
        self.state['routes'] = {MAIN: 'thunderbird'}  # records copied from a Windows PC
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))
        with self.assertRaisesRegex(errors.Oops, 'Windows only'):
            commands.do_mailbox(self.state, MAIN, 'thunderbird')

    def test_a_tested_password_keeps_the_servers_and_is_not_saved(self):
        found = {'imap': 'imap.example.com', 'smtp': 'smtp.example.com', 'port': 465, 'help': 'x', 'typed': False}
        with mock.patch.object(mailsetup, 'servers', return_value=found), mock.patch.object(mailsetup, 'test') as test, \
                mock.patch.object(winsys, 'save_password') as save, mock.patch.object(tbridge, 'register') as register:
            said = self.said(lambda: commands.do_mailbox(self.state, MAIN), ['abcd efgh ijkl mnop'])
            self.assertEqual(test.call_args[0][3], 'abcdefgh' + 'ijklmnop')
            self.assertIn('FDB_SMTP_PASS', said)
            self.assertNotIn('Thunderbird', said)
            self.assertEqual(self.state['profile']['servers']['smtp'], 'smtp.example.com')
            os.environ['FDB_SMTP_PASS'] = 'already-set'  # the one in the settings file is tested without a question
            self.said(lambda: commands.do_mailbox(self.state, MAIN))
            self.assertEqual(test.call_args[0][3], 'already-set')
        save.assert_not_called()
        register.assert_not_called()

    def test_no_password_leaves_it_and_says_how_to_go_on(self):
        found = {'imap': 'imap.example.com', 'smtp': 'smtp.example.com', 'port': 465, 'help': 'x', 'typed': False}
        with mock.patch.object(mailsetup, 'servers', return_value=found):
            said = self.said(lambda: commands.do_mailbox(self.state, MAIN))
        self.assertIn('mailbox ' + MAIN, said)

    def test_setup_does_not_ask_about_other_addresses(self):
        storage.save(self.state)
        mailsetup.NEW[:] = [OTHER]
        said = self.said(mailsetup.follow_up)
        self.assertIn('are not read', said)
        with self.assertRaisesRegex(errors.Oops, 'only the address'):
            commands.do_mailbox(self.state, OTHER, 'app-password')

    def test_nothing_sends_you_to_setup_cmd(self):
        with mock.patch.object(winsys, 'daily_run', return_value=None), self.assertRaisesRegex(errors.Oops, 'cron'):
            commands.do_schedule('on')
        self.assertIn('anti_data_broker.py setup', self.said(install.install))
        rows = {row['address']: row for row in dashboard.mail_panel(self.state)}
        self.assertTrue(rows[MAIN]['choices'])
        self.assertEqual(rows[OTHER]['choices'], [])

    def test_the_guide_the_messages_name_is_there(self):
        self.assertTrue((Path(__file__).resolve().parent.parent / 'linux' / 'README.md').is_file())
