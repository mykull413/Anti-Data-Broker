"""The browser extension: its files, and that the tool keeps its details current."""

import json
import shutil
import subprocess
from unittest import mock

from anti_data_broker import extension, storage, tracker

from .support import FdbCase


class ExtensionTest(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['formonly'] = {'name': 'Form Only Data', 'email': '', 'website': 'https://formonly.example'}
        clip = mock.patch.object(extension, 'to_clipboard', return_value=False)
        clip.start()  # leave the real clipboard alone
        self.addCleanup(clip.stop)

    def test_it_is_not_written_until_you_set_it_up(self):
        storage.save(self.state)
        self.assertFalse(extension.folder().exists())

    def test_setup_writes_a_minimal_extension(self):
        message = extension.install(self.state)
        self.assertIn('Load unpacked', message)
        manifest = json.loads((extension.folder() / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['manifest_version'], 3)
        self.assertEqual(sorted(manifest['permissions']), ['activeTab', 'scripting'])  # no access to any site until you click
        self.assertNotIn('host_permissions', manifest)
        # Without a click it sees one thing: the dashboard on this computer, to say it is loaded.
        self.assertEqual([c['matches'] for c in manifest['content_scripts']], [['http://127.0.0.1/*']])
        hello = (extension.folder() / 'hello.js').read_text(encoding='utf-8')
        self.assertIn('meta[name="anti-data-broker-dashboard"]', hello)
        # It tells its own background one fixed word (look for a newer copy in the folder), and passes on nothing of the page.
        self.assertEqual(hello.count('sendMessage'), 1)
        hello = hello.replace("chrome.runtime.sendMessage('check-for-update')", '')
        for word in ('fetch', 'sendMessage', 'XMLHttpRequest', 'innerText', 'value'):
            self.assertNotIn(word, hello)
        for name in ('background.js', 'fill.js', 'data.json'):
            self.assertTrue((extension.folder() / name).is_file(), name)

    def test_saving_keeps_its_details_current(self):
        extension.install(self.state)
        read = lambda: json.loads((extension.folder() / 'data.json').read_text(encoding='utf-8'))
        self.assertEqual(read()['forms'], [])
        tracker.prepare_forms(self.state, 5, 'Form Only')
        storage.save(self.state)
        self.assertEqual([f['company'] for f in read()['forms']], ['Form Only Data'])
        self.assertEqual(extension.write(self.state), [])  # nothing changed, nothing written

    def test_an_older_copy_still_running_never_rolls_it_back(self):
        extension.install(self.state)
        manifest = extension.folder() / 'manifest.json'
        newer = json.loads(manifest.read_text(encoding='utf-8'))
        newer['version'] = '99.0'
        manifest.write_text(json.dumps(newer), encoding='utf-8')
        tracker.prepare_forms(self.state, 5, 'Form Only')
        self.assertEqual(extension.write(self.state), [])
        self.assertEqual(json.loads(manifest.read_text(encoding='utf-8'))['version'], '99.0')

    def test_the_folder_is_there_without_pressing_anything(self):
        """Setup writes it; for a setup from before that, the dashboard writes it when it first looks."""
        self.assertFalse(extension.folder().exists())
        self.assertTrue(extension.ready(self.state))
        self.assertTrue((extension.folder() / 'manifest.json').is_file())

    def test_its_scripts_parse(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        extension.install(self.state)
        for name in ('fill.js', 'background.js', 'hello.js'):
            done = subprocess.run(['node', '--check', str(extension.folder() / name)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, name + ': ' + done.stderr)
