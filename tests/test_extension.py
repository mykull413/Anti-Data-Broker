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
        self.assertEqual(sorted(manifest['permissions']), ['activeTab', 'scripting', 'storage'])  # no access to any site until you click
        self.assertNotIn('host_permissions', manifest)
        self.assertEqual(manifest['optional_host_permissions'], ['https://*/*'])  # grants nothing: it may ask you, one site at a time
        # Without a click it sees one thing: the dashboard on this computer, to say it is loaded.
        self.assertEqual([c['matches'] for c in manifest['content_scripts']], [['http://127.0.0.1/*']])
        hello = (extension.folder() / 'hello.js').read_text(encoding='utf-8')
        self.assertIn('meta[name="anti-data-broker-dashboard"]', hello)
        # It tells its own background one fixed word (look for a newer copy in the folder) and the details the page holds out.
        self.assertEqual(hello.count('tell('), 2)
        self.assertIn("tell('check-for-update')", hello)
        self.assertIn('tell({details: event.detail})', hello)
        self.assertEqual(hello.count('sendMessage'), 1)
        for word in ('fetch', 'XMLHttpRequest', 'innerText', 'value'):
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

    def test_only_the_page_itself_can_ask_to_enter_a_box_from_another_site(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        script = '''const asked = [], listeners = [], on = {addListener: f => listeners.push(f)};
globalThis.chrome = {runtime: {onMessage: on, getURL: x => x, getManifest: () => ({version: '1'})}, action: {onClicked: {addListener() {}}},
  permissions: {request: async what => { asked.push(what.origins); return true; }}, scripting: {executeScript: async () => []}};
''' + extension.BACKGROUND + '''
const send = (message, sender) => { for (const f of listeners) f(message, sender, () => {}); };
const page = {tab: {id: 1}, frameId: 0};
send({allow: 'https://forms.example.com'}, page);
send({allow: 'https://forms.example.com'}, {tab: {id: 1}, frameId: 7});  // a box on the page
send({allow: 'https://forms.example.com'}, {});                          // no page at all
for (const bad of ['https://*', 'http://forms.example.com', 'https://a.example.com/*', '*://*/*', '']) send({allow: bad}, page);
console.log(JSON.stringify(asked));'''
        done = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [['https://forms.example.com/*']])

    def test_a_copy_on_another_computer_takes_the_details_from_the_dashboard(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        script = '''let folder = '{"values": {}, "forms": []}', kept = {};const listeners = [];
globalThis.fetch = async () => ({text: async () => folder, json: async () => ({version: '1'})});
globalThis.chrome = {runtime: {onMessage: {addListener: f => listeners.push(f)}, getURL: x => x, getManifest: () => ({version: '1'})}, action: {onClicked: {addListener() {}}},
  storage: {local: {get: async () => kept, set: async x => { kept = x; }, remove: async () => { kept = {}; }}}, permissions: {}, scripting: {}};
''' + extension.BACKGROUND + '''
const said = [], count = async () => said.push((await details()).forms.length);
const send = async (text, url, frameId = 0) => { for (const f of listeners) f({details: text}, {tab: {id: 1}, frameId, url}, () => {}); await new Promise(r => setTimeout(r, 5)); };
const page = 'http://127.0.0.1:8123/', one = '{"values": {}, "forms": [1]}';
console.warn = () => {};
(async () => {
  await count();
  await send(one, 'https://broker.example/'); await count();                    // not the dashboard
  await send(one, 'http://127.0.0.1.broker.example/'); await count();
  await send(one, page, 3); await count();                                      // a box in it
  await send('{"forms": 1}', page); await send('nonsense', page); await count();  // not details
  await send(one, page); await count();                                         // the dashboard: a copy which stands still
  folder = '{"values": {}, "forms": [1, 2]}'; await count();                    // the folder has moved on: it is newer
  await send(folder, page); said.push(Object.keys(kept).length);                // the same as the folder: nothing is kept
  console.log(JSON.stringify(said));
})();'''
        done = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), '[0,0,0,0,0,1,2,0]', done.stderr)

    def test_over_ssh_it_says_how_to_put_it_on_the_computer_in_front_of_you(self):
        with mock.patch.dict('os.environ', {'SSH_CONNECTION': '192.0.2.2 5000 192.0.2.9 22'}), mock.patch.object(extension.getpass, 'getuser', return_value='pat'):
            said = extension.install(self.state)
            self.assertIn('Put the extension on this computer', said)
            self.assertIn('scp -r "pat@192.0.2.9:' + extension.folder().as_posix() + '" .', said)
        with mock.patch.dict('os.environ', {'SSH_CONNECTION': 'fe80::1%2 5000 2001:db8::9 22'}):
            self.assertIn('@[2001:db8::9]:', extension.copy_command())
        with mock.patch.dict('os.environ'):
            for name in ('SSH_CONNECTION', 'SSH_CLIENT'):
                extension.os.environ.pop(name, None)
            self.assertFalse(extension.over_ssh())
            self.assertNotIn('scp', extension.install(self.state))

    def test_a_box_from_another_site_is_offered_and_never_entered_unasked(self):
        extension.install(self.state)
        fill, background = ((extension.folder() / name).read_text(encoding='utf-8') for name in ('fill.js', 'background.js'))
        self.assertIn('Fill in the box from ', fill)
        self.assertIn('if (!e.isTrusted) return;', fill, 'the page cannot press it for you')
        self.assertIn('Open that box in a tab of its own', fill)
        self.assertIn('el.shadowRoot', fill, 'a box inside a web component is found too')
        self.assertIn('You allowed it, but the button still cannot reach', fill, 'it does not ask again and again')
        self.assertEqual(background.count('chrome.permissions.request'), 1)
        self.assertLess(background.index('chrome.permissions.request'), background.index('chrome.action.onClicked'))

    def test_its_scripts_parse(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        extension.install(self.state)
        for name in ('fill.js', 'background.js', 'hello.js'):
            done = subprocess.run(['node', '--check', str(extension.folder() / name)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, name + ': ' + done.stderr)
