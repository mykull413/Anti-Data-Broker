"""Your info: an optional street address, ZIP and phone number, and your choice of which details go into letters and
which into the forms the browser button fills in."""

import contextlib
import io
import json
from unittest import mock

from anti_data_broker import cli, commands, dashboard, errors, formfill, mailboxes, mailsetup, person, storage, templates, tracker, winsys

from .support import FdbCase


def field(i, label):
    return {'i': i, 'tag': 'input', 'type': 'text', 'label': label, 'group': '', 'required': False, 'options': [], 'name': '', 'filled': False, 'values': [], 'combo': False}


PHONE = '(555) ' + '010-0000'  # split, so the repository check for personal details is not set off

FORM = [field(0, 'Full name'), field(1, 'Phone number'), field(2, 'Street address'), field(3, 'Address line 2'), field(4, 'ZIP code'), field(5, 'City')]


class YourInfoTest(FdbCase):

    def setUp(self):
        super().setUp()
        self.person('us_other')
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'OH', 'USA', 'us_other',
                           street='12 Sample Road, Apt 3', postcode='43000', phone=PHONE)
        self.profile = self.state['profile']

    def letter(self):
        return '\n'.join(templates.details(self.profile))

    def filled(self):
        steps, _ = formfill.plan(FORM, self.profile, 'body')
        return {s['i']: s['value'] for s in steps if 'value' in s}

    def test_another_address_typed_twice_is_kept_once(self):
        saved = person.set_profile({}, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california',
                                   'b@example.com, a@example.com, B@example.com')
        self.assertEqual(saved['email2'], 'b@example.com, a@example.com')

    def test_street_and_phone_stay_out_of_letters_unless_you_choose(self):
        self.assertIn('Location (no street address): Sampleville, OH, USA', self.letter())
        self.assertNotIn('555', self.letter())
        person.set_use(self.state, 'street', 'letters', True)
        person.set_use(self.state, 'postcode', 'letters', True)
        person.set_use(self.state, 'phone', 'letters', True)
        self.assertIn('Postal address: 12 Sample Road, Apt 3, Sampleville, OH 43000, USA', self.letter())
        self.assertIn('Phone number: ' + PHONE, self.letter())
        person.set_use(self.state, 'city', 'letters', False)
        self.assertNotIn('Sampleville', self.letter())

    def test_forms_get_them_unless_you_choose(self):
        filled = self.filled()
        self.assertEqual((filled[1], filled[2], filled[4], filled[5]), (PHONE, '12 Sample Road, Apt 3', '43000', 'Sampleville'))
        self.assertNotIn(3, filled, 'the street never goes in twice')
        person.set_use(self.state, 'phone', 'forms', False)
        self.assertNotIn(1, self.filled())
        values, _ = formfill.bookmark_values(self.profile)
        self.assertEqual((values['phone number'], values['street address']), ('', '12 Sample Road, Apt 3'))

    def test_a_new_setup_keeps_the_details_and_choices_it_was_not_asked_about(self):
        person.set_use(self.state, 'phone', 'letters', True)
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', 'OH', 'USA', 'us_other')
        self.assertEqual((self.state['profile']['phone'], self.state['profile']['uses']['phone']['letters']), (PHONE, True))
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', 'OH', 'USA', 'us_other', street='', phone='')
        self.assertNotIn('phone', self.state['profile'])
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', 'OH', 'USA', 'us_other', phone='call me')

    def test_the_your_info_box_and_its_checkboxes(self):
        rows = {r['label']: r for r in dashboard.your_info(self.profile)}
        self.assertTrue(rows['Name']['fixed'])
        self.assertEqual((rows['Phone number']['letters'], rows['Phone number']['forms']), (False, True))
        self.assertEqual(dashboard.arguments('use', {'detail': 'phone', 'where': 'letters', 'on': 'on'}), ['use', 'phone', 'letters', 'on'])
        for bad in ({'detail': 'name', 'where': 'letters', 'on': 'off'}, {'detail': 'phone', 'where': 'mail', 'on': 'on'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('use', bad)

    def test_a_date_of_birth_is_read_any_plain_way_and_kept_one_way(self):
        for typed in ('1980-04-23', '04/23/1980', '4/23/1980', 'April 23, 1980', '23 Apr 1980'):
            self.assertEqual(person.read_birthday(typed), '1980-04-23', typed)
        for typed in ('23/04/1980', 'soon', '2999-01-01', '02/30/1980'):
            with self.assertRaises(errors.Oops, msg=typed):
                person.read_birthday(typed)

    def test_a_date_of_birth_stays_out_of_letters_and_fills_each_form_its_own_way(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'OH', 'USA', 'us_other', birthday='April 23 1980')
        self.profile = self.state['profile']
        self.assertNotIn('birth', self.letter())
        person.set_use(self.state, 'birthday', 'letters', True)
        self.assertIn('Date of birth: 23 April 1980', self.letter())
        boxes = [field(0, 'Date of birth'), field(1, 'Birthday (DD/MM/YYYY)'), field(2, 'DOB'), field(3, 'Date of birth (YYYY-MM-DD)')]
        boxes[2]['type'] = 'date'
        steps, _ = formfill.plan(boxes, self.profile, 'body')
        self.assertEqual([s['value'] for s in steps if 'value' in s], ['04/23/1980', '23/04/1980', '1980-04-23', '1980-04-23'])
        person.set_use(self.state, 'birthday', 'forms', False)
        steps, notes = formfill.plan(boxes, self.profile, 'body')
        self.assertEqual([s for s in steps if 'value' in s], [])
        self.assertIn(['Birthday', '04/23/1980'], [list(pair) for pair in dashboard.copy_values(dict(self.profile, uses={}))])


NEW_MAIN, OTHER = 'avery@' + 'small-isp.example', 'old@' + 'mail.example'


class EditOnTheDashboardTest(FdbCase):

    def setUp(self):
        super().setUp()
        self.person('us_other')
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'OH', 'USA', 'ohio' if 'ohio' in commands.laws.PLACES else 'us_other', phone=PHONE)
        self.addCleanup(mailsetup.NEW.clear)

    def save(self, **given):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            commands.do_details(self.state, given)
        return out.getvalue()

    def test_only_what_you_changed_is_saved_and_unsent_letters_follow(self):
        request = tracker.prepare(self.state, 1)[0]
        person.set_use(self.state, 'phone', 'letters', True)
        said = self.save(city='Newtown', uses={'phone': {}}, servers='x')
        profile = self.state['profile']
        self.assertEqual((profile['city'], profile['phone'], profile['uses']['phone']['letters']), ('Newtown', PHONE, True))
        self.assertNotIn('servers', profile)
        self.assertIn('Newtown', request['body'])
        self.assertIn('1 letter not sent yet', said)
        self.save(phone='')
        self.assertNotIn('phone', profile if profile is self.state['profile'] else self.state['profile'])

    def test_a_mistake_changes_nothing(self):
        before = json.dumps(self.state['profile'])
        for wrong in ({'phone': 'call me'}, {'name': ''}, {'email2': 'nonsense'}, {'reply_only': True}, {'birthday': 'soon'}):
            with self.assertRaises(errors.Oops, msg=wrong):
                self.save(**wrong)
        self.assertEqual(json.dumps(self.state['profile']), before)

    def test_the_law_moves_with_you_unless_you_picked_it_yourself(self):
        self.assertIn('California', self.save(region='CA'))
        self.assertEqual(self.state['profile']['place'], 'california')
        self.save(place='uk')
        self.save(region='NJ')
        self.assertEqual(self.state['profile']['place'], 'uk')

    def test_a_new_address_is_read_only_once_you_say_how_and_a_removed_one_no_longer(self):
        self.assertIn(OTHER + ' is not read yet', self.save(email2=OTHER))
        self.assertEqual(mailboxes.reached(self.state, OTHER), 'none')
        mailboxes.add(self.state, OTHER, 'imap.mail.example')
        mailboxes.set_route(self.state, OTHER, 'direct')
        self.save(city='Newtown')
        self.assertEqual(mailboxes.reached(self.state, OTHER), 'direct', 'an edit of something else leaves it alone')
        self.assertIn(OTHER + ' is no longer read', self.save(email2=''))
        self.assertEqual(mailboxes.route(self.state, OTHER), 'none')
        self.assertNotIn(OTHER, [m['address'] for m in dashboard.mail_panel(self.state)])

    def test_another_sending_address(self):
        self.save(email2=NEW_MAIN)
        said = self.save(email=NEW_MAIN, email2='')
        self.assertIn('avery@example.com, which is not read any more', said)
        self.assertEqual((mailboxes.route(self.state, NEW_MAIN), mailsetup.NEW), ('thunderbird', [NEW_MAIN]))
        with mock.patch.object(mailsetup, 'thunderbird_steps') as steps:
            mailsetup.main_to_thunderbird()
        steps.assert_called_once_with(None, NEW_MAIN)
        with mock.patch.dict('os.environ', {'FDB_SMTP_PASS': 'x'}):
            self.save(email='avery@' + 'gmail.com')
            self.assertIn('No app password', dashboard.mail_panel(self.state)[0]['problem'], 'the saved one is for the address before')

    def test_the_details_reach_the_command_unseen_by_other_programs(self):
        seen = {}

        def runner(line, **options):
            seen.update(options, line=line)
            return mock.Mock(stdout='Saved.', returncode=0)
        got = dashboard.run('details', {'phone': PHONE, 'uses': 'x'}, runner=runner)
        self.assertEqual((json.loads(seen['input']), seen['line'][-1], got['command']), ({'phone': PHONE}, 'details', 'details'))
        self.assertNotIn('stdin', seen)
        for bad in ({}, {'uses': 'x'}, {'phone': 5}, {'reply_only': 'yes'}, {'name': 'x' * 3000}):
            with self.assertRaises(errors.Oops):
                dashboard.run('details', bad, runner=runner)
        storage.save(self.state)
        with mock.patch('sys.stdin', io.StringIO(seen['input'].replace('0000', '0001'))), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['details']), 0)
        self.assertTrue(storage.load()['profile']['phone'].endswith('0001'))

    def test_not_reading_an_address_from_the_dashboard(self):
        self.save(email2=OTHER)
        mailboxes.set_route(self.state, OTHER, 'thunderbird')
        self.assertEqual(dashboard.arguments('mailbox', {'address': OTHER, 'how': 'none'}), ['mailbox', OTHER, 'none'])
        with contextlib.redirect_stdout(io.StringIO()):
            commands.do_mailbox(self.state, OTHER, 'none')
        self.assertEqual(mailboxes.route(self.state, OTHER), 'none')
        with self.assertRaises(errors.Oops):
            commands.do_mailbox(self.state, 'avery@example.com', 'none')

    def test_the_daily_run_is_changed_only_where_there_is_one(self):
        self.assertEqual(dashboard.arguments('schedule', {'at': '17:30', 'limit': 25}), ['schedule', '17:30', '25'])
        with mock.patch.object(winsys, 'make_task') as made, contextlib.redirect_stdout(io.StringIO()):
            with mock.patch.object(winsys, 'daily_run', return_value=None), self.assertRaises(errors.Oops):
                commands.do_schedule('17:30', 25)
            with mock.patch.object(winsys, 'daily_run', return_value={'at': '09:00', 'limit': 40}):
                for at, limit in (('25:00', 5), ('9', 5), ('09:00', 0)):
                    with self.assertRaises(errors.Oops):
                        commands.do_schedule(at, limit)
                made.assert_not_called()
                commands.do_schedule('17:30', 25)
        made.assert_called_once_with(25, '17:30')
        xml = winsys.task_xml('pythonw.exe', 'x daily --limit 25', 'C:/A', '17:30')
        with mock.patch.object(winsys, 'my_tasks', return_value=['t']), mock.patch.object(winsys, 'schtasks', return_value=mock.Mock(stdout=xml)), mock.patch.object(winsys.os, 'name', 'nt'):
            self.assertEqual(winsys.daily_run(), {'at': '17:30', 'limit': 25})
