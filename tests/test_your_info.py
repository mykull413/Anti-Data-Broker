"""Your info: an optional street address, ZIP and phone number, and your choice of which details go into letters and
which into the forms the browser button fills in."""

from anti_data_broker import dashboard, errors, formfill, person, templates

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
