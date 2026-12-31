"""The Windows side in Python: where the folder may sit, the daily task, the saved password, the daily run's log."""

import io
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from anti_data_broker import cli, dashboard, install, storage, winsys

from .support import FdbCase


class PlaceTests(FdbCase):
    def kinds(self, folder, **env):
        home = Path('D:/Profiles/avery')
        env = dict({'TEMP': 'D:/Profiles/avery/Temp', 'PROGRAMFILES': 'C:/Program Files', 'PROGRAMFILES(X86)': 'C:/Program Files (x86)'}, **env)
        with mock.patch('tempfile.gettempdir', return_value=env['TEMP']):
            return [kind for kind, _ in winsys.place_problems(folder, env, home)]

    def test_inside_the_zip_or_temp_stops(self):
        self.assertEqual(self.kinds('D:/Profiles/avery/Temp/Temp1_AntiDataBroker.zip/AntiDataBroker'), ['stop'])
        self.assertEqual(self.kinds('D:/stuff/AntiDataBroker.zip/AntiDataBroker'), ['stop'])

    def test_program_files_stops(self):
        self.assertEqual(self.kinds('C:/Program Files/AntiDataBroker'), ['stop'])
        self.assertEqual(self.kinds('C:/Program Files (x86)/AntiDataBroker'), ['stop'])

    def test_downloads_and_onedrive_warn(self):
        self.assertEqual(self.kinds('D:/Profiles/avery/Downloads/AntiDataBroker'), ['warn'])
        self.assertEqual(self.kinds('E:/CloudSync/Documents/AntiDataBroker', OneDrive='E:/CloudSync'), ['warn'])

    def test_documents_is_fine(self):
        self.assertEqual(self.kinds('D:/Profiles/avery/Documents/AntiDataBroker'), [])
        self.assertEqual(self.kinds('C:/AntiDataBroker (1)'), [])


class TaskTests(unittest.TestCase):
    def test_the_task_is_valid_xml_with_the_command_and_settings(self):
        xml = winsys.task_xml('C:/A & B/python/pythonw.exe', '"C:/A & B/app/anti_data_broker.py" daily --limit 40', 'C:/A & B/app', ['09:30', '18:00'], 'Sends <letters>')
        root = ET.fromstring(xml.split('\n', 1)[1])
        ns = {'t': 'http://schemas.microsoft.com/windows/2004/02/mit/task'}
        self.assertEqual(root.find('.//t:Command', ns).text, 'C:/A & B/python/pythonw.exe')
        self.assertIn('daily --limit 40', root.find('.//t:Arguments', ns).text)
        self.assertEqual([at.text for at in root.findall('.//t:StartBoundary', ns)], ['2026-01-01T09:30:00', '2026-01-01T18:00:00'])
        self.assertEqual(root.find('.//t:StartWhenAvailable', ns).text, 'true')

    def test_the_program_runs_the_launcher_windowless(self):
        command = winsys.program('daily', windowless=True)
        self.assertEqual(Path(command[1]).name, 'anti_data_broker.py')
        self.assertTrue(Path(command[1]).is_file())
        self.assertEqual(command[2:], ['daily'])


@unittest.skipUnless(os.name == 'nt', 'Windows only')
class PasswordTests(FdbCase):
    def test_saved_password_reads_back_without_spaces(self):
        winsys.save_password('wxyz qrst uvwx mnop')
        self.assertNotIn('wxyz', winsys.secret_file().read_text())
        self.assertEqual(winsys.read_password(), 'wxyzqrstuvwxmnop')

    def test_with_saved_password_fills_the_environment_once(self):
        winsys.save_password('abcd')
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('FDB_SMTP_PASS', None)
            winsys.with_saved_password()
            self.assertEqual(os.environ['FDB_SMTP_PASS'], 'abcd')


class UnblockTests(FdbCase):
    def test_the_download_mark_comes_off(self):
        file = Path(self.folder.name, 'a.txt')
        file.write_text('x')
        if os.name != 'nt':
            self.skipTest('Windows streams')
        with open(str(file) + ':Zone.Identifier', 'w') as mark:
            mark.write('[ZoneTransfer]\nZoneId=3\n')
        self.assertGreaterEqual(winsys.unblock(self.folder.name), 1)
        self.assertFalse(os.path.exists(str(file) + ':Zone.Identifier'))


class DailyTests(FdbCase):
    def test_the_run_is_logged_and_sends_only_with_a_password(self):
        seen = []

        class Run:
            def __init__(self, line, **options):
                seen.append(line)
                self.stdout, self.returncode = io.StringIO('Wrote 3 letters.\n'), 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with mock.patch.object(install.subprocess, 'Popen', Run), mock.patch.object(winsys, 'read_password', return_value=None), \
                mock.patch.dict(os.environ, {}, clear=False), mock.patch('sys.stdout', io.StringIO()):
            os.environ.pop('FDB_SMTP_PASS', None)
            self.assertEqual(install.daily(25), 0)
        self.assertEqual(seen[0][-3:], ['auto', '--limit', '25'])
        log = next((storage.home() / 'logs').glob('auto-*.log')).read_text(encoding='utf-8')
        self.assertIn('No saved app password', log)
        self.assertIn('Wrote 3 letters.', log)
        self.assertIn('exit code 0', log)


class WindowlessTests(FdbCase):
    def test_no_console_writes_to_the_background_log(self):
        with mock.patch.object(sys, 'stdout', None), mock.patch.object(sys, 'stderr', sys.stderr):
            cli.quiet_window()
            print('hello from nowhere')
            sys.stdout.flush()
            self.assertIn('hello from nowhere', (storage.home() / 'logs' / 'background.log').read_text(encoding='utf-8'))
            sys.stdout.close()

    def test_buttons_run_through_the_launcher_and_typing_windows_get_a_console(self):
        self.assertEqual(Path(dashboard.tool_command(['status'])[1]).name, 'anti_data_broker.py')
        with mock.patch.object(sys, 'executable', str(Path(sys.executable).with_name('pythonw.exe'))):
            console = Path(dashboard.tool_command(['setup'], console=True)[0]).name.lower()
        self.assertEqual(console, 'python.exe' if Path(sys.executable).with_name('python.exe').is_file() else 'pythonw.exe')

    def test_no_dashboard_running_means_none(self):
        self.assertIsNone(dashboard.running_already())


class TwoCopiesTests(unittest.TestCase):
    """Each extracted copy is one person's: a second copy on the same PC gets its own task, never the first one's."""

    def setUp(self):
        self.tasks = {}

        def schtasks(*words):
            done = mock.Mock(returncode=0, stdout='', stderr='')
            if words[:3] == ('/Query', '/FO', 'CSV'):
                done.stdout = ''.join('"\\' + name + '","N/A","Ready"\n' for name in self.tasks)
            elif words[0] == '/Query' and '/XML' in words:
                done.stdout = '<Arguments>"' + self.tasks.get(words[2], '') + '\\anti_data_broker.py" daily</Arguments>'
            return done
        for patch in (mock.patch.object(winsys, 'schtasks', side_effect=schtasks), mock.patch.object(winsys.getpass, 'getuser', return_value='Sam')):
            patch.start()
            self.addCleanup(patch.stop)

    def name_for(self, folder):
        with mock.patch.object(storage, 'install_folder', return_value=Path(folder)):
            return winsys.task_name_for(), winsys.my_tasks()

    def test_a_new_task_is_named_after_the_windows_user(self):
        # Another user's task is not shown to this one, yet its name is taken for the whole PC.
        self.assertEqual(self.name_for('D:/Docs/AntiDataBroker'), ('Anti Data Broker (daily, Sam)', []))

    def test_a_copy_keeps_the_task_it_has_whatever_it_is_called(self):
        for name in ('Anti Data Broker (daily)', 'Anti Data Broker (daily, AntiDataBroker)', 'Anti Data Broker (daily, Sam)'):
            self.tasks.clear()
            self.tasks[name] = 'D:\\Docs\\AntiDataBroker\\app'
            self.assertEqual(self.name_for('D:/Docs/AntiDataBroker'), (name, [name]))

    def test_a_second_copy_gets_a_name_of_its_own(self):
        self.tasks['Anti Data Broker (daily)'] = 'D:\\Docs\\AntiDataBroker\\app'
        self.assertEqual(self.name_for('D:/Docs/AntiDataBroker (1)'), ('Anti Data Broker (daily, Sam)', []))
        self.tasks['Anti Data Broker (daily, Sam)'] = 'D:\\Docs\\AntiDataBroker (1)\\app'
        self.assertEqual(self.name_for('D:/Docs/New'), ('Anti Data Broker (daily, Sam, New)', []))
        self.tasks['Anti Data Broker (daily, Sam, New)'] = 'E:\\New\\app'
        self.assertEqual(self.name_for('D:/Docs/New'), ('Anti Data Broker (daily, Sam, New 2)', []))

    def test_a_user_name_with_other_letters_finds_its_task_again(self):
        winsys.getpass.getuser.return_value = 'Jos\u00e9: <x>'
        name = 'Anti Data Broker (daily, Jos\u00e9 x)'
        self.assertEqual(self.name_for('D:/Docs/Jos\u00e9/AntiDataBroker'), (name, []))
        with mock.patch.object(winsys, 'schtasks') as schtasks:  # as Windows prints it: in another code page
            schtasks.side_effect = lambda *words: mock.Mock(stdout='"\\Anti Data Broker (daily, Jos\u201a x)","N/A","Ready"\n' if '/XML' not in words else
                                                            '<Arguments>"D:\\Docs\\Jos\u201a\\AntiDataBroker\\app\\x.py" daily</Arguments>' if words[2] == name else '')
            self.assertEqual(self.name_for('D:/Docs/Jos\u00e9/AntiDataBroker'), (name, [name]))

    def test_a_similar_folder_name_is_not_ours(self):
        self.assertFalse(winsys.ours('"D:\\Docs\\AntiDataBroker2\\app\\anti_data_broker.py"', 'D:/Docs/AntiDataBroker'))
        self.assertTrue(winsys.ours('"D:\\Docs\\AntiDataBroker\\app\\anti_data_broker.py"', 'D:/Docs/AntiDataBroker'))


class PolicyTests(FdbCase):
    def test_setup_shows_the_policy_before_it_asks_anything(self):
        with mock.patch.object(winsys, 'place_problems', return_value=[('stop', 'Not here.')]), mock.patch.object(install.updater, 'repo', return_value='owner/name'), \
                mock.patch('builtins.input', side_effect=AssertionError('asked')), mock.patch('sys.stdout', new_callable=io.StringIO) as out:
            self.assertEqual(install.install(), 1)
        said = out.getvalue()
        self.assertIn('you accept its use and privacy policy', said)
        self.assertIn('https://github.com/owner/name/blob/main/policy.md', said)
        self.assertLess(said.index('policy.md'), said.index('Not here.'))
