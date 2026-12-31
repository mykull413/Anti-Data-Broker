"""The dashboard: only listed commands run, only with the key, only from this computer's own address."""

import http.client
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from anti_data_broker import dashboard, errors, keep, registry, storage, tracker

from .support import FdbCase


class ArgumentsTest(FdbCase):
    def test_buttons_become_the_same_command_lines(self):
        self.assertEqual(dashboard.arguments('auto', {'limit': '40', 'send': True, 'inbox': True}), ['auto', '--limit', '40', '--send', '--inbox'])
        self.assertEqual(dashboard.arguments('letters', {'limit': 20, 'match': 'people  search'}), ['letters', '--limit', '20', '--match', 'people search'])
        self.assertEqual(dashboard.arguments('sent', {'ref': 'REQ-1A2B3C4D'}), ['sent', 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('theirs', {'ref': 'req-1a2b3c4d', 'number': 'CASE 77'}), ['list', '--theirs', 'req-1a2b3c4d', 'CASE 77'])
        self.assertEqual(dashboard.arguments('skip', {'text': 'advertising', 'undo': True}), ['skip', 'advertising', '--undo'])
        self.assertEqual(dashboard.arguments('add', {'name': 'Some Broker', 'email': 'privacy@broker.example'}), ['add', 'Some Broker', 'privacy@broker.example'])
        self.assertEqual(dashboard.arguments('status', {'anything': 'ignored'}), ['status'])

    def test_anything_else_is_refused(self):
        for command, given in [('update-list', {}), ('mcp', {}), ('sent', {}), ('sent', {'ref': 'req-1; del'}), ('sent', {'ref': 'all'}),
                               ('letters', {'limit': 'lots'}), ('business', {'switch': 'maybe'}), ('registered', {'switch': 'maybe'}), ('skip', {}), ('add', {'email': 'x'})]:
            with self.assertRaises(errors.Oops, msg=command):
                dashboard.arguments(command, given)

    def test_limits_stay_in_bounds(self):
        self.assertEqual(dashboard.arguments('send', {'limit': 99999}), ['send', '--limit', '500'])
        self.assertEqual(dashboard.arguments('send', {'limit': -3}), ['send', '--limit', '1'])


class RunTest(FdbCase):
    def fake(self, seen):
        def runner(line, **options):
            seen.append((line, options))
            return mock.Mock(returncode=0, stdout='done\n')
        return runner

    def test_sending_and_reading_mail_need_the_password(self):
        for command, given in [('send', {}), ('auto', {'send': True}), ('inbox', {}), ('auto', {'inbox': True})]:
            with self.assertRaises(errors.Oops):
                dashboard.run(command, given, runner=self.fake([]))
        seen = []
        dashboard.run('auto', {'limit': 5}, runner=self.fake(seen))  # writing letters needs no password
        with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'x'}):
            dashboard.run('send', {'limit': 5}, runner=self.fake(seen))
        self.assertEqual([line[-3:] for line, _ in seen], [['auto', '--limit', '5'], ['send', '--limit', '5']])
        self.assertEqual(seen[0][1]['stdin'], dashboard.subprocess.DEVNULL)  # nothing can wait for typing

    def test_run_the_daily_task_now_checks_for_updates_like_the_scheduled_run(self):
        with mock.patch.object(dashboard.updater, 'after_run', return_value='Update: Up to date.') as after:
            got = dashboard.run('auto', {'limit': 5}, runner=self.fake([]))
            self.assertIn('Update: Up to date.', got['output'])
            dashboard.run('status', {}, runner=self.fake([]))
        self.assertEqual(after.call_count, 1, 'only the daily task looks')

    def test_run_the_daily_task_now_goes_in_the_daily_run_log_and_the_newest_run_shows(self):
        log = storage.daily_log()
        log.write_text('==== 2026-12-18T09:00:02  auto --limit 40 --send --inbox\nthe morning run\n==== exit code 0\n', encoding='utf-8')
        self.assertIn('the morning run', dashboard.latest_log()['text'])
        before = dashboard.stamp()
        with mock.patch.object(dashboard.updater, 'after_run', return_value=''):
            dashboard.run('auto', {'limit': 5}, runner=self.fake([]))
        self.assertNotEqual(dashboard.stamp(), before, 'an open page sees it')
        shown = dashboard.latest_log()['text']
        self.assertRegex(shown, r'^==== \S+  auto --limit 5\ndone\n==== exit code 0$')
        self.assertIn('the morning run', log.read_text(encoding='utf-8'), 'kept in the file')
        dashboard.run('status', {}, runner=self.fake([]))
        self.assertEqual(dashboard.latest_log()['text'], shown, 'only the daily task is logged')

    def test_a_pasted_reply_goes_through_a_file_that_is_removed(self):
        seen, files = [], []

        def runner(line, **options):
            files.append(line[-1])
            with open(line[-1], encoding='utf-8') as pasted:
                seen.append(pasted.read())
            return mock.Mock(returncode=0, stdout='They say deleted.')
        got = dashboard.run('reply', {'ref': 'req-1a2b3c4d', 'text': 'Your data has been deleted.'}, runner=runner)
        self.assertEqual(seen, ['Your data has been deleted.'])
        self.assertFalse(os.path.exists(files[0]))
        self.assertEqual(got['command'], 'reply req-1a2b3c4d')
        with self.assertRaises(errors.Oops):
            dashboard.run('reply', {'text': '  '}, runner=runner)

    def test_companies_that_are_not_brokers_are_shown_apart_with_their_links(self):
        self.person()
        self.state['brokers']['app-old'] = {'name': 'Old Copy Example', 'email': '', 'website': 'https://old.example.com', 'rights_url': '', 'source': ''}
        storage.save(self.state)
        registry.APPS_LIST = self.platforms
        got = dashboard.snapshot()
        self.assertIn('Facebook', [c['name'] for c in got['others']])
        self.assertFalse({'Facebook', 'Old Copy Example'} & {b['company'] for b in got['all_brokers']})
        self.assertEqual(got['brokers']['known'], len(got['all_brokers']))
        self.assertIn("['others','Non-Data Brokers','']", dashboard.PAGE, 'a total of their own at the top, in the plain color')

    def test_ignore_unignore_and_stranger_buttons_become_command_lines(self):
        self.assertEqual(dashboard.arguments('ignore', {'ref': 'req-1a2b3c4d'}), ['ignore', 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('ignore', {'text': 'some-broker'}), ['ignore', 'some-broker'], 'picked from the list: no request needed')
        with self.assertRaises(errors.Oops):
            dashboard.arguments('ignore', {'text': '--undo'})
        self.assertEqual(dashboard.arguments('unignore', {'text': 'some-broker'}), ['ignore', 'some-broker', '--undo'])
        self.assertEqual(dashboard.arguments('stranger', {'key': '0123456789ab', 'answer': 'theirs'}), ['stranger', '0123456789ab', 'theirs'])
        for bad in ({'key': '0123456789ab', 'answer': 'maybe'}, {'key': 'x; del', 'answer': 'not'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('stranger', bad)
        desk = 'help@' + 'parent-group.example.net'
        self.assertEqual(dashboard.arguments('link', {'ref': 'req-1a2b3c4d', 'address': desk}), ['link', desk, 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('link', {'ref': 'req-1a2b3c4d', 'address': desk, 'undo': True}), ['link', desk, 'req-1a2b3c4d', '--undo'])
        for bad in ({'address': desk}, {'ref': 'req-1a2b3c4d'}, {'ref': 'req-1a2b3c4d', 'address': '--undo'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('link', bad)
        with self.assertRaises(errors.Oops):
            dashboard.arguments('ignore', {})

    def test_an_ignored_broker_shows_as_ignored_and_gets_nothing_more(self):
        from anti_data_broker import formfill, records, roster, storage
        self.person()
        made = tracker.prepare(self.state, 3)
        tracker.mark_sent(self.state, [r['ref'] for r in made])
        one = made[0]
        self.state.setdefault('mail', []).append({'ref': one['ref'], 'label': 'reminder', 'subject': 'Re', 'body': 'x'})
        one['state'] = 'form'
        roster.ignore_broker(self.state, one['ref'])
        self.assertEqual(self.state['mail'], [], 'what waited to go to it is set aside')
        self.state['mail'].append({'ref': one['ref'], 'label': 'answer-1', 'subject': 'Re', 'body': 'x'})  # a later reply queues an answer
        self.assertEqual(records.unsent(self.state), [], 'and nothing queued later goes either')
        self.assertNotIn(one['ref'], [e['ref'] for e in formfill.own_browser_queue(self.state)])
        storage.save(self.state)
        got = dashboard.snapshot()
        row = next(r for r in got['requests'] if r['ref'] == one['ref'])
        self.assertEqual((row['state'], row['status']), ('ignored', 'Ignored'))
        self.assertEqual([b['ref'] for b in got['ignored']], [one['ref']])
        self.assertEqual([b['key'] for b in got['all_brokers'] if b['kind'] == 'ignored'], [one['broker']])
        self.assertEqual(next(b for b in got['all_brokers'] if b['ref'] == one['ref'])['kind'], 'ignored')
        roster.ignore_broker(self.state, got['ignored'][0]['key'], undo=True)
        self.assertEqual(self.state['skip'], [])
        self.assertEqual(one['state'], 'form', 'unignored, it is where it was')
        self.assertIn('No longer ignored.', one['log'][-1])

    def test_the_letters_folder_is_looked_through_once_however_many_requests(self):
        self.person()
        tracker.prepare(self.state, 2)
        storage.save(self.state)
        with mock.patch.object(keep, 'written', side_effect=AssertionError('once for each request')), mock.patch.object(keep, 'all_written', wraps=keep.all_written) as looked:
            self.assertGreater(len(dashboard.snapshot()['requests']), 1)
        self.assertEqual(looked.call_count, 1)

    def test_snapshot_shows_every_request(self):
        self.person()
        tracker.prepare(self.state, 3)
        from anti_data_broker import storage
        storage.save(self.state)
        got = dashboard.snapshot()
        self.assertEqual(len(got['requests']), 3)
        self.assertEqual(got['counts'], {'draft': 3})
        self.assertEqual(got['profile']['name'], 'Avery Exampleton')
        self.assertFalse(got['mail_on'])


class ServerTest(FdbCase):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), dashboard.Handler)
        self.port = self.server.server_address[1]
        dashboard.Handler.key, dashboard.Handler.origin = 'secret-key', 'http://127.0.0.1:' + str(self.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, headers=None, body=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        connection.request(method, path, body=body, headers=headers or {})
        answer = connection.getresponse()
        return answer.status, answer.read().decode('utf-8')

    def test_the_browser_buttons_files_for_a_browser_on_another_computer(self):
        self.person()
        storage.save(self.state)
        self.assertEqual(self.ask('GET', '/api/extension')[0], 403)  # they hold your details: only with the key
        status, body = self.ask('GET', '/api/extension', {'X-Key': dashboard.Handler.key})
        files = (json.loads(body) if isinstance(body, (str, bytes)) else body)['files']
        self.assertEqual(status, 200)
        self.assertEqual(sorted(files), ['background.js', 'data.json', 'fill.js', 'hello.js', 'manifest.json'])

    def test_the_page_needs_the_key(self):
        self.assertEqual(self.ask('GET', '/?t=secret-key')[0], 200)
        # A reload asks for "/" bare: it gets a page with no data in it, which goes back in with the key its tab kept.
        status, page = self.ask('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('sessionStorage.getItem', page)
        for private in ('/api/', 'snapshot', 'secret-key', 'Your info'):
            self.assertNotIn(private, page)
        status, page = self.ask('GET', '/?t=wrong')
        self.assertEqual(status, 403)
        self.assertIn('dashboard page has expired', page)
        self.assertEqual(self.ask('GET', '/', {'Host': 'evil.example:' + str(self.port)})[0], 403)
        self.assertEqual(self.ask('GET', '/api/state')[0], 403)

    def test_the_page_can_ask_whether_anything_changed(self):
        storage.save(self.state)
        self.assertEqual(self.ask('GET', '/api/stamp')[0], 403, 'the key, as for everything else')
        look = lambda path='/api/stamp': json.loads(self.ask('GET', path, {'X-Key': 'secret-key'})[1])['stamp']
        with mock.patch.object(dashboard.clock, 'now', return_value=1_800_000_000):
            first = look()
            self.assertEqual(look(), first, 'nothing happened: nothing to draw')
            self.assertEqual(look('/api/state'), first)
            self.state['note'] = 'a reply came in'
            storage.save(self.state)
            second = look()
            self.assertNotEqual(second, first)
            (storage.home() / 'logs').mkdir(exist_ok=True)
            (storage.home() / 'logs' / 'auto-2027-01-15.log').write_text('Running', encoding='utf-8')
            self.assertNotEqual(look(), second, 'the daily run wrote to its log')
        self.assertNotIn('setInterval(load', dashboard.PAGE)

    def test_another_list_is_shown_from_what_the_page_already_has(self):
        self.assertIn("d.onclick=()=>show(filter===key?'':key)", dashboard.PAGE)
        self.assertIn("$('f').onchange=e=>show(e.target.value)", dashboard.PAGE)
        show = dashboard.PAGE.split('function show(key){', 1)[1].split('\n', 1)[0]
        self.assertNotIn('load(', show)
        self.assertNotIn('api(', show)

    def test_another_website_cannot_press_buttons(self):
        body = json.dumps({'do': 'status'})
        self.assertEqual(self.ask('POST', '/api/run', {'Content-Type': 'application/json'}, body)[0], 403)  # no key
        self.assertEqual(self.ask('POST', '/api/run', {'X-Key': 'secret-key', 'Content-Type': 'text/plain'}, body)[0], 403)  # a plain form post
        self.assertEqual(self.ask('POST', '/api/run', {'X-Key': 'secret-key', 'Content-Type': 'application/json', 'Origin': 'https://evil.example'}, body)[0], 403)
        self.assertEqual(self.ask('GET', '/?t=secret-key', {'Host': 'evil.example:' + str(self.port)})[0], 403)  # a name pointed at this computer

    def test_a_button_runs_with_the_key(self):
        with mock.patch.object(dashboard, 'run', return_value={'command': 'status', 'code': 0, 'output': 'fine'}) as run:
            status, text = self.ask('POST', '/api/run', {'X-Key': 'secret-key', 'Content-Type': 'application/json', 'Origin': dashboard.Handler.origin}, json.dumps({'do': 'status', 'args': {}}))
        self.assertEqual((status, json.loads(text)['output']), (200, 'fine'))
        run.assert_called_once_with('status', {})

    def test_a_window_or_page_not_on_the_list_is_refused(self):
        headers = {'X-Key': 'secret-key', 'Content-Type': 'application/json'}
        for asked in ({'do': 'window', 'args': {'name': 'cmd'}}, {'do': 'page', 'args': {'name': '../state.json'}}):
            status, text = self.ask('POST', '/api/run', headers, json.dumps(asked))
            self.assertEqual(json.loads(text)['code'], 1)


class ManageTest(FdbCase):

    def test_the_manage_buttons_fit_where_the_request_stands(self):
        base = {'ref': 'req-00000001', 'broker': 'me-1', 'log': []}
        self.state['brokers']['me-1'] = {'name': 'Some Broker', 'email': '', 'website': '', 'rights_url': ''}
        can = lambda state, queued=(), **more: dashboard.can_do(self.state, {**base, 'state': state, **more}, queued)
        self.assertEqual(can('draft'), ['sent', 'notlisted', 'refuses', 'unreachable', 'theirs'], 'a letter not gone yet is not written again')
        self.assertEqual(can('sent'), ['notlisted', 'refuses', 'unreachable', 'again', 'theirs'])
        self.assertEqual(can('wont_delete', via='form', form_url='https://x.example/form'), ['notlisted', 'retry', 'toform', 'again', 'theirs'])
        self.assertEqual(can('answered', ['answer-x'])[0], 'sent')
        self.assertEqual(can('form', via='form', form_url='https://x.example/form'),
                         ['submitted', 'broken', 'blocked', 'noid', 'notmine', 'notlisted', 'refuses', 'unreachable', 'checkform', 'again', 'theirs'])
        self.assertEqual(can('verify_email')[:2], ['confirmed', 'expired'])
        self.assertEqual(can('done'), ['theirs'])
        self.state['skip'] = ['me-1']
        self.assertEqual(can('sent'), [], 'ignored: Unignore first')
        self.assertNotIn('Selected request', dashboard.PAGE)
        self.assertIn("textContent:'Manage'", dashboard.PAGE)


class PageScriptTest(unittest.TestCase):

    def test_the_page_script_parses(self):
        """A stray quote in a message breaks the whole page: it opens empty."""
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        script = '\n'.join(re.findall(r'<script>(.*?)</script>', dashboard.PAGE, re.S))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'page.js')
            with open(path, 'w', encoding='utf-8') as file:
                file.write(script)
            done = subprocess.run(['node', '--check', path], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_an_open_drop_down_holds_the_redraw(self):
        """Back from another tab the page looked for news and drew itself again, which closed the drop-down just opened."""
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        part = dashboard.PAGE[dashboard.PAGE.index('let picking=null'):dashboard.PAGE.index('// The page redraws itself when something changed')]
        script = '''const on={},document={activeElement:null,addEventListener:(k,f)=>on[k]=f};let markedAt=0;const highlighted=()=>false;''' + part + '''
const box={},menu={closest:()=>menu},said=[],hit=(kind,on_,key)=>{document.activeElement=on_===menu?menu:box;on[kind]({target:on_,key})};box.closest=()=>null;
said.push(inUse());hit('mousedown',menu);said.push(inUse());on.change({target:menu});said.push(inUse());
hit('keydown',menu,'ArrowDown');said.push(inUse());on.keydown({target:menu,key:'Escape'});said.push(inUse());
hit('mousedown',menu);document.activeElement=box;said.push(inUse());
hit('mousedown',menu);openedAt-=121000;said.push(inUse());console.log(JSON.stringify(said));'''
        done = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), '[false,true,false,true,false,false,false]', done.stderr)
        self.assertIn('if(quiet&&inUse())return', dashboard.PAGE, 'opened while the news was on its way')
