"""update: GitHub releases, checked against their checksum, installed over the program only; Auto update on or off."""

import contextlib
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from unittest import mock

from anti_data_broker import VERSION, cli, dashboard, errors, roster, storage, updater

from .support import FdbCase

REPO = 'someone/anti-data-broker'
LOADED = {'in_registry': 900, 'new': 3, 'with_email': 800, 'dropped': 1, 'from': 'the live registry', 'pulled': ''}


def release_zip(version, extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('AntiDataBroker/app/anti_data_broker.py', 'print(1)\n')
        z.writestr('AntiDataBroker/app/src/anti_data_broker/__init__.py', "VERSION = '" + version + "'\n")
        z.writestr('AntiDataBroker/README.txt', 'read me\n')
        z.writestr('AntiDataBroker/python/python.exe', 'not touched')
        z.writestr('AntiDataBroker/data/state.json', '{}')
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return out.getvalue()


class Releases:
    """GitHub, as the updater sees it: the latest release and its two files."""

    def __init__(self, version, data=None, digest=None):
        self.data = data or release_zip(version)
        self.digest = digest or hashlib.sha256(self.data).hexdigest()
        base = 'https://github.com/' + REPO + '/releases/download/v' + version + '/'
        self.release = {'tag_name': 'v' + version, 'html_url': 'https://github.com/' + REPO + '/releases/tag/v' + version,
                        'assets': [{'name': updater.ZIP, 'browser_download_url': base + updater.ZIP},
                                   {'name': updater.SUM, 'browser_download_url': base + updater.SUM}]}
        self.asked = []

    def __call__(self, url, accept='', most=0):
        self.asked.append(url)
        if url.endswith('/releases/latest'):
            return json.dumps(self.release).encode()
        return self.data if url.endswith(updater.ZIP) else (self.digest + '  AntiDataBroker.zip\n').encode()


def newer():
    parts = list(updater.version(VERSION)) + [0, 0, 0]
    return '.'.join(str(n) for n in parts[:2] + [parts[2] + 1])


class UpdateTests(FdbCase):

    def setUp(self):
        super().setUp()
        self.top = Path(self.folder.name) / 'AntiDataBroker'
        (self.top / 'app' / 'src' / 'anti_data_broker').mkdir(parents=True)
        (self.top / 'app' / 'anti_data_broker.py').write_text('print(0)\n')
        (self.top / 'app' / 'src' / 'anti_data_broker' / '__init__.py').write_text("VERSION = '" + VERSION + "'\n")
        (self.top / 'app' / 'src' / 'anti_data_broker' / 'gone.py').write_text('old\n')
        (self.top / 'python').mkdir()
        (self.top / 'python' / 'python.exe').write_text('the real one')
        patcher = mock.patch.object(updater, 'repo', return_value=REPO)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_update_source_asks_nobody(self):
        with mock.patch.object(updater, 'repo', return_value=''), mock.patch('urllib.request.urlopen') as asked, \
                mock.patch.object(roster, 'load_brokers', return_value=LOADED), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['update']), 0)
        asked.assert_not_called()
        self.assertIn('No update source', shown.getvalue())

    def test_up_to_date_changes_nothing(self):
        github = Releases(VERSION)
        self.assertIn('is up to date', updater.install(self.state, github, self.top))
        self.assertEqual(len(github.asked), 1)
        self.assertTrue((self.top / 'app' / 'src' / 'anti_data_broker' / 'gone.py').exists())

    def test_a_newer_release_replaces_the_program_only(self):
        said = updater.install(self.state, Releases(newer()), self.top)
        self.assertIn('to ' + newer(), said)
        self.assertEqual((self.top / 'app' / 'anti_data_broker.py').read_text(), 'print(1)\n')
        self.assertEqual((self.top / 'README.txt').read_text(), 'read me\n')
        self.assertFalse((self.top / 'app' / 'src' / 'anti_data_broker' / 'gone.py').exists())
        self.assertEqual((self.top / 'python' / 'python.exe').read_text(), 'the real one')
        self.assertFalse((self.top / 'data' / 'state.json').exists())
        self.assertEqual(self.state['update']['installed'], newer())
        self.assertTrue((storage.home() / 'updates' / ('app-' + VERSION) / 'anti_data_broker.py').is_file(), 'the old program is kept')

    def test_a_download_that_does_not_match_its_checksum_is_refused(self):
        with self.assertRaises(errors.Oops) as said:
            updater.install(self.state, Releases(newer(), digest='0' * 64), self.top)
        self.assertIn('checksum', str(said.exception))
        self.assertEqual((self.top / 'app' / 'anti_data_broker.py').read_text(), 'print(0)\n')

    def test_a_file_outside_the_folder_is_refused(self):
        data = release_zip(newer(), {'AntiDataBroker/app/../../evil.py': 'x'})
        with self.assertRaises(errors.Oops):
            updater.install(self.state, Releases(newer(), data=data), self.top)
        self.assertFalse((Path(self.folder.name) / 'evil.py').exists())

    def test_a_release_pointing_elsewhere_is_refused(self):
        github = Releases(newer())
        github.release['assets'][0]['browser_download_url'] = 'https://example.org/AntiDataBroker.zip'
        self.assertIn('somewhere other than its own GitHub page', updater.install(self.state, github, self.top))
        self.assertEqual(len(github.asked), 1, 'nothing was downloaded')
        self.assertEqual((self.top / 'app' / 'anti_data_broker.py').read_text(), 'print(0)\n')

    def test_an_older_version_inside_is_refused(self):
        with self.assertRaises(errors.Oops) as said:
            updater.install(self.state, Releases(newer(), data=release_zip('0.0.1')), self.top)
        self.assertIn('not newer', str(said.exception))

    def test_a_daily_run_asks_github_at_most_once_a_day(self):
        github = Releases(newer())
        storage.save(self.state)
        self.assertIn('is out. Auto update is off', updater.after_run(github))
        self.assertEqual(len(github.asked), 1, 'auto update off: it only looks')
        self.assertEqual(updater.after_run(github), '', 'a second run the same day asks nobody')
        self.assertEqual(len(github.asked), 1)
        later = storage.load()
        later['update']['checked_at'] -= updater.CHECK_EVERY
        storage.save(later)
        self.assertIn('is out', updater.after_run(github), 'a day later it asks again')
        self.assertEqual(len(github.asked), 2)
        # A check that failed is tried again on the next run.
        broken = mock.Mock(side_effect=errors.Oops('GitHub did not answer'))
        later = storage.load()
        later['update']['checked_at'] -= updater.CHECK_EVERY
        storage.save(later)
        self.assertIn('GitHub did not answer', updater.after_run(broken))
        self.assertIn('is out', updater.after_run(github))

    def test_auto_update_is_off_until_turned_on(self):
        self.assertFalse(updater.is_on(self.state))
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            cli.main(['update', 'on'])
        self.assertIn('Auto update: On', shown.getvalue())
        self.assertTrue(updater.is_on(storage.load()))

    def update(self, *words, **lists):
        """Run the update command with the lists' own download standing in. Returns (code, what it said, times the lists were asked)."""
        storage.save(self.state)
        with mock.patch.object(roster, 'load_brokers', **lists) as asked, mock.patch.object(updater, 'install', return_value='Program looked at.') as program, \
                mock.patch.object(updater, 'check', return_value=None), contextlib.redirect_stdout(io.StringIO()) as shown:
            code = cli.main(['update', *words])
        return code, shown.getvalue(), asked.call_count, program.call_count

    def test_check_for_updates_brings_the_lists_up_to_date_too(self):
        code, said, lists, program = self.update(return_value={**LOADED, 'pulled': 'Broker lists updated from GitHub (version 2).'})
        self.assertEqual((code, lists, program), (0, 1, 1), 'the lists are asked once')
        self.assertLess(said.index('Broker lists updated from GitHub'), said.index('Program looked at.'))
        self.assertIn('New to your list: 3', said)
        self.assertIn('nothing newer', self.update(return_value=LOADED)[1])

    def test_lists_that_fail_do_not_stop_the_program_update(self):
        code, said, _, program = self.update(side_effect=errors.Oops('Could not reach any registry.'))
        self.assertEqual((code, program), (0, 1))
        self.assertIn('Could not reach any registry.', said)
        self.assertIn('The lists were not brought up to date.', said)

    def test_only_looking_or_switching_auto_update_leaves_the_lists(self):
        for word in ('check', 'on', 'off'):
            self.assertEqual(self.update(word, return_value=LOADED)[2:], (0, 0), word)

    def test_the_dashboard_has_a_button_for_the_lists_alone_and_one_for_both(self):
        self.assertEqual(dashboard.arguments('brokers', {}), ['brokers'])
        self.assertIn('>Update broker lists<', dashboard.PAGE)
        self.assertIn('>Check for updates<', dashboard.PAGE)

    def test_get_help_opens_the_issues_page_and_the_official_steps_have_no_button(self):
        self.assertEqual(dashboard.snapshot()['update']['help'], 'https://github.com/' + REPO + '/issues')
        with mock.patch.object(updater, 'repo', return_value=''):
            self.assertEqual(dashboard.snapshot()['update']['help'], '', 'no project page, no button')
        self.assertNotIn('Free official steps', re.sub(r'<!--.*?-->', '', dashboard.PAGE, flags=re.S))
        self.assertIn('more', dashboard.COMMANDS, 'only the button is gone')

    def test_replies_by_hand_have_no_section_but_still_work_typed(self):
        self.assertNotIn('A broker answered', dashboard.PAGE)
        self.assertNotIn('savedf', dashboard.PAGE)
        self.assertTrue({'reply', 'saved'} <= set(dashboard.COMMANDS))

    def test_version_flag(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit) as ended:
            cli.main(['--version'])
        self.assertEqual(ended.exception.code, 0)
        self.assertEqual(shown.getvalue().strip(), 'Anti Data Broker ' + VERSION)
