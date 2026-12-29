"""A mail server of your own: its port, encryption, sign-in and certificate, under the original project's setting names."""
import imaplib
import io
import os
import ssl
from unittest import mock

from anti_data_broker import errors, inbound, mailboxes, mailsetup, outbound, person, roster, tracker

from tests.support import FdbCase, REGISTRY


class Box:
    """A stand-in for a reading server: what was done to it, in order."""
    encrypts = 'OK'

    def __init__(self, host, port=None, ssl_context=None):
        self.done = [('open', host, port, ssl_context is not None)]
        Box.last = self

    def starttls(self, ssl_context=None):
        self.done.append(('starttls', ssl_context.verify_mode, ssl_context.check_hostname))
        return (self.encrypts, [])

    def login(self, name, secret):
        self.done.append(('login', name, secret))

    def select(self, folder, readonly=False):
        return ('OK', [])

    def shutdown(self):
        self.done.append(('shutdown',))

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False


class OwnServerTests(FdbCase):

    def test_reading_defaults_to_the_usual_port(self):
        inbound.reach(Box, 'imap.example.com', main=True)
        self.assertEqual(Box.last.done, [('open', 'imap.example.com', None, True)])

    def test_reading_with_a_port_and_starttls(self):
        for settings, port in (({'FDB_IMAP_SECURITY': 'starttls'}, 143), ({'FDB_IMAP_SECURITY': 'starttls', 'FDB_IMAP_PORT': '1143'}, 1143),
                               ({'FDB_IMAP_SECURITY': 'STARTTLS', 'FDB_IMAP_HOST': '127.0.0.1:1144'}, 1144)):
            with self.subTest(settings=settings), mock.patch.dict(os.environ, settings):
                mailboxes.test_login('mail.example.com', 'avery', 'secret', Box, main=True)
                self.assertEqual(Box.last.done, [('open', 'mail.example.com', port, False), ('starttls', ssl.CERT_REQUIRED, True), ('login', 'avery', 'secret')])
        with mock.patch.dict(os.environ, {'FDB_IMAP_PORT': '9993'}):
            inbound.reach(Box, 'mail.example.com', main=True)
        self.assertEqual(Box.last.done, [('open', 'mail.example.com', 9993, True)])

    def test_what_setup_saved_is_used_for_reading_and_sending(self):
        own = {'imap_port': 1143, 'imap_security': 'starttls', 'smtp_port': 1465, 'smtp_security': 'ssl', 'user': 'averyx'}
        for main in (True, False):
            inbound.reach(Box, 'mail.example.com', main=main, own=own)
            self.assertEqual(Box.last.done[0], ('open', 'mail.example.com', 1143, False), main)
        self.assertEqual(inbound.own_login('a', 'p', own), ('averyx', 'p'))
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        self.state['profile']['servers'] = {'for': 'avery@example.org', 'imap': 'mail.example.com', 'smtp': 'mail.example.com', 'port': 1465, 'own': own}
        roster.import_registry(self.state, REGISTRY)
        tracker.prepare(self.state, 1)
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 1, 'secret')
        self.assertEqual((seen['host'], seen['implicit']), (('mail.example.com', 1465), True))
        # A server set in the environment is taken as it is, with nothing saved for another one mixed in.
        with mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'other.example.com'}):
            self.assertEqual(outbound.own_settings(self.state['profile']), {})

    def test_a_certificate_file_that_is_none_or_holds_the_key_is_refused(self):
        for text, said in (('not a certificate', 'cannot be used'), ('-----BEGIN ' + 'PRIVATE KEY-----', 'private key')):
            file = os.path.join(self.folder.name, 'mail.crt')
            with open(file, 'w') as out:
                out.write(text)
            with self.assertRaisesRegex(errors.Oops, said):
                outbound.read_certificate(file)

    def test_nothing_is_signed_in_to_without_encryption(self):
        with mock.patch.dict(os.environ, {'FDB_IMAP_SECURITY': 'starttls'}), mock.patch.object(Box, 'encrypts', 'NO'), self.assertRaises(errors.Oops):
            mailboxes.test_login('mail.example.com', 'avery', 'secret', Box, main=True)
        self.assertEqual(Box.last.done[-1], ('shutdown',))
        self.assertNotIn('login', [step[0] for step in Box.last.done])
        for protocol in ('SMTP', 'IMAP'):
            with mock.patch.dict(os.environ, {'FDB_' + protocol + '_SECURITY': 'none'}), self.assertRaisesRegex(errors.Oops, 'ssl or starttls'):
                outbound.security(protocol)

    def test_your_other_addresses_do_not_use_these_settings(self):
        with mock.patch.dict(os.environ, {'FDB_IMAP_SECURITY': 'starttls', 'FDB_IMAP_PORT': '1143', 'FDB_MAIL_CA_FILE': 'missing.pem'}):
            inbound.reach(Box, 'imap.example.com')
        self.assertEqual(Box.last.done, [('open', 'imap.example.com', None, True)])

    def test_who_signs_in(self):
        for settings, want in (({}, ('a', 'p')), ({'FDB_SMTP_USER': 's'}, ('s', 'p')), ({'FDB_SMTP_USER': 's', 'FDB_IMAP_USER': 'i', 'FDB_IMAP_PASS': 'q'}, ('i', 'q'))):
            with mock.patch.dict(os.environ, settings):
                self.assertEqual(inbound.own_login('a', 'p'), want)

    def test_sending_with_a_port_in_the_host_and_ssl_or_starttls(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        tracker.prepare(self.state, 3)
        for settings, port, implicit in (({'FDB_SMTP_HOST': '127.0.0.1:1025'}, 1025, False), ({'FDB_SMTP_HOST': '127.0.0.1', 'FDB_SMTP_SECURITY': 'ssl'}, 465, True),
                                         ({'FDB_SMTP_HOST': '127.0.0.1:1025', 'FDB_SMTP_SECURITY': 'ssl'}, 1025, True)):
            seen, server, no_wait = self.mail_server()
            with self.subTest(settings=settings), server, no_wait, mock.patch.dict(os.environ, settings):
                self.assertEqual(outbound.smtp_host(self.state['profile']), '127.0.0.1')
                tracker.send_all(self.state, 1, 'secret')
                self.assertEqual((seen['host'], seen['implicit']), (('127.0.0.1', port), implicit))

    def test_the_test_tries_only_what_you_set(self):
        tried = []

        def refused(host, port):
            tried.append(port)
            raise OSError('refused')
        for settings, ports in (({}, [587, 465]), ({'FDB_SMTP_PORT': '1025'}, [1025]), ({'FDB_SMTP_SECURITY': 'ssl'}, [465])):
            tried.clear()
            with mock.patch.object(outbound, 'signed_out', refused), mock.patch.dict(os.environ, settings), self.assertRaises(errors.Oops):
                outbound.test_login('mail.example.com', None, 'a', 'p')
            self.assertEqual(tried, ports)

    def test_a_certificate_of_your_own(self):
        with mock.patch.dict(os.environ, {'FDB_MAIL_CA_FILE': os.path.join(self.folder.name, 'missing.pem')}), self.assertRaisesRegex(errors.Oops, 'FDB_MAIL_CA_FILE'):
            outbound.trusted()
        self.assertIn('FDB_MAIL_CA_FILE', outbound.explain(ssl.SSLCertVerificationError('self-signed certificate')))
        self.assertEqual(outbound.trusted().verify_mode, ssl.CERT_REQUIRED)

    def test_bad_ports_are_refused(self):
        for bad in ('0', '70000', 'x'):
            with mock.patch.dict(os.environ, {'FDB_IMAP_PORT': bad}), self.assertRaisesRegex(errors.Oops, 'FDB_IMAP_PORT'):
                inbound.reach(Box, 'mail.example.com', main=True)

    def test_your_own_server_is_used_without_a_question(self):
        self.person()
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': '127.0.0.1:1143', 'FDB_SMTP_HOST': '127.0.0.1:1025'}), mock.patch('sys.stdout', io.StringIO()):
            found = mailsetup.servers(self.state, 'avery@example.com')
        self.assertEqual((found['imap'], found['smtp'], found['port']), ('127.0.0.1', '127.0.0.1', 1025))

    def test_the_real_reading_class_is_swapped_for_starttls(self):
        with mock.patch.dict(os.environ, {'FDB_IMAP_SECURITY': 'starttls'}), mock.patch.object(imaplib, 'IMAP4', Box):
            inbound.reach(imaplib.IMAP4_SSL, 'mail.example.com', main=True)
        self.assertEqual(Box.last.done[0], ('open', 'mail.example.com', 143, False))
