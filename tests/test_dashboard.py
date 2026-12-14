"""The dashboard: only listed commands run, only with the key, only from this computer's own address."""

import http.client
import http.server
import json
import os
import threading
from unittest import mock

from fuck_data_brokers import dashboard, errors, tracker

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
                               ('letters', {'limit': 'lots'}), ('business', {'switch': 'maybe'}), ('skip', {}), ('add', {'name': 'x'})]:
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

    def test_snapshot_shows_every_request(self):
        self.person()
        tracker.prepare(self.state, 3)
        from fuck_data_brokers import storage
        storage.save(self.state)
        got = dashboard.snapshot()
        self.assertEqual(len(got['requests']), 3)
        self.assertEqual(got['counts'], {'draft': 3})
        self.assertEqual(got['profile']['name'], 'Avery Exampleton')
        self.assertFalse(got['password'])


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

    def test_the_page_needs_the_key(self):
        self.assertEqual(self.ask('GET', '/?t=secret-key')[0], 200)
        self.assertEqual(self.ask('GET', '/')[0], 403)
        self.assertEqual(self.ask('GET', '/?t=wrong')[0], 403)
        self.assertEqual(self.ask('GET', '/api/state')[0], 403)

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
