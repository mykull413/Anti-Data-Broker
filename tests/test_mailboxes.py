"""Reading your other addresses, read only: finding the server, the matching of form replies there, and the
"confirm your email" status."""

import copy
import imaplib
import os
import subprocess
from email.message import EmailMessage
from unittest import mock

from anti_data_broker import dashboard, errors, inbound, keep, mailboxes, replies, storage, tracker

from .support import FdbCase
from .test_inbox import imap_heads

PASS = 'app-password-for-test'
OTHER = 'avery.other@lookup-mail.example'
OTHER_HOST = 'imap.lookup-mail.example'


def mail(sender, subject, body, ident, html=False):
    message = EmailMessage()
    message['From'], message['Subject'], message['Message-ID'] = sender, subject, ident
    message.set_content(body, subtype='html' if html else 'plain')
    return bytes(message)


def servers(boxes, calls, refuse=()):
    """Stand-ins for mail servers: `boxes` maps host -> folder -> {number: raw}. Any command that would change a
    mailbox (STORE, COPY, EXPUNGE and the like) is missing here, so using one fails the test."""

    class Mailbox:
        def __init__(self, host, ssl_context=None):
            self.host, self.open = host, None

        def __enter__(self):
            return self

        def __exit__(self, *problem):
            return False

        def login(self, user, password):
            calls.append(('login', self.host, user))
            if password != PASS or self.host in refuse:
                raise imaplib.IMAP4.error('AUTHENTICATIONFAILED')

        def list(self):
            return 'OK', [('(\\HasNoChildren' + (' \\Junk' if name == 'Bulk' else '') + ') "/" "' + name + '"').encode()
                          for name in boxes.get(self.host, {})]

        def select(self, folder, readonly=False):
            calls.append(('select', self.host, folder, readonly))
            self.open = boxes.get(self.host, {}).get(folder.strip('"'))
            return ('OK', [b'1']) if self.open is not None else ('NO', [b'no such folder'])

        def search(self, charset, *criteria):
            return 'OK', [b' '.join(sorted(self.open))]

        def fetch(self, number, what):
            if what.startswith('(INTERNALDATE'):
                return imap_heads(self.open, number)
            return 'OK', [(b'x', self.open[number]), b')']

    return Mailbox


class ServerTests(FdbCase):
    def test_the_big_providers_come_from_the_table(self):
        self.assertEqual(mailboxes.find_servers('someone@' + 'yahoo.com')['imap'], 'imap.mail.yahoo.com')
        google = mailboxes.find_servers('Someone@' + 'GMAIL.com')
        self.assertEqual((google['imap'], google['smtp'], google['port']), ('imap.gmail.com', 'smtp.gmail.com', 587))
        self.assertIn('Thunderbird', mailboxes.find_servers('someone@' + 'outlook.com')['help'], 'it can be tried, with a warning')
        self.assertEqual(mailboxes.find_servers('someone@' + 'proton.me')['imap'], '')
        for host, _ in list(mailboxes.KNOWN.values()):
            self.assertTrue(not host or host in mailboxes.SENDING, host)

    def test_a_domain_run_by_google_is_found_by_its_mail_record(self):
        said = 'own-domain.example\tMX preference = 1, mail exchanger = aspmx.l.google.com.\n'
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=said))
        self.assertEqual(mailboxes.find_servers('me@own-domain.example', run=run)['imap'], 'imap.gmail.com')
        self.assertEqual(run.call_args[0][0], ['nslookup', '-type=mx', 'own-domain.example'], 'only the domain is looked up')

    def test_the_public_directory_is_asked_only_when_you_agree_and_gets_only_the_domain(self):
        quiet = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=''))
        page = (b'<clientConfig><emailProvider><incomingServer type="imap"><hostname>mail.%EMAILDOMAIN%</hostname>'
                b'<port>993</port><socketType>SSL</socketType></incomingServer><outgoingServer type="smtp"><hostname>out.%EMAILDOMAIN%</hostname>'
                b'<port>465</port><socketType>SSL</socketType></outgoingServer></emailProvider></clientConfig>')
        fetch = mock.Mock(return_value=page)
        self.assertEqual(mailboxes.find_servers('me@small-isp.example', run=quiet, fetch=fetch)['imap'], '')
        fetch.assert_not_called()
        found = mailboxes.find_servers('me@small-isp.example', online=True, run=quiet, fetch=fetch)
        self.assertEqual((found['imap'], found['smtp'], found['port']), ('mail.small-isp.example', 'out.small-isp.example', 465))
        self.assertEqual(fetch.call_args[0][0], mailboxes.DIRECTORY + 'small-isp.example')
        plain = page.replace(b'SSL', b'plain')
        self.assertEqual(mailboxes.directory_servers('small-isp.example', lambda url: plain), {'imap': '', 'smtp': '', 'port': None}, 'never a server without encryption')

    def test_the_password_file_does_not_name_the_address_and_the_request_mailbox_is_refused(self):
        self.assertNotIn('avery', mailboxes.secret_file(OTHER).name)
        self.person()
        with self.assertRaises(errors.Oops):
            mailboxes.add(self.state, self.state['profile']['email'], 'imap.example.com')
        self.state['profile']['email2'] = OTHER + ', ' + self.state['profile']['email']
        self.assertEqual(mailboxes.other_addresses(self.state['profile']), [OTHER])


class LookupMailboxTests(FdbCase):
    def setUp(self):
        super().setUp()
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.person('california')
        self.state['brokers']['form-only'] = {'name': 'Formonly Broker Inc', 'email': '', 'website': 'https://formonly-broker.example'}
        self.request = tracker.prepare_forms(self.state, 1)[0]
        tracker.mark_sent(self.state, [self.request['ref']])
        self.request['via'] = 'form'
        mailboxes.add(self.state, OTHER, OTHER_HOST)
        self.calls = []
        patcher = mock.patch.object(mailboxes, 'password', return_value=PASS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, other_folders, refuse=()):
        boxes = {'imap.example.com': {'INBOX': {}}, OTHER_HOST: other_folders}
        return inbound.inbox(self.state, PASS, servers(boxes, self.calls, refuse))

    def test_a_confirm_link_in_the_spam_folder_shows_as_confirm_your_email_and_a_later_deleted_closes_it(self):
        body = ('<p>Thanks for your privacy request.</p><p><a href="https://privacy.formonly-broker.example/verify?t=abc">'
                'Click here to verify your email address</a></p>')
        found = self.read({'INBOX': {}, 'Bulk': {b'1': mail('Privacy <privacy@formonly-broker.example>', 'Verify your request', body, '<v1@x>', html=True)}})
        self.assertEqual(self.request['state'], 'verify_email', found)
        self.assertEqual(self.request['verify_link'], 'https://privacy.formonly-broker.example/verify?t=abc')
        self.assertIn(('select', OTHER_HOST, '"Bulk"', True), self.calls, 'the spam folder is read, read-only')
        self.assertTrue(all(call[-1] is True for call in self.calls if call[0] == 'select'), 'every folder opened read-only')
        self.assertEqual(self.state['readers'][OTHER]['problem'], '')
        self.assertTrue(self.state['readers'][OTHER]['last_read'])
        self.read({'INBOX': {b'2': mail('privacy@formonly-broker.example', 'Your request is complete', 'We have deleted your personal information.', '<d1@x>')}})
        self.assertEqual(self.request['state'], 'done')
        self.assertNotIn('verify_link', self.request)

    def test_a_confirm_link_to_someone_elses_site_is_not_kept(self):
        body = '<a href="https://tracker.elsewhere.example/c?u=1">Verify your email</a>'
        self.read({'INBOX': {b'1': mail('privacy@formonly-broker.example', 'Verify your request', body, '<v2@x>', html=True)}})
        self.assertEqual(self.request['state'], 'verify_email')
        self.assertFalse(self.request.get('verify_link'))
        self.assertIn('tracker.elsewhere.example', '\n'.join(self.request['log']), 'you are told where it would go')

    def test_a_form_service_reply_is_matched_by_the_broker_it_names(self):
        text = 'Your privacy request to Formonly Broker has been completed. We have deleted your personal information.'
        self.read({'INBOX': {b'1': mail('no-reply@' + 'privacyportal.onetrust.com', 'Your request is complete', text, '<o1@x>')}})
        self.assertEqual(self.request['state'], 'done')

    def test_a_form_service_reply_naming_no_broker_changes_nothing(self):
        text = 'Your privacy request has been completed. We have deleted your personal information.'
        self.read({'INBOX': {b'1': mail('no-reply@' + 'privacyportal.onetrust.com', 'Your request is complete', text, '<o2@x>')}})
        self.assertEqual(self.request['state'], 'sent')

    AWAY = ('The request you submitted says you live in Idaho. We do not currently accept privacy requests from people in states such as yours, '
            'which have no privacy law. Your request is closed.')

    def test_a_form_refused_for_your_state_is_marked_refused_to_delete_and_can_be_put_back(self):
        due = self.request['due_at']
        self.read({'INBOX': {b'1': mail('no-reply@formonly-broker.example', 'Request Closed', self.AWAY, '<s1@x>')}})
        self.assertEqual(self.request['state'], 'wont_delete')
        self.assertFalse(self.state.get('mail'), 'nothing is written to them')
        tracker.refuses(self.state, self.request['ref'], undo=True)
        self.assertEqual((self.request['state'], self.request['due_at']), ('sent', due))

    def test_the_same_words_from_a_stranger_change_nothing(self):
        self.read({'INBOX': {b'1': mail('no-reply@elsewhere.example', 'Request Closed', self.AWAY, '<s2@x>')}})
        self.assertEqual(self.request['state'], 'sent')

    def test_a_refusal_once_left_alone_is_read_again_once_and_only_from_the_broker(self):
        for sender, checks, turned in (('no-reply@formonly-broker.example', 'pass', True), ('no-reply@elsewhere.example', 'pass', False), ('no-reply@formonly-broker.example', 'fail', False)):
            raw = mail(sender, 'Request Closed', self.AWAY, '<s3@x>')
            raw = b'Authentication-Results: mx.example.com; dmarc=' + checks.encode() + b' header.from=' + sender.split('@')[1].encode() + b'\r\n' + raw
            state = copy.deepcopy(self.state)
            request = state['requests'][self.request['ref']]
            keep.keep(state, request['ref'], raw, ident='<s3@x>', kind='unconfirmed', how='domain')
            self.assertEqual(inbound.read_refusals_again(state), ['Formonly Broker Inc'] if turned else [], (sender, checks))
            self.assertEqual(request['state'], 'wont_delete' if turned else 'sent')
            self.assertEqual(inbound.read_refusals_again(state), [])

    def test_only_a_plain_refusal_about_where_you_live_turns_you_away(self):
        for text in (self.AWAY, 'Because you reside in Idaho, which does not have a consumer privacy law, we are unable to process your request.',
                     'Your state does not grant this right, so we will not be processing your request.'):
            self.assertEqual(replies.classify(text), 'turned_away', text)
        for text, kind in {'We are unable to process your request until you tell us the state you live in, as rights differ.': None,
                           'If you live in a state with no privacy law, we do not accept requests.': None,
                           'We do not accept requests from individuals in states that do not have a privacy law. Please use our web form.': 'use_form',
                           'Although we are not required to act on requests from residents of states such as yours, we have deleted your personal information.': 'done',
                           'Your state has no privacy law. We received your request and will process it.': 'received',
                           'We are unable to process your request.': 'refused'}.items():
            self.assertNotEqual(replies.classify(text), 'turned_away', text)
            if kind:
                self.assertEqual(replies.classify(text), kind, text)

    def test_an_unclear_reply_without_the_reference_changes_nothing(self):
        self.read({'INBOX': {b'1': mail('privacy@formonly-broker.example', 'Hello', 'Please send us a copy of your passport.', '<u1@x>')}})
        self.assertEqual(self.request['state'], 'sent')

    def test_a_failing_other_mailbox_is_noted_and_never_stops_the_run(self):
        self.read({'INBOX': {}}, refuse=(OTHER_HOST,))
        self.assertIn('said no', self.state['readers'][OTHER]['problem'])

    def test_the_other_mailboxes_are_read_even_when_the_request_mailbox_fails(self):
        with self.assertRaises(errors.Oops):
            self.read({'INBOX': {b'1': mail('privacy@formonly-broker.example', 'Done', 'We have deleted your personal information.', '<f1@x>')}},
                      refuse=('imap.example.com',))
        self.assertEqual(self.request['state'], 'done')

    def test_you_confirm_it_and_it_waits_on_them_again(self):
        body = '<a href="https://formonly-broker.example/verify?t=1">Confirm your email</a>'
        self.read({'INBOX': {b'1': mail('privacy@formonly-broker.example', 'Verify', body, '<c1@x>', html=True)}})
        self.assertEqual(self.request['state'], 'verify_email')
        tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual(self.request['state'], 'sent')
        with self.assertRaises(errors.Oops):
            tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual(dashboard.arguments('confirmed', {'ref': self.request['ref']}), ['confirmed', self.request['ref']])

    def test_the_confirmation_tool_shows_the_email_and_an_expired_link_is_asked_for_again(self):
        ref, sender = self.request['ref'], 'privacy@formonly-broker.example'
        body = '<a href="https://formonly-broker.example/verify?t=1">Confirm your email</a>'
        self.read({'INBOX': {b'1': mail(sender, 'Verify your request', body, '<e1@x>', html=True)}})
        storage.save(self.state)
        waiting = dashboard.snapshot()['confirms']
        self.assertEqual([(e['ref'], e['link'], e['from'], e['subject'], e['by_form']) for e in waiting],
                         [(ref, 'https://formonly-broker.example/verify?t=1', sender, 'Verify your request', True)])
        self.assertTrue((keep.folder() / waiting[0]['file']).is_file(), 'View Email has the saved email to open')
        self.state['brokers']['form-only']['rights_url'] = 'https://formonly-broker.example/privacy'
        self.assertIn('Submit it once more', tracker.link_expired(self.state, ref))
        self.assertEqual((self.request['state'], self.request.get('verify_link')), ('form', None), 'its form is on the list again, the dead link gone')
        with self.assertRaises(errors.Oops):
            tracker.link_expired(self.state, ref)
        self.assertEqual(dashboard.arguments('expired', {'ref': ref}), ['expired', ref])
        storage.save(self.state)
        self.assertEqual(dashboard.snapshot()['confirms'], [])

    def test_a_code_instead_of_a_link_is_shown_to_type_in(self):
        body = '<p>To go on with your removal request, type in this one-time code.</p><p>It works for 30 minutes.</p><h1>0412345</h1>'
        self.read({'INBOX': {b'1': mail('support@formonly-broker.example', 'Your removal request', body, '<c1@x>', html=True)}})
        self.assertEqual((self.request['state'], self.request['verify_code']), ('verify_email', ['0412345', '30 minutes']))
        self.assertNotIn('0412345', ' '.join(self.request['log']))
        storage.save(self.state)
        self.assertEqual([(e['code'], e['lasts'], e['link']) for e in dashboard.snapshot()['confirms']], [('0412345', '30 minutes', '')])
        tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual((self.request['state'], self.request.get('verify_code')), ('sent', None))

    def test_an_expired_link_after_a_letter_writes_the_letter_again_and_the_dead_link_does_not_come_back(self):
        self.state['brokers']['by-mail'] = {'name': 'Bymail Broker Inc', 'email': 'privacy@' + 'bymail-broker.example', 'website': 'https://bymail-broker.example'}
        request = next(r for r in tracker.prepare(self.state, 50) if r['broker'] == 'by-mail')
        tracker.mark_sent(self.state, [request['ref']])
        replies.read_reply(self.state, request['ref'], 'Please click the link below to verify your email address.', links=[('https://bymail-broker.example/verify?t=1', 'Verify')])
        self.assertEqual(request['state'], 'verify_email')
        tracker.link_expired(self.state, request['ref'])
        self.assertEqual(request['state'], 'draft')
        tracker.mark_sent(self.state, [request['ref']])
        replies.read_reply(self.state, request['ref'], 'Please click the link below to verify your email address.', links=[])
        self.assertEqual((request['state'], request['verify_link']), ('verify_email', ''))

    def test_form_replies_to_the_request_mailbox_are_read_too_spam_folder_and_form_services_included(self):
        """Forms now give brokers the mailbox the tool reads, so their replies come there."""
        self.state['readers'].clear()
        text = 'Your privacy request to Formonly Broker has been completed. We have deleted your personal information.'
        boxes = {'imap.example.com': {'INBOX': {}, 'Bulk': {b'1': mail('no-reply@' + 'privacyportal.onetrust.com', 'Your request is complete', text, '<g1@x>')}}}
        inbound.inbox(self.state, PASS, servers(boxes, self.calls))
        self.assertEqual(self.request['state'], 'done')
        self.assertIn(('select', 'imap.example.com', '"Bulk"', True), self.calls)
