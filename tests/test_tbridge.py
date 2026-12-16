"""The Thunderbird bridge: which addresses go through it, and how the tool answers its add-on."""

import base64
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from unittest import mock

from anti_data_broker import clock, mailboxes, person, records, roster, storage, tbridge, tracker
from tests.support import REGISTRY, FdbCase

YAHOO = 'avery@' + 'yahoo.com'
HOTMAIL = 'avery@' + 'hotmail.com'
GMAIL = 'avery@' + 'gmail.com'
ADDON = Path(tbridge.SOURCE)


def raw_mail(sender, subject, body, ident='<reply-1@broker1.example.com>', date='Tue, 15 Dec 2026 10:00:00 +0000'):
    return ('From: ' + sender + '\r\nTo: ' + YAHOO + '\r\nSubject: ' + subject + '\r\nMessage-ID: ' + ident + '\r\nDate: ' + date +
            '\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n' + body + '\r\n').encode('utf-8')


class RoutingTests(FdbCase):
    def test_each_provider_goes_the_way_it_can(self):
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, '', '', '', 'other', email2=YAHOO + ',' + HOTMAIL + ',avery@' + 'proton.me')
        self.assertEqual(mailboxes.route(self.state, GMAIL), 'direct')
        self.assertEqual(mailboxes.route(self.state, HOTMAIL), 'thunderbird', 'Microsoft takes no app password')
        self.assertEqual(mailboxes.route(self.state, YAHOO), 'thunderbird', 'Yahoo with no saved app password')
        self.assertEqual(mailboxes.route(self.state, 'avery@' + 'proton.me'), 'none')
        self.assertEqual(mailboxes.via_thunderbird(self.state), [YAHOO, HOTMAIL])
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))
        mailboxes.set_route(self.state, YAHOO, 'direct')
        mailboxes.set_route(self.state, HOTMAIL, 'direct')
        self.assertEqual(mailboxes.via_thunderbird(self.state), [HOTMAIL], 'a Yahoo app password can be chosen; Microsoft cannot')

    def test_a_yahoo_address_with_a_saved_app_password_is_read_as_before(self):
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, '', '', '', 'other', email2=YAHOO)
        file = mailboxes.secret_file(YAHOO)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('x', encoding='ascii')
        self.assertEqual(mailboxes.route(self.state, YAHOO), 'direct')

    def test_a_reader_through_thunderbird_is_never_signed_in_to(self):
        from anti_data_broker import inbound
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, '', '', '', 'other', email2=YAHOO)
        mailboxes.add(self.state, YAHOO, 'imap.mail.yahoo.com')
        calls = []
        with mock.patch.object(mailboxes, 'password', lambda a: calls.append(a) or 'secret'):
            inbound.read_other_addresses(self.state, self.state['profile'], {}, set(), set(), {}, [], connect=lambda *a, **k: calls.append('connect'))
        self.assertEqual(calls, [])


class BridgeCase(FdbCase):
    def setUp(self):
        super().setUp()
        person.set_profile(self.state, 'Avery Exampleton', YAHOO, 'Sampleville', 'CA', 'USA', 'california')
        roster.import_registry(self.state, REGISTRY)

    def ask(self, kind, **body):
        return tbridge.handle(self.state, dict(body, type=kind, id=7))

    def hello(self):
        return self.ask('hello', identities=[{'id': 'id1', 'email': YAHOO.upper(), 'accountId': 'account1'}], thunderbird='140.5', version='1.0')


class HostTests(BridgeCase):
    def test_messages_are_framed_as_thunderbird_frames_them(self):
        out = io.BytesIO()
        tbridge.write_frame(out, {'type': 'hello', 'text': 'café'})
        self.assertEqual(int.from_bytes(out.getvalue()[:4], 'little'), len(out.getvalue()) - 4)
        out.seek(0)
        self.assertEqual(tbridge.read_frame(out), {'type': 'hello', 'text': 'café'})
        self.assertIsNone(tbridge.read_frame(out), 'closed')

    def test_hello_names_the_identity_and_what_is_missing(self):
        answer = self.hello()
        self.assertEqual(answer['id'], 7)
        self.assertEqual(answer['addresses'], [{'identityId': 'id1', 'accountId': 'account1', 'email': YAHOO, 'main': True}])
        self.assertEqual(self.state['thunderbird']['problem'], '')
        person.set_profile(self.state, 'Avery Exampleton', YAHOO, 'Sampleville', 'CA', 'USA', 'california', email2=HOTMAIL)
        answer = self.hello()
        self.assertEqual(answer['missing'], [HOTMAIL])
        self.assertIn(HOTMAIL, self.state['thunderbird']['problem'])

    def test_a_reply_from_thunderbird_is_read_like_one_from_gmail_and_only_once(self):
        request = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [request['ref']])
        raw = raw_mail('privacy@broker1.example.com', 'Re: ' + request['ref'], 'We have deleted your personal information as requested.')
        self.assertEqual(self.ask('known', ids=['reply-1@broker1.example.com'])['new'], ['reply-1@broker1.example.com'])
        answer = self.ask('mail', account=YAHOO, items=[{'raw': base64.b64encode(raw).decode()}])
        self.assertEqual(answer['found'], 1)
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'done')
        self.assertEqual(self.ask('known', ids=['reply-1@broker1.example.com'])['new'], [], 'read once')
        self.assertEqual(self.ask('mail', account=YAHOO, items=[{'raw': base64.b64encode(raw).decode()}])['found'], 0)

    def test_mail_from_an_address_not_through_thunderbird_is_refused(self):
        self.assertIn('error', self.ask('mail', account=GMAIL, items=[]))

    def test_nothing_is_handed_out_until_a_send_is_asked_for(self):
        tracker.prepare(self.state, 3)
        self.assertIsNone(self.ask('outgoing')['letter'])

    def test_letters_go_one_at_a_time_up_to_the_limit_and_are_recorded(self):
        refs = [r['ref'] for r in tracker.prepare(self.state, 3)]
        self.assertEqual(tracker.send_all(self.state, 2), [], 'asked, not sent')
        letter = self.ask('outgoing')['letter']
        self.assertEqual((letter['ref'], letter['identity'], letter['to']), (refs[0], YAHOO, self.state['brokers'][self.state['requests'][refs[0]]['broker']]['email']))
        self.assertIsNone(self.ask('outgoing')['letter'], 'never a second while the first is out')
        self.assertTrue(self.ask('sent', ref=letter['ref'], label='request', headerMessageId='abc@yahoo.example')['ok'])
        self.assertEqual(self.state['requests'][refs[0]]['state'], 'sent')
        self.assertEqual(self.state['requests'][refs[0]]['sent_ids'], ['<abc@yahoo.example>'])
        second = self.ask('outgoing')['letter']
        self.assertEqual(second['ref'], refs[1])
        self.ask('sent', ref=second['ref'], label='request', headerMessageId='def@yahoo.example')
        self.assertIsNone(self.ask('outgoing')['letter'], 'the limit was 2')
        self.assertNotIn('tb_send', self.state)
        self.assertEqual(self.state['requests'][refs[2]]['state'], 'draft')

    def test_a_letter_not_handed_out_is_not_recorded(self):
        ref = tracker.prepare(self.state, 1)[0]['ref']
        tracker.send_all(self.state, 5)
        self.assertFalse(self.ask('sent', ref=ref, label='request', headerMessageId='x@y')['ok'])
        self.assertEqual(self.state['requests'][ref]['state'], 'draft')

    def test_a_failure_stops_the_batch_and_says_why(self):
        tracker.prepare(self.state, 2)
        tracker.send_all(self.state, 5)
        letter = self.ask('outgoing')['letter']
        self.ask('send_failed', ref=letter['ref'], label='request', error='Sending limit reached.')
        self.assertNotIn('tb_send', self.state)
        self.assertIn('Sending limit reached', self.state['thunderbird']['problem'])
        self.assertEqual(self.state['requests'][letter['ref']]['state'], 'draft')

    def test_a_letter_never_answered_for_is_not_sent_again(self):
        tracker.prepare(self.state, 1)
        tracker.send_all(self.state, 5)
        letter = self.ask('outgoing')['letter']
        with mock.patch.object(clock, 'now', lambda: self.state['tb_send']['pending']['at'] + tbridge.STUCK + 1):
            self.assertIsNone(self.ask('outgoing')['letter'])
        self.assertIn('Sent folder', self.state['thunderbird']['problem'])
        self.assertIn(letter['ref'], self.state['thunderbird']['problem'])

    def test_held_brokers_are_never_handed_out(self):
        ref = tracker.prepare(self.state, 1)[0]['ref']
        self.state['brokers'][self.state['requests'][ref]['broker']]['unseen'] = True
        tracker.send_all(self.state, 5)
        self.assertIsNone(self.ask('outgoing')['letter'])

    def test_a_test_letter_goes_to_yourself(self):
        tbridge.ask_test(self.state)
        letter = self.ask('outgoing')['letter']
        self.assertEqual((letter['to'], letter['identity']), (YAHOO, YAHOO))
        self.ask('sent', ref='test', label='test', headerMessageId='t@y')
        self.assertIn('<t@y>', tbridge.do_test(self.state))
        self.assertNotIn('tb_test', self.state)

    def test_the_daily_run_asks_thunderbird_to_send(self):
        tracker.prepare(self.state, 1)
        with mock.patch.object(tracker.roster, 'load_brokers', lambda state: {'new': 0}):
            done = tracker.routine(self.state, 5, send=True)
        self.assertIn(tracker.THUNDERBIRD_SENDS, done['notes'])
        self.assertTrue(self.state['tb_send'])

    def test_the_host_answers_over_its_input_and_output(self):
        storage.save(self.state)
        frames = io.BytesIO()
        tbridge.write_frame(frames, {'type': 'ping', 'id': 1})
        tbridge.write_frame(frames, {'type': 'hello', 'id': 2, 'identities': [{'id': 'i', 'email': YAHOO, 'accountId': 'a'}]})
        frames.seek(0)
        out = io.BytesIO()
        with mock.patch('sys.stdout'), mock.patch('sys.stderr'):
            self.assertEqual(tbridge.serve(frames, out), 0)
        out.seek(0)
        self.assertEqual(tbridge.read_frame(out), {'id': 1, 'pong': True})
        self.assertEqual(tbridge.read_frame(out)['addresses'][0]['email'], YAHOO)
        self.assertTrue(storage.load()['thunderbird']['seen_at'], 'saved')


class InstallTests(FdbCase):
    def test_the_add_on_file_holds_the_add_on(self):
        with zipfile.ZipFile(tbridge.build_xpi()) as xpi:
            self.assertEqual(sorted(xpi.namelist()), ['background.js', 'manifest.json'])
            manifest = json.loads(xpi.read('manifest.json'))
        self.assertEqual(manifest['browser_specific_settings']['gecko']['id'], tbridge.ADDON_ID)
        self.assertIn('nativeMessaging', manifest['permissions'])
        for never in ('messagesMove', 'messagesDelete', 'messagesUpdate', 'messagesTags', 'accountsFolders'):
            self.assertNotIn(never, manifest['permissions'], 'it can only read, and send')

    def test_thunderbird_is_told_where_the_program_is(self):
        written = {}

        class Reg:
            HKEY_CURRENT_USER, REG_SZ = 'HKCU', 1

            class CreateKey:
                def __init__(self, hive, name):
                    written['key'] = (hive, name)

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            @staticmethod
            def SetValueEx(key, name, reserved, kind, value):
                written['value'] = value

        file = tbridge.register(Reg)
        self.assertEqual(written['key'], ('HKCU', 'Software\\Mozilla\\NativeMessagingHosts\\anti_data_broker'))
        self.assertEqual(written['value'], str(file))
        manifest = json.loads(file.read_text(encoding='utf-8'))
        self.assertEqual((manifest['name'], manifest['type'], manifest['allowed_extensions']), ('anti_data_broker', 'stdio', [tbridge.ADDON_ID]))
        self.assertIn('tbhost', Path(manifest['path']).read_text(encoding='utf-8'))


NODE_TEST = r'''
const {makeBridge} = require(process.argv[1]);
const calls = [], posted = [];
let listener = null, disconnect = null;
const host = (m) => {
  posted.push(m);
  const reply = {id: m.id};
  if (m.type === 'hello') Object.assign(reply, {addresses: [{email: 'me@x.example', identityId: 'id1', accountId: 'a1', main: true}], days: 30, minutes: 10, max_bytes: 5000000});
  if (m.type === 'known') reply['new'] = m.ids;
  if (m.type === 'mail') reply.read = m.items.length;
  if (m.type === 'outgoing') reply.letter = posted.filter((p) => p.type === 'outgoing').length === 1 ? {ref: 'req-1', label: 'request', to: 'privacy@broker.example', identity: 'me@x.example', subject: 's', body: 'b'}
                                         : posted.filter((p) => p.type === 'outgoing').length === 2 ? {ref: 'req-2', label: 'request', to: 'privacy@broker.example', identity: 'nobody@x.example', subject: 's', body: 'b'} : null;
  if (m.type === 'sent') reply.ok = true;
  Promise.resolve().then(() => listener(reply));
};
const record = (name, value) => (...args) => { calls.push(name); return Promise.resolve(typeof value === 'function' ? value(...args) : value); };
const api = new Proxy({
  runtime: {connectNative: () => ({postMessage: host, onMessage: {addListener: (f) => { listener = f; }}, onDisconnect: {addListener: (f) => { disconnect = f; }}}),
            getBrowserInfo: record('getBrowserInfo', {version: '140'}), getManifest: () => ({version: '1.0'})},
  accounts: {list: record('accounts.list', [{id: 'a1', identities: [{id: 'id1', email: 'Me@x.example'}]}])},
  folders: {query: record('folders.query', (q) => [{id: q.specialUse[0]}])},
  messages: {query: record('messages.query', (q) => ({id: null, messages: q.folderId === 'inbox' ? [{id: 1, headerMessageId: 'm1', size: 10}] : []})),
             continueList: record('messages.continueList', {id: null, messages: []}), getRaw: record('messages.getRaw', 'From: a\r\n\r\nhi')},
  storage: {local: {get: record('storage.get', {}), set: record('storage.set', undefined)}},
  compose: {beginNew: record('compose.beginNew', {id: 5, windowId: 6}), sendMessage: record('compose.sendMessage', {headerMessageId: 'sent-1'})},
  windows: {update: record('windows.update', {})},
}, {get: (t, k) => t[k] || new Proxy({}, {get: (_, name) => (...a) => { calls.push('FORBIDDEN ' + String(k) + '.' + String(name)); return Promise.resolve(); }})});
const timers = {setTimeout: (f) => { setImmediate(f); return 0; }, setInterval: () => 1, clearInterval: () => {}};
// Thunderbird's timers refuse to be called as a method of another object; Node's do not, so make them refuse here.
for (const name of ['setTimeout', 'setInterval', 'clearInterval', 'clearTimeout']) {
  const real = global[name];
  global[name] = function (...args) { if (this !== undefined && this !== global) throw new TypeError(name + ' called on an object that does not implement interface Window'); return name === 'setTimeout' ? real(args[0], 0) : name === 'setInterval' ? 0 : undefined; };
}
makeBridge(api).start().then(() => {
  console.log(JSON.stringify({calls, posted: posted.filter((p) => !p.stage).map((p) => Object.assign({}, p, {items: p.items && p.items.length}))}));
});
'''


class AddonTests(FdbCase):
    def test_the_add_on_reads_hands_over_and_sends_only_what_it_is_given(self):
        if not shutil.which('node'):
            self.skipTest('node is not installed')
        done = subprocess.run(['node', '-e', NODE_TEST, str(ADDON / 'background.js')], capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        kinds = [p['type'] for p in result['posted']]
        self.assertEqual(kinds, ['hello', 'report', 'known', 'mail', 'outgoing', 'sent', 'outgoing', 'send_failed'])
        self.assertEqual(result['posted'][3]['account'], 'me@x.example')
        self.assertEqual((result['posted'][1]['messages'], result['posted'][1]['fresh']), (1, 1))
        self.assertEqual(result['posted'][5]['headerMessageId'], 'sent-1')
        self.assertIn('no account', result['posted'][7]['error'])
        self.assertEqual(result['calls'].count('compose.sendMessage'), 1, 'the letter from an identity it does not have is never sent')
        self.assertFalse([c for c in result['calls'] if c.startswith('FORBIDDEN')], 'nothing but reading and sending')
