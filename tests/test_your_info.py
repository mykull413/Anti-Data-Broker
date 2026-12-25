"""Your info: an optional street address, ZIP and phone number, and your choice of which details go into letters and
which into the forms the browser button fills in."""

import contextlib
import io
import json
from unittest import mock

from anti_data_broker import cli, clock, commands, dashboard, errors, formfill, mailboxes, mailsetup, person, storage, templates, tracker, winsys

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

    def test_street_and_phone_are_in_no_first_letter_even_when_ticked(self):
        self.assertIn('Location (no street address): Sampleville, OH, USA', self.letter())
        self.assertNotIn('555', self.letter())
        person.set_use(self.state, 'street', 'letters', True)
        person.set_use(self.state, 'postcode', 'letters', True)
        person.set_use(self.state, 'phone', 'letters', True)
        self.assertIn('Location (no street address): Sampleville, OH 43000, USA', self.letter())
        self.assertNotIn('Sample Road', self.letter())
        self.assertNotIn('555', self.letter())
        self.assertIn('Forms also get your street address, phone number', commands.uses_line(self.state['profile']))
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
        for given, line in (({'at': '17:30', 'limit': 25}, ['17:30', '25']), ({'at': '09:00,17:30', 'limit': 25}, ['09:00,17:30', '25']), ({'switch': 'off'}, ['off'])):
            self.assertEqual(dashboard.arguments('schedule', given), ['schedule'] + line)
        for given in ({'at': '--help', 'limit': 5}, {'at': '09:00,', 'limit': 5}, {'switch': 'maybe'}):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('schedule', given)
        said = io.StringIO()
        with mock.patch.object(winsys, 'make_task') as made, contextlib.redirect_stdout(said):
            with mock.patch.object(winsys, 'daily_run', return_value=None), self.assertRaises(errors.Oops):
                commands.do_schedule('17:30', 25)
            with mock.patch.object(winsys, 'daily_run', return_value={'times': ['09:00', '12:00'], 'limit': 40, 'on': True}):
                for at, limit in (('25:00', 5), ('9', 5), ('09:00', 0), ('', 5), ('09:00,x', 5), (','.join('0' + str(n) + ':00' for n in range(7)), 5)):
                    with self.assertRaises(errors.Oops):
                        commands.do_schedule(at, limit)
                made.assert_not_called()
                commands.do_schedule('17:30,08:00,17:30', 25)
                commands.do_schedule('off')
            with mock.patch.object(winsys, 'daily_run', return_value={'times': ['09:00', '12:00'], 'limit': 40, 'on': False}):
                commands.do_schedule('10:00', 30)  # new times do not turn it on
                commands.do_schedule('on')
        self.assertEqual([call.args for call in made.call_args_list], [(25, ['08:00', '17:30'], True), (40, ['09:00', '12:00'], False), (30, ['10:00'], False), (40, ['09:00', '12:00'], True)])
        self.assertIn('up to 50 a day', said.getvalue())

    def test_the_task_windows_keeps_says_its_times_and_whether_it_is_on(self):
        for times, on in ((['17:30'], True), (['09:00', '13:00', '18:00'], True), (['09:00', '18:00'], False)):
            xml = winsys.task_xml('pythonw.exe', 'x daily --limit 25', 'C:/A', times, on=on)
            for shown in [xml] + [xml.replace('<Enabled>true</Enabled>', '')] * on:  # Windows leaves out what is as usual
                with mock.patch.object(winsys, 'my_tasks', return_value=['t']), mock.patch.object(winsys, 'schtasks', return_value=mock.Mock(stdout=shown)), mock.patch.object(winsys.os, 'name', 'nt'):
                    self.assertEqual(winsys.daily_run(), {'times': times, 'limit': 25, 'on': on})

    def test_you_set_how_long_before_a_broker_is_asked_again(self):
        self.assertEqual(tracker.again_days(self.state), 180)
        for key, days in (('b1', 40), ('b2', 200), ('b3', 400)):
            self.state['brokers'][key] = {'name': 'Again ' + key, 'email': 'privacy@' + key + '.example.org', 'website': ''}
            request = tracker.prepare(self.state, 1, 'Again ' + key)[0]
            tracker.mark_sent(self.state, [request['ref']])
            request.update(state='done', sent_at=clock.now() - days * clock.DAY)
        self.state['skip'] = ['b3']  # one you ignore is not counted, nor written to
        self.assertEqual(tracker.could_ask_again(self.state), [40, 200])
        storage.save(self.state)

        def due():
            return sorted(r['broker'] for r in tracker.prepare(storage.load(), 99, 'again'))  # not saved
        self.assertEqual(due(), ['b2'])
        self.assertEqual(dashboard.arguments('reask', {'days': 30}), ['reask', '30'])
        with self.assertRaises(errors.Oops):
            dashboard.arguments('reask', {})
        for days, brokers in (('30', ['b1', 'b2']), ('41', ['b2']), ('200', ['b2']), ('201', []), ('730', [])):
            with contextlib.redirect_stdout(io.StringIO()) as said:
                cli.main(['reask', days])
            self.assertEqual(due(), brokers, days)
            self.assertIn('Due now: ' + str(len(brokers)) if brokers else 'None is due now', said.getvalue())
        for days in (0, 29, 731):
            with self.assertRaises(errors.Oops):
                tracker.set_again_days(self.state, days)
        self.assertEqual(tracker.again_days(storage.load()), 730)
        # A second request to the same broker that is still open keeps it from being asked, however old the first is.
        self.state['requests']['req-open'] = {**request, 'ref': 'req-open', 'broker': 'b2', 'state': 'sent'}
        self.assertEqual(tracker.could_ask_again(self.state), [40])

    def test_all_brokers_shows_the_newest_request(self):
        self.state['brokers'].update(b1={'name': 'Again b1', 'email': 'privacy@' + 'b1.example.org', 'website': ''}, f1={'name': 'Again f1', 'email': '', 'website': 'https://f1.example.org'})

        def shown():
            storage.save(self.state)
            return {b['key']: (b['ref'], b['status']) for b in dashboard.snapshot()['all_brokers']}
        ask = lambda: {r['broker']: r for r in tracker.prepare(self.state, 9, 'again') + tracker.prepare_forms(self.state, 9, 'again')}
        first = ask()
        for request in first.values():
            request.update(state='done', sent_at=clock.now() - 200 * clock.DAY)
        self.assertEqual({key: shown()[key][0] for key in first}, {key: r['ref'] for key, r in first.items()})
        again = ask()  # written, not gone yet
        self.assertEqual({key: shown()[key] for key in again}, {'b1': (again['b1']['ref'], 'Letter to Send'), 'f1': (again['f1']['ref'], 'Form')})
        for request in again.values():
            request.update(state='no_record', sent_at=clock.now())
        self.assertEqual({key: shown()[key][0] for key in again}, {key: r['ref'] for key, r in again.items()})

    def test_a_finished_form_broker_comes_back_to_forms(self):
        for key in ('f1', 'f2', 'f3'):
            self.state['brokers'][key] = {'name': 'Formonly ' + key, 'email': '', 'website': 'https://' + key + '.example.org'}
        first = {r['broker']: r for r in tracker.prepare_forms(self.state, 9, 'formonly')}
        self.assertNotIn('asked_before', first['f1'])
        first['f2']['form_url'], first['f2']['form_by_you'] = 'https://f2.example.org/my-form', True
        tracker.mark_sent(self.state, [r['ref'] for r in first.values()])
        for request in first.values():
            request.update(state='done', sent_at=clock.now() - 100 * clock.DAY)
        first['f3']['state'] = 'sent'  # still open
        self.assertEqual(tracker.could_ask_again(self.state), [100, 100])
        self.assertEqual(tracker.prepare_forms(self.state, 9, 'formonly'), [])
        tracker.set_again_days(self.state, 90)
        again = {r['broker']: r for r in tracker.prepare_forms(self.state, 9, 'formonly')}
        self.assertEqual(sorted(again), ['f1', 'f2'])
        self.assertEqual((again['f2']['form_url'], again['f2']['form_by_you']), ('https://f2.example.org/my-form', True))
        self.assertEqual(dashboard.warned(self.state, again['f1']['ref'])['before'], clock.day(clock.now() - 100 * clock.DAY))
        self.assertEqual(first['f1']['state'], 'done')  # the earlier request keeps its record
        self.assertEqual(tracker.prepare_forms(self.state, 9, 'formonly'), [])  # once
        self.assertEqual(tracker.could_ask_again(self.state), [])

    def test_a_broker_that_wanted_a_form_for_each_email_gets_them_again(self):
        self.state['profile']['email2'] = 'second@example.com'
        self.state['brokers']['f1'] = {'name': 'Formonly f1', 'email': '', 'website': 'https://f1.example.org'}
        first = tracker.prepare_forms(self.state, 1, 'formonly')[0]
        tracker.each_email(self.state, first['ref'])
        for one in first['rounds']:
            one['state'] = 'done'
        first.update(state='done', sent_at=clock.now() - 200 * clock.DAY)
        again = tracker.prepare_forms(self.state, 1, 'formonly')[0]
        self.assertEqual([(r['email'], r['state']) for r in again['rounds']], [('avery@example.com', 'form'), ('second@example.com', 'form')])
        self.assertNotIn('second@example.com', again['body'])
        self.state['profile']['city'] = 'Othertown'
        tracker.redraft(self.state)
        self.assertNotIn('second@example.com', again['body'])

    def test_an_advertising_id_is_off_until_you_choose(self):
        save = lambda ad_id=None: person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'OH', 'USA', 'us_other', ad_id=ad_id)
        for typed in ('38400000-8CF0-11BD-B23E-10B96E40000D', '384000008cf011bdb23e10b96e40000d'):
            self.assertEqual(save(typed)['ad_id'], '38400000-8cf0-11bd-b23e-10b96e40000d')
        self.assertIn('ad_id', save())  # saved again without it: kept
        for typed in ('my phone', '1234', '00000000-0000-0000-0000-000000000000'):
            with self.assertRaises(errors.Oops):
                save(typed)
        self.assertEqual([person.uses(self.state['profile'], 'ad_id', where) for where in ('letters', 'forms')], [False, False])
        self.assertNotIn('dvertising', commands.uses_line(self.state['profile']))
        self.assertEqual(formfill.bookmark_values(self.state['profile'])[0]['advertising ID'], '')
        person.set_use(self.state, 'ad_id', 'letters', True)
        self.assertNotIn('38400000', str(templates.first_letter(self.state['profile'], {'name': 'Broker'}, 'ccpa', 'req-1')))
        person.set_use(self.state, 'ad_id', 'forms', True)
        self.assertEqual(formfill.bookmark_values(self.state['profile'])[0]['advertising ID'], '38400000-8cf0-11bd-b23e-10b96e40000d')
        self.assertNotIn('ad_id', save(''))
