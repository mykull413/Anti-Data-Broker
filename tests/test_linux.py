"""Linux, from the command line: passwords in private files, cron for the daily run, and no Thunderbird add-on."""
import io
import os
import subprocess
from pathlib import Path
from unittest import mock

from anti_data_broker import cli, commands, cron, dashboard, errors, install, mailboxes, mailsetup, storage, tbridge, winsys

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

    FOUND = {'imap': 'imap.example.com', 'smtp': 'smtp.example.com', 'port': 465, 'help': 'x', 'typed': False}

    def mailbox(self, address, answers=()):
        """Give an address its password, with the servers found and the test passed. What was said, and what was tested."""
        with mock.patch.object(mailsetup, 'servers', return_value=dict(self.FOUND)), mock.patch.object(mailsetup, 'test') as test, \
                mock.patch.object(tbridge, 'register') as register:
            said = self.said(lambda: commands.do_mailbox(self.state, address), answers)
        register.assert_not_called()
        self.assertNotIn('Thunderbird', said)
        return said, test.call_args and test.call_args[0][3]

    def test_a_tested_password_is_saved_for_you_alone_and_used_by_every_command(self):
        said, tested = self.mailbox(MAIN, ['abcd efgh ijkl mnop'])
        self.assertEqual(tested, 'abcdefgh' + 'ijklmnop')
        self.assertIn('not encrypted', said)
        self.assertEqual(self.state['profile']['servers']['smtp'], 'smtp.example.com')
        file = storage.home() / 'app.password'
        self.assertEqual(winsys.read_password(), tested)
        if os.name != 'nt':
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with mock.patch.object(winsys, 'LOADED', None), mock.patch.dict(os.environ):
            cli.saved_password_here(self.state)
            self.assertEqual(os.environ['FDB_SMTP_PASS'], tested)
        with mock.patch.object(winsys, 'LOADED', None), mock.patch.dict(os.environ):
            cli.saved_password_here(dict(self.state, password_for='earlier@example.net'))
            self.assertNotIn('FDB_SMTP_PASS', os.environ, 'another address\'s password never goes to this one\'s server')

    def test_one_typed_on_the_dashboard_is_saved_the_same_way(self):
        storage.save(self.state)
        for address, secret in ((MAIN, 'account-password'), (OTHER, 'other-secret')):
            with mock.patch.object(mailsetup, 'found_servers', return_value=dict(self.FOUND)), mock.patch.object(mailsetup, 'test') as test:
                said = self.said(lambda: mailsetup.save_typed({'address': address, 'password': secret}))
            self.assertEqual(test.call_args[0][3], secret)
            self.assertIn('not encrypted', said)
            self.assertNotIn(secret, said)
        self.assertEqual((winsys.read_password(), mailboxes.password(OTHER)), ('account-password', 'other-secret'))
        if os.name != 'nt':
            self.assertEqual((storage.home() / 'app.password').stat().st_mode & 0o777, 0o600)

    def test_the_settings_file_goes_first(self):
        with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'already-set'}):
            self.assertEqual(self.mailbox(MAIN)[1], 'already-set', 'tested without a question')
            self.assertIsNone(winsys.read_password(), 'and not written down twice')
            with mock.patch.object(mailsetup, 'servers', return_value=dict(self.FOUND)), \
                    mock.patch.object(mailsetup, 'test', side_effect=[errors.Oops('It said no.'), None]):
                said = self.said(lambda: commands.do_mailbox(self.state, MAIN), ['y', 'n', 'another-one'])
        self.assertIn('Take that line out', said)

    def test_no_password_leaves_it_and_says_how_to_go_on(self):
        self.assertIn('mailbox ' + MAIN, self.mailbox(MAIN)[0])

    def test_your_other_addresses_are_read_too(self):
        said, tested = self.mailbox(OTHER, ['secret-of-the-other'])
        self.assertIn('is read with its app password', said)
        self.assertEqual((mailboxes.password(OTHER), tested), ('secret-of-the-other',) * 2)
        self.assertEqual(self.state['readers'][OTHER]['host'], 'imap.example.com')
        self.assertIsNone(winsys.read_password(), 'the one that sends keeps its own')
        self.assertEqual(mailboxes.forget_all(), 1)
        self.assertIsNone(mailboxes.password(OTHER))

    def test_setup_asks_about_other_addresses(self):
        storage.save(self.state)
        mailsetup.NEW[:] = [OTHER]
        self.assertIn('is not read', self.said(mailsetup.follow_up, ['n', 'n']))

    def test_a_password_saved_by_windows_is_passed_over(self):
        (storage.home() / storage.SECRET_NAME).write_text('00ff', encoding='ascii')
        self.assertIsNone(winsys.read_password())

    def test_records_copied_from_windows_are_asked_for_their_passwords(self):
        self.state.update(routes={MAIN: 'direct', OTHER: 'thunderbird'}, readers={OTHER: {'host': 'imap.example.com'}}, password_for=MAIN)
        storage.save(self.state)
        self.assertTrue(mailsetup.missing(self.state, MAIN))
        self.assertIn('none is saved on this computer yet', self.said(lambda: commands.do_mailbox(self.state)))
        self.assertIn('No app password is saved', {row['address']: row for row in dashboard.mail_panel(self.state)}[OTHER]['problem'])
        with mock.patch.object(mailsetup, 'servers', side_effect=lambda *a, **k: dict(self.FOUND)), mock.patch.object(mailsetup, 'test'):
            said = self.said(mailsetup.follow_up, ['y', 'first-secret', 'y', 'other-secret'])
        self.assertIn('No app password is saved on this computer for ' + MAIN, said)
        self.assertEqual((winsys.read_password(), mailboxes.password(OTHER)), ('first-secret', 'other-secret'))
        self.assertFalse(mailsetup.missing(None, MAIN) or mailsetup.missing(None, OTHER))

    def test_a_password_in_the_settings_file_is_not_asked_for(self):
        (storage.home() / 'settings').write_text("export FDB_SMTP_PASS='x'\n", encoding='utf-8')
        self.assertFalse(mailsetup.missing(self.state, MAIN))

    def test_the_dashboard_says_how_to_save_a_password(self):
        storage.save(self.state)
        with mock.patch.dict(os.environ), mock.patch.object(winsys, 'LOADED', None):
            os.environ.pop('FDB_SMTP_PASS', None)
            for command in ('send', 'inbox'):
                with self.assertRaisesRegex(errors.Oops, 'Your info and Settings.*' + MAIN):
                    dashboard.run(command, {})

    def test_nothing_sends_you_to_setup_cmd(self):
        with mock.patch.object(winsys, 'daily_run', return_value=None), self.assertRaisesRegex(errors.Oops, 'anti_data_broker.py install'):
            commands.do_schedule('on')
        rows = {row['address']: row for row in dashboard.mail_panel(self.state)}
        self.assertTrue(rows[MAIN]['choices'])
        self.assertTrue(rows[OTHER]['choices'])

    def test_the_guide_the_messages_name_is_there(self):
        self.assertTrue((Path(__file__).resolve().parent.parent / 'linux' / 'README.md').is_file())


class CronTests(FdbCase):
    """The daily run in a pretend crontab."""

    OTHERS = ['# my own lines', 'MAILTO=""', '30 2 * * * /usr/bin/backup --all', '0 5 * * 1 python3 /elsewhere/anti_data_broker.py daily --limit 5']

    def setUp(self):
        super().setUp()
        storage.windows.return_value = False
        self.table, self.refused = None, ''

        def crontab(*words, given=None):
            if self.refused:
                return subprocess.CompletedProcess([], 1, '', self.refused)
            if words == ('-',):
                self.table = given
                return subprocess.CompletedProcess([], 0, '', '')
            return subprocess.CompletedProcess([], 1, '', 'no crontab for avery') if self.table is None else subprocess.CompletedProcess([], 0, self.table, '')
        patcher = mock.patch.object(cron, 'crontab', crontab)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_is_made_changed_switched_off_and_removed_and_your_own_lines_stay(self):
        self.assertIsNone(winsys.daily_run())
        self.table = '\n'.join(self.OTHERS) + '\n'
        winsys.make_task(25, ['18:30', '09:05'])
        self.assertEqual(self.table.splitlines()[:4], self.OTHERS)
        self.assertEqual([line.split(' * * * ')[0] for line in self.table.splitlines()[4:]], ['5 9', '30 18'])
        self.assertEqual(winsys.daily_run(), {'times': ['09:05', '18:30'], 'limit': 25, 'on': True})
        with mock.patch('builtins.print'):
            commands.do_schedule('off')
            self.assertEqual(winsys.daily_run(), {'times': ['09:05', '18:30'], 'limit': 25, 'on': False})
            commands.do_schedule('07:00', 10)
            self.assertEqual(winsys.daily_run()['on'], False)
            commands.do_schedule('on')
        self.assertEqual(winsys.daily_run(), {'times': ['07:00'], 'limit': 10, 'on': True})
        self.assertTrue(cron.remove())
        self.assertEqual(self.table.splitlines(), self.OTHERS)
        self.assertFalse(cron.remove())

    def test_a_line_typed_from_the_guide_is_this_copys_too(self):
        top = cron.folder()
        with mock.patch.object(cron.Path, 'home', return_value=top.parent):
            for home in ('$HOME', '${HOME}', '~'):
                self.table = '5 9 * * * . ' + home + '/' + top.name + '/data/settings; cd ' + home + '/' + top.name + ' && python3 anti_data_broker.py daily --limit 40 >/dev/null 2>&1\n'
                if os.name != 'nt':  # a Windows path has other slashes
                    self.assertEqual(winsys.daily_run(), {'times': ['09:05'], 'limit': 40, 'on': True}, home)
                    winsys.make_task(20)
                    self.assertEqual(len(self.table.splitlines()), 1, 'not a second run beside it')
        self.assertFalse(cron.ours('5 9 * * * cd ' + str(top) + '-old && python3 anti_data_broker.py daily'))
        self.assertFalse(cron.ours('# 5 9 * * * cd ' + str(top) + ' && python3 anti_data_broker.py daily'))

    def test_a_crontab_that_cannot_be_read_is_never_written_over(self):
        self.refused = 'you are not allowed to use this program'
        with self.assertRaisesRegex(errors.Oops, 'could not be read'):
            winsys.make_task()
        self.assertIsNone(self.table)
        self.assertIsNone(winsys.daily_run())

    def test_the_command_reads_the_settings_file_and_a_percent_sign_does_not_cut_it(self):
        with mock.patch.object(cron, 'folder', return_value=Path('/srv/100% mine')):
            said = cron.command(7)
        self.assertIn("'/srv/100\\% mine'" if os.name != 'nt' else '100\\% mine', said)
        self.assertIn('settings', said)
        self.assertIn('daily --limit 7', said)

    def test_setup_goes_from_details_to_the_daily_run(self):
        self.person()
        self.state['profile']['email2'] = OTHER
        storage.save(self.state)
        asked = []

        def set_up(state, address, *more):
            asked.append(address)
            return 'direct'
        with mock.patch.object(cli, 'main', return_value=0) as details, mock.patch.object(mailsetup, 'set_up', set_up), \
                mock.patch.object(mailsetup.prompts, 'read_prompt', return_value=''), mock.patch('builtins.input', return_value='y'), \
                mock.patch.object(cron, 'running', return_value=False), mock.patch.object(winsys, 'make_shortcut') as shortcut, \
                mock.patch.object(install.moving, 'earlier', return_value=None), mock.patch('sys.stdout', io.StringIO()) as out:
            self.assertEqual(install.install(), 0)
        details.assert_called_once_with(['setup', '--details-only'])
        shortcut.assert_not_called()
        self.assertEqual(asked, [MAIN, OTHER])
        self.assertEqual(winsys.daily_run(), {'times': ['09:00'], 'limit': 40, 'on': True})
        self.assertIn('cron is not running', out.getvalue())
        for windows_only in ('Setup.cmd', 'Thunderbird', 'Task Scheduler'):
            self.assertNotIn(windows_only, out.getvalue())

    def test_removing_it(self):
        self.person()
        winsys.make_task()
        winsys.save_password('secret-of-avery')
        mailboxes.save_password(OTHER, 'secret-of-the-other')
        with mock.patch('sys.stdout', io.StringIO()) as out:
            install.remove()
        self.assertEqual(self.table, '')
        self.assertIsNone(winsys.read_password())
        self.assertIsNone(mailboxes.password(OTHER))
        self.assertNotIn('shortcut', out.getvalue())


class NameServerTests(FdbCase):
    ANSWER = (b'\x01\x02\x81\x80\x00\x01\x00\x02\x00\x00\x00\x00' b'\x04mine\x07example\x00\x00\x0f\x00\x01'
              b'\xc0\x0c\x00\x0f\x00\x01\x00\x00\x01\x00\x00\x09\x00\x14\x04late\xc0\x0c'
              b'\xc0\x0c\x00\x0f\x00\x01\x00\x00\x01\x00\x00\x0f\x00\x05\x03mx1\x05titan\xc0\x0c')

    def test_the_answer_of_a_name_server_is_read_in_order(self):
        self.assertEqual(mailboxes.read_dns(self.ANSWER), ['mx1.titan.mine.example', 'late.mine.example'])

    def test_it_is_asked_only_where_there_is_no_nslookup(self):
        def missing(*a, **k):
            raise FileNotFoundError
        with mock.patch.object(mailboxes, 'ask_dns', return_value=['mx1.titan.email']) as ask:
            self.assertEqual(mailboxes.mail_record('mine.example', missing), [])
            storage.windows.return_value = False
            self.assertEqual(mailboxes.find_servers('avery@mine.example', run=missing)['imap'], 'imap.titan.email')
        ask.assert_called_once_with('mine.example')

    def test_nslookup_on_linux_puts_the_order_first(self):
        said = 'mine.example\tmail exchanger = 10 mx1.titan.email.\n'
        self.assertEqual(mailboxes.mail_record('mine.example', lambda *a, **k: subprocess.CompletedProcess([], 0, said)), ['mx1.titan.email'])
