"""Choosing how an address is reached: App Password or Mozilla Thunderbird Add-on, for any address."""

import contextlib
import io
import json
import os
import smtplib
from unittest import mock

from anti_data_broker import VERSION, cli, commands, dashboard, errors, inbound, install, mailboxes, mailsetup, outbound, person, prompts, storage, tbridge, winsys

from .support import FdbCase

GMAIL = 'avery@' + 'gmail.com'
YAHOO = 'avery@' + 'yahoo.com'
OUTLOOK = 'avery@' + 'outlook.com'
OWN = 'avery@small-isp.example'
SECRET = ''.join(['abcd', 'efgh', 'ijkl', 'mnop'])  # made up; in pieces, as Google shows one


class FlowCase(FdbCase):
    """The questions answered by a list, the mail servers by stand-ins, and passwords kept in a dictionary."""

    def setUp(self):
        super().setUp()
        self.asked, self.answers, self.tested, self.saved, self.refuse, self.owns = [], [], [], {}, set(), []

        def read_prompt(question, secret=False):
            self.asked.append(question)
            if not self.answers:
                self.fail('a question too many: ' + question)
            return self.answers.pop(0)

        def reading(host, address, secret, connect=None, main=False, own=None):
            self.tested.append((host, address, secret))
            self.owns.append(own)
            if host in self.refuse or secret in self.refuse:
                raise errors.Oops(host + ' said no.')

        def sending(host, port, address, secret, own=None):
            self.tested.append((host, address, secret))
            self.owns.append(own)
            if host in self.refuse:
                raise errors.Oops('The sending server ' + host + ' refused the app password.')
            return port or 587

        self.directory = mock.Mock(return_value={'imap': '', 'smtp': '', 'port': None})
        for target, name, stand_in in [
                (prompts, 'read_prompt', read_prompt), (mailboxes, 'test_login', reading), (outbound, 'test_login', sending),
                (mailboxes, 'mail_record', lambda domain, run=None: []), (mailboxes, 'directory_servers', self.directory),
                (mailboxes, 'password', self.saved.get), (mailboxes, 'save_password', self.saved.__setitem__),
                (winsys, 'read_password', lambda: self.saved.get('main')), (winsys, 'save_password', lambda text: self.saved.__setitem__('main', text)),
                (tbridge, 'register', lambda *a, **k: None), (tbridge, 'build_xpi', lambda *a, **k: 'addon.xpi')]:
            patcher = mock.patch.object(target, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def me(self, email, others=''):
        person.set_profile(self.state, 'Avery Exampleton', email, '', '', '', 'other', email2=others)
        storage.save(self.state)

    def go(self, act, *answers):
        """What was printed, with every answer used."""
        self.answers, out = list(answers), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.result = act()
        self.assertEqual(self.answers, [], 'every answer was asked for')
        self.state = storage.load()
        return out.getvalue()

    def set_up(self, address, *answers, how=''):
        return self.go(lambda: mailsetup.set_up(None, address, how), *answers)


class DefaultTests(FlowCase):
    def test_gmail_starts_with_an_app_password_and_every_other_address_with_thunderbird(self):
        self.assertEqual([label for _, label in mailboxes.choices(GMAIL)], ['App Password (default)', 'Mozilla Thunderbird Add-on'])
        for address in (YAHOO, OUTLOOK, OWN, 'avery@' + 'proton.me'):
            self.assertEqual([label for _, label in mailboxes.choices(address)], ['App Password', 'Mozilla Thunderbird Add-on (default)'], address)

    def test_enter_takes_the_default(self):
        self.me(OWN)
        mailboxes.start_new(self.state, {})
        storage.save(self.state)
        said = self.set_up(OWN, '')
        self.assertIn('2. Mozilla Thunderbird Add-on (default)', said)
        self.assertEqual(self.result, 'thunderbird')
        self.assertTrue(mailboxes.main_via_thunderbird(self.state))
        self.me(GMAIL)
        self.set_up(GMAIL, '', SECRET)
        self.assertEqual((self.result, self.saved['main']), ('direct', SECRET))

    def test_only_new_addresses_get_a_default_and_the_ones_you_had_stay_as_they_are(self):
        self.me(OWN, YAHOO)
        mailboxes.add(self.state, YAHOO, 'imap.mail.yahoo.com')
        before = dict(self.state['profile'])
        routes = [mailboxes.route(self.state, a) for a in (OWN, YAHOO)]
        self.state['profile']['email2'] = YAHOO + ',' + OUTLOOK
        self.assertEqual(mailboxes.start_new(self.state, before), [OUTLOOK])
        self.assertEqual([mailboxes.route(self.state, a) for a in (OWN, YAHOO)], routes)
        self.assertEqual(self.state['routes'], {OUTLOOK: 'thunderbird'})

    def test_another_address_made_the_sending_one_is_asked_about_again(self):
        self.me(GMAIL, OWN)
        before = dict(self.state['profile'])
        self.state['profile'].update(email=OWN, email2=GMAIL)
        self.assertEqual(mailboxes.start_new(self.state, before), [OWN])
        self.saved['main'] = SECRET
        self.assertIsNone(mailsetup.saved_password(self.state, OWN), 'the saved password is the earlier address\'s')


class AppPasswordTests(FlowCase):
    def test_an_app_password_can_be_used_for_outlook_and_is_then_used_to_send_and_read(self):
        self.me(OUTLOOK)
        self.set_up(OUTLOOK, '1', 'abcd efgh ijkl mnop')
        self.assertEqual(self.result, 'direct')
        self.assertEqual(self.tested, [('outlook.office365.com', OUTLOOK, SECRET), ('smtp-mail.outlook.com', OUTLOOK, SECRET)])
        self.assertEqual(outbound.smtp_host(self.state['profile']), 'smtp-mail.outlook.com')
        self.assertEqual(inbound.imap_host(self.state['profile']), 'outlook.office365.com')
        self.assertFalse(mailboxes.main_via_thunderbird(self.state))

    def test_a_provider_that_lets_no_mail_program_in_is_said_and_nothing_is_asked(self):
        address = 'avery@' + 'tuta.com'
        self.me(address)
        self.assertIn('a new free Gmail account works well', self.set_up(address))
        self.assertIsNone(self.result)

    def test_a_failed_test_says_so_saves_nothing_and_offers_thunderbird(self):
        self.me(YAHOO)
        self.refuse.add('imap.mail.yahoo.com')
        said = self.set_up(YAHOO, '1', SECRET, '')
        self.assertIn('The app password did not work for ' + YAHOO, said)
        self.assertIn('1. Use the Mozilla Thunderbird Add-on', said)
        self.assertEqual((self.result, self.saved), ('thunderbird', {}))
        self.assertTrue(mailboxes.main_via_thunderbird(self.state))

    def test_a_password_that_reads_but_cannot_send_has_failed(self):
        self.me(YAHOO)
        self.refuse.add('smtp.mail.yahoo.com')
        self.assertIn('refused the app password', self.set_up(YAHOO, '1', SECRET, '1'))
        self.assertEqual(self.saved, {})

    def test_trying_again_works(self):
        self.me(GMAIL)
        self.refuse.add('wrongwrongwrongw')
        self.set_up(GMAIL, '1', 'wrongwrongwrongw', '2', SECRET)
        self.assertEqual((self.result, self.saved), ('direct', {'main': SECRET}))

    def test_a_known_provider_whose_servers_changed_can_be_corrected(self):
        self.me(YAHOO)
        self.refuse.add('imap.mail.yahoo.com')
        said = self.set_up(YAHOO, '1', SECRET, '3', 'new.yahoo.example', '', '', '', '', '', '', '', '')
        self.assertIn('3. Change the server settings', said)
        self.assertTrue([q for q in self.asked if 'smtp.mail.yahoo.com' in q], 'what the table says is the suggestion')
        self.assertEqual((self.result, self.saved), ('direct', {'main': SECRET}), 'Enter used the password typed before')
        servers = self.state['profile']['servers']
        self.assertEqual((servers['imap'], servers['smtp'], servers['port']), ('new.yahoo.example', 'smtp.mail.yahoo.com', 587))
        self.set_up(YAHOO, '1', '', '', '', '', '', '', '', '', '', '')  # set up again: Enter keeps what was corrected
        self.assertEqual(self.state['profile']['servers'], servers)

    def test_the_new_servers_can_be_left_for_thunderbird(self):
        self.me(YAHOO)
        self.refuse.add('imap.mail.yahoo.com')
        self.set_up(YAHOO, '1', SECRET, '3', 'T')
        self.assertEqual((self.result, self.saved), ('thunderbird', {}))

    def test_servers_set_outside_the_program_are_not_offered_for_change(self):
        self.me(YAHOO)
        self.refuse.add('mail.small-isp.example')
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'mail.small-isp.example'}):
            self.assertNotIn('Change the server settings', self.set_up(YAHOO, '1', SECRET, '3'))
        self.assertIsNone(self.result)

    def test_without_thunderbird_the_servers_can_be_changed_too(self):
        self.me(YAHOO)
        self.refuse.add('imap.mail.yahoo.com')
        with mock.patch.object(mailsetup.storage, 'windows', lambda: False), mock.patch.dict(os.environ):
            os.environ.pop('FDB_SMTP_PASS', None)
            self.set_up(YAHOO, SECRET, 'y', 'y', 'new.yahoo.example', '', '', '', '', '', '', '', '', how='direct')
        self.assertEqual((self.result, self.state['profile']['servers']['imap']), ('direct', 'new.yahoo.example'))

    def test_leaving_it_keeps_the_password_and_the_way_that_worked(self):
        self.me(GMAIL)
        self.saved['main'] = SECRET
        self.refuse.add('wrongwrongwrongw')
        self.set_up(GMAIL, '1', 'y', 'wrongwrongwrongw', '4')
        self.assertIsNone(self.result)
        self.assertEqual(self.saved, {'main': SECRET})
        self.assertEqual(mailboxes.route(self.state, GMAIL), 'direct')

    def test_pressing_enter_for_the_password_offers_thunderbird(self):
        self.me(GMAIL)
        self.assertIn('No app password was typed', self.set_up(GMAIL, '1', '', '1'))
        self.assertEqual(self.result, 'thunderbird')

    def test_another_address_is_read_with_its_own_password_or_not_at_all(self):
        self.me(GMAIL, YAHOO)
        self.go(lambda: mailsetup.offer(None, YAHOO), 'y', '1', SECRET)
        self.assertEqual(self.saved, {YAHOO: SECRET})
        self.assertEqual(self.state['readers'][YAHOO]['host'], 'imap.mail.yahoo.com')
        self.assertEqual([t[0] for t in self.tested], ['imap.mail.yahoo.com'], 'no sending server: nothing is sent from it')
        self.go(lambda: mailsetup.offer(None, YAHOO), 'n')
        self.assertEqual(mailboxes.reached(self.state, YAHOO), 'none')


class UnknownProviderTests(FlowCase):
    def test_the_directory_is_asked_only_with_your_ok(self):
        self.me(OWN)
        self.directory.return_value = {'imap': 'in.small-isp.example', 'smtp': 'out.small-isp.example', 'port': 465}
        said = self.set_up(OWN, '1', 'y', '', SECRET)
        self.assertNotIn('help pages', said)
        self.directory.assert_called_once_with('small-isp.example')
        self.assertEqual(self.state['profile']['servers'], {'for': OWN, 'imap': 'in.small-isp.example', 'smtp': 'out.small-isp.example', 'port': 465})

    def test_you_can_type_the_servers_and_correct_them_after_a_failed_test(self):
        self.me(OWN)
        self.refuse.add('imap.small-isp.example')
        self.set_up(OWN, '1', 'n', '', '', '', SECRET, '3', 'not a server!', 'mail.small-isp.example', '', '', '', '', '', '', '', '')
        self.directory.assert_not_called()
        self.assertEqual(self.result, 'direct')
        self.assertEqual((inbound.imap_host(self.state['profile']), outbound.smtp_host(self.state['profile'])),
                         ('mail.small-isp.example', 'smtp.small-isp.example'))

    def test_t_goes_to_thunderbird_instead_of_a_server_name(self):
        self.me(OWN)
        self.set_up(OWN, '1', 'n', '', 'T')
        self.assertEqual((self.result, self.tested), ('thunderbird', []))

    def test_check_inbox_through_thunderbird_never_asks_for_a_server(self):
        self.me(OWN)
        mailboxes.set_route(self.state, OWN, 'thunderbird')
        inbound.inbox(self.state, None, mock.Mock(side_effect=AssertionError('signed in itself')))

    def test_the_tested_servers_are_used_only_for_the_address_they_were_tested_with(self):
        self.me(OWN)
        self.state['profile']['servers'] = {'for': OWN, 'imap': 'in.small-isp.example', 'smtp': 'out.small-isp.example', 'port': 465}
        storage.save(self.state)
        self.me(GMAIL)
        self.assertEqual(outbound.smtp_host(self.state['profile']), 'smtp.gmail.com')


class ServerOfYourOwnTests(FlowCase):
    """Its ports, encryption, sign-in name and certificate, asked for in setup and used from then on."""
    ANSWERS = ('mail.small-isp.example', '1143', 'none', 'starttls', '', '1465', 'ssl', 'averyx', 'missing.pem', '')

    def test_they_are_asked_for_tested_and_saved(self):
        self.me(OWN)
        said = self.set_up(OWN, '1', 'n', 'y', *self.ANSWERS, 'pass word')
        want = {'imap_port': 1143, 'imap_security': 'starttls', 'smtp_port': 1465, 'smtp_security': 'ssl', 'user': 'averyx'}
        self.assertIn('never signs in without encryption', said)
        self.assertIn('cannot be used as a certificate', said)
        self.assertEqual((self.result, self.saved['main']), ('direct', 'pass word'), 'a space that is part of a password stays')
        self.assertEqual(self.tested, [('mail.small-isp.example', 'averyx', 'pass word'), ('smtp.small-isp.example', 'averyx', 'pass word')])
        self.assertEqual(self.owns, [want, want])
        self.assertEqual(outbound.own_settings(self.state['profile']), want)
        self.assertEqual(self.state['profile']['servers']['port'], 1465)
        # Set up again: what was saved is what Enter keeps, and "no" goes back to the usual settings.
        self.set_up(OWN, '1', '', '', '', '', '', '', '', '', '', 'n')
        self.assertEqual(outbound.own_settings(self.state['profile']), want)
        self.set_up(OWN, '1', 'n', 'n')
        self.assertEqual(outbound.own_settings(self.state['profile']), {})

    def test_one_of_your_other_addresses(self):
        self.me(GMAIL, OWN)
        self.set_up(OWN, '1', 'n', 'y', 'nas', '143', '', '', '', SECRET)
        reader = self.state['readers'][OWN]
        self.assertEqual((reader['host'], reader['own']), ('nas', {'imap_port': 143, 'imap_security': 'starttls'}))
        self.assertEqual(self.owns, [reader['own']], 'nothing is sent from it, so no sending server is asked for')

    def test_after_a_failed_test_what_you_typed_is_the_suggestion(self):
        self.me(OWN)
        self.refuse.add('mail.small-isp.example')
        self.set_up(OWN, '1', 'n', 'y', *self.ANSWERS, SECRET, '3', 'mail2.small-isp.example', '', '', '', '', '', '', '', '')
        self.assertEqual((self.result, self.state['profile']['servers']['imap']), ('direct', 'mail2.small-isp.example'))
        self.assertEqual(outbound.own_settings(self.state['profile'])['imap_port'], 1143)

    def test_a_big_provider_is_never_asked_about(self):
        self.me(GMAIL, YAHOO)
        self.set_up(GMAIL, '1', SECRET)
        self.set_up(YAHOO, '1', SECRET)
        self.assertFalse([question for question in self.asked if 'settings of its own' in question])


class SendingTestTests(FdbCase):
    def test_the_other_usual_port_is_tried_and_a_refused_password_is_not_tried_twice(self):
        tried = []

        @contextlib.contextmanager
        def signed_out(host, port):
            tried.append(port)
            if port == 587:
                raise OSError('timed out')
            yield server
        server = mock.Mock()
        with mock.patch.object(outbound, 'signed_out', signed_out):
            self.assertEqual(outbound.test_login('smtp.small-isp.example', None, OWN, SECRET), 465)
            server.login.side_effect = smtplib.SMTPAuthenticationError(535, b'no')
            tried.clear()
            with self.assertRaisesRegex(errors.Oops, 'refused the app password'):
                outbound.test_login('smtp.small-isp.example', 465, OWN, SECRET)
        self.assertEqual(tried, [465])
        server.send_message.assert_not_called()


class CommandTests(FlowCase):
    def test_mailbox_shows_the_two_choices_and_changes_one(self):
        self.me(GMAIL, YAHOO)
        said = self.go(lambda: cli.main(['mailbox']))
        self.assertIn('App Password (default) or Mozilla Thunderbird Add-on\n', said)
        self.assertIn('App Password or Mozilla Thunderbird Add-on (default)\n', said)
        self.go(lambda: cli.main(['mailbox', YAHOO, 'app-password']), SECRET)
        self.assertEqual((self.result, mailboxes.reached(self.state, YAHOO)), (0, 'direct'))
        self.assertIn('To finish, once:', self.go(lambda: cli.main(['mailbox', YAHOO, 'thunderbird'])))
        self.assertEqual(mailboxes.reached(self.state, YAHOO), 'thunderbird')

    def test_readers_add_takes_a_server_you_name(self):
        self.me(GMAIL, OWN)
        self.go(lambda: cli.main(['readers', 'add', OWN, '--server', 'in.small-isp.example']), '', SECRET)
        self.assertEqual(self.state['readers'][OWN]['host'], 'in.small-isp.example')
        self.go(lambda: cli.main(['readers', 'remove', OWN]))
        self.assertEqual(mailboxes.reached(self.state, OWN), 'none')

    def test_setup_offers_both_ways_for_every_address(self):
        self.me(GMAIL, OUTLOOK)
        said = self.go(install.other_addresses, 'y', '')
        self.assertIn('Mozilla Thunderbird Add-on (default)', said)
        self.assertEqual(mailboxes.reached(self.state, OUTLOOK), 'thunderbird')

    def test_edit_my_details_asks_about_each_new_address(self):
        self.me(GMAIL, OUTLOOK)
        mailsetup.NEW[:] = [OUTLOOK]
        self.saved['main'] = 'abcd'
        self.assertIn('To finish, once:', self.go(mailsetup.follow_up, 'y', '2', ''))
        self.assertEqual(mailsetup.NEW, [])


    def test_setup_goes_over_the_email_settings_you_have(self):
        self.me(GMAIL, OUTLOOK)
        self.state['routes'] = {OUTLOOK: 'thunderbird'}
        self.saved['main'] = 'abcd'
        storage.save(self.state)
        said = self.go(mailsetup.follow_up, '')  # Enter: all stays as it is
        self.assertIn(GMAIL + ': sends and reads with an app password', said)
        self.assertIn(OUTLOOK + ': through Thunderbird', said)
        self.assertEqual(self.tested, [])
        self.go(mailsetup.follow_up, 'y', '', '', 'n')  # yes: Gmail keeps its way and password, the other is not read any more
        self.assertEqual(self.saved['main'], 'abcd')
        self.assertEqual(mailboxes.reached(self.state, OUTLOOK), 'none')


class DashboardTests(FlowCase):
    def test_every_address_is_listed_with_both_labelled_choices(self):
        self.me(GMAIL, OUTLOOK + ',' + OWN)
        rows = dashboard.mail_panel(self.state)
        self.assertEqual([r['address'] for r in rows], [GMAIL, OUTLOOK, OWN])
        self.assertEqual([r['how'] for r in rows], ['direct', 'thunderbird', 'none'])
        self.assertEqual(rows[0]['choices'], mailboxes.choices(GMAIL))
        self.assertEqual(rows[2]['usual'], 'thunderbird')
        self.assertIn('No app password', rows[0]['problem'])

    def test_thunderbird_is_one_press_and_an_app_password_never_goes_on_the_command_line(self):
        self.me(GMAIL, OWN)
        self.assertEqual(dashboard.arguments('mailbox', {'address': OWN, 'how': 'thunderbird'}), ['mailbox', OWN, 'thunderbird'])
        for given in ({'address': OWN, 'how': 'direct'}, {'address': '--help', 'how': 'thunderbird'}, {'how': 'thunderbird'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('mailbox', given)
        self.assertEqual(dashboard.arguments('mail-password', {'address': GMAIL, 'password': SECRET}), ['mail-password'])
        with self.assertRaises(errors.Oops):
            dashboard.open_window('mailbox')  # it is typed on the page now
        seen = {}

        def runner(line, **options):
            seen.update(options, line=line)
            return mock.Mock(stdout='It works.', returncode=0)
        with mock.patch.object(winsys, 'LOADED', 'the saved one'), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'the saved one'}), mock.patch.object(dashboard, 'take_up_password'):
            said = dashboard.run('mail-password', {'address': GMAIL, 'password': SECRET, 'more': 'x'}, runner)
        self.assertNotIn(SECRET, ' '.join(seen['line']) + str(said))
        self.assertEqual(json.loads(seen['input']), {'address': GMAIL, 'password': SECRET})
        self.assertNotIn('FDB_SMTP_PASS', seen['env'], 'the one saved before is not taken for a setting of yours')
        for bad in ({}, {'address': GMAIL, 'password': 5}, {'address': GMAIL, 'password': 'x' * 501}, {'address': GMAIL, 'servers': 'x'}):
            with self.assertRaises(errors.Oops):
                dashboard.password_given(bad)

    def test_a_password_saved_while_the_dashboard_is_open_is_taken_up(self):
        with mock.patch.object(winsys, 'LOADED', None):
            for saved in ('first', 'second'):
                self.saved['main'] = saved
                winsys.with_saved_password()
                self.assertEqual(os.environ['FDB_SMTP_PASS'], saved)
            self.saved.clear()
            winsys.with_saved_password()
            self.assertNotIn('FDB_SMTP_PASS', os.environ)
            os.environ['FDB_SMTP_PASS'] = 'set by you'
            self.saved['main'] = 'third'
            winsys.with_saved_password()
            self.assertEqual(os.environ['FDB_SMTP_PASS'], 'set by you')

    def test_the_password_of_the_address_that_sent_before_is_never_used(self):
        self.person()
        self.saved['main'] = 'the old one'
        self.state['password_for'] = 'earlier@' + 'example.net'
        storage.save(self.state)
        with mock.patch.object(winsys, 'LOADED', None):
            winsys.with_saved_password()
            self.assertNotIn('FDB_SMTP_PASS', os.environ)
            with self.assertRaisesRegex(errors.Oops, 'went out from before'):
                dashboard.run('send', {})
            self.state['password_for'] = self.state['profile']['email'].lower()
            storage.save(self.state)
            winsys.with_saved_password()
            self.assertEqual(os.environ['FDB_SMTP_PASS'], 'the old one')

    def test_mailbox_with_no_address_yet_says_to_set_up_first(self):
        with self.assertRaises(errors.Oops):
            commands.do_mailbox(None)


class TypedOnThePageTests(FlowCase):
    SERVERS = {'imap': 'Mail.Small-ISP.example', 'imap_port': '1143', 'imap_security': 'starttls', 'smtp': 'mail.small-isp.example', 'smtp_port': '1465', 'smtp_security': 'ssl', 'user': 'averyx'}

    def typed(self, address, password=SECRET, **more):
        return self.go(lambda: mailsetup.save_typed({'address': address, 'password': password, **more}))

    def refused(self, said, *given, **more):
        with self.assertRaisesRegex(errors.Oops, said):
            self.typed(*given, **more)

    def settings(self, address):
        return mailsetup.page_settings(self.state, address)

    def test_a_password_that_works_is_saved(self):
        self.me(GMAIL, YAHOO)
        self.assertIn('sends your letters', self.typed(GMAIL, 'abcd efgh ijkl mnop'))
        self.assertEqual((self.saved['main'], mailboxes.reached(self.state, GMAIL)), (SECRET, 'direct'))
        self.assertIn('Nothing is ever sent from it', self.typed(YAHOO, 'another'))
        self.assertEqual((self.saved[YAHOO], self.saved['main'], self.state['readers'][YAHOO]['host']), ('another', SECRET, 'imap.mail.yahoo.com'))
        self.assertEqual((self.settings(YAHOO)['saved'], self.settings(GMAIL)['saved']), (True, True))
        self.assertNotIn(SECRET, json.dumps(dashboard.mail_panel(self.state)), 'the page is never given one back')

    def test_one_that_fails_changes_nothing(self):
        self.me(GMAIL)
        self.typed(GMAIL)
        self.refuse.add('wrong')
        self.refused('did not work, so nothing was changed.*said no', GMAIL, 'wrong')
        self.assertEqual(self.saved['main'], SECRET)

    def test_an_empty_password_means_the_saved_one(self):
        self.me(GMAIL)
        self.refused('Type the password first', GMAIL, '')
        self.typed(GMAIL)
        self.assertIn('It works', self.typed(GMAIL, ''))
        self.assertEqual(self.tested[-1][2], SECRET)

    def test_only_your_own_addresses_that_can_be_reached(self):
        self.me(GMAIL, 'avery@' + 'hey.com')
        self.refused('not one of your addresses', OWN)
        self.refused('lets no other mail program in', 'avery@' + 'hey.com')
        self.assertEqual(self.tested, [])

    def test_a_server_of_your_own(self):
        self.me(OWN)
        self.refused('does not know the mail server of small-isp.example', OWN)
        self.directory.assert_not_called()
        self.typed(OWN, servers=self.SERVERS)
        own = {'imap_port': 1143, 'imap_security': 'starttls', 'smtp_port': 1465, 'smtp_security': 'ssl', 'user': 'averyx'}
        self.assertEqual(self.state['profile']['servers'], {'for': OWN, 'imap': 'mail.small-isp.example', 'smtp': 'mail.small-isp.example', 'port': 1465, 'own': own})
        self.assertEqual({k: self.settings(OWN)[k] for k in own}, own)
        self.typed(OWN, 'a newer one')
        self.assertEqual((self.saved['main'], self.state['profile']['servers']['own']), ('a newer one', own), 'the settings stay when only the password is new')

    def test_the_settings_of_another_address_ask_nothing_about_sending(self):
        self.me(GMAIL, OWN)
        self.typed(OWN, servers={k: v for k, v in self.SERVERS.items() if not k.startswith('smtp')})
        self.assertEqual(self.state['readers'][OWN]['own'], {'imap_port': 1143, 'imap_security': 'starttls', 'user': 'averyx'})
        self.assertNotIn('smtp', self.settings(OWN))

    def test_settings_that_cannot_be_right_are_refused(self):
        self.me(OWN)
        for key, value, said in (('imap', 'not a host', 'Reading'), ('smtp', '', 'Sending'), ('imap_port', '0', 'port'), ('smtp_port', 'x', 'port'), ('imap_security', 'none', 'never signs in without'),
                                 ('certificate', '***', 'could not be read'), ('certificate', 'bm90IG9uZQ==', 'cannot be used')):
            self.refused(said, OWN, servers={**self.SERVERS, key: value})
        self.assertEqual((self.tested, self.saved), ([], {}))

    def test_a_certificate_is_kept_until_you_stop_using_it(self):
        self.me(OWN)
        with mock.patch.object(outbound, 'certificate_text', return_value='THE CERTIFICATE'):
            self.typed(OWN, servers={**self.SERVERS, 'certificate': 'eA=='})
        self.assertTrue(self.settings(OWN)['certificate'])
        self.typed(OWN, servers=self.SERVERS)
        self.assertEqual(self.owns[-1]['certificate'], 'THE CERTIFICATE')
        self.typed(OWN, servers={**self.SERVERS, 'no_certificate': True})
        self.assertFalse(self.settings(OWN)['certificate'])

    def test_servers_are_looked_up_only_when_you_ask(self):
        self.me(OWN)
        self.directory.return_value = {'imap': 'in.small-isp.example', 'smtp': 'out.small-isp.example', 'port': 465}
        self.typed(OWN, lookup=True)
        self.directory.assert_called_once_with('small-isp.example')
        self.assertEqual(self.state['profile']['servers']['smtp'], 'out.small-isp.example')

    def test_servers_named_in_the_settings_file_are_not_changed_here(self):
        self.me(OWN)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'mail.small-isp.example', 'FDB_SMTP_HOST': 'mail.small-isp.example'}):
            self.assertTrue(self.settings(OWN)['fixed'])
            self.refused('settings file names', OWN, servers=self.SERVERS)
            self.assertIn('It works', self.typed(OWN))

    def test_the_page_hides_the_password_until_you_ask(self):
        self.assertIn("type:'password',autocomplete:'new-password'", dashboard.PAGE)
        self.assertIn('Show password', dashboard.PAGE)

    def test_the_version_is_on_the_page(self):
        self.me(GMAIL)
        self.assertEqual(dashboard.snapshot()['update']['version'], VERSION)
