"""Mail through Thunderbird asked for directly (add-on 2.0): the host Thunderbird starts, its door, reading and sending."""

import base64
import contextlib
import email
import email.utils
import io
import json
import os
import threading
import time
from unittest import mock

from anti_data_broker import clock, errors, inbound, mailboxes, person, roster, storage, tbmail, tbridge, tracker
from tests.support import REGISTRY, FdbCase

YAHOO = 'avery@' + 'yahoo.com'
SECOND = 'avery.two@' + 'yahoo.com'
GMAIL = 'avery@' + 'gmail.com'


def raw_mail(sender, subject, body, ident='reply-1@broker1.example.com', extra='', to=YAHOO):
    return ('From: ' + sender + '\r\nTo: ' + to + '\r\nSubject: ' + subject + '\r\nMessage-ID: <' + ident + '>\r\nDate: ' + email.utils.formatdate(clock.now()) + '\r\n' + extra +
            'Content-Type: text/plain; charset=utf-8\r\n\r\n' + body + '\r\n').encode('utf-8')


class FakeAddon:
    """Thunderbird and the add-on in it: mail by address and folder, and the letters that went out."""

    def __init__(self, *addresses):
        self.addresses, self.mail, self.sent, self.asked, self.can_send = list(addresses), {}, [], [], True
        self.refuse = self.lose = self.away = None
        self.bad, self.open = {}, set()  # an address its server refuses, and one it still shows a message about

    def put(self, address, raw, folder='inbox'):
        self.mail.setdefault((address, folder), []).append(raw)

    def hello(self):
        return {'type': 'hello', 'id': 1, 'version': '2.0', 'thunderbird': '153.0', 'can_send': self.can_send, 'identities': [{'id': a, 'email': a, 'accountId': a} for a in self.addresses]}

    def answer(self, what, given):
        self.asked.append(what)
        if self.away and what in ('list', 'read') and given.get('account') == self.away:
            return {'error': 'Its server is out of reach.'}
        everything = [raw for found in self.mail.values() for raw in found]
        if what == 'list':
            out = []
            for raw in self.mail.get((given['account'], given['folder']), []):
                head = email.message_from_bytes(raw)
                out.append({'id': everything.index(raw), 'ident': head['Message-ID'].strip('<>'), 'from': head['From'], 'subject': head['Subject'], 'date': email.utils.parsedate_to_datetime(head['Date']).timestamp() * 1000,
                            'size': len(raw), 'answers': head['In-Reply-To'] or '', 'quotes': False})
            return {'folders': ['/' + given['folder']], 'left': 0, 'messages': out}
        if what == 'read':
            return {'raw': base64.b64encode(everything[given['message']]).decode()}
        if what == 'find' and given['to'] in self.open:
            return {'error': tbmail.LATE}
        if what == 'send':
            if given['to'] in self.bad:
                return dict(self.bad[given['to']])
            if self.refuse:
                return dict(self.refuse)
            self.sent.append(given)
            return {'error': 'Thunderbird did not answer in time.'} if self.lose else {'messageId': 'tb-' + str(len(self.sent)) + '@yahoo.example'}
        if what == 'find':
            return {'messageId': next(('tb-' + str(n) + '@yahoo.example' for n, one in enumerate(self.sent, 1) if one['subject'] == given['subject'] and one['body'] == given['body']), None)}
        return {}

    def ask(self, what, seconds=120, **given):  # as a line to it, with no host between
        return tbmail.answered(self.answer(what, given))


class Case(FdbCase):
    def setUp(self):
        super().setUp()
        person.set_profile(self.state, 'Avery Exampleton', self.main, 'Sampleville', 'ID', 'USA', 'us_other', ', '.join(self.others))
        for address in self.through:
            mailboxes.set_route(self.state, address, 'thunderbird')
        roster.import_registry(self.state, REGISTRY)
        self.state['thunderbird'] = {'addon': '2.0'}
        self.addCleanup(tbridge.STEPS.clear)
        self.addCleanup(tbridge.TROUBLE.__setitem__, 0, 0)
        self.addCleanup(tbmail.WRONG.clear)
        self.bird = FakeAddon(*self.through)

    main, others, through = YAHOO, (), (YAHOO,)

    def on_line(self):
        return mock.patch.object(tbmail, 'line', lambda: contextlib.nullcontext(self.bird))

    def letter(self, n=0):
        tracker.prepare(self.state, n + 1)
        ref = sorted(self.state['requests'])[n]
        return self.state['requests'][ref], self.state['brokers'][self.state['requests'][ref]['broker']]

    def more_brokers(self):
        for n in range(4):
            self.state['brokers']['x%d' % n] = {'name': 'Extra %d' % n, 'email': 'desk@' + 'extra%d.example' % n, 'website': '', 'source': 'test'}

    def address(self, request):
        return self.state['brokers'][request['broker']]['email']

    def send(self, limit=20):
        with self.on_line():
            return tbmail.send(self.state, limit, sleep=lambda s: None)


class SendTests(Case):
    def test_letters_go_out_and_a_reply_is_known_by_the_message_id_thunderbird_gave(self):
        tracker.prepare(self.state, 2)
        with self.on_line(), mock.patch.object(tbmail.time, 'sleep'):
            done = tracker.send_all(self.state, 1)
        self.assertEqual((len(done), len(self.bird.sent)), (1, 1), 'up to the limit')
        request, letter = self.state['requests'][done[0]], self.bird.sent[0]
        self.assertEqual((request['state'], request['sent_ids'], letter['account'], letter['body']), ('sent', ['<tb-1@yahoo.example>'], YAHOO, request['body']))
        self.assertNotIn('handed', self.state['thunderbird'])
        self.bird.put(YAHOO, raw_mail('desk@' + 'helpdesk.example', 'Ticket 4711', 'We have deleted your personal information from our systems.', extra='In-Reply-To: <tb-1@yahoo.example>\r\n'))
        with self.on_line():
            inbound.inbox(self.state)
        self.assertIn('Reply:', ' '.join(request['log']), 'no reference and an unknown sender: only the ID tells')

    def test_a_refusal_stops_the_rest_and_nothing_is_marked_sent(self):
        tracker.prepare(self.state, 2)
        self.bird.refuse = {'error': 'It may not send yet.', 'before': True}
        with self.assertRaises(errors.Oops) as said:
            self.send()
        self.assertIn('may not send yet', str(said.exception))
        self.assertEqual({r['state'] for r in self.state['requests'].values()}, {'draft'})
        self.assertNotIn('handed', self.state['thunderbird'], 'it certainly did not go')
        self.assertIn('may not send yet', tbridge.status(self.state)['problem'])

    def test_a_letter_whose_answer_was_lost_is_found_in_sent_and_never_goes_twice(self):
        request, _ = self.letter()
        self.bird.lose = True
        self.assertIn(tracker.REFUSED, self.send()[0])
        self.assertEqual((request['state'], storage.load()['thunderbird']['aside'][0]['key']), ('draft', request['ref'] + ':request'))
        self.bird.lose = None
        self.assertEqual(self.send(), [request['ref']])
        self.assertEqual((len(self.bird.sent), request['state'], request['sent_ids']), (1, 'sent', ['<tb-1@yahoo.example>']))

    def test_a_letter_that_never_went_goes_with_the_next_send(self):
        request, _ = self.letter()
        self.bird.refuse = {'error': 'messages.sendMessage failed: Sending FAILED! An error occurred while sending mail. The mail server responded: Looks like spam. Please check the message and try again.', 'before': False}
        self.assertIn('Looks like spam; it still waits', self.send()[0])
        self.assertIn('This email was not sent: The mail server responded: Looks like spam', request['log'][-1])
        self.bird.refuse = None
        self.assertEqual(self.send(), [request['ref']])
        self.assertEqual(self.bird.asked, ['send', 'find', 'send'])
        self.assertNotIn('send_refused', request)

    def test_one_letter_the_server_refuses_never_holds_up_the_rest(self):
        self.more_brokers()
        made = tracker.prepare(self.state, 4)
        bad = self.address(made[1])
        self.bird.bad[bad] = {'error': tbmail.LATE}  # Thunderbird shows a message, and answers once it is closed
        done = self.send()
        self.assertEqual((len(self.bird.sent), sum(tracker.REFUSED in line for line in done)), (3, 1))
        self.assertIn('press OK there', tbridge.status(self.state)['problem'])
        self.assertIn('Not known whether', self.state['requests'][made[1]['ref']]['log'][-1])
        self.bird.open.add(bad)
        self.bird.asked.clear()
        self.assertEqual(self.send(), [], 'the message is still open')
        self.assertEqual(self.bird.asked, ['find'], 'not sent again while nobody knows whether it went')
        self.bird.open.clear()
        self.bird.bad.clear()
        self.assertEqual(self.send(), [made[1]['ref']])
        self.assertEqual(len({one['to'] for one in self.bird.sent}), 4)
        self.assertNotIn('aside', self.state['thunderbird'])

    def test_a_letter_that_went_once_the_message_was_closed_is_not_sent_again(self):
        request, _ = self.letter()
        self.bird.lose = True
        self.send()
        self.bird.open.add(self.address(request))
        self.send()
        self.assertEqual(request['state'], 'draft')
        self.bird.open.clear()
        self.assertEqual(self.send(), [request['ref']])
        self.assertEqual(len(self.bird.sent), 1)

    def test_two_letters_in_a_row_that_fail_stop_the_run_and_go_last_the_next_time(self):
        self.more_brokers()
        made = tracker.prepare(self.state, 4)
        self.bird.refuse = {'error': 'Unable to log in.', 'before': False}
        with self.assertRaises(errors.Oops) as said:
            self.send()
        self.assertIn('2 letters in a row did not go. The last: Unable to log in.', str(said.exception))
        self.assertEqual(self.bird.asked.count('send'), 2)
        self.bird.refuse = None
        self.assertEqual(self.send(), [made[n]['ref'] for n in (2, 3, 0, 1)])

    def test_thunderbird_closing_stops_the_run_at_once(self):
        self.more_brokers()
        tracker.prepare(self.state, 4)
        self.bird.refuse = {'error': tbmail.CLOSED}
        with self.assertRaises(errors.Oops):
            self.send()
        self.assertEqual(self.bird.asked, ['send'])
        self.assertIn('handed', self.state['thunderbird'], 'looked for in Sent the next time')

    def test_the_daily_run_sends_and_reads_in_one_go_and_carries_on_when_thunderbird_is_closed(self):
        self.state['thunderbird'].update(replies=3, replies_told=1)
        with self.on_line(), mock.patch.object(tbmail.time, 'sleep'), mock.patch.object(roster, 'load_brokers', return_value={'new': 0}):
            done = tracker.routine(self.state, 2, True, True)
        self.assertEqual((len(done['sent']), done['waiting_to_send']), (2, 0))
        self.assertIn('2 new replies read from your mailboxes.', done['notes'], 'what the host read by itself since the last run')
        self.assertNotIn('tb_send', self.state)
        with mock.patch.object(tbmail, 'connect', return_value=None), mock.patch.object(tbridge, 'start_minimised', return_value='Thunderbird is not installed.'), \
                mock.patch.object(roster, 'load_brokers', return_value={'new': 0}):
            done = tracker.routine(self.state, 2, True, True)
        self.assertEqual(done['sent'], [])
        self.assertTrue(any('not installed' in note for note in done['notes']))

    def test_the_dashboard_says_when_sending_was_not_allowed_yet(self):
        self.state['thunderbird'].update(seen_at=clock.now(), can_send=False)
        self.assertEqual(tbridge.status(self.state)['problem'], tbridge.MAY_NOT_SEND)
        self.state['thunderbird']['can_send'] = True
        self.assertEqual(tbridge.status(self.state)['problem'], '')

    def test_a_test_letter_goes_to_yourself(self):
        with self.on_line():
            self.assertIn('The test went to ' + YAHOO, tbridge.do_test(self.state))
        self.assertEqual(self.bird.sent[0]['to'], YAHOO)


class ReadTests(Case):
    """Letters go out through Gmail; two other addresses are only read, through Thunderbird."""

    main, others, through = GMAIL, (YAHOO, SECOND), (YAHOO, SECOND)

    def setUp(self):
        super().setUp()
        self.request, self.broker = self.letter()
        tracker.record_send(self.state, dict(tracker.to_send(self.state)[0], message_id='<gmail-1@mail.example>'))

    def read(self):
        with self.on_line(), mock.patch.object(inbound, 'reach', side_effect=OSError('no Gmail here')), contextlib.suppress(OSError):
            inbound.inbox(self.state, 'x')

    def test_replies_at_your_other_addresses_are_read_by_the_same_rules_and_once(self):
        self.bird.put(SECOND, raw_mail('Privacy <' + self.broker['email'] + '>', 'Your request', 'We have deleted your personal information from our systems.'), 'junk')
        self.bird.put(YAHOO, raw_mail('friend@' + 'private.example', 'Dinner', 'See you on Sunday', 'dinner@private.example'))
        self.read()
        self.assertEqual(self.request['state'], 'done')
        self.assertEqual(self.bird.asked.count('read'), 1, 'the rest of your mail is never handed over')
        self.read()
        self.assertEqual(self.bird.asked.count('read'), 1)
        self.assertTrue(all(self.state['thunderbird']['addresses'][a]['last_read'] for a in self.others))

    def test_one_address_that_fails_never_stops_the_other(self):
        self.bird.away = YAHOO
        self.bird.put(SECOND, raw_mail(self.broker['email'], 'Your request', 'We have deleted your personal information from our systems.'))
        with self.on_line(), mock.patch.object(inbound, 'reach', side_effect=OSError('no Gmail here')):
            with self.assertRaises(OSError):
                inbound.inbox(self.state, 'x')
        self.assertEqual(self.request['state'], 'done')
        self.assertIn('out of reach', tbmail.problems()[0])
        self.assertEqual(tbmail.problems(), [])
        self.assertTrue(self.state['thunderbird']['addresses'][YAHOO]['problem'])

    def test_an_older_add_on_is_still_asked_the_old_way(self):
        self.state['thunderbird']['addon'] = '1.6'
        self.read()
        self.assertEqual(self.bird.asked, [])
        self.assertTrue(tbridge.wake_up(self.state, 'read'))
        self.state['thunderbird']['addon'] = '2.0'
        self.assertIsNone(tbridge.wake_up(self.state, 'read'))
        tbridge.ASKED = None

    def test_odd_header_lines_are_taken_as_text(self):
        self.bird.answer = lambda what, given: {'folders': ['/Inbox'], 'messages': [{'id': 1, 'ident': 'a@b', 'from': 'Jos\u00e9\r\nBcc: x <a@b.example>', 'subject': 'Caf\u00e9 \U0001f600\n', 'date': 0, 'size': 1, 'answers': 'one@x two', 'quotes': False}]}
        (number, head, arrived, quotes), = tbmail.Box(self.bird, YAHOO).heads(0)
        self.assertEqual((number, head['From'], head['Subject'], head['Bcc'], head['In-Reply-To'], arrived), (1, 'Jos\u00e9 Bcc: x <a@b.example>', 'Caf\u00e9 \U0001f600', None, '<one@x>', None))


class HostTests(Case):
    """The whole line: a command, the named pipe, the host, and a stand-in for the add-on at the end of it."""

    main, others, through = GMAIL, (YAHOO,), (YAHOO,)

    def setUp(self):
        super().setUp()
        self.request, self.broker = self.letter()
        tracker.record_send(self.state, dict(tracker.to_send(self.state)[0], message_id='<gmail-1@mail.example>'))
        self.state['thunderbird'] = {}
        storage.save(self.state)
        down, up = os.pipe(), os.pipe()
        self.to_host, self.from_host = os.fdopen(down[1], 'wb'), os.fdopen(up[0], 'rb')
        host_in, host_out = os.fdopen(down[0], 'rb'), os.fdopen(up[1], 'wb')
        self.welcome, writing = [], threading.Lock()

        def addon():
            while (message := tbridge.read_frame(self.from_host)) is not None:
                if 'do' not in message:
                    self.welcome.append(message)
                    continue
                answer = self.bird.answer(message['do'], {k: v for k, v in message.items() if k not in ('do', 'ask')})
                with writing:
                    tbridge.write_frame(self.to_host, dict(answer, answer=message['ask']))

        def tell(message):
            with writing:
                tbridge.write_frame(self.to_host, message)

        def run():
            tbmail.Host(host_in, host_out).run(self.bird.hello())
            host_out.close()

        self.tell = tell
        self.threads = [threading.Thread(target=run, daemon=True), threading.Thread(target=addon, daemon=True)]
        for one in self.threads:
            one.start()

    def tearDown(self):
        self.close()
        super().tearDown()

    def close(self):
        if not self.to_host.closed:
            self.to_host.close()
        for one in self.threads:
            one.join(10)
        self.from_host.close()

    def until(self, check):
        end = time.monotonic() + 20
        while not (found := check()):
            self.assertLess(time.monotonic(), end, 'it never came')
            time.sleep(0.02)
        return found

    def test_it_welcomes_the_add_on_and_reads_at_once_and_when_mail_comes(self):
        self.until(lambda: self.welcome)
        self.assertEqual(self.welcome[0], {'id': 1, 'addresses': [YAHOO], 'missing': [], 'sends': ''})
        self.until(lambda: (storage.load()['thunderbird'].get('addresses') or {}).get(YAHOO))
        self.bird.put(YAHOO, raw_mail(self.broker['email'], 'Your request', 'We have deleted your personal information from our systems.'))
        self.tell({'type': 'mail_came'})
        self.until(lambda: storage.load()['requests'][self.request['ref']]['state'] == 'done')
        self.assertEqual(storage.load()['thunderbird']['replies'], 1, 'counted by the next daily run')

    def test_a_command_reads_through_the_door_while_it_holds_your_records(self):
        self.until(lambda: (storage.load()['thunderbird'].get('addresses') or {}).get(YAHOO))
        self.until(lambda: (tbridge.folder() / tbmail.DOOR).exists())
        with storage.one_at_a_time():
            state = storage.load()
            self.bird.put(YAHOO, raw_mail(self.broker['email'], 'Your request', 'We have deleted your personal information from our systems.' + ' ' * 300000))
            found = []
            tbmail.read_yours(state, [YAHOO], inbound.reading_context(state), found)
            storage.save(state)
        self.assertEqual((len(found), state['requests'][self.request['ref']]['state']), (1, 'done'))
        self.assertFalse(state['thunderbird'].get('replies'), 'counted by the command itself')

    def test_the_door_needs_its_key_and_is_gone_with_thunderbird(self):
        file = tbridge.folder() / tbmail.DOOR
        self.until(file.exists)
        right = file.read_text(encoding='utf-8')
        file.write_text(json.dumps(dict(json.loads(right), key='00' * 32)), encoding='utf-8')
        self.assertIsNone(tbmail.connect())
        file.write_text(right, encoding='utf-8')
        link = self.until(tbmail.connect)
        self.assertEqual(link.ask('list', account=YAHOO, folder='inbox')['messages'], [])
        with self.assertRaises(errors.Oops):
            link.line.send_bytes(b'not a question')  # it hangs up, and takes the next command
            link.ask('list', account=YAHOO, folder='inbox')
        link.close()
        self.until(tbmail.connect).close()
        self.close()
        self.assertFalse(file.exists())
        self.assertIsNone(tbmail.connect())

    def test_thunderbird_is_started_when_it_is_closed(self):
        starts = []
        ready = self.until(tbmail.connect)
        with mock.patch.object(tbmail, 'connect', side_effect=[None, None, ready]), mock.patch.object(tbridge, 'start_minimised', side_effect=lambda: starts.append(1) or tbridge.STARTED):
            with tbmail.line(sleep=lambda s: None) as link:
                self.assertIs(link, ready)
        self.assertEqual(starts, [1])


class FirstMessageTests(Case):
    def test_an_older_add_on_gets_the_older_bridge(self):
        for version, direct in (('1.6', False), ('2.0', True), ('2.1', True)):
            frames, out = io.BytesIO(), io.BytesIO()
            tbridge.write_frame(frames, dict(self.bird.hello(), version=version))
            frames.seek(0)
            with mock.patch('sys.stdout'), mock.patch('sys.stderr'), mock.patch.object(tbmail, 'serve', return_value=5) as served:
                self.assertEqual((tbridge.serve(frames, out), served.called), (5, True) if direct else (0, False))
