"""The Thunderbird bridge: which addresses go through it, and how the tool answers its add-on."""

import base64
import contextlib
import io
import json
import os
import shutil
import subprocess
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from anti_data_broker import clock, dashboard, errors, inbound, install, keep, mailboxes, mailsetup, person, roster, storage, tbmail, tbridge, tracker, updater
from tests.support import REGISTRY, FdbCase

YAHOO = 'avery@' + 'yahoo.com'
HOTMAIL = 'avery@' + 'hotmail.com'
GMAIL = 'avery@' + 'gmail.com'
ADDON = Path(tbridge.SOURCE)


def raw_mail(sender, subject, body, ident='<reply-1@broker1.example.com>', date='Tue, 15 Dec 2026 10:00:00 +0000'):
    return ('From: ' + sender + '\r\nTo: ' + YAHOO + '\r\nSubject: ' + subject + '\r\nMessage-ID: ' + ident + '\r\nDate: ' + date +
            '\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n' + body + '\r\n').encode('utf-8')


class RoutingTests(FdbCase):
    def test_the_bridge_ends_when_the_program_was_put_in_place_again_under_the_same_version(self):
        same = updater.code_files()
        self.assertFalse(updater.files_changed())
        name, size, when = same[0]
        hour_ago = int((time.time() - 3600) * 1e9)
        with mock.patch.object(updater, 'code_files', lambda: [(name, size + 1, hour_ago)]):
            self.assertTrue(updater.files_changed())
            frames, out = io.BytesIO(), io.BytesIO()
            tbridge.write_frame(frames, {'type': 'wake', 'id': 1})
            frames.seek(0)
            with mock.patch('sys.stdout'), mock.patch('sys.stderr'):
                self.assertEqual(tbridge.serve(frames, out), 0)
            self.assertEqual(out.getvalue(), b'', 'it ends, and the add-on starts the new one')
        with mock.patch.object(updater, 'code_files', lambda: [(name, size + 1, int(time.time() * 1e9))]):
            self.assertFalse(updater.files_changed(), 'still being copied in')

    def test_an_address_set_up_before_the_choice_was_recorded_keeps_its_way(self):
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, '', '', '', 'other', email2=YAHOO + ',' + HOTMAIL + ',avery@' + 'proton.me')
        self.assertEqual(mailboxes.route(self.state, GMAIL), 'direct')
        self.assertEqual(mailboxes.route(self.state, HOTMAIL), 'thunderbird', 'Microsoft takes no app password')
        self.assertEqual(mailboxes.route(self.state, YAHOO), 'thunderbird', 'Yahoo with no saved app password')
        self.assertEqual(mailboxes.route(self.state, 'avery@' + 'proton.me'), 'none')
        self.assertEqual(mailboxes.via_thunderbird(self.state), [YAHOO, HOTMAIL])
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))
        mailboxes.set_route(self.state, YAHOO, 'direct')
        mailboxes.set_route(self.state, HOTMAIL, 'direct')
        self.assertEqual(mailboxes.via_thunderbird(self.state), [], 'an app password can be chosen for any address')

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

    def test_a_form_services_mail_passed_over_before_is_asked_for_once_more(self):
        tracker.mark_sent(self.state, [tracker.prepare(self.state, 1)[0]['ref']])
        self.state.update(read=['<f1>', '<f2>'], keeping_since=1)
        item = lambda ident, sender: {'id': ident, 'from': sender, 'subject': 'Hello', 'date': clock.now() * 1000}
        items = [item('f1', 'noreply@m.' + 'onetrust.com'), item('f2', 'someone@shop.example')]
        self.assertEqual(self.ask('known', account=YAHOO, items=items)['new'], ['f1'])
        self.state['second_look'] = [keep.key('<f1>')]
        self.assertEqual(self.ask('known', account=YAHOO, items=items)['new'], [])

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

    def test_mail_is_picked_by_sender_and_subject_as_in_gmail_and_looked_at_again_when_that_changes(self):
        request = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [request['ref']])
        item = lambda ident, sender, subject='Hello', fresh=False: {'id': ident, 'from': sender, 'subject': subject, 'date': 0, 'fresh': fresh}
        items = [item('new-1', 'friend@' + 'example.org', 'RE: your letter', fresh=True),  # a new reply: once (it may answer your letter)
                 item('new-2', 'friend@' + 'example.org', fresh=True),             # new, and about nothing of yours: never downloaded
                 item('old-1', 'friend@' + 'example.org', 'Re: lunch'),            # a reply handed over before: not again
                 item('old-2', 'privacy@broker1.example.com'),                    # their domain: looked at again, as Gmail does
                 item('old-3', 'someone@' + 'example.org', 'Re: ' + request['ref']),  # your reference
                 item('old-4', 'support@other-site.example')]                      # a domain nobody named yet
        self.assertEqual(self.ask('known', account=YAHOO, items=items)['new'], ['new-1', 'old-2', 'old-3'])
        self.state.setdefault('also_from', {})[request['broker']] = ['other-site.example']  # "it's theirs"
        self.assertIn('old-4', self.ask('known', account=YAHOO, items=items)['new'])
        desk = 'desk' + '@gmail.com'
        self.assertEqual(self.ask('known', account=YAHOO, items=[item('old-5', desk)])['new'], [])
        inbound.link_sender(self.state, request['ref'], desk)  # the Add button
        self.assertEqual(self.ask('known', account=YAHOO, items=[item('old-5', desk)])['new'], ['old-5'])
        self.state['read'] = ['<old-2>']
        self.assertNotIn('old-2', self.ask('known', account=YAHOO, items=items)['new'], 'read once')
        self.assertEqual(self.ask('known', ids=['old-1', 'old-2'])['new'], ['old-1'], 'an add-on before 1.4 sends only IDs')

    def test_check_inbox_asks_thunderbird_for_a_round_now_and_waits_to_say_what_it_read(self):
        request = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [request['ref']])
        self.assertFalse(self.ask('wake')['go'], 'nothing asked')
        asked = tbridge.wake_up(self.state, 'read')
        self.assertTrue(self.ask('wake')['go'])
        out = []
        self.assertFalse(tbridge.wait_for_round(asked, out.append, limit=0, load=lambda: self.state, sleep=lambda s: None, start=lambda: ''))
        self.assertIn('has not finished yet', out[-1])
        self.ask('begin')
        raw = raw_mail('privacy@broker1.example.com', 'Re: ' + request['ref'], 'We have deleted your personal information as requested.')
        self.ask('mail', account=YAHOO, items=[{'raw': base64.b64encode(raw).decode()}])
        self.ask('done')
        self.assertNotIn('tb_wake', self.state, 'answered')
        out = []
        self.assertTrue(tbridge.wait_for_round(asked, out.append, limit=0, load=lambda: self.state, sleep=lambda s: None, start=lambda: ''))
        self.assertIn('Example Broker 1', out[-1])
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, 'Sampleville', 'CA', 'USA', 'california')
        self.assertIsNone(tbridge.wake_up(self.state, 'read'), 'nothing goes through Thunderbird: nothing to wait for')

    def test_the_daily_run_counts_its_own_replies_and_thunderbirds_in_one_total(self):
        from anti_data_broker import commands
        requests = tracker.prepare(self.state, 2)
        tracker.mark_sent(self.state, [r['ref'] for r in requests])

        def arrives(number, request):
            raw = raw_mail(self.state['brokers'][request['broker']]['email'], 'Re: ' + request['ref'], 'We have received your request.', '<reply-' + str(number) + '@broker.example.com>')
            self.ask('mail', account=YAHOO, items=[{'raw': base64.b64encode(raw).decode()}])
            self.assertEqual(self.state['thunderbird']['replies'], number)

        def daily(during=lambda: None):
            def round_now():  # Thunderbird reads while the command waits
                self.state = storage.load()
                during()
                self.ask('begin')
                self.ask('done')
                storage.save(self.state)
                return tbridge.STARTED
            with mock.patch('builtins.print') as said, mock.patch.object(inbound, 'inbox', return_value=[{}, {}]), mock.patch.object(tbridge, 'start_minimised', round_now), \
                    mock.patch.object(tracker.roster, 'load_brokers', return_value={'new': 0}):
                commands.do_auto(self.state, 1, False, True)
                storage.save(self.state)
                tbridge.follow_up(said)
            self.state = storage.load()
            text = '\n'.join(str(call.args[0]) for call in said.call_args_list if call.args)
            self.assertNotIn('Thunderbird', text)
            return [line for line in text.splitlines() if 'read from' in line]

        arrives(1, requests[0])  # between two daily runs
        self.assertEqual(daily(lambda: arrives(2, requests[1])), ['4 new replies read from your mailboxes.'])
        self.assertEqual(daily(), ['2 new replies read from your mailboxes.'], 'each counted once')

    def test_the_daily_run_counts_letters_thunderbird_sent_in_its_sent_line(self):
        from anti_data_broker import commands
        tracker.prepare(self.state, 3)

        def daily(sends, fails=False):
            def round_now():  # Thunderbird sends while the command waits
                self.state = storage.load()
                self.ask('begin')
                for number in range(sends):
                    letter = self.ask('outgoing')['letter']
                    self.ask('sent', ref=letter['ref'], label=letter['label'], headerMessageId='m' + str(number) + letter['ref'] + '@yahoo.example')
                if fails:
                    letter = self.ask('outgoing')['letter']
                    self.ask('send_failed', ref=letter['ref'], label=letter['label'], error='Sending limit reached.')
                self.ask('done')
                storage.save(self.state)
                return ''
            with contextlib.redirect_stdout(io.StringIO()) as said, mock.patch.object(inbound, 'inbox', return_value=[]), mock.patch.object(tbridge, 'start_minimised', round_now), \
                    mock.patch.object(tracker.roster, 'load_brokers', return_value={'new': 0}):
                commands.do_auto(self.state, 0, True, True)
                storage.save(self.state)
                self.assertEqual(said.getvalue(), '', 'the counts wait for Thunderbird')
                tbridge.follow_up()
            self.state = storage.load()
            return said.getvalue()

        said = daily(2, fails=True)
        self.assertRegex(said, r'(?m)^Sent: +2$')
        self.assertRegex(said, r'(?m)^Waiting for you to send: 1$')
        self.assertNotIn('Sent: req-', said)
        self.assertNotIn(tracker.THUNDERBIRD_SENDS, said)
        self.assertEqual(said.count('Sending limit reached'), 1, 'what went wrong is still said, once')
        self.assertTrue(said.endswith('0 new replies read from your mailboxes.\n'), said)
        said = daily(1)
        self.assertRegex(said, r'(?m)^Sent: +1$', 'only what this run sent')
        self.assertNotIn('Thunderbird', said)

    def test_you_can_send_and_read_your_gmail_through_thunderbird_and_switch_back(self):
        from anti_data_broker import commands, outbound, winsys
        person.set_profile(self.state, 'Avery Exampleton', GMAIL, 'Sampleville', 'CA', 'USA', 'california', email2=HOTMAIL)
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))
        with mock.patch.object(tbridge, 'register'), mock.patch('builtins.print') as said:
            commands.do_mailbox(self.state)
            self.assertIn('with an app password', said.call_args_list[0].args[0])
            commands.do_mailbox(self.state, GMAIL, 'thunderbird')
            self.assertIn('Google\'s own window', ' '.join(c.args[0] for c in said.call_args_list))
        self.assertTrue(mailboxes.main_via_thunderbird(self.state))
        tracker.prepare(self.state, 1)
        tracker.send_all(self.state, 5)
        self.assertEqual(self.ask('outgoing')['letter']['identity'], GMAIL, 'sent as Gmail sent it, only through Thunderbird')
        with mock.patch('builtins.print'), mock.patch.object(winsys, 'read_password', return_value='abcdefghijklmnop'), \
                mock.patch.object(winsys, 'save_password'), mock.patch('anti_data_broker.prompts.read_prompt', return_value=''), \
                mock.patch.object(mailboxes, 'test_login'), mock.patch.object(outbound, 'test_login', return_value=587):
            commands.do_mailbox(self.state, GMAIL, 'direct')  # the app password saved before is tested and used again
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))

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

    def written(self):
        file = storage.home() / 'logs' / 'thunderbird.log'
        return file.read_text(encoding='utf-8') if file.exists() else ''

    def check_begins(self):
        self.ask('begin')
        self.ask('report', stage='listing /INBOX')
        self.ask('report', account=YAHOO, folders=['/INBOX'], messages=3, fresh=1)

    def test_a_check_that_goes_well_writes_nothing_and_one_that_does_not_writes_its_steps(self):
        self.addCleanup(tbridge.STEPS.clear)
        self.addCleanup(tbridge.TROUBLE.__setitem__, 0, 0)
        self.check_begins()
        self.ask('done')
        self.assertEqual(self.written(), '')
        self.check_begins()
        self.ask('report', error='messages.query did not answer in 300 seconds')
        lines = self.written().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('listing /INBOX', lines[0])
        self.assertIn('did not answer', lines[2])
        self.check_begins()  # and one Thunderbird never says the end of
        self.ask('begin')
        self.assertIn('That check did not finish.', self.written().splitlines()[-1])
        self.assertEqual(len(self.written().splitlines()), 6)
        self.ask('done')
        self.assertEqual(self.state['thunderbird']['tally']['problems'], 2)

    def test_each_day_with_checks_is_one_line_once_it_is_over(self):
        for _ in range(3):
            self.check_begins()
            self.ask('done')
        tbridge.tally(self.state, 'replies', 1)
        day = self.state['thunderbird']['tally']['day']
        later = clock.now() + 2 * clock.DAY
        with mock.patch.object(clock, 'now', lambda: later):
            for _ in range(2):
                self.ask('done')
        self.assertEqual(self.written().count('\n'), 1)
        self.assertIn('On ' + day + ': 3 checks, 1 new reply, no letters sent, no problems.', self.written())
        self.assertEqual(self.state['thunderbird']['tally']['checks'], 2)

    def test_a_full_log_starts_afresh_and_only_one_old_one_is_kept(self):
        with mock.patch.object(storage, 'LOG_LIMIT', 100):
            for n in range(20):
                tbridge.log('line ' + str(n) + ' ' + 'x' * 20)
        logs = storage.home() / 'logs'
        self.assertEqual(sorted(f.name for f in logs.iterdir()), ['thunderbird.log', 'thunderbird.old.log'])
        self.assertIn('line 19 ', self.written())
        for file in logs.iterdir():
            self.assertLess(file.stat().st_size, 200)
        with mock.patch.object(storage, 'LOG_LIMIT', 1), mock.patch.object(storage.os, 'replace', side_effect=PermissionError):
            tbridge.log('still written')  # another run has it open
        self.assertIn('still written', self.written())


class InstallTests(FdbCase):
    def test_the_add_on_file_holds_the_add_on(self):
        with zipfile.ZipFile(tbridge.build_xpi()) as xpi:
            self.assertEqual(sorted(xpi.namelist()), ['background.js', 'manifest.json', 'setup.html', 'setup.js'])
            manifest = json.loads(xpi.read('manifest.json'))
        self.assertEqual(manifest['browser_specific_settings']['gecko']['id'], tbridge.ADDON_ID)
        self.assertIn('nativeMessaging', manifest['permissions'])
        self.assertEqual(manifest['optional_permissions'], ['messages.send'], 'sending waits for your click')
        for never in ('compose', 'compose.send', 'messagesMove', 'messagesDelete', 'messagesUpdate', 'messagesTags', 'accountsFolders'):
            self.assertNotIn(never, manifest['permissions'], 'it can only read, and send')

    def test_an_older_thunderbird_is_not_offered_an_add_on_it_cannot_run(self):
        gecko = tbridge.addon_manifest()['browser_specific_settings']['gecko']
        offered = tbridge.updates_file('v9.9.9')['addons'][gecko['id']]['updates'][0]
        self.assertEqual(offered['applications'], {'gecko': {'strict_min_version': gecko['strict_min_version']}})
        self.assertIn('/v9.9.9/', offered['update_link'])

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

    @unittest.skipUnless(os.name == 'nt', 'a batch file')
    def test_thunderbird_can_start_the_program_from_any_folder(self):
        for name in ('Jos\u00e9 \u0141ukasz', '100% mine (1)'):
            home = Path(self.folder.name, name)
            home.mkdir()
            ping = io.BytesIO()
            tbridge.write_frame(ping, {'type': 'ping', 'id': 7})
            with mock.patch.dict(os.environ, {'FDB_HOME': str(home)}):
                script = tbridge.host_script()
            done = subprocess.run('cmd.exe /d /s /c ""' + str(script) + '""', input=ping.getvalue(), capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(tbridge.read_frame(io.BytesIO(done.stdout)), {'id': 7, 'pong': True}, done.stderr)
            self.assertTrue((home / 'logs' / 'thunderbird.log').is_file(), 'it found this copy\'s own data folder')


NODE_TEST = r'''
// Run as a plain script, as Thunderbird runs it. require() would go by any package.json in a folder above this one: with
// "type": "module" there, newer Node loads the file as a module, and makeBridge is not handed over.
const box = {exports: {}};
new Function('module', require('fs').readFileSync(process.argv[1], 'utf8'))(box);
const {makeBridge} = box.exports;
const calls = [], posted = [], plan = JSON.parse(process.argv[2]), answers = {};
let listener = null, store = {}, mayBusy = plan.busy || 0, older = plan.older || 0;
const began = Date.now(), next = () => new Promise((go) => setImmediate(go));
const host = (m) => {
  posted.push(m);
  if (m.type === 'hello') Promise.resolve().then(() => listener(mayBusy-- > 0 ? {id: 1, error: 'busy'} : older-- > 0 ? {id: 1, addresses: [{email: 'me@x.example', main: true}], missing: [], days: 35, minutes: 10} : {id: 1, addresses: ['me@x.example'], missing: [], sends: plan.sends || ''}));
  if (m.answer) answers[m.answer] = m;
};
const record = (name, value) => (...args) => { calls.push([name, ...args]); return Promise.resolve(typeof value === 'function' ? value(...args) : value); };
const record1 = (name, make) => () => { calls.push([name]); return make(); };
const mail = [
  {id: 1, headerMessageId: 'm1', size: 10, author: 'Broker <privacy@broker.example>', subject: 'Re: hello', date: new Date(5)},
  {id: 2, headerMessageId: 'm2', size: 10, author: 'Shop <shop@x.example>', subject: 'Sale', date: new Date(6)},
  {id: 3, headerMessageId: 'm3', size: 99e6, author: 'Big <big@x.example>', subject: 'Re: big', date: new Date(7)}];
const letters = [{id: 9, headerMessageId: 'sent-0', subject: 'Reminder', recipients: ['Privacy <privacy@broker.example>']}];
const api = new Proxy({
  runtime: {connectNative: record1('connectNative', () => ({postMessage: host, disconnect: record('disconnect'), onMessage: {addListener: (f) => { listener = f; }}, onDisconnect: {addListener: () => {}}})),
            getBrowserInfo: record('getBrowserInfo', {version: '153.0'}), getManifest: () => ({version: '2.0'}), sendMessage: record('runtime.sendMessage')},
  accounts: {list: record('accounts.list', [{id: 'a1', identities: [{id: 'id1', email: 'Me@x.example'}, {id: 'id2', email: 'other@x.example'}]}])},
  permissions: {contains: record('permissions.contains', Boolean(plan.allowed))},
  tabs: {create: record('tabs.create')},
  folders: {query: record('folders.query', (q) => [{id: q.specialUse[0], path: '/' + q.specialUse[0]}])},
  messages: {query: record('messages.query', (q) => ({id: q.folderId === 'inbox' ? 'more' : null, messages: q.folderId === 'inbox' ? mail.slice(0, 1) : q.folderId === 'sent' ? letters : []})),
             continueList: record('messages.continueList', {id: null, messages: mail.slice(1)}),
             getHeaders: record('messages.getHeaders', {'in-reply-to': ['<letter-2@x.example>']}),
             getRaw: record('messages.getRaw', 'From: a\r\nReferences: <old@x.example>\r\n <letter-1@x.example>\r\n\r\nabout req-0123abcd'),
             listInlineTextParts: record('messages.listInlineTextParts', [{content: 'Please  answer.\r\n'}]),
             sendMessage: record('messages.sendMessage', () => plan.fails ? Promise.reject(new Error('the server said no')) : {headerMessageId: 'sent-1'})},
  storage: {local: {get: record('storage.get', () => store), set: record('storage.set', (v) => { store = v; })}},
}, {get: (t, k) => t[k] || new Proxy({}, {get: (_, name) => (...a) => { calls.push(['FORBIDDEN ' + String(k) + '.' + String(name)]); return Promise.resolve(); }})});
// Thunderbird's timers refuse to be called as a method of another object; Node's do not, so make them refuse here.
for (const name of ['setTimeout', 'clearTimeout']) {
  const real = global[name];
  global[name] = function (...args) { if (this !== undefined && this !== global) throw new TypeError(name + ' called on an object that does not implement interface Window'); return name === 'setTimeout' ? real(args[0], args[1] === 180000 && plan.older ? 0 : args[1] >= 60000 ? 60000 : 0) : real(...args); };
}
(async () => {
  const bridge = makeBridge(api);
  bridge.connect();
  for (let n = 0; n < 200; n++) await next();
  while (Date.now() < began + 100) await next();
  let asked = 0;
  for (const question of plan.ask || []) {
    const ask = ++asked;
    listener(Object.assign({ask}, question));
    if (question.wait === false) continue;
    for (let n = 0; n < 500 && !answers[ask]; n++) await next();
  }
  for (let n = 0; n < 500 && Object.keys(answers).length < asked; n++) await next();
  console.log(JSON.stringify({calls, answers, posted: posted.filter((p) => p.type), store, state: await bridge.state()}));
  process.exit(0);
})();
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AddonTests(FdbCase):
    LETTER = {'do': 'send', 'key': 'req-1:request', 'account': 'me@x.example', 'from': 'me@x.example', 'to': 'privacy@broker.example', 'subject': 's', 'body': 'b'}
    LIST = {'do': 'list', 'account': 'ME@x.example', 'folder': 'inbox', 'since': 1000, 'look_for': 20, 'max_bytes': 1000}

    def play(self, *ask, **plan):
        done = subprocess.run(['node', '-e', NODE_TEST, str(ADDON / 'background.js'), json.dumps(dict(plan, ask=ask))], capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertFalse([c for c in result['calls'] if c[0].startswith('FORBIDDEN')], 'nothing but reading and sending')
        self.count = lambda name: sum(c[0] == name for c in result['calls'])
        return result

    def test_it_says_which_addresses_it_has_and_again_while_the_tool_is_busy(self):
        result = self.play(busy=2)
        self.assertEqual([p['type'] for p in result['posted']], ['hello'] * 3)
        self.assertEqual((result['posted'][0]['identities'][0], result['posted'][0]['can_send'], result['posted'][0]['version']), ({'id': 'id1', 'email': 'me@x.example', 'accountId': 'a1'}, False, '2.0'))
        self.assertTrue(result['state']['connected'])
        self.assertEqual(self.count('tabs.create'), 0, 'an address that is only read needs no page')

    def test_a_program_older_than_the_add_on_is_said_and_the_line_is_opened_again_until_it_is_updated(self):
        result = self.play(older=1000)
        self.assertFalse(result['state']['connected'], 'the program before 1.4 answers too, but asks for nothing')
        self.assertIn('Check for updates', result['state']['problem'])
        self.assertGreater(self.count('disconnect'), 1, 'closed, so that the updated program is the one started next')
        self.assertLessEqual(self.count('tabs.create'), 1, 'its page opens once, not at every try')
        result = self.play(self.LIST, older=3)
        self.assertEqual((self.count('connectNative'), self.count('disconnect'), self.count('tabs.create')), (4, 3, 0))
        self.assertEqual((result['state']['connected'], result['state']['problem'], len(result['answers']['1']['messages'])), (True, '', 3))

    def test_it_lists_senders_and_subjects_and_looks_inside_replies_itself(self):
        result = self.play(self.LIST, self.LIST, dict(self.LIST, all=True))
        first, again, every = (result['answers'][str(n)]['messages'] for n in (1, 2, 3))
        self.assertEqual([m['ident'] for m in first], ['m1', 'm2', 'm3'], 'every page of the list')
        self.assertEqual((first[0]['from'], first[0]['quotes'], first[0]['answers'].split()), ('Broker <privacy@broker.example>', True, ['<old@x.example>', '<letter-1@x.example>']))
        self.assertEqual((first[1]['answers'], first[1]['quotes'], first[2]['answers']), ('', False, ''), 'not a reply; too big')
        self.assertEqual(first, again)
        self.assertEqual(self.count('messages.getRaw'), 1, 'each reply is looked at once')
        self.assertEqual(every[1]['answers'], '<letter-2@x.example>')
        self.assertEqual(sorted(result['store']['looked']), ['m1', 'm2'], 'kept for when Thunderbird starts again')

    def test_it_hands_over_a_message_asked_for(self):
        result = self.play({'do': 'read', 'message': 1})
        self.assertIn(b'about req-', base64.b64decode(result['answers']['1']['raw']))

    def test_a_letter_goes_out_only_once_you_allowed_it(self):
        result = self.play(self.LETTER, sends='me@x.example')
        self.assertTrue(result['answers']['1']['before'])
        self.assertIn('Allow sending', result['answers']['1']['error'])
        self.assertEqual((self.count('messages.sendMessage'), self.count('tabs.create')), (0, 1), 'its page opened, for the click')
        result = self.play(self.LETTER, dict(self.LETTER, account='nobody@x.example'), dict(self.LETTER, to='a@x.example, b@x.example'), sends='me@x.example', allowed=True)
        self.assertEqual(result['answers']['1']['messageId'], 'sent-1')
        self.assertIn('no account', result['answers']['2']['error'])
        self.assertTrue(result['answers']['3']['before'])
        self.assertEqual((self.count('messages.sendMessage'), self.count('tabs.create')), (1, 0))
        sent = next(c for c in result['calls'] if c[0] == 'messages.sendMessage')
        self.assertEqual((sent[1]['identityId'], sent[1]['to'], sent[2]), ('id1', ['privacy@broker.example'], {'mode': 'sendNow'}))

    def test_the_same_letter_asked_twice_at_once_goes_once(self):
        result = self.play(dict(self.LETTER, wait=False), self.LETTER, allowed=True)
        self.assertEqual([result['answers'][n]['messageId'] for n in '12'], ['sent-1', 'sent-1'])
        self.assertEqual(self.count('messages.sendMessage'), 1)

    def test_a_letter_thunderbird_could_not_send_may_still_have_gone(self):
        answer = self.play(self.LETTER, allowed=True, fails=True)['answers']['1']
        self.assertEqual((answer['error'], answer['before']), ('the server said no', False))

    def test_a_letter_whose_answer_was_lost_is_looked_for_in_sent(self):
        find = {'do': 'find', 'key': 'k', 'to': 'privacy@broker.example', 'subject': 'Reminder', 'body': 'Please answer.', 'since': 0}
        result = self.play(find, dict(find, body='Another letter.'), dict(find, to='desk@other.example'))
        self.assertEqual([result['answers'][n]['messageId'] for n in '123'], ['sent-0', None, None])

    def test_it_does_nothing_else_it_is_asked(self):
        result = self.play({'do': 'delete', 'message': 1}, {'do': 'constructor'})
        self.assertTrue(all('cannot do that' in result['answers'][n]['error'] for n in '12'))


class SetupWaitTests(BridgeCase):
    """Setup's Thunderbird step: it waits for the add-on, and a running one is asked to tell its accounts again."""

    def run_step(self, accounts_over_time):
        """accounts_over_time: what Thunderbird has at each pause, as the add-on would tell it when asked."""
        from anti_data_broker import extension, install
        storage.save(self.state)
        now, pauses, slept = [1000.0], list(accounts_over_time), []

        def pause(seconds):  # time passes; an add-on asked to say hello does, with the accounts it has then
            if seconds <= 0:
                return
            slept.append(seconds)
            now[0] += seconds
            with storage.one_at_a_time():
                state = storage.load()
                have = pauses.pop(0) if len(pauses) > 1 else pauses[0]
                if tbridge.wake(state, {})['hello']:
                    tbridge.handle(state, {'type': 'hello', 'id': 1, 'identities': [{'id': 'i' + str(n), 'email': a} for n, a in enumerate(have)]})
                    storage.save(state)

        out = io.StringIO()
        with mock.patch.object(install, 'pause', pause), mock.patch('time.time', lambda: now[0]), \
                mock.patch.object(tbridge, 'thunderbird_exe', return_value='thunderbird.exe'), mock.patch.object(tbridge, 'register'), \
                mock.patch.object(tbridge, 'build_xpi', return_value=Path('addon.xpi')), mock.patch.object(extension, 'to_clipboard', return_value=False), \
                mock.patch('sys.stdout', out):
            done = install.thunderbird_step(wait=300)
        return done, out.getvalue(), now[0] - 1000.0, slept

    def test_an_add_on_already_running_is_asked_and_the_steps_stay_up_15_seconds(self):
        done, said, took, slept = self.run_step([[YAHOO]])
        self.assertTrue(done)
        self.assertIn('The add-on is connected: ' + YAHOO, said)
        self.assertLess(said.index('3. Thunderbird must be running'), said.index('The add-on is connected'))
        self.assertGreaterEqual(took, 15)
        self.assertLess(took, 30, 'not the whole 5 minutes')

    def test_a_missing_address_is_said_once_under_the_steps_and_counts_once_added(self):
        done, said, took, slept = self.run_step([[], [], [], [], [], [], [], [], [YAHOO]])
        self.assertTrue(done)
        self.assertEqual(said.count('no account for ' + YAHOO), 1)
        self.assertLess(said.index('3. Thunderbird must be running'), said.index('no account for'))
        self.assertNotIn('then restart', said.lower())

    def test_the_steps_say_to_have_junk_checked_too(self):
        self.assertIn('always check this folder', self.run_step([[YAHOO]])[1])

    def test_no_add_on_at_all_moves_on_after_the_wait(self):
        from anti_data_broker import install
        storage.save(self.state)
        with mock.patch.object(install, 'pause', lambda s: None), mock.patch('time.time', side_effect=[0, 0] + [400] * 20), \
                mock.patch.object(tbridge, 'thunderbird_exe', return_value='x'), mock.patch.object(tbridge, 'register'), \
                mock.patch.object(tbridge, 'build_xpi', return_value=Path('a.xpi')), mock.patch('sys.stdout', io.StringIO()) as out:
            self.assertFalse(install.thunderbird_step(wait=300))
        self.assertIn('has not said hello yet', out.getvalue())


class OneCopyTests(FdbCase):
    """Thunderbird can be connected to one copy at a time: another one never takes it over without asking."""

    def setUp(self):
        super().setUp()
        self.other = Path(self.folder.name, 'Other copy')
        self.file = self.other / 'data' / 'thunderbird' / (tbridge.HOST_NAME + '.json')
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{}', encoding='utf-8')
        tbridge.registered.side_effect = lambda reg=None: str(self.file)
        person.set_profile(self.state, 'Avery Exampleton', 'avery@' + 'yahoo.com', 'Sampleville', 'CA', 'USA', 'california')
        storage.save(self.state)

    def steps(self, answer, tty=True):
        with mock.patch.object(tbridge, 'register') as register, mock.patch.object(tbmail, 'poke'), mock.patch.object(mailsetup, 'yes', return_value=answer) as yes, \
                mock.patch.object(mailsetup.sys, 'stdin', mock.Mock(isatty=lambda: tty)), contextlib.redirect_stdout(io.StringIO()) as said:
            mailsetup.thunderbird_steps(None, 'avery@' + 'yahoo.com')
        return register.called, yes.called, said.getvalue()

    def test_it_asks_before_taking_over(self):
        self.assertEqual(tbridge.other_copy(), str(self.other))
        taken, asked, said = self.steps(False)
        self.assertEqual((taken, asked), (False, True))
        self.assertIn(str(self.other), said)
        self.assertIn('Windows account of their own', said)
        self.assertEqual(self.steps(True)[:2], (True, True))

    def test_a_dashboard_button_with_nobody_to_ask_leaves_it(self):
        taken, asked, said = self.steps(True, tty=False)
        self.assertEqual((taken, asked), (False, False))
        self.assertIn('Connect Thunderbird to this copy', said)

    def test_setup_leaves_it_when_you_say_no(self):
        with mock.patch.object(tbridge, 'thunderbird_exe', return_value='x'), mock.patch.object(tbridge, 'register') as register, \
                mock.patch.object(mailsetup, 'may_connect', return_value=False), mock.patch('builtins.print'):
            self.assertFalse(install.thunderbird_step(wait=0))
        register.assert_not_called()

    def test_a_copy_that_is_gone_is_no_other_copy(self):
        self.file.unlink()
        self.assertEqual((tbridge.other_copy(), tbridge.points_elsewhere()), ('', True))
        self.assertEqual(self.steps(False)[:2], (True, False))

    def test_the_check_and_the_dashboard_name_the_other_copy(self):
        with mock.patch.object(tbmail, 'connect', return_value=None), mock.patch.object(tbridge, 'start_minimised', side_effect=AssertionError('started')), \
                self.assertRaises(errors.Oops) as problem, tbmail.line():
            pass
        self.assertIn(str(self.other), str(problem.exception))
        panel = dashboard.thunderbird_panel(self.state)
        self.assertEqual((panel['connect'], panel['other']), (True, str(self.other)))
        self.assertIn(str(self.other), panel['problem'])

    def test_the_button_takes_it_back(self):
        self.assertEqual(dashboard.arguments('thunderbird-here', {}), ['thunderbird-here'])
        with mock.patch.object(tbridge, 'register') as register:
            self.assertIn('open it again', tbridge.connect_here())
        register.assert_called_once_with()
        tbridge.registered.side_effect = lambda reg=None: str(tbridge.folder() / (tbridge.HOST_NAME + '.json'))
        self.assertFalse(dashboard.thunderbird_panel(self.state)['connect'])


class FakeRegistry:
    HKEY_CURRENT_USER = 'HKCU'

    def __init__(self, named):
        self.named, self.deleted = named, False

    def OpenKey(self, root, path):
        if self.named is None:
            raise OSError('no key')
        return contextlib.nullcontext(path)

    def QueryValueEx(self, key, name):
        return (self.named, 1)

    def DeleteKey(self, root, path):
        self.deleted = True


class UnregisterTests(FdbCase):

    def test_only_this_copys_registration_is_removed(self):
        mine = str(tbridge.folder() / (tbridge.HOST_NAME + '.json'))
        for named, removed in ((mine, True), (mine.upper(), os.name == 'nt'), ('C:\\Other\\data\\thunderbird\\' + tbridge.HOST_NAME + '.json', False), (None, False)):
            with self.subTest(named=named):
                reg = FakeRegistry(named)
                self.assertEqual(tbridge.unregister(reg), removed)
                self.assertEqual(reg.deleted, removed)
