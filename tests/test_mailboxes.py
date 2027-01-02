"""Reading your other addresses, read only: finding the server, the matching of form replies there, and the
"confirm your email" status."""

import copy
import email.utils
import imaplib
import os
import subprocess
from email.message import EmailMessage
from unittest import mock

from anti_data_broker import clock, commands, dashboard, errors, formcheck, formfill, formwatch, inbound, keep, mailboxes, manage, replies, storage, tracker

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

    def test_the_table_of_providers_is_complete_and_names_each_domain_once(self):
        domains, ends = [], []
        for (imap, told), smtp, port, own, records in mailboxes.PROVIDERS:
            with self.subTest(imap or own):
                self.assertTrue(told)
                self.assertTrue(own or records)
                if imap:
                    self.assertRegex(imap, '^' + mailboxes.HOST + '$')
                    self.assertRegex(smtp, '^' + mailboxes.HOST + '$')
                    self.assertIn(port, (465, 587))
                else:
                    self.assertEqual((smtp, port), ('', None))
            domains += own.split()
            ends += records.split()
        self.assertEqual(len(domains), len(set(domains)))
        self.assertEqual(len(ends), len(set(ends)))
        self.assertGreater(len(domains), 150)

    def test_sister_addresses_and_domains_run_by_a_known_company_need_no_server_names(self):
        run = mock.Mock(side_effect=AssertionError('the table knows it'))
        for domain, imap, smtp in (('yahoo.fr', 'imap.mail.yahoo.com', 'smtp.mail.yahoo.com'), ('cox.net', 'imap.mail.yahoo.com', 'smtp.mail.yahoo.com'),
                                   ('virginmedia.com', 'imap.virginmedia.com', 'smtp.virginmedia.com'), ('hotmail.co.uk', 'outlook.office365.com', 'smtp-mail.outlook.com')):
            found = mailboxes.find_servers('someone@' + domain, run=run)
            self.assertEqual((found['imap'], found['smtp']), (imap, smtp))
        said = 'own-domain.example\tMX preference = 1, mail exchanger = mx1.titan.email.\n'
        found = mailboxes.find_servers('me@own-domain.example', run=mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=said)))
        self.assertEqual((found['imap'], found['smtp'], found['port']), ('imap.titan.email', 'smtp.titan.email', 465))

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
        self.request['law'] = 'us_other'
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
            request['law'] = 'us_other'
            keep.keep(state, request['ref'], raw, ident='<s3@x>', kind='unconfirmed', how='domain')
            self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(state)], ['turned_away'] if turned else [], (sender, checks))
            self.assertEqual(request['state'], 'wont_delete' if turned else 'sent')
            self.assertEqual(inbound.read_left_alone_again(state), [])

    def test_only_a_plain_refusal_about_where_you_live_turns_you_away(self):
        for text in (self.AWAY, 'Because you reside in Idaho, which does not have a consumer privacy law, we are unable to process your request.',
                     'Your state does not grant this right, so we will not be processing your request.',
                     'It seems the person named in your request lives in a state that does not have a privacy law covering our data. Because of this, we are not able to process the request now. '
                     'If you think this is a mistake, you may appeal.'):
            self.assertEqual(replies.classify(text), 'turned_away', text)
        for text, kind in {'We are unable to process your request until you tell us the state you live in, as rights differ.': None,
                           'If you live in a state with no privacy law, we do not accept requests.': None,
                           'If the person lives in a state that does not have a privacy law, tell us. Because of this, we are not able to process the request yet.': None,
                           'The person lives in a state that does not have a privacy law. Even so, we have deleted your personal information.': 'done',
                           'The person lives in a state that does not have a privacy law. Because of this, we cannot process your request until you confirm your state.': None,
                           'We do not accept requests from individuals in states that do not have a privacy law. Please use our web form.': 'use_form',
                           'Although we are not required to act on requests from residents of states such as yours, we have deleted your personal information.': 'done',
                           'Your state has no privacy law. We received your request and will process it.': 'received',
                           'We are unable to process your request.': 'refused'}.items():
            self.assertNotEqual(replies.classify(text), 'turned_away', text)
            if kind:
                self.assertEqual(replies.classify(text), kind, text)

    COMMENT = ('<p>Hello from Formonly Broker.</p><p>A message was posted on your privacy request. Read it by signing in to our portal.</p>'
               '<a href="%s">View Request</a> <a href="https://formonly-broker.example/privacy-policy">Privacy policy</a>')
    PORTAL = 'https://formonly.my.' + 'onetrust.com/privacyaccess/abc'

    def comment(self, number, link=PORTAL):
        self.read({'INBOX': {number.encode(): mail('no-reply@' + 'privacyportal.onetrust.com', 'News on your request', self.COMMENT % link, '<c' + number + '@x>', html=True)}})

    def test_a_comment_in_their_portal_waits_to_be_read_and_comes_back_with_the_next_one(self):
        self.comment('1')
        self.assertEqual((self.request['state'], self.request['message_link']), ('message', self.PORTAL))
        rows = [{'ref': self.request['ref'], 'state': 'message', 'company': 'Formonly Broker Inc'}]
        self.assertEqual([e['link'] for e in dashboard.message_queue(self.state, rows)], [self.PORTAL])
        tracker.message_read(self.state, self.request['ref'], 'waiting')
        self.assertEqual(self.request['state'], 'acknowledged')
        self.assertNotIn('message_link', self.request)
        self.comment('2')
        self.assertEqual(self.request['state'], 'message')
        tracker.message_read(self.state, self.request['ref'], 'answered')
        self.assertEqual(self.request['state'], 'acknowledged', 'back to where it was')
        self.comment('3')
        tracker.message_read(self.state, self.request['ref'], 'refuses')
        self.assertEqual(self.request['state'], 'wont_delete')
        self.comment('4')
        self.assertEqual(self.request['state'], 'wont_delete', 'you marked them')

    def test_a_refusal_that_opted_you_out_says_so_until_you_try_them_again(self):
        self.comment('1')
        tracker.message_read(self.state, self.request['ref'], 'optedout')
        storage.save(self.state)
        shown = lambda: [(r['status'], r['note'] == dashboard.STATE_NOTES['opted_out']) for r in dashboard.snapshot()['requests'] if r['ref'] == self.request['ref']]
        self.assertEqual((self.request['state'], shown()), ('wont_delete', [('Refused to Delete (Opt-out Only)', True)]))
        tracker.refuses(self.state, self.request['ref'], undo=True)
        tracker.refuses(self.state, self.request['ref'])
        storage.save(self.state)
        self.assertEqual(shown(), [('Refused to Delete', False)], 'this time they refused it all')

    CODE = ('<p>Here is your way in to the Formonly Broker portal, to see your privacy request. It works for 15 minutes.</p>'
            '<p>Access code: %s</p>')

    def code(self, number, code='B7k2Qx'):
        self.read({'INBOX': {number.encode(): mail('no-reply@' + 'm.onetrust.com', 'Your way in', self.CODE % code, '<a' + number + '@x>', html=True)}})

    def test_an_access_code_shows_under_confirm_your_email_and_goes_back_to_the_message(self):
        self.comment('1')
        self.code('2')
        self.assertEqual((self.request['state'], self.request['verify_code']), ('verify_email', ['B7k2Qx', '15 minutes']))
        shown = dashboard.confirm_queue(self.state, [dict(ref=self.request['ref'], state='verify_email', company='F', verify_link='', better='', dead='', dead_all={})])[0]
        self.assertEqual((shown['access'], shown['portal'], shown['to_read']), (True, self.PORTAL, True))
        self.code('3', '482913')
        self.assertEqual(self.request['verify_code'][0], '482913', 'the newest one')
        tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual((self.request['state'], self.request['message_link']), ('message', self.PORTAL))
        self.assertNotIn('verify_access', self.request)
        self.code('4')
        self.assertIn('new code', tracker.link_expired(self.state, self.request['ref']))
        self.assertEqual(self.request['state'], 'message', 'never back to their form')
        self.code('5')
        self.comment('6')
        self.assertEqual((self.request['state'], self.request['before_message']), ('message', 'sent'), 'a newer message')

    def test_a_request_they_closed_starts_over_with_their_form(self):
        ref = self.request['ref']
        self.request.update(form_url='https://formonly-broker.example/privacy-request', reminded=5, their_ref='OLD1')
        self.comment('1')
        self.assertIn('redo', dashboard.can_do(self.state, self.request, None))
        tracker.message_read(self.state, ref, 'closed')
        self.assertEqual((self.request['state'], self.request['via'], self.request['due_at']), ('form', 'form', 0))
        for gone in ('message_link', 'before_message', 'reminded', 'their_ref'):
            self.assertNotIn(gone, self.request)
        self.assertNotIn('redo', dashboard.can_do(self.state, self.request, None))
        with self.assertRaises(errors.Oops):
            tracker.ask_again(self.state, ref)
        dashboard.snapshot()
        tracker.mark_sent(self.state, [ref])
        self.assertEqual(self.request['state'], 'sent')
        self.assertGreater(self.request['due_at'], clock.now() + 20 * clock.DAY, 'their time starts again')
        self.comment('2')
        self.assertEqual(self.request['state'], 'message')
        self.request['state'] = 'done'
        with self.assertRaises(errors.Oops):
            tracker.ask_again(self.state, ref)

    def test_starting_over_without_a_form_that_works_writes_the_letter_again(self):
        self.state['brokers'][self.request['broker']]['email'] = 'privacy@formonly-broker.example'
        self.request.update(form_url='https://formonly-broker.example/privacy-request', form_walls=['form_broken'])
        self.comment('1')
        self.assertNotIn('redo', dashboard.can_do(self.state, self.request, None))
        tracker.message_read(self.state, self.request['ref'], 'closed')
        self.assertEqual((self.request['state'], self.request.get('via')), ('draft', None))

    def test_a_form_for_other_states_with_no_address_on_record_can_still_go_on(self):
        ref, broker = self.request['ref'], self.state['brokers'][self.request['broker']]
        self.assertFalse(broker.get('email'))
        self.request.update(state='form', via='form', sent_at=0)
        with self.assertRaises(errors.Oops):
            tracker.form_wall(self.state, ref, 'not_resident')
        other = copy.deepcopy(self.state)
        tracker.form_wall(other, ref, 'not_resident', 'privacy@' + 'formonly-broker.example')
        self.assertEqual((other['requests'][ref]['state'], other['requests'][ref].get('via')), ('draft', None))
        tracker.refuses(self.state, ref)
        self.assertEqual(self.request['state'], 'wont_delete')
        for part in ("k==='notmine'?'refuses':'unreachable'", 'has no email address on record. Type a privacy address'):
            self.assertIn(part, dashboard.PAGE, 'the page asks for one, or ends the request')

    def stranger(self, address, subject, body, ident):
        found = self.read({'INBOX': {ident.encode(): mail(address, subject + ' ' + self.request['ref'], body, '<' + ident + '@x>', html=True)}})
        self.assertEqual([s['sender'] for s in self.state['strangers']], [address], found)
        return self.state['strangers'][0]['key']

    def test_saying_a_reply_is_theirs_reads_it_at_once_from_the_saved_copy(self):
        key = self.stranger('desk@' + 'forms-r-us.example', 'Your privacy request', '<p>Formonly Broker: your request must be verified. Respond with CONFIRM within 20 days.</p>', 's1')
        with mock.patch.object(commands, 'read_now') as inbox:
            commands.do_stranger(self.state, key, 'theirs')
        inbox.assert_not_called()
        self.assertEqual((self.request['state'], self.request['verify_reply'], self.state['strangers']), ('verify_email', ['CONFIRM', '20 days'], []))
        storage.save(self.state)
        shown = dashboard.snapshot()['confirms'][0]
        self.assertEqual((shown['reply'], shown['reply_by'], shown['came_to']), ('CONFIRM', '20 days', ''))  # this mail has no To line
        tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual(self.request['state'], 'sent')
        self.assertNotIn('verify_reply', self.request)

    def test_a_reply_that_is_theirs_but_not_understood_changes_no_status(self):
        key = self.stranger('desk@' + 'forms-r-us.example', 'Your privacy request', '<p>Formonly Broker says hello about your privacy request.</p>', 's2')
        self.assertIn("can't tell what it means", inbound.answer_stranger(self.state, key, True))
        self.assertEqual((self.request['state'], self.state['strangers']), ('sent', []))

    def test_without_a_saved_copy_the_inbox_is_read_instead(self):
        key = self.stranger('desk@' + 'forms-r-us.example', 'Your privacy request', '<p>Formonly Broker says hello about your privacy request.</p>', 's3')
        for saved in self.request['replies']:
            (keep.folder() / saved['file']).unlink()
        with mock.patch.object(commands, 'read_now') as inbox:
            commands.do_stranger(self.state, key, 'theirs')
        inbox.assert_called_once()
        self.assertEqual(self.request['state'], 'sent')

    def test_a_form_services_second_address_is_known_and_its_link_is_offered(self):
        host = 'https://dsr.' + 'trustsuperset.com/'
        body = ('<p>Formonly Broker got a privacy request with your address. If you sent that request, please confirm it:</p><a href="' + host + 'not-my-request?id=1">That was not me</a>'
                '<a href="' + host + 'verify?id=1">Yes, it was me</a>')
        self.read({'INBOX': {b'1': mail('formonly@' + 'supersetinbox.com', 'About your request', body, '<ss1@x>', html=True)}})
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', host + 'verify?id=1'))
        self.assertFalse(self.state.get('strangers'))

    def test_mail_to_confirm_that_older_code_set_aside_is_picked_up_once(self):
        body = '<p>Formonly Broker got a privacy request with your address. If you sent that request, please confirm it:</p><a href="https://dsr.' + 'trustsuperset.com/verify?id=%s">Yes, it was me</a>'
        sender = 'formonly@' + 'supersetinbox.com'
        self.read({'INBOX': {b'1': mail(sender, 'About your request', body % '1', '<o1@x>', html=True)}})
        self.assertTrue(self.request['verify_link'].endswith('id=1'))
        def left(state, number, kind='unconfirmed', text=body):
            request = state['requests'][self.request['ref']]
            keep.keep(state, request['ref'], mail(sender, 'About your request', text % number, '<o' + number + '@x>', html=True), ident='<o' + number + '@x>', kind=kind, how='linked')
            request['replies'][-1]['at'] = clock.now() + 60
            request['left_read_again'] = 2
            return request
        state = copy.deepcopy(self.state)
        request = left(state, '2')
        self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(state)], ['click_link'])
        self.assertTrue(request['verify_link'].endswith('id=2'), 'the newer link')
        self.assertEqual(inbound.read_left_alone_again(state), [])
        state = copy.deepcopy(self.state)
        request = left(state, '3')
        request['replies'][-1]['at'] = clock.now()
        tracker.email_confirmed(state, request['ref'])
        self.assertEqual((inbound.read_left_alone_again(state), request['state']), ([], 'sent'), 'you confirmed since')
        state = copy.deepcopy(self.state)
        request = left(state, '4')
        request['replies'][-1]['at'] = clock.now()
        manage.set_status(state, request['ref'], 'acknowledged')
        self.assertEqual((inbound.read_left_alone_again(state), request['state']), ([], 'acknowledged'), 'you set its status since')
        state = copy.deepcopy(self.state)
        tracker.email_confirmed(state, self.request['ref'])
        left(state, '4', 'unclear', self.COMMENT)
        self.assertEqual(inbound.read_left_alone_again(state), [], 'a message was looked for before')

    def dated(self, sender, subject, body, ident):
        return ('Date: ' + email.utils.formatdate(clock.now()) + '\r\n').encode() + mail(sender, subject, body, '<' + ident + '@x>', html=True)

    def test_mail_from_a_result_service_or_another_desk_of_theirs_is_found(self):
        for sender, body in (('no-reply@compliance.' + 'fmnotify.com', '<p>For Formonlybroker</p><p>Privacy request. Outcome No matching data found</p>'),
                             ('desk@privacy.' + 'formonly-broker.example', '<p>About your privacy request: we found no data about you.</p>')):
            state = copy.deepcopy(self.state)
            state['brokers'][self.request['broker']]['name'] = 'Form Only Broker Inc'
            body = body.replace('Formonlybroker', 'Formonlybroker, Inc')
            found = inbound.place_message(state, self.dated(sender, 'Your privacy request', body, 'w1'))
            self.assertEqual((found or {}).get('kind'), 'no_record', sender)
        self.assertIsNone(inbound.place_message(self.state, self.dated('news@mail.' + 'formonly-broker.example', 'Our winter offers', '<p>We found no data about you.</p>', 'w2')), 'a newsletter')

    def test_a_form_services_mail_passed_over_before_is_looked_at_once_more(self):
        raw = self.dated('noreply@m.' + 'onetrust.com', 'Important news', '<p>Formonly Broker: the privacy team left you a comment. Press View Request to read it.</p>', 'p1')
        self.state.update(read=['<p1@x>'], keeping_since=1)
        state = copy.deepcopy(self.state)
        self.assertEqual(inbound.place_message(state, raw)['kind'], 'new_message')
        self.assertIsNone(inbound.place_message(state, raw))
        state = copy.deepcopy(self.state)
        state.update(second_look=[keep.key('<p1@x>')], second_rules=inbound.SECOND_RULES)
        self.assertIsNone(inbound.place_message(state, raw), 'only once')
        confirm = self.dated('noreply@m.' + 'onetrust.com', 'Your request', '<p>Formonly Broker: please confirm your email by clicking the button below.</p>', 'p2')
        self.state['read'] = ['<p2@x>']
        self.request['log'].append(clock.day(clock.now()) + '  You confirmed your email with them.')
        self.assertIsNone(inbound.place_message(self.state, confirm), 'you dealt with it')
        self.assertEqual(self.request['state'], 'sent')

    def test_two_companies_of_one_group_each_get_one_of_its_mails(self):
        other = copy.deepcopy(self.request)
        other.update(ref='req-0000beef', broker='sister')
        self.state['requests'][other['ref']] = other
        for key, name in ((self.request['broker'], 'Northern Fax Inc'), ('sister', 'Southern Fax Inc')):
            self.state['brokers'][key] = dict(self.state['brokers'][self.request['broker']], name=name, website='https://acmedavis.example')
        for number in '12':
            body = '<p>One more step: please confirm your email by clicking the button below. Privacy request.</p><a href="https://privacyportal.' + 'onetrust.com/verify/' + number + '">Confirm</a>'
            inbound.place_message(self.state, self.dated('"On Behalf Of Acme Davis\' Privacy Team" <noreply@m.' + 'onetrust.com>', 'Your privacy request', body, 'g' + number))
        self.assertEqual({r['state'] for r in (self.request, other)}, {'verify_email'})
        self.assertEqual({r['verify_link'][-1] for r in (self.request, other)}, {'1', '2'})

    def test_word_that_requests_by_email_go_nowhere_sends_you_to_the_form(self):
        self.request.update(via=None, log=[])
        broker = self.state['brokers'][self.request['broker']]
        broker['email'] = 'privacy@' + 'formonly-broker.example'
        text = '<p>Privacy requests sent by e-mail are not handled. Please use our online form: <a href="https://formonly-broker.example/privacy-form">privacy form</a>.</p>'
        state = copy.deepcopy(self.state)
        self.assertEqual(inbound.place_message(state, self.dated('help@' + 'formonly-broker.example', 'Your privacy email', text, 'n1'))['kind'], 'use_form')
        self.request['log'] = [clock.day(clock.now()) + '  Form submitted.']
        self.assertEqual(inbound.place_message(self.state, self.dated('help@' + 'formonly-broker.example', 'Your privacy email', text, 'n1'))['kind'], 'unconfirmed', 'you used it since')

    def test_words_learned_from_replies_left_unread(self):
        for text, kind in (('Action required: check and verify your opt-out request. Use our opt-out page for more.', 'click_link'),
                           ('For a personal privacy request, please submit it at https://x.example/form', 'use_form'), ('For a privacy request please submit it at https://x.example', 'use_form'),
                           ('Deletion request: fill out the data deletion request at https://x.example', 'use_form'),
                           ('We keep no lists, so we have nothing to remove from our systems.', 'no_record')):
            self.assertEqual(replies.classify(text), kind, text)
        self.assertNotEqual(replies.classify('We have nothing to remove from our systems yet.'), 'no_record')

    def test_a_date_with_no_time_zone_is_utc(self):
        for zone in ('-0000', '+0000', 'GMT'):
            self.assertEqual(inbound.came_at({'Date': 'Thu, 24 Dec 2026 00:06:31 ' + zone}), 1798070791, zone)
        self.assertIsNone(inbound.came_at({'Date': 'soon'}))

    def test_a_broker_that_wants_your_street_address_is_told_no(self):
        text = 'We file by address. Please send us your full street address so we can take you off our lists.'
        broker = self.state['brokers'][self.request['broker']]
        broker['email'] = 'privacy@' + 'formonly-broker.example'
        self.state['profile'].update(street='12 Sample Lane', uses={'street': {'letters': False}})
        self.request.update(via=None)
        for asks, says_no in ((text, True), (text + ' We also need your date of birth.', False)):
            state = copy.deepcopy(self.state)
            answer = replies.read_reply(state, self.request['ref'], asks)['answer']['body']
            self.assertEqual('do not agree to give it' in answer, says_no, asks)
            self.assertNotIn('Sample Lane', answer)
        state = copy.deepcopy(self.state)
        first = replies.read_reply(state, self.request['ref'], text)['answer']['body']
        quoted = 'We received your message. ' + chr(10) + chr(10).join('> ' + line for line in first.splitlines())
        self.assertEqual(replies.read_reply(state, self.request['ref'], quoted)['kind'], 'received', 'our own words, quoted back, ask for nothing')
        self.state['profile']['uses'] = {'street': {'letters': True}}
        self.assertIsNone(replies.read_reply(self.state, self.request['ref'], text)['answer'], 'you allow it to be sent')
        self.assertEqual((self.request['state'], self.request['asks']), ('message', 'wants_street'))

    def test_a_brokers_own_name_does_not_make_a_link_one_to_confirm_with(self):
        broker = {'name': 'Verified People', 'email': '', 'website': 'https://verifiedpeople.example'}
        links = [('https://click.verifiedpeople.example/logo', ''), ('https://click.verifiedpeople.example/go', 'VERIFY OPT-OUT')]
        self.assertEqual(replies.verify_link(broker, links)[0], links[1][0])

    def test_only_a_word_to_send_back_to_confirm_a_request_counts(self):
        for text, word in (('Please respond with "YES" to verify your deletion request.', 'YES'), ('Your request must be verified: reply with confirm.', 'CONFIRM')):
            self.assertEqual(replies.reply_word(text)[0], word, text)
            self.assertEqual(replies.classify(text), 'click_link', text)
        for text in ('Reply with confirmation of your address to verify your request.', 'Reply YES to get our offers.', 'We will reply with confirm status to your request.',
                     'We have deleted your data. Respond with YES to verify your request.'):
            self.assertNotEqual(replies.classify(text), 'click_link', text)

    def test_an_access_code_that_ran_out_goes_back_by_itself(self):
        self.request['state'] = 'acknowledged'
        self.code('1')
        self.request['replies'][-1]['at'] = clock.now() - 60
        self.assertEqual(tracker.portal_codes_over(self.state), [])
        self.request['replies'][-1]['at'] = clock.now() - 16 * 60
        self.assertEqual(len(tracker.portal_codes_over(self.state)), 1)
        self.assertEqual(self.request['state'], 'acknowledged')

    def test_only_mail_that_carries_the_code_is_an_access_code(self):
        for text in ('Your request is under way. To see it, get an access code with the button below and log in to the portal.',
                     'Use the access code: portal to view your request.', 'Your door access code: 4821. See you Monday.'):
            self.assertEqual(replies.portal_code(text), ('', ''), text)

    def test_what_a_message_said_closes_the_request_and_only_one_waiting_can_be_answered(self):
        for said in ('done', 'no_record'):
            self.request['state'] = 'sent'
            self.comment('5' + said[0])
            tracker.message_read(self.state, self.request['ref'], said)
            self.assertEqual(self.request['state'], said)
            self.comment('6' + said[0])
            self.assertEqual(self.request['state'], said, 'settled stays settled')
        with self.assertRaises(errors.Oops):
            tracker.message_read(self.state, self.request['ref'], 'done')
        self.assertEqual(dashboard.arguments('message', {'ref': 'req-0a1b2c3d', 'said': 'refuses'}), ['message', 'req-0a1b2c3d', 'refuses'])
        for bad in ({'said': 'done'}, {'ref': 'req-0a1b2c3d'}, {'ref': 'req-0a1b2c3d', 'said': '--undo'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('message', bad)

    def test_a_link_to_somewhere_else_is_not_shown_and_a_deletion_still_counts(self):
        self.comment('7', 'https://tracker.elsewhere.example/view-request')
        self.assertEqual((self.request['state'], self.request['message_link']), ('message', ''))
        self.assertIn('tracker.elsewhere.example', '\n'.join(self.request['log']))
        self.read({'INBOX': {b'8': mail('privacy@formonly-broker.example', 'Complete', 'We have deleted your personal information.', '<c8@x>')}})
        self.assertEqual(self.request['state'], 'done')
        self.assertNotIn('before_message', self.request)

    def test_a_message_never_loses_a_confirm_email_that_waits_and_the_other_way_round(self):
        verify = '<p>Your privacy request.</p><a href="https://formonly-broker.example/verify?t=1">Click here to verify your email address</a>'
        self.read({'INBOX': {b'1': mail('privacy@formonly-broker.example', 'Verify', verify, '<w1@x>', html=True)}})
        self.comment('9')
        tracker.message_read(self.state, self.request['ref'], 'answered')
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', 'https://formonly-broker.example/verify?t=1'))
        self.comment('10')
        self.read({'INBOX': {b'2': mail('privacy@formonly-broker.example', 'Verify', verify, '<w2@x>', html=True)}})
        self.assertEqual(self.request['state'], 'verify_email')
        tracker.email_confirmed(self.state, self.request['ref'])
        self.assertEqual(self.request['state'], 'message', 'their message is still unread')

    def test_comments_and_identity_links_left_alone_before_are_found_again(self):
        identity = ('Formonly Broker has your privacy request. Use this email verification link to verify your identity. '
                    '<a href="https://formonly.' + 'privacyportal.co/identity?token=1">Verify My Identity</a>')
        for text, was, state_now, field in ((self.COMMENT % self.PORTAL, 'use_form', 'message', 'message_link'), (identity, 'unconfirmed', 'verify_email', 'verify_link')):
            state = copy.deepcopy(self.state)
            request = state['requests'][self.request['ref']]
            keep.keep(state, request['ref'], mail('no-reply@' + 'm.ketch.com', 'Your request', text, '<k@x>', html=True), ident='<k@x>', kind=was, how='service')
            self.assertEqual(len(inbound.read_left_alone_again(state)), 1)
            self.assertEqual(request['state'], state_now)
            self.assertTrue(request[field].startswith('https://formonly.'))

    LAST = ('<p>Here are the final steps for completing your privacy request. The link stops working after 24 hours.</p>'
            '<a href="https://formonly-broker.example/removal/form?token=abc">Click here to fill out the form</a>')

    LAST_LINK = 'https://formonly-broker.example/removal/form?token='

    def last(self, number, token):
        self.read({'INBOX': {number.encode(): mail('noreply@formonly-broker.example', 'Complete your request', self.LAST.replace('token=abc', 'token=' + token), '<l' + number + '@x>', html=True)}})

    def test_the_link_to_the_last_page_of_their_form_puts_it_back_in_forms(self):
        first = formcheck.request_form(self.state, self.request)
        self.last('1', 'abc')
        self.assertEqual((self.request['state'], formcheck.request_form(self.state, self.request)), ('form', self.LAST_LINK + 'abc'))
        self.assertIn('one last page', ' '.join(self.request['log']))
        self.assertIn(self.LAST_LINK + 'abc', [e['url'] for e in formfill.own_browser_queue(self.state)], 'the browser button knows it')
        self.assertIn('last page of their form', dashboard.warned(self.state, self.request['ref'])['warnings'][0])
        self.last('2', 'def')  # you started again, and they sent a new link
        self.assertEqual(formcheck.request_form(self.state, self.request), self.LAST_LINK + 'def')
        tracker.mark_sent(self.state, [self.request['ref']])
        self.assertEqual((self.request['state'], formcheck.request_form(self.state, self.request)), ('sent', first), 'the used link is not offered again')
        manage.back_to_form(self.state, self.request['ref'])
        self.assertEqual(formcheck.request_form(self.state, self.request), first)

    def test_a_last_page_is_never_opened_ahead_of_you(self):
        self.last('1', 'abc')
        opened = lambda *given: self.fail('it opened ' + str(given))
        formwatch.warn_forms(self.state, read=opened)
        with mock.patch.object(formcheck, 'read_page', opened), self.assertRaises(errors.Oops):
            formcheck.form_check(self.state, self.request['ref'])

    def test_a_last_page_left_alone_before_is_found_again(self):
        keep.keep(self.state, self.request['ref'], mail('noreply@formonly-broker.example', 'Complete your request', self.LAST, '<l@x>', html=True), ident='<l@x>', kind='unconfirmed', how='domain')
        self.assertEqual(len(inbound.read_left_alone_again(self.state)), 1)
        self.assertEqual((self.request['state'], formcheck.request_form(self.state, self.request)), ('form', self.LAST_LINK + 'abc'))

    def test_a_last_page_with_no_link_of_theirs_waits_under_confirmations(self):
        raw = mail('noreply@formonly-broker.example', 'Complete your request', self.LAST.replace('formonly-broker.example', 'elsewhere.example'), '<l9@x>', html=True)
        self.read({'INBOX': {b'9': raw}})
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', ''))

    def test_a_confirm_mail_to_each_address_once_taken_for_receipts_gives_both_links(self):
        body = '<p>We received a privacy request for this address. If you made this request, click below to confirm it.</p><a href="https://formonly-broker.example/verify?token=%s">Confirm request</a>'
        when = email.utils.formatdate(clock.now())
        for number in ('1', '2'):
            raw = b'Date: ' + when.encode() + b'\r\n' + mail('privacy@formonly-broker.example', 'Confirm your request', body % number, '<t' + number + '@x>', html=True)
            keep.keep(self.state, self.request['ref'], raw, ident='<t' + number + '@x>', kind='received', how='domain')
        self.request['state'] = 'acknowledged'
        self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(self.state)], ['click_link'] * 2)
        links = [self.request['verify_link'], *(link for link, _ in self.request['verify_more'])]
        self.assertEqual(sorted(links), ['https://formonly-broker.example/verify?token=1', 'https://formonly-broker.example/verify?token=2'])

    def test_only_a_notice_that_a_message_waits_is_one(self):
        for text in ('You have a new message about your privacy request. Sign in to read it.', 'A reply has been posted to your request. View request'):
            self.assertEqual(replies.classify(text), 'new_message', text)
        for text in ('Thank you for your message about your request. We will reply soon.', 'You can view our privacy portal and leave a comment.',
                     'A comment has been added to your request: we have deleted your personal information. View request',
                     'A comment has been added to your request. Please send a copy of your passport. View request'):
            self.assertNotEqual(replies.classify(text), 'new_message', text)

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
