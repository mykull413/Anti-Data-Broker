"""The browser extension: its files, and that the tool keeps its details current."""

import json
import shutil
import subprocess
from unittest import mock

from fuck_data_brokers import extension, storage, tracker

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

    def test_its_scripts_parse(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        extension.install(self.state)
        for name in ('fill.js', 'background.js'):
            done = subprocess.run(['node', '--check', str(extension.folder() / name)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, name + ': ' + done.stderr)
