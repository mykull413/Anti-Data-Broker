"""Reading replies from the person's own mailbox, through a stand-in IMAP server."""

import contextlib
import email.utils
import imaplib
import io
import json
import os
import re
from unittest import mock

from anti_data_broker import clock, commands, dashboard, errors, formfill, inbound, keep, person, replies, roster, storage, timings, tracker

from .support import FdbCase


def imap_heads(box, numbers, arrived=None, blank=b''):
    """What a mail server answers to a fetch of INTERNALDATE and a few header lines for a set of messages."""
    items = [b'9 (FLAGS (\\Seen))']  # servers may slip another message's flag change in first (issue #21)
    for number in numbers.split(b','):
        head = re.split(rb'\r?\n\r?\n', box[number] or blank, maxsplit=1)[0] + b'\r\n\r\n'
        stamp = imaplib.Time2Internaldate((arrived or {}).get(number, clock.now())).encode()
        items += [(number + b' (INTERNALDATE ' + stamp + b' BODY[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)] {' + str(len(head)).encode() + b'}', head), b')']
    return 'OK', items


class InboxTests(FdbCase):
    def raw_mail(self, sender, subject, body, ident=None, markup=False, headers=None):
        from email.message import EmailMessage
        message = EmailMessage()
        if sender is not None:
            message['From'] = sender
        if subject is not None:
            message['Subject'] = subject
        if ident is not None:
            message['Message-ID'] = ident
        for name, value in (headers or {}).items():
            message[name] = value
        message.set_content(body, subtype='html' if markup else 'plain')
        return bytes(message)

    def imap_server(self, boxes, calls=None):
        """A stand-in for the IMAP mailbox: `boxes` maps `ref` -> {msg_num: raw_bytes_or_None}."""
        calls = [] if calls is None else calls
        flat = {number: raw for per_ref in boxes.values() for number, raw in per_ref.items()}
        # A message whose body never comes back still has headers: its subject names the request it is filed under.
        heads = {number: raw or ('Subject: Re: ' + ref).encode() for ref, per_ref in boxes.items() for number, raw in per_ref.items()}

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                calls.append(('connect', host, ssl_context is not None))

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                calls.append(('login', user, password))
                if password != 'app-password-for-test':
                    raise imaplib.IMAP4.error('AUTHENTICATIONFAILED')

            def select(self, folder, readonly=False):
                calls.append(('select', folder, readonly))
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                calls.append(('search',) + criteria)
                if 'TEXT' in criteria:  # a text search finds the messages that carry the words
                    term = criteria[criteria.index('TEXT') + 1].encode().lower()
                    return 'OK', [b' '.join(sorted(n for n, raw in flat.items() if raw and term in raw.lower()))]
                return 'OK', [b' '.join(sorted(flat))]

            def fetch(self, number, what):
                calls.append(('fetch', what))
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(heads, number)
                raw = flat.get(number)
                # Servers may slip another message's flag change in first, or send no body at all (issue #21).
                return 'OK', [b'9 (FLAGS (\\Seen))', (b'x', raw), b')'] if raw else [number + b' (BODY[] NIL)']

        return Mailbox, calls

    def test_replies_a_mail_rule_filed_in_another_folder_are_read_and_a_missing_folder_is_named(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        filed = {b'1': self.raw_mail('Privacy Team <noreply@' + broker['email'].split('@')[1] + '>', 'Re: ' + request['subject'],
                                     'Your information has been deleted.', '<filed@example.com>')}
        # Keyed by the wire form of each name, in modified UTF-7 and quoted when the name holds a space.
        folders, selected = {'INBOX': {}, 'Brokers': {}, 'Donn&AOk-es': filed, '"Broker Replies"': {}}, []

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                self.open = None

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                folder.encode('ascii')  # imaplib sends the name as ASCII, as a real server connection does
                selected.append((folder, readonly))
                self.open = folders.get(folder)
                return ('OK', [b'1']) if self.open is not None else ('NO', [b'Mailbox does not exist'])

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(self.open))]

            def fetch(self, number, what):
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(self.open, number)
                return 'OK', [(b'x', self.open[number]), b')']

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_FOLDERS', None)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'unset, only INBOX is read')
            self.assertEqual(selected, [('INBOX', True)])
            os.environ['FDB_IMAP_FOLDERS'] = 'INBOX, Brokers ,Missing,Données,Broker Replies'
            missing = []
            self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox, missing=missing)], ['done'])
            self.assertEqual(request['state'], 'done')
            self.assertEqual(selected[1:], [('INBOX', True), ('Brokers', True), ('Missing', True), ('Donn&AOk-es', True), ('"Broker Replies"', True)])
            self.assertEqual(missing, ['Missing'], 'a folder the server does not have is named, and the rest are still read')
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'a filed reply is read once')

    def test_your_copy_of_a_letter_sent_from_a_per_broker_address_is_never_read_as_their_reply(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        alias = person.for_broker(self.state['profile'], broker)['email']
        # Your Bcc copy, filed by a rule in a folder FDB_IMAP_FOLDERS names, quotes the letter: read as theirs it would answer it.
        copy = {b'1': self.raw_mail(alias, request['subject'], request['body'], '<copy@optout.example.net>')}
        folders = {'INBOX': {}, 'Requests': copy}

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                self.open = None

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                self.open = folders.get(folder)
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(self.open))]

            def fetch(self, number, what):
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(self.open, number)
                return 'OK', [(b'x', self.open[number]), b')']

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_FOLDERS': 'INBOX,Requests'}):
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertEqual(request['state'], 'sent')

    def test_a_folder_name_goes_out_as_imap_takes_it(self):
        for name, wire in (('INBOX', 'INBOX'), ('Données', 'Donn&AOk-es'), ('A&B', 'A&-B'), ('Broker Replies', '"Broker Replies"'),
                           ('~peter/mail/日本語/台北', '~peter/mail/&ZeVnLIqe-/&U,BTFw-')):  # the last is RFC 3501's own example
            self.assertEqual(inbound.imap_folder(name), wire, name)

    def test_the_inbox_command_names_a_folder_it_could_not_find(self):
        self.sent_request('california')

        def found_nothing(state, password=None, connect=None, missing=None):
            missing.append('Brokres')
            return []

        out = io.StringIO()
        with mock.patch.object(inbound, 'inbox', found_nothing), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test', 'FDB_IMAP_HOST': 'imap.example.com'}), \
                contextlib.redirect_stdout(out):
            commands.do_inbox(self.state)
        self.assertIn('No new replies.', out.getvalue())
        self.assertIn(inbound.MISSING_FOLDERS + 'Brokres', out.getvalue())

    def test_replies_are_read_from_the_persons_own_mailbox_without_changing_it(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        draft = tracker.prepare(self.state, 1)[0]
        domain = broker['email'].split('@')[1]
        box = {b'1': self.raw_mail('Privacy Team <noreply@' + domain + '>', 'Re: ' + request['subject'], '<p>Your information <b>has&nbsp;been deleted</b>. We&#39;re done.</p>', '<one@example.com>', True),
               b'2': self.raw_mail('helper@somewhere-else.example', 'Re: ' + request['subject'], 'Please send a copy of your passport.', '<two@example.com>'),
               b'3': self.raw_mail(self.state['profile']['email'], request['subject'], 'my own letter', '<three@example.com>'),
               b'4': None}  # a match whose body never comes back
        Mailbox, calls = self.imap_server({ref: box})

        with self.assertRaises(errors.Oops, msg='a provider it does not know is said so, not guessed'):
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(calls, [])
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        with self.assertRaises(errors.Oops):
            inbound.inbox(self.state, 'wrong', Mailbox)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['done', 'stranger'])
        self.assertEqual(request['state'], 'done', 'the reply from the broker\'s own domain was acted on; the stranger\'s was not')
        self.assertIn('somewhere-else.example', found[1]['meaning'])
        # It only looks: the folder is opened read-only, messages are peeked at, and only its own references are searched for.
        self.assertIn(('select', 'INBOX', True), calls)
        self.assertEqual({call[1] for call in calls if call[0] == 'fetch'}, {'(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)])', '(BODY.PEEK[])'})
        since = inbound.imap_day(request['sent_at'])
        self.assertEqual([call[1:] for call in calls if call[0] == 'search'], [('SINCE', since), ('SINCE', since, 'TEXT', 'req-')], 'two searches a look: mail since the first letter, and of it what carries a reference; the matching is done here')
        self.assertNotIn(b'my own letter', b''.join(str(call).encode() for call in calls))
        self.assertEqual(sum(1 for call in calls if call == ('fetch', '(BODY.PEEK[])')), 3, 'only the matches are downloaded, and not your own letter')
        self.assertTrue(all(call[2] for call in calls if call[0] == 'connect'))
        self.assertNotIn(draft['ref'], str(calls))
        # A second look reads nothing twice.
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertNotIn('app-password-for-test', json.dumps(self.state))

    def test_a_bounce_and_a_reply_that_drops_the_reference_are_still_read(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')  # only the brokers below
        for n in (1, 2, 3):
            self.state['brokers']['b-' + str(n)] = {'name': 'Broker ' + str(n), 'email': 'privacy@broker' + str(n) + '.example.com', 'website': 'https://broker' + str(n) + '.example.com'}
        self.state['brokers']['b-4'] = {'name': 'Broker 1 Again', 'email': 'other@broker1.example.com', 'website': 'https://broker1.example.com'}  # once privacy@broker4, corrected
        self.state['brokers']['b-5'] = {'name': 'Free Mail Broker', 'email': 'brokerfive@freemail.example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [r['ref'] for r in made.values()])
        dead, quiet = made['b-2'], made['b-3']
        self.state['brokers']['b-2']['website'] = ''  # no form to fall back on, so the bounce closes the request

        bounce = EmailMessage()
        bounce['From'], bounce['Subject'], bounce['Message-ID'] = 'Mail Delivery Subsystem <mailer-daemon@mail.example.com>', 'Delivery Status Notification (Failure)', '<bounce@example.com>'
        bounce.set_content("Address not found. Your message wasn't delivered to privacy@broker2.example.com because the address couldn't be found.")
        bounce.add_attachment('From: x\nSubject: ' + dead['subject'] + '\n', subtype='rfc822-headers')
        reply = EmailMessage()
        reply['From'], reply['Subject'], reply['Message-ID'] = 'privacy@broker3.example.com', 'Identity Verification Required', '<reply@example.com>'
        reply.set_content("Please respond to this email with a copy of your driver's license or passport.\n\n> Subject: " + quiet['subject'])
        # Mail from the broker's domain that does not name the request may be about something else entirely.
        receipt = EmailMessage()
        receipt['From'], receipt['Subject'], receipt['Message-ID'] = 'orders@broker3.example.com', 'Your order', '<receipt@example.com>'
        receipt.set_content('Your payment has been processed. Thank you for shopping with us.')
        # A server still trying says so in its delivery report; it has not given up.
        delay = ('From: Mail Delivery Subsystem <mailer-daemon@mail.example.com>\nSubject: Delivery Status Notification (Delay)\nMessage-ID: <delay@example.com>\n'
                 'MIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
                 '--b\nContent-Type: text/plain\n\nDelivery incomplete. There was a temporary problem delivering your message to privacy@broker3.example.com. Gmail will retry for 46 more hours.\n'
                 '--b\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; mail.example.com\n\nFinal-Recipient: rfc822; privacy@broker3.example.com\nAction: delayed\nStatus: 4.4.1\n'
                 '--b\nContent-Type: text/rfc822-headers\n\nTo: privacy@broker3.example.com\nSubject: ' + quiet['subject'] + '\n--b--\n').encode()
        # Outlook's bounce carries the letter's subject, so the reference search finds it; it still must name the address in use now.
        outlook = EmailMessage()
        outlook['From'], outlook['Subject'], outlook['Message-ID'] = 'postmaster@outlook.example.com', 'Undeliverable: ' + made['b-4']['subject'], '<outlook@example.com>'
        outlook.set_content("Your message to privacy@broker4.example.com couldn't be delivered.")
        # A bounce from before the letter was sent again to a corrected address names the old address. It is not a bounce of this letter.
        old = EmailMessage()
        old['From'], old['Subject'], old['Message-ID'] = 'Mail Delivery Subsystem <mailer-daemon@mail.example.com>', 'Delivery Status Notification (Failure)', '<old-bounce@example.com>'
        old.set_content("Address not found. Your message wasn't delivered to privacy@broker4.example.com because the domain couldn't be found.")
        old.add_attachment('From: x\nTo: privacy@broker4.example.com\nSubject: ' + made['b-4']['subject'] + '\n', subtype='rfc822-headers')
        # Mail from a domain two open requests share, from a free mail domain, or from before the letter, names nobody.
        shared_domain, free, early = EmailMessage(), EmailMessage(), EmailMessage()
        for message, sender, ident in ((shared_domain, 'news@broker1.example.com', '<shared@example.com>'), (free, 'brokerfive@freemail.example.com', '<free@example.com>'),
                                       (early, 'privacy@broker3.example.com', '<early@example.com>')):
            message['From'], message['Subject'], message['Message-ID'] = sender, 'Your data has been deleted', ident
            message.set_content('Your data has been deleted.')
        box = {b'5': bytes(outlook), b'6': bytes(old), b'7': bytes(bounce), b'8': bytes(reply), b'9': bytes(receipt), b'10': delay,
               b'11': bytes(shared_domain), b'12': bytes(free), b'13': bytes(early)}
        arrived = {b'13': dead['sent_at'] - 3 * clock.DAY}  # a server's search by day can still return it
        searched, fetched = [], []

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                assert readonly
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                searched.append(criteria)
                return 'OK', [b' '.join(sorted(box, key=int)) if criteria == ('SINCE', inbound.imap_day(dead['sent_at'])) else b'']

            def fetch(self, number, what):
                fetched.append(number)
                return imap_heads(box, number, arrived) if what.startswith('(INTERNALDATE') else ('OK', [(b'x', box[number]), b')'])

        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        shared = mock.patch.object(inbound, 'SHARED_MAIL', inbound.SHARED_MAIL | {'freemail.example.com'})
        shared.start()
        self.addCleanup(shared.stop)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(dead['ref'], 'bounced'), (quiet['ref'], 'wants_id'), (quiet['ref'], 'unconfirmed'), (quiet['ref'], 'delayed')])
        self.assertEqual(dead['state'], 'bounced', 'the bounce is matched by the copy of the letter it carries')
        self.assertIn('I do not agree to send one', found[1]['answer']['body'], 'the reply that names the request only in its quote is answered like any other')
        self.assertEqual((found[2]['reads_as'], found[2]['answer']), ('done', None))
        self.assertNotIn(quiet['state'], ('done', 'bounced'), 'neither the delay nor the receipt closed the request')
        self.assertFalse({b'12', b'13'} & set(fetched[1:]), 'a free mail domain and mail from before the letter are not downloaded')
        self.assertEqual(len(searched), 2)
        before = len(fetched)
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'nothing is read twice')
        self.assertEqual(len(fetched) - before, 1, 'nor downloaded twice, not even a bounce of an old address: only the header list is asked for again')
        self.assertNotIn(made['b-4']['state'], ('bounced', 'form'), 'the old bounce left the corrected letter alone')
        self.assertEqual(inbound.imap_day(clock.DAY), '01-Jan-1970', 'a server dates mail in its own timezone, so the search starts a day early')

    def test_inbox_reads_multiple_headerless_messages_without_blocking_or_repeating(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        box = {
            b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', None, headers={'Date': 'Mon, 30 Nov 2026 10:00:00 +0000', 'X-Server-Tag': 'fetch-1'}),
            b'2': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'Your information has been deleted.', '   ', headers={'Date': 'Mon, 30 Nov 2026 10:05:00 +0000'}),
        }
        Mailbox, _ = self.imap_server({ref: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['received', 'done'])
        self.assertEqual(request['state'], 'done')
        self.assertNotIn('None', self.state['read'])
        self.assertEqual(len(self.state['read']), 2)
        self.assertTrue(all(ident.startswith('sha256:') for ident in self.state['read']))
        box[b'1'] = self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', None, headers={'Date': 'Mon, 30 Nov 2026 10:00:00 +0000', 'X-Server-Tag': 'fetch-2'})
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])

    def test_a_run_that_stops_partway_keeps_the_mail_it_already_read(self):
        """A mailbox that goes quiet after a refusal was read must not make the next run read that refusal again: the answer
        already sent would then count as ignored, and a second refusal and a final notice would follow."""
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        Mailbox, _ = self.imap_server({ref: {
            b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], "Please respond to this email with a copy of your driver's license or passport.", '<first@example.com>'),
            b'2': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', '<second@example.com>')}})
        quiet = [b'2']  # the messages whose body the server never delivers

        class Drops(Mailbox):
            def fetch(self, number, what):
                if what == '(BODY.PEEK[])' and number in quiet:
                    raise TimeoutError('timed out')
                return super().fetch(number, what)

        os.environ['FDB_IMAP_HOST'], os.environ['FDB_SMTP_HOST'] = 'imap.example.com', 'mail.example.com'
        with self.assertRaises(TimeoutError):
            inbound.inbox(self.state, 'app-password-for-test', Drops)
        self.assertEqual(request['answers'], ['wants_id'], 'the first message was read and answered')
        self.assertEqual(request['state'], 'answered')
        self.assertEqual(self.state.get('read'), ['<first@example.com>'], 'it is recorded as read although the run stopped')
        self.assertEqual([item['label'] for item in self.state['mail']], ['answer-wants_id'])

        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 10, 'app-password-for-test')
        self.assertEqual([str(message['To']) for message in seen['messages']], [broker['email']], 'the answer went out')
        self.assertEqual(self.state['mail'], [])

        quiet.clear()
        found = inbound.inbox(self.state, 'app-password-for-test', Drops)
        self.assertEqual([item['kind'] for item in found], ['received'], 'only the message the first run never got is read now')
        self.assertEqual(request['answers'], ['wants_id'], 'the refusal is not counted a second time')
        self.assertEqual(request['state'], 'answered')
        self.assertNotIn('notice_due', request)
        self.assertEqual(self.state['mail'], [], 'no final notice is queued')
        self.assertEqual(self.state['read'], ['<first@example.com>', '<second@example.com>'])

    def test_inbox_never_matches_empty_domains(self):
        self.person('california')
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker Inc', 'email': '', 'website': 'https://formonly-broker.example'}
        sheet = tracker.prepare_forms(self.state, 1)[0]
        tracker.mark_sent(self.state, [sheet['ref']])
        emailed = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [emailed['ref']])
        Mailbox, _ = self.imap_server({
            sheet['ref']: {
                b'1': self.raw_mail(None, 'Re: ' + sheet['subject'], 'Your information has been deleted.', '<no-from-form@example.com>'),
                b'2': self.raw_mail('someone@other.example.com', 'Re: ' + sheet['subject'], 'Your information has been deleted.', '<stranger-form@example.com>'),
            },
            emailed['ref']: {
                b'3': self.raw_mail(None, 'Re: ' + emailed['subject'], 'Your information has been deleted.', '<no-from-mail@example.com>'),
            },
        })
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['stranger', 'stranger', 'stranger'])
        self.assertEqual((sheet['state'], emailed['state']), ('sent', 'sent'))
        self.assertIn('an unknown address', found[0]['meaning'])

    def test_their_help_desk_and_their_name_under_another_ending_are_theirs(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        broker['email'] = 'privacy@' + 'databroker.tv'
        Mailbox, _ = self.imap_server({request['ref']: {
            b'1': self.raw_mail('Support <support@' + 'databroker.zendesk.com>', 'Ticket received', 'Re: ' + request['ref'] + chr(10) + 'We have received your request.', '<desk@x.example>'),
            b'2': self.raw_mail('privacy@' + 'databroker.com', 'RE: ' + request['subject'], 'We have deleted your personal information.', '<sister@x.example>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['received', 'done'])

    def test_another_ending_without_the_reference_in_the_subject_is_not_theirs(self):
        request = self.sent_request('california')
        self.state['brokers'][request['broker']]['email'] = 'privacy@' + 'databroker.tv'
        self.assertFalse(inbound.sister_domain('databroker.tv.collector.example', 'databroker.tv'))
        self.assertFalse(inbound.sister_domain('privacy.databroker.com', 'databroker.tv'), 'nothing in front of either')
        self.assertTrue(inbound.sister_domain('databroker.com', 'databroker.tv'))

    def two_requests(self):
        """Two sent letters to brokers of one group, sharing a mail domain, each with the ID it went out with."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.state['brokers']['g-1'] = {'name': 'Group Holdings', 'email': 'privacy@group.example.com', 'website': 'https://www.group-site.example'}
        self.state['brokers']['g-2'] = {'name': 'Group Leads', 'email': 'privacy@groupleads.example.com', 'website': 'https://www.groupleads-site.example'}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [r['ref'] for r in made.values()])
        made['g-1']['sent_ids'], made['g-2']['sent_ids'] = ['<letter-one@example.com>'], ['<letter-two@example.com>']
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        return made['g-1'], made['g-2']

    def test_a_reply_to_your_letter_counts_from_whoever_answers_for_the_broker(self):
        one, two = self.two_requests()
        Mailbox, _ = self.imap_server({'x': {
            # Their parent company answers, subject cut short, but it replies to the letter itself.
            b'1': self.raw_mail('privacy@parent-company.example.net', 'Your request', 'We have deleted your personal information.', '<parent@x.example>',
                                headers={'In-Reply-To': '<letter-two@example.com>'}),
            # From the group's shared domain, but quoting the other letter's ID: it answers that one.
            b'2': self.raw_mail('legal@group.example.com', 'Re: Privacy Request', 'We could not find any records matching your information.' + chr(10) + 'References: <letter-one@example.com>', '<group@x.example>')}})
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(sorted((i['ref'], i['kind']) for i in found), sorted([(two['ref'], 'done'), (one['ref'], 'no_record')]))

    def test_their_outside_help_desk_answering_your_letter_with_the_reference_counts(self):
        one, two = self.two_requests()
        Mailbox, _ = self.imap_server({'x': {
            b'1': self.raw_mail('ccpa@' + 'owner.zendesk.com', '[Request received] ' + one['subject'], 'We have received your request.', '<desk@x.example>',
                                headers={'In-Reply-To': '<letter-one@example.com>'}),
            b'2': self.raw_mail('privacy@groupleads.example.com', 'Thank you for your Privacy Request', 'We process personal information on behalf of our clients and cannot assist you directly; please use the web form of the company.', '<proc@x.example>')}})
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(i['ref'], i['kind'], i.get('reads_as')) for i in found], [(one['ref'], 'received', None), (two['ref'], 'unconfirmed', 'use_form')], 'a plain use-our-form without the reference is listed, not acted on')

    def test_a_reference_only_in_the_text_from_a_privacy_service_is_read(self):
        one, _ = self.two_requests()
        service = 'noreply@' + 'trustsuperset.com'
        Mailbox, calls = self.imap_server({'x': {
            b'1': self.raw_mail(service, 'Confirmation: Your Right to Erasure request has been completed', 'Request details: ' + one['ref'] + chr(10) + 'Your request has been completed.', '<svc@x.example>'),
            b'2': self.raw_mail('news@unrelated.example.org', 'Weekly news', 'Nothing about you.', '<news@x.example>')}})
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(i['ref'], i['kind']) for i in found], [(one['ref'], 'done')])
        self.assertEqual(sum(1 for call in calls if call == ('fetch', '(BODY.PEEK[])')), 1, 'the newsletter is not downloaded')

    def test_their_website_domain_with_the_reference_and_a_plain_privacy_answer_from_their_domain_count(self):
        one, two = self.two_requests()
        Mailbox, _ = self.imap_server({'x': {
            b'1': self.raw_mail('privacy@' + 'groupleads-site.example', 'Re: ' + two['subject'], 'We have received your request and are processing it.', '<site@x.example>'),
            b'2': self.raw_mail('privacy@group.example.com', 'Your Data Removal Request Has Been Completed', 'Your data removal request has been completed.', '<plain@x.example>')}})
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(sorted((i['ref'], i['kind']) for i in found), sorted([(two['ref'], 'received'), (one['ref'], 'done')]))

    def test_you_say_whether_a_stranger_is_theirs_and_the_tool_remembers(self):
        one, two = self.two_requests()
        Mailbox, _ = self.imap_server({'x': {
            b'1': self.raw_mail('privacy@parent-group.example.net', 'RE: ' + one['subject'], 'We have deleted your personal information.', '<parent-1@x.example>'),
            b'2': self.raw_mail('someone@other-firm.example.net', 'RE: ' + two['subject'], 'We have deleted your personal information.', '<other-1@x.example>')}})
        self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['stranger', 'stranger'])
        listed = {s['ref']: s for s in self.state['strangers']}
        storage.save(self.state)
        self.assertEqual(len(dashboard.snapshot()['strangers']), 2)
        for shown in dashboard.snapshot()['strangers']:  # each has a saved copy for its View Email button
            self.assertTrue((keep.folder() / shown['file']).is_file(), shown)
        self.assertEqual(listed[one['ref']]['sender'], 'privacy@parent-group.example.net')
        inbound.answer_stranger(self.state, listed[one['ref']]['key'], True)
        inbound.answer_stranger(self.state, listed[two['ref']]['key'], False)
        self.assertEqual(self.state['strangers'], [])
        self.assertEqual(one['state'], 'done', 'read at once from its saved copy')
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'and not a second time')
        self.assertEqual(self.state['also_from'], {one['broker']: ['parent-group.example.net']})
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'the one set aside is never looked at again')
        with self.assertRaises(errors.Oops):
            inbound.answer_stranger(self.state, listed[one['ref']]['key'], True)

    def test_an_address_you_link_to_a_broker_has_its_missed_reply_found_and_read(self):
        one, two = self.two_requests()
        desk, customer = 'privacydesk' + '@gmail.com', 'someoneelse' + '@gmail.com'
        Mailbox, _ = self.imap_server({'x': {
            b'1': self.raw_mail(desk, 'Your privacy request', 'We have deleted your personal information as requested.', '<desk-1@x.example>'),
            b'2': self.raw_mail(customer, 'Your privacy request', 'We have deleted your personal information as requested.', '<else-1@x.example>')}})
        read = lambda: [(i['ref'], i['kind']) for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)]
        self.assertEqual(read(), [], 'nothing ties it to a broker')
        inbound.link_sender(self.state, one['ref'], desk.upper())
        self.assertEqual(self.state['also_from'], {one['broker']: [desk]}, 'that address alone, not all of the mail service')
        self.assertEqual(read(), [(one['ref'], 'done')])
        self.assertEqual((one['state'], two['state']), ('done', 'sent'))
        inbound.link_sender(self.state, one['ref'], desk, undo=True)
        self.assertEqual((self.state['also_from'], one['state']), ({}, 'done'))
        with self.assertRaises(errors.Oops):
            inbound.link_sender(self.state, one['ref'], desk, undo=True)

    def test_a_reply_under_your_subject_cut_off_before_the_reference_is_an_answer(self):
        body = 'We need more information. Please send a copy of your driver\'s license.'
        for cut, forged, kind in (('RE: {}', False, 'wants_id'), ('Re: RE: {}...', False, 'wants_id'), ('{}', False, 'unconfirmed'), ('RE: {}', True, 'unconfirmed'),
                                  ('RE: State privacy', False, 'unconfirmed'), ('RE: Another subject that is long enough to count', False, 'unconfirmed')):
            with self.subTest(cut=cut, forged=forged):
                self.tearDown()
                self.setUp()
                one, _ = self.two_requests()
                start = one['subject'].split(' [')[0]
                self.assertGreater(len(start), inbound.SUBJECT_START)
                Mailbox, _ = self.imap_server({'x': {b'1': self.raw_mail('privacy@' + 'group.example.com', cut.format(start), body, '<cut@x.example>',
                                                                       headers={'Authentication-Results': 'mx.example.com; spf=fail; dkim=none; dmarc=fail'} if forged else {})}})
                self.assertEqual([(i['ref'], i['kind']) for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], [(one['ref'], kind)])

    def test_a_form_sent_by_their_own_mailing_list_counts_and_a_deletion_does_not(self):
        for body, kind, state in (('Please submit your request through our privacy portal: https://www.group-site.example/my-choices/', 'use_form', 'form'),
                                  ('We have deleted your personal information.', 'unconfirmed', 'sent')):
            with self.subTest(kind=kind):
                self.tearDown()
                self.setUp()
                one, _ = self.two_requests()
                Mailbox, _ = self.imap_server({one['ref']: {b'1': self.raw_mail('privacy@' + 'group.example.com', 'Re: ' + one['subject'], body, '<list@x.example>', headers={
                    'Authentication-Results': 'mx.example.com; dkim=pass; spf=pass; dmarc=fail', 'In-Reply-To': '<letter-one@example.com>'})}})
                self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], [kind])
                self.assertEqual(one['state'], state)

    def test_another_company_on_the_same_help_desk_is_not_this_broker(self):
        one, _ = self.two_requests()
        self.state['brokers']['g-1']['email'] = 'privacy@' + 'group-desk.zendesk.com'
        Mailbox, _ = self.imap_server({'x': {b'1': self.raw_mail('support@' + 'other-company.zendesk.com', 'Your deletion request', 'We have received your privacy request.', '<other@x.example>')}})
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertEqual((one['state'], one.get('replies') or []), ('sent', []))

    def test_linked_mail_about_something_else_or_not_really_theirs_changes_nothing(self):
        one, two = self.two_requests()
        desk = 'help@' + 'parent-group.example.net'
        Mailbox, _ = self.imap_server({'x': {
            b'1': self.raw_mail(desk, 'Your invoice', 'Your payment has been processed.', '<invoice@x.example>'),
            b'2': self.raw_mail(desk, 'Your privacy request', 'We have deleted your personal information as requested.', '<forged@x.example>',
                                headers={'Authentication-Results': 'mx.example.com; spf=fail; dkim=none; dmarc=fail'})}})
        inbound.link_sender(self.state, one['ref'], desk)
        self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['unconfirmed', 'unconfirmed'])
        self.assertEqual((one['state'], two['state']), ('sent', 'sent'))

    def test_linked_mail_that_quotes_another_request_is_not_given_to_this_one(self):
        one, two = self.two_requests()
        desk = 'help@' + 'parent-group.example.net'
        Mailbox, _ = self.imap_server({'x': {b'1': self.raw_mail(desk, 'Done', 'About ' + two['ref'] + ': we have deleted your personal information.', '<quotes@x.example>')}})
        inbound.link_sender(self.state, one['ref'], desk)
        self.assertEqual([(i['ref'], i['kind']) for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], [(two['ref'], 'stranger')])
        self.assertEqual((one['state'], two['state']), ('sent', 'sent'))

    def test_mail_listed_but_not_acted_on_is_read_again_once_you_link_its_sender(self):
        one, _ = self.two_requests()
        sender = 'privacy@' + 'group.example.com'
        Mailbox, _ = self.imap_server({'x': {b'1': self.raw_mail(sender, 'Privacy request', 'We are unable to verify your identity. Please send a copy of your ID for this privacy request.', '<again@x.example>')}})
        self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['unconfirmed'])
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'read once')
        inbound.link_sender(self.state, one['ref'], sender)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(len(found), 1)
        self.assertNotIn(found[0]['kind'], ('unconfirmed', 'stranger'))
        self.assertEqual([r['kind'] for r in one['replies']], [found[0]['kind']], 'kept once, under what it turned out to say')

    def form_listed_days_ago(self, days):
        """A form put on the list some days ago and never marked submitted, and the address its broker answers from."""
        self.two_requests()
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker', 'email': '', 'website': 'https://formonly.example', 'rights_url': 'https://formonly.example/privacy'}
        form = next(r for r in tracker.prepare(self.state, 10, forms=True) if r['broker'] == 'form-only')
        form['log'] = [clock.day(clock.now() - days * clock.DAY) + '  Form sheet written.']
        return form, 'desk' + '@gmail.com'

    def test_a_form_reply_from_a_linked_address_counts_from_the_day_the_form_was_listed(self):
        from email.utils import formatdate
        form, desk = self.form_listed_days_ago(10)
        at = lambda days: {'Date': formatdate(clock.now() - days * clock.DAY)}
        early = self.raw_mail(desk, 'Privacy request', 'We have deleted your personal information.', '<early@x.example>', headers=at(20))
        reply = self.raw_mail(desk, 'Privacy request', 'We have received your privacy request and are processing it.', '<reply@x.example>', headers=at(8))
        self.assertIsNone(inbound.place_message(self.state, reply), 'not linked yet')
        inbound.link_sender(self.state, form['ref'], desk)
        self.assertIsNone(inbound.place_message(self.state, early), 'older than the form')
        self.assertEqual(inbound.place_message(self.state, reply)['kind'], 'received')
        self.assertTrue(form['sent_at'], 'their reply says they have it')
        # Marked submitted late: the same reply, for a form said to be submitted only now.
        form.update(state='sent', sent_at=clock.now())
        again = self.raw_mail(desk, 'Privacy request', 'We have deleted your personal information as requested.', '<done@x.example>', headers=at(7))
        self.assertEqual(inbound.place_message(self.state, again)['kind'], 'done')
        self.assertEqual(form['state'], 'done')

    def test_replies_from_an_ignored_broker_change_nothing_until_it_is_unignored(self):
        self.two_requests()
        request = next(r for r in self.state['requests'].values() if r['sent_at'])
        key, ref = request['broker'], request['ref']
        roster.ignore_broker(self.state, ref)
        before = json.dumps(request)
        reply = self.raw_mail(self.state['brokers'][key]['email'], 'Re: ' + ref, 'We have deleted your personal information as requested.', '<late@x.example>')
        self.assertIsNone(inbound.place_message(self.state, reply))
        self.assertIsNone(inbound.place_message(self.state, reply))
        self.assertEqual(json.dumps(request), before, 'no status, no log, no copy kept')
        self.assertEqual(self.state['ignored_mail'][key], ['<late@x.example>'])
        roster.ignore_broker(self.state, ref, undo=True)
        self.assertEqual(inbound.place_message(self.state, reply)['kind'], 'done')
        self.assertEqual(request['state'], 'done')

    def test_the_mailbox_search_goes_back_to_the_day_a_linked_form_was_listed(self):
        form, desk = self.form_listed_days_ago(10)
        Mailbox, calls = self.imap_server({'x': {b'1': self.raw_mail(desk, 'Please confirm', 'Please click the link to confirm your email address.', '<confirm@x.example>')}})
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertNotIn(inbound.imap_day(clock.now() - 10 * clock.DAY), str(calls))
        inbound.link_sender(self.state, form['ref'], desk)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertIn(inbound.imap_day(inbound.answers_from(form)), str(calls))
        self.assertEqual([(i['ref'], i['kind']) for i in found], [(form['ref'], 'click_link')])

    def test_other_mail_from_an_address_linked_to_a_form_broker_changes_nothing(self):
        form, desk = self.form_listed_days_ago(10)
        inbound.link_sender(self.state, form['ref'], desk)
        found = inbound.place_message(self.state, self.raw_mail(desk, 'Your order', 'We have received your payment and are processing it.', '<order@x.example>'))
        self.assertEqual((found['kind'], form['state'], form['sent_at']), ('unconfirmed', 'draft', 0))

    def test_addresses_that_cannot_stand_for_a_broker_are_refused(self):
        one, two = self.two_requests()
        for bad in ('', 'not an address', 'avery@example.com', 'mailer-daemon@' + 'mail.example.net', 'noreply@' + 'onetrust.com', 'x@' + 'groupleads-site.example'):
            with self.assertRaises(errors.Oops, msg=bad):
                inbound.link_sender(self.state, one['ref'], bad)
        with self.assertRaises(errors.Oops):
            inbound.link_sender(self.state, 'req-00000000', 'help@' + 'parent-group.example.net')
        two.update(sent_at=0, state='draft')
        with self.assertRaises(errors.Oops):
            inbound.link_sender(self.state, two['ref'], 'help@' + 'parent-group.example.net')
        self.assertFalse(self.state.get('also_from'))

    def test_emails_saved_as_files_are_read_for_the_request_they_answer(self):
        import html as markup
        one, two = self.two_requests()
        two['via'] = 'form'
        folder = os.path.join(os.environ['FDB_HOME'], 'Saved emails')
        os.makedirs(folder)
        files = {
            # The raw source, from the broker's website domain, no reference: the form request it answers.
            'a.txt': self.raw_mail('privacy@' + 'groupleads-site.example', 'Your request is complete', 'We have deleted your personal information.', '<saved-a@x.example>'),
            # The raw-source page saved as a web page, with the reference in it.
            'b.html': ('<html><body><pre>' + markup.escape(self.raw_mail('help@unknown-desk.example.org', 'Re: ' + one['subject'], 'We received your request.', '<saved-b@x.example>').decode()) + '</pre></body></html>').encode(),
            # Only the text, copied by hand: nothing says which request, so it stays until its name does.
            'c.txt': 'Hello, we could not find any records about you.'.encode(),
        }
        for name, data in files.items():
            with open(os.path.join(folder, name), 'wb') as out:
                out.write(data)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            commands.do_saved(self.state)
        self.assertEqual((two['state'], one['state']), ('done', 'acknowledged'), printed.getvalue())
        self.assertEqual(sorted(os.listdir(folder)), ['c.txt', 'read'])
        self.assertIn('reference at the start of the file', printed.getvalue())
        os.rename(os.path.join(folder, 'c.txt'), os.path.join(folder, one['ref'] + ' c.txt'))
        with contextlib.redirect_stdout(io.StringIO()):
            commands.do_saved(self.state)
        self.assertEqual(one['state'], 'no_record')
        self.assertEqual(sorted(os.listdir(os.path.join(folder, 'read'))), sorted(['a.txt', 'b.html', one['ref'] + ' c.txt']))
        # The same email saved again is not read twice.
        with open(os.path.join(folder, 'again.txt'), 'wb') as out:
            out.write(files['a.txt'])
        self.assertEqual(inbound.read_saved_mail(self.state, files['a.txt'])['kind'], 'already')

    def test_a_saved_privacy_service_email_is_placed_by_its_links_and_its_style_sheet_is_not_read(self):
        one, two = self.two_requests()
        page = ('<html><head><style>body { width: 100% !important; } .x { color: red; }</style></head><body>'
                '<p>Dear Avery,</p><p>One more step is required. Please confirm your email by clicking on the button below.</p>'
                '<a href="https://groupleads-privacy.my.onetrust.com/confirm?t=1">Confirm email</a>'
                '<p><a href="https://www.groupleads-site.example/privacy">Privacy</a></p>'
                '<p>This email was sent from Group Leads Powered by OneTrust</p></body></html>')
        # The service sends web-page markup in a part that says it is plain text.
        data = self.raw_mail('no-reply@m.' + 'onetrust.com', '(Request ID: ABC123) Your Privacy Request', page, '<svc-1@x.example>')
        sender, subject, text, ident, links = inbound.saved_text(data)
        self.assertNotIn('important', text)
        self.assertIn('One more step', text)
        found = inbound.read_saved_mail(self.state, data)
        self.assertEqual((found['ref'], two['state'], one['state']), (two['ref'], 'verify_email', 'sent'))
        # One naming no broker you wrote to stays unplaced.
        other = self.raw_mail('no-reply@m.' + 'onetrust.com', 'Request logged', page.replace('groupleads-site', 'someone-else').replace('Group Leads', 'Someone Else'), '<svc-2@x.example>')
        self.assertEqual(inbound.read_saved_mail(self.state, other)['kind'], 'unmatched')

    def test_a_privacy_service_answering_a_letter_in_the_brokers_name_counts(self):
        # The letter went by email, and the broker answered through OneTrust, signing with its name and no reference.
        one, two = self.two_requests()
        page = ('<html><body><p>Group Leads</p><p>Dear Avery,</p><p>Your privacy request has been received. Your Request ID is '
                'ZZ12345, please keep this for your records. Select request type: Please delete my personal information</p>'
                '<p>This email was sent from Group Leads Powered by OneTrust</p></body></html>')
        sender = 'Group Leads Privacy <no-reply@m.' + 'onetrust.com>'
        receipt = self.raw_mail(sender, 'Thanks', page.replace('privacy request', 'order').replace('Please delete my personal information', 'Shoes'), '<svc-4@x.example>')
        # Not about a privacy request: listed for you, nothing changed.
        self.assertEqual(inbound.place_message(self.state, receipt)['kind'], 'unconfirmed')
        self.assertEqual(two['state'], 'sent')
        data = self.raw_mail(sender, '(Request ID: ZZ12345) Request logged successfully', page, '<svc-3@x.example>')
        found = inbound.place_message(self.state, data)
        self.assertEqual((found['ref'], two['state'], one['state']), (two['ref'], 'acknowledged', 'sent'))

    def test_a_form_confirmation_goes_to_the_request_whose_form_you_opened(self):
        # One company listed twice under two names, both sent to the same OneTrust form. The mail names only one of
        # them ("Group Leads"); you opened the form for the other ("Group Holdings") and filled it in.
        one, two = self.two_requests()
        form = 'https://privacyportal.' + 'onetrust.com/webform/abc/def'
        for request in (one, two):
            request.update(state='form', via='form', form_url=form)
        two['state'] = 'sent'  # its form went in days ago
        page = ('<p>Group Leads</p><p>Please confirm your email address to submit your privacy request: '
                '<a href="https://privacyportal.' + 'onetrust.com/confirm?t=1">Confirm</a></p>')
        sender = 'Group Leads Privacy <no-reply@m.' + 'onetrust.com>'
        formfill.form_opened(self.state, one['ref'])
        found = inbound.place_message(self.state, self.raw_mail(sender, 'Verify your email', page, '<svc-5@x.example>', markup=True))
        self.assertEqual((found['ref'], one['state'], two['state']), (one['ref'], 'verify_email', 'sent'))
        # You confirm it: the form went in, so it waits on them, and it says so.
        tracker.email_confirmed(self.state, one['ref'])
        self.assertEqual((one['state'], one['via'], 'before_verify' in one), ('sent', 'form', False))
        self.assertIn('Form submitted', ' '.join(one['log']))
        # Opened long ago, and the other one waits on nothing: the mail goes to the one it names, as before.
        self.state['form_opened']['at'] -= 10 * clock.DAY
        found = inbound.place_message(self.state, self.raw_mail(sender, 'Verify your email', page, '<svc-6@x.example>', markup=True))
        self.assertEqual(found['ref'], two['ref'])

    def form_mail(self, company='groupleads-site.example', signed='Group-Privacy', ident='<any-1@x.example>', link='https://groupleads-site.example/confirm?t=1',
                  subject='Verify your email for a new privacy request', says='Before we proceed, please confirm that you submitted this request.'):
        page = ('<p>Email Verification</p><p>We have received a privacy request. ' + says + ' <a href="' + link + '">Confirm</a></p>'
                '<p>Questions? Write to privacy_office@' + company + '.</p>')
        return self.raw_mail(signed + ' <no-reply@' + 'unknown-vendor.example.net>', subject, page, ident, markup=True)

    def test_a_confirm_email_from_any_company_that_runs_their_form(self):
        one, two = self.two_requests()
        two['via'] = 'form'
        site = self.state['brokers'][two['broker']]
        site['website'] = 'groupleads-site.example'
        self.assertIsNone(inbound.place_message(self.state, self.form_mail()), 'no form went in lately')
        two['log'].append(clock.day(clock.now()) + '  Form submitted. They have until later.')
        ctx = inbound.reading_context(self.state)
        head = lambda subject: {'From': 'X <no-reply@' + 'unknown-vendor.example.net>', 'Subject': subject, 'Message-ID': '<n@x>', 'In-Reply-To': '', 'References': ''}
        self.assertEqual(inbound.choose(ctx, head('Verify your email'), None, False, True), (None, 'form', None))
        self.assertIsNone(inbound.choose(ctx, head('Our winter sale'), None, False, True))
        # Someone else's: names no broker of yours. Nothing changes.
        self.assertIsNone(inbound.place_message(self.state, self.form_mail('someone-else.example', 'Someone Else', '<any-2@x.example>', 'https://someone-else.example/confirm')))
        # Not a request to confirm: shown to you, never acted on.
        done = self.form_mail(ident='<any-3@x.example>', subject='Your privacy request', says='We have deleted your personal information.')
        self.assertNotEqual((inbound.place_message(self.state, done) or {}).get('kind'), 'done')
        self.assertEqual(two['state'], 'sent')
        # Its link to an unknown site is not offered; one to theirs is.
        found = inbound.place_message(self.state, self.form_mail(ident='<any-4@x.example>', link='https://track.unknown-vendor.example.net/confirm'))
        self.assertEqual((found['ref'], two['state'], two['verify_link'], one['state']), (two['ref'], 'verify_email', '', 'sent'))
        self.assertIn('which I do not know', found['meaning'])
        inbound.place_message(self.state, self.form_mail(ident='<any-5@x.example>'))
        self.assertEqual(two['verify_link'], 'https://groupleads-site.example/confirm?t=1')

    def test_a_forged_one_changes_nothing(self):
        one, two = self.two_requests()
        two['via'] = 'form'
        self.state['brokers'][two['broker']]['website'] = 'groupleads-site.example'
        two['log'].append(clock.day(clock.now()) + '  Form submitted.')
        failed = b'Authentication-Results: mx.example.com; dkim=fail; spf=fail; dmarc=fail header.from=unknown-vendor.example.net\n' + self.form_mail()
        self.assertEqual(inbound.place_message(self.state, failed)['kind'], 'unconfirmed')
        self.assertEqual(two['state'], 'sent')

    def test_a_form_opened_but_not_marked_submitted_counts_too(self):
        one, two = self.two_requests()
        two.update(state='form', via='form', sent_at=None)
        self.state['brokers'][two['broker']]['website'] = 'groupleads-site.example'
        formfill.form_opened(self.state, two['ref'])
        self.assertEqual(inbound.place_message(self.state, self.form_mail())['kind'], 'click_link')
        self.assertEqual(two['state'], 'verify_email')

    def test_a_form_services_mail_that_gives_only_their_web_address_or_short_name(self):
        one, two = self.two_requests()
        two['via'] = 'form'
        self.state['brokers'][two['broker']].update(name='Zephyrine Brand Solutions, Inc.', website='groupleads-site.example')
        mail = lambda ident, **more: self.form_mail(ident=ident, **more).replace(b'unknown-vendor.example.net', b'bigid.cloud')
        self.assertEqual(inbound.place_message(self.state, mail('<b-1@x>'))['ref'], two['ref'])
        two['state'] = 'sent'
        self.assertIsNone(inbound.place_message(self.state, mail('<b-2@x>', company='x.example', signed='Zephyrine-Privacy', link='https://a.bigidprivacy.cloud/confirm')))
        two['log'].append(clock.day(clock.now()) + '  Form submitted.')
        self.assertEqual(inbound.place_message(self.state, mail('<b-3@x>', company='x.example', signed='Zephyrine-Privacy', link='https://a.bigidprivacy.cloud/confirm'))['ref'], two['ref'])

    def test_a_broker_listed_under_its_web_address_is_known_by_its_name(self):
        named = lambda name, text, writer='': inbound.names_it(inbound.core_name(name), text.lower(), writer)
        self.assertTrue(named('Blue Barn.com, LLC', 'Dear Avery, the Blue Barn team'))
        self.assertFalse(named('Blue Barn.com, LLC', 'Dear Avery, the Blue Barrel team'))
        self.assertTrue(named('Barnlist.com, Inc.', 'Dear Avery', 'The Barnlist Privacy Team'))
        self.assertTrue(named('Barnlist.com, Inc.', 'write to help@' + 'barnlist.com'))
        # One ordinary word is in any such mail: it counts only as the whole name it is signed with.
        self.assertFalse(named('INFORMATION.COM, LLC', 'your personal information', 'Acme Information Team'))
        self.assertFalse(named('Lob.com, Inc.', 'a lob of data', 'Acme'))
        self.assertFalse(named('Acme Data, Inc.', 'acme'))

    def test_a_privacy_service_mail_that_matches_nothing_yet_is_read_again(self):
        # The form went in, but its request is not marked submitted and never had a letter: the mail must not be lost.
        one, two = self.two_requests()
        two.update(state='draft', via='form', sent_at=0)
        page = '<p>Group Leads</p><p>Please confirm your email address to submit your privacy request: <a href="https://privacyportal.' + 'onetrust.com/confirm?t=1">Confirm</a></p>'
        now = email.utils.formatdate(clock.now())
        dated = lambda when, ident: b'Date: ' + when.encode() + b'\n' + self.raw_mail('Group Leads Privacy <no-reply@m.' + 'onetrust.com>', 'Verify your email', page, ident, markup=True)
        self.assertIsNone(inbound.place_message(self.state, dated(now, '<svc-7@x.example>')))
        self.assertNotIn('<svc-7@x.example>', self.state['read'])
        tracker.mark_sent(self.state, [two['ref']])
        self.assertEqual(inbound.place_message(self.state, dated(now, '<svc-7@x.example>'))['ref'], two['ref'])
        self.assertEqual(two['state'], 'verify_email')
        # One from long ago is let go.
        self.state['requests'].pop(two['ref'])
        self.assertIsNone(inbound.place_message(self.state, dated(email.utils.formatdate(clock.now() - 60 * clock.DAY), '<svc-8@x.example>')))
        self.assertIn('<svc-8@x.example>', self.state['read'])

    def test_mail_from_a_domain_you_said_is_theirs_goes_to_their_request(self):
        request = self.sent_request('california')
        request.update(state='form', via='form')
        page = '<p>Please confirm your email address to submit your privacy request: <a href="https://privacy.other-site.example/c?t=1">Confirm</a></p>'
        mail = lambda n: self.raw_mail('Support <support@other-site.' + 'example>', 'Verify your email', page, '<also-%d@x.example>' % n, markup=True)
        self.assertIsNone(inbound.place_message(self.state, mail(1)))  # a domain nobody named is not theirs
        self.state.setdefault('also_from', {})[request['broker']] = ['other-site.example']
        self.assertEqual(inbound.place_message(self.state, mail(2))['ref'], request['ref'])

    def test_each_check_logs_how_long_its_steps_took_and_nothing_from_the_mail(self):
        request = self.sent_request('california')
        Mailbox, _ = self.imap_server({request['ref']: {
            b'1': self.raw_mail('privacy@newname.example.org', 'RE: ' + request['subject'], 'We have deleted your personal information.', '<t@x.example>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        log = (storage.home() / 'logs' / timings.LOG).read_text(encoding='utf-8')
        self.assertEqual(log.count('inbox check: '), 2, 'one entry for each check')
        for step in ('connect', 'login', 'select INBOX', 'search', 'fetch', 'everything else'):
            self.assertIn(step, log)
        for private in ('example.org', 'newname', 'deleted', request['ref'], self.state['profile']['email'], 'app-password'):
            self.assertNotIn(private, log)

    def test_confirming_your_email_puts_the_request_back_where_it_was(self):
        request = self.sent_request('california')
        replies.read_reply(self.state, request['ref'], 'We have received your request.')
        self.assertEqual(request['state'], 'acknowledged')
        replies.read_reply(self.state, request['ref'], 'Please confirm your email address by clicking the link below. https://example.com/confirm')
        self.assertEqual((request['state'], request['before_verify']), ('verify_email', 'acknowledged'))
        tracker.email_confirmed(self.state, request['ref'])
        self.assertEqual((request['state'], 'before_verify' in request), ('acknowledged', False))

    def test_mail_from_a_sender_it_did_not_know_is_looked_at_again_and_listed_once(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        Mailbox, _ = self.imap_server({request['ref']: {
            b'1': self.raw_mail('privacy@newname.example.org', 'RE: ' + request['subject'], 'We have deleted your personal information.', '<later@x.example>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['stranger'])
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'listed only the first time')
        broker['email'] = 'privacy@newname.example.org'  # the broker's new address, learned later
        self.assertEqual([i['kind'] for i in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['done'])
        self.assertEqual(request['state'], 'done')
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'and read once')

    def test_a_sender_that_only_looks_like_the_broker_changes_nothing(self):
        """The broker's address written into the name in front of <...>, or a domain that only starts like theirs, is
        someone else: such mail once closed a request as done."""
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        Mailbox, _ = self.imap_server({request['ref']: {
            b'1': self.raw_mail('"' + broker['email'] + '" <thief@collector.example.net>', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<name@x.example>'),
            b'2': self.raw_mail('privacy@' + domain + '_x.collector.example.net', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<alike@x.example>'),
            b'3': self.raw_mail('Their Privacy Team <PRIVACY@' + domain.upper() + '>', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<real@x.example>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['stranger', 'stranger', 'done'], 'only the broker\'s own address, inside <...>, is the broker')
        self.assertIn('thief@collector.example.net', found[0]['meaning'], 'the person is told who really wrote')
        self.assertEqual(request['state'], 'done')

    def test_a_bounce_is_believed_only_from_your_provider_the_broker_or_with_the_letters_id(self):
        """Anyone can write "mailer-daemon" in front of their own domain, and a bounce closes a request. So a bounce is
        believed only when it carries the ID the letter went out with, or comes from your own provider's mail server or
        from the broker's own domain. Any other is listed for you and changes nothing. Mail that cannot be read is
        listed too, and the rest is still read."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', 'Sampleville', 'CA', 'USA', 'california')
        for n in range(1, 6):  # no website, so no form: a believed bounce closes the request
            self.state['brokers']['b-' + str(n)] = {'name': 'Broker ' + str(n), 'email': 'privacy@broker' + str(n) + '.example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        os.environ['FDB_SMTP_HOST'] = 'mail.example.org'
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 10, 'app-password-for-test')
        went = {message['To']: message['Message-ID'] for message in seen['messages']}
        self.assertEqual(made['b-2']['sent_ids'], [went['privacy@broker2.example.com']], 'the ID each letter went out with is kept')

        def bounce(sender, key, carries_id=False):
            to, request = self.state['brokers'][key]['email'], made[key]
            copy = 'To: ' + to + '\nSubject: ' + request['subject'] + '\n' + ('Message-ID: ' + request['sent_ids'][0] + '\n' if carries_id else '')
            return ('From: ' + sender + '\nSubject: Undelivered Mail Returned to Sender\nMessage-ID: <' + key + '@bounce.example>\nMIME-Version: 1.0\n'
                    'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
                    '--b\nContent-Type: text/plain\n\nYour message to ' + to + ' could not be delivered: the address does not exist.\n'
                    '--b\nContent-Type: message/delivery-status\n\nFinal-Recipient: rfc822; ' + to + '\nAction: failed\nStatus: 5.1.1\n'
                    '--b\nContent-Type: text/rfc822-headers\n\n' + copy + '--b--\n').encode()
        odd = ('From: privacy@broker5.example.com\nSubject: Re: ' + made['b-5']['subject'] + '\nMessage-ID: <odd@broker5.example>\n'
               'Content-Type: text/plain; charset=x-no-such-charset\n\nWe have deleted your data.\n').encode()
        Mailbox, _ = self.imap_server({'all': {
            b'1': bounce('Mail Delivery System <MAILER-DAEMON@collector.example.net>', 'b-1'),  # a stranger's, with no ID
            b'2': odd,  # a charset nobody knows: reading it raises
            b'3': bounce('Mail Delivery System <mailer-daemon@relay.elsewhere.example>', 'b-2', carries_id=True),  # someone else's server, with the ID
            b'4': bounce('Mail Delivery Subsystem <mailer-daemon@mx.example.org>', 'b-3'),  # your own provider's server
            b'5': bounce('postmaster@mx.broker4.example.com', 'b-4')}})  # the broker's own mail server
        os.environ['FDB_IMAP_HOST'] = 'imap.example.org'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(made['b-1']['ref'], 'unconfirmed'), (made['b-5']['ref'], 'unreadable'), (made['b-2']['ref'], 'bounced'),
                                                                          (made['b-3']['ref'], 'bounced'), (made['b-4']['ref'], 'bounced')])
        self.assertEqual((made['b-1']['state'], made['b-5']['state']), ('sent', 'sent'), 'the stranger\'s bounce and the mail that could not be read changed nothing')
        self.assertEqual(found[0]['reads_as'], 'bounced')
        self.assertIn('collector.example.net', found[0]['meaning'], 'the person is told who really wrote')
        self.assertIn('reply', found[1]['meaning'], 'and how to hand over what could not be read')
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'none of it is read twice')

    def test_a_mailbox_that_cannot_be_read_never_stops_the_scheduled_run(self):
        self.sent_request('california')
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=LookupError('unknown encoding: x-no-such-charset'))):
            done = tracker.routine(self.state, 1, read=True)
        self.assertTrue(any(note.startswith('Your mailbox was not read') for note in done['notes']), done['notes'])
        self.assertIn('send_page', done, 'the rest of the run still happened')

    def test_the_reading_server_stays_with_the_sending_servers_company(self):
        """The app password goes to the reading server, so a name that only contains "smtp" is never rewritten into
        another company's domain: mail.smtp2go.com is not mail.imap2go.com."""
        self.assertEqual(inbound.imap_host({'email': 'avery@gmail.com'}), 'imap.gmail.com')
        self.assertEqual(inbound.imap_host({'email': 'avery@' + 'gmx.com'}), 'imap.gmx.com', 'its sending server is mail.gmx.com')
        for sending, reading in (('smtp.gmail.com', 'imap.gmail.com'), ('smtp.mail.yahoo.com', 'imap.mail.yahoo.com'), ('smtp.mail.me.com', 'imap.mail.me.com'),
                                 ('mail.example.org', 'mail.example.org'), ('mail.smtp2go.com', 'mail.smtp2go.com'), ('smtp.smtpmail.example', 'imap.smtpmail.example')):
            os.environ['FDB_SMTP_HOST'] = sending
            self.assertEqual(inbound.imap_host({'email': 'avery@example.org'}), reading, sending)

    def test_bounce_matches_the_named_request_even_when_broker_domain_has_an_open_request_and_mixed_case(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.state['brokers']['b-1'] = {'name': 'First Broker', 'email': 'Privacy@Shared.Example.com', 'website': ''}
        self.state['brokers']['b-2'] = {'name': 'Second Broker', 'email': 'Other@Shared.Example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [r['ref'] for r in made.values()])
        # Bounce comes from mailer-daemon@shared.example.com and names b-2 even though b-1 shares that domain.
        bounce = EmailMessage()
        bounce['From'] = 'mailer-daemon@shared.example.com'
        bounce['Subject'] = 'Undelivered Mail Returned to Sender'
        bounce['Message-ID'] = '<shared-bounce@example.com>'
        bounce.set_content('Could not deliver to Other@Shared.Example.com.\n\nSubject: ' + made['b-2']['subject'])
        # Domain-matched reply with mixed-case broker email.
        reply = EmailMessage()
        reply['From'] = 'privacy@shared.example.com'
        reply['Subject'] = 'Your deletion request'
        reply['Message-ID'] = '<upper-domain@example.com>'
        reply.set_content('Your information has been deleted.\n\n> Subject: ' + made['b-1']['subject'])
        Mailbox, _ = self.imap_server({made['b-2']['ref']: {b'1': bytes(bounce)}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(made['b-2']['ref'], 'bounced')])
        self.assertEqual(made['b-2']['state'], 'bounced')
        self.assertEqual(made['b-1']['state'], 'sent', 'only b-2 bounced; with 1 open request left, domain match now works')
        Mailbox2, _ = self.imap_server({made['b-1']['ref']: {b'2': bytes(reply)}})
        found2 = inbound.inbox(self.state, 'app-password-for-test', Mailbox2)
        self.assertEqual([(item['ref'], item['kind']) for item in found2], [(made['b-1']['ref'], 'done')])
        self.assertEqual(made['b-1']['state'], 'done')

    def test_unreferenced_bounce_from_broker_domain_with_single_open_request_is_unconfirmed(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.state['brokers']['b-1'] = {'name': 'Single Broker', 'email': 'privacy@single.example.com', 'website': ''}
        req = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [req['ref']])
        bounce = EmailMessage()
        bounce['From'] = 'mailer-daemon@single.example.com'
        bounce['Subject'] = 'Undelivered Mail Returned to Sender'
        bounce['Message-ID'] = '<unreferenced-bounce@example.com>'
        bounce.set_content('Your message to privacy@single.example.com could not be delivered.')
        Mailbox, _ = self.imap_server({req['ref']: {b'1': bytes(bounce)}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(req['ref'], 'unconfirmed')])
        self.assertEqual(req['state'], 'sent')
