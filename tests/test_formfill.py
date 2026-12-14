"""The form helper: what it fills in, what it leaves for you, and how it records a form you submitted. No browser."""

from fuck_data_brokers import formfill, records

from .support import FdbCase


PROFILE = {'name': 'Avery Quinn Example', 'email': 'avery@example.com', 'email2': 'aq@example.org', 'city': 'Springfield', 'region': 'Ohio', 'country': 'United States', 'place': 'ohio'}


def field(i, label, tag='input', type='text', required=False, group='', options=(), name='', filled=False):
    return {'i': i, 'tag': tag, 'type': type, 'label': label, 'group': group, 'required': required, 'options': list(options), 'name': name, 'filled': filled}


class PlanTest(FdbCase):
    def steps(self, fields, profile=PROFILE):
        steps, left = formfill.plan(fields, profile, 'the letter')
        return {s['i']: s for s in steps}, left

    def test_fills_only_what_a_letter_gives(self):
        got, left = self.steps([field(0, 'First Name'), field(1, 'Last Name'), field(2, 'Email address', type='email'), field(3, 'City'),
                                field(4, 'State', tag='select', options=['Select...', 'Ohio', 'Oregon']), field(5, 'Country', tag='select', options=['Canada', 'United States'])])
        self.assertEqual((got[0]['value'], got[1]['value'], got[2]['value'], got[3]['value']), ('Avery', 'Example', 'avery@example.com', 'Springfield'))
        self.assertEqual((got[4]['option'], got[5]['option']), (1, 1))
        self.assertEqual(left, [])

    def test_never_fills_what_the_letter_never_gave(self):
        got, left = self.steps([field(0, 'Phone number', required=True), field(1, 'Street address', required=True), field(2, 'Date of birth', required=True),
                                field(3, 'Upload your ID', type='file', required=True), field(4, 'Zip code')])
        self.assertTrue(all(step.get('mark') for step in got.values()))
        self.assertNotIn(4, got)  # optional and not ours to fill: left alone, not even pointed out
        self.assertEqual(len(left), 4)
        self.assertIn('phone number', left[0])

    def test_picks_deletion_and_opt_out_and_myself(self):
        got, left = self.steps([field(0, 'Delete my personal information', type='checkbox', group='What would you like to do?'),
                                field(1, 'Access my personal information', type='checkbox', group='What would you like to do?'),
                                field(2, 'Do not sell or share my personal information', type='checkbox', group='What would you like to do?'),
                                field(3, 'Myself', type='radio', group='Who are you submitting for?'),
                                field(4, 'Someone else, as their authorized agent', type='radio', group='Who are you submitting for?'),
                                field(5, 'Request type', tag='select', options=['Choose', 'Know what you hold', 'Delete my data'])])
        self.assertEqual((got[0]['check'], got[2]['check'], got[3]['check'], got[5]['option']), (True, True, True, 2))
        self.assertNotIn(1, got)
        self.assertNotIn(4, got)
        self.assertEqual(left, [])

    def test_a_sworn_statement_is_yours_to_tick(self):
        got, left = self.steps([field(0, 'I declare under penalty of perjury that I am the consumer', type='checkbox', required=True)])
        self.assertTrue(got[0]['mark'])
        self.assertIn('yourself', left[0])

    def test_request_text_goes_in_the_details_box(self):
        got, _ = self.steps([field(0, 'Additional details', tag='textarea'), field(1, 'Company name', required=True)])
        self.assertEqual(got[0]['value'], 'the letter')
        self.assertTrue(got[1]['mark'])

    def test_a_filled_field_is_left_as_you_typed_it(self):
        got, _ = self.steps([field(0, 'Email', type='email', filled=True)])
        self.assertNotIn(0, got)

    def test_reply_only_mailbox_is_not_given_as_the_lookup_address(self):
        got, _ = self.steps([field(0, 'Email', type='email')], dict(PROFILE, reply_only=True))
        self.assertEqual(got[0]['value'], 'aq@example.org')


class NameTest(FdbCase):
    def test_middle_names_are_left_out(self):
        self.assertEqual(formfill.name_parts('Avery Quinn Example'), ('Avery', 'Quinn', 'Example'))
        self.assertEqual(formfill.name_parts('Avery Quinn Lee Example'), ('Avery', 'Quinn Lee', 'Example'))
        self.assertEqual(formfill.name_parts('Avery Example'), ('Avery', '', 'Example'))
        self.assertEqual(formfill.name_parts('Avery'), ('Avery', '', 'Avery'))

    def test_surname_particles_and_endings_stay_with_the_surname(self):
        self.assertEqual(formfill.name_parts('Avery Quinn van der Berg'), ('Avery', 'Quinn', 'van der Berg'))
        self.assertEqual(formfill.name_parts('Avery Quinn Example Jr.'), ('Avery', 'Quinn', 'Example Jr.'))

    def test_family_name_and_email_are_not_mistaken_for_a_middle_initial(self):
        steps, _ = formfill.plan([field(0, 'Family name', required=True), field(1, 'Email', required=True), field(2, 'M.I.', required=True)], PROFILE, 'x')
        self.assertEqual([s.get('value') for s in steps], ['Example', 'avery@example.com', 'Q'])

    def test_a_middle_name_box_gets_the_middle_name(self):
        steps, left = formfill.plan([field(0, 'First name'), field(1, 'Middle name'), field(2, 'Last name'), field(3, 'M.I.', required=True)], PROFILE, 'x')
        self.assertEqual([s['value'] for s in steps], ['Avery', 'Quinn', 'Example', 'Q'])
        self.assertEqual(left, [])

    def test_no_middle_name_leaves_its_box_empty(self):
        steps, left = formfill.plan([field(0, 'Middle name')], dict(PROFILE, name='Avery Example'), 'x')
        self.assertEqual((steps, left), ([], []))


class FakeWindow:
    """A window whose page has one email field; it records what it was asked to do."""
    pages = []

    def __init__(self, show=False, profile=None):
        self.applied = []

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def open(self, url):
        FakeWindow.pages.append(url)
        return True

    def read_fields(self, settle=0):
        return {'url': FakeWindow.pages[-1], 'fields': [field(0, 'Email', type='email')], 'captcha': True, 'frames': 0}

    def run(self, expression, wait=15):
        if expression.startswith(formfill.APPLY):
            self.applied.append(expression)
            return 1
        return '{"text": "Thank you, your request has been received."}'


class FillFormsTest(FdbCase):
    def form_broker(self, state, website):
        state['brokers']['formonly'] = {'name': 'Form Only Data', 'email': '', 'website': website, 'rights_url': website.rstrip('/') + '/privacy'}

    def test_submitted_form_is_recorded_and_its_clock_starts(self):
        self.person()
        state = self.state
        self.form_broker(state, 'https://formonly.example')
        answers = iter(['d'])
        done = formfill.fill_forms(state, 5, 'Form Only', ask=lambda prompt: next(answers), window_class=FakeWindow)
        self.assertEqual(len(done), 1)
        request = state['requests'][done[0]]
        self.assertEqual(request['state'], 'sent')
        self.assertTrue(request['due_at'])

    def test_skip_and_quit_record_nothing(self):
        self.person()
        state = self.state
        self.form_broker(state, 'https://formonly.example')
        for answer in ('s', 'q'):
            answers = iter([answer])
            self.assertEqual(formfill.fill_forms(state, 5, 'Form Only', ask=lambda prompt: next(answers), window_class=FakeWindow), [])
        self.assertTrue(state['requests'] and all(records.form_waiting(r) for r in state['requests'].values()))

    def test_details_are_not_filled_on_a_strangers_site_unless_you_say_so(self):
        self.person()
        state = self.state
        self.form_broker(state, 'https://formonly.example')
        asked = []
        window = FakeWindow()
        window.pages.append('https://elsewhere.example/form')
        lines = formfill.fill_page(window, state, {'broker': 'formonly', 'body': 'x', 'form_url': ''}, ask=lambda prompt: asked.append(prompt) or 'n')
        self.assertTrue(asked)
        self.assertEqual(window.applied, [])
        self.assertIn('Nothing was filled in', lines[0])
