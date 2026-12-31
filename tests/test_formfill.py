"""The form helper: what it fills in, what it leaves for you, and how it records a form you submitted. No browser."""

import json
import re
import shutil
import subprocess

from anti_data_broker import formcheck, formfill, laws, records, replies, templates, tracker

from .support import FdbCase


PROFILE = {'name': 'Avery Quinn Example', 'email': 'avery@example.com', 'email2': 'aq@example.org', 'city': 'Springfield', 'region': 'Ohio', 'country': 'United States', 'place': 'ohio'}
# Letters go from a mailbox made only for these requests; brokers know the person by the other two.
REPLY_ONLY = dict(PROFILE, email='requests@example.net', email2='aq@example.org, avery@example.com', reply_only=True)


def field(i, label, tag='input', type='text', required=False, group='', options=(), name='', filled=False, values=(), combo=False):
    return {'i': i, 'tag': tag, 'type': type, 'label': label, 'group': group, 'required': required, 'options': list(options), 'name': name, 'filled': filled,
            'values': list(values), 'combo': combo}


class PlanTest(FdbCase):
    def steps(self, fields, profile=PROFILE):
        steps, left = formfill.plan(fields, profile, 'the letter')
        return {s['i']: s for s in steps}, left

    NOTED = [field(0, 'Date of Birth * (required if Street Address not provided)'), field(1, 'Street Address * (required if Date of Birth not provided)'),
             field(2, 'Phone (only needed if you have no email)'), field(3, 'City - optional when a ZIP code is given'), field(4, 'Required if applicable', name='email')]

    def test_a_note_on_when_a_box_is_needed_is_not_what_it_asks(self):
        got, _ = self.steps(self.NOTED, dict(PROFILE, street='12 Sample Road', phone='555-0100', birthday='1980-04-23'))
        self.assertEqual({i: s['value'] for i, s in got.items() if i < 4}, {0: '23/04/1980', 1: '12 Sample Road', 2: '555-0100', 3: PROFILE['city']})
        self.assertEqual(formcheck.asks_for('Street Address (required if Date of Birth not provided)'), 'street address')

    def test_your_main_address_is_never_the_additional_one(self):
        form = [field(0, 'Email', type='email'), field(1, 'Additional email', type='email'), field(2, 'Additional email 2', type='email')]
        got, _ = self.steps(form, REPLY_ONLY)
        self.assertEqual({i: s['value'] for i, s in got.items()}, {0: 'aq@example.org', 1: 'avery@example.com'})
        # The site already put an address in the email box: the extra boxes get only the others.
        for there, extra in (('aq@example.org', ['avery@example.com']), ('avery@example.com', []), ('requests@example.net', ['avery@example.com'])):
            standing = [dict(form[0], filled=True, holds=there)] + form[1:]
            self.assertEqual([s['value'] for s in self.steps(standing, REPLY_ONLY)[0].values()], extra, there)
            steps, _ = formfill.plan(form[1:], REPLY_ONLY, 'the letter', locked=[there])
            self.assertEqual([s['value'] for s in steps], extra, there + ' in a box you cannot change')
        # The extra box holds the main one, from an earlier press: the next in line takes its place. Any other address there stays.
        for holds, extra in (('aq@example.org', ['avery@example.com']), ('someone@example.com', [])):
            pressed = [dict(form[0], filled=True, holds='aq@example.org'), dict(form[1], filled=True, holds=holds)]
            self.assertEqual([s['value'] for s in self.steps(pressed, REPLY_ONLY)[0].values()], extra, holds)

    def test_an_address_that_is_not_where_you_live_never_gets_your_street(self):
        home = dict(PROFILE, street='12 Sample Road', uses={'street': {'forms': True}})
        labels = ['IP address', 'Your IP address (optional)', 'IPv4 Address', 'IP Addresses', 'IP', 'Website address', 'Web address of the page', 'MAC address']
        fields = [field(n, label) for n, label in enumerate(labels)] + [field(8, '', name='ip_address'), field(9, 'IP address', tag='textarea'), field(10, 'Street address'), field(11, 'Address')]
        got, left = self.both(fields, home)
        self.assertEqual({i: s['value'] for i, s in got.items() if 'value' in s}, {10: '12 Sample Road', 11: '12 Sample Road'})
        got, left = self.both([field(0, 'IP address', required=True)], home)
        self.assertIn('IP address', left[0], 'one they insist on is left for you to decide')

    def test_an_advertising_id_goes_in_its_own_box_only_when_ticked(self):
        mine = dict(PROFILE, phone='555 010 0199', ad_id='38400000-8cf0-11bd-b23e-10b96e40000d')
        labels = ['Mobile advertising ID', 'Mobile Ad ID (MAID)', 'IDFA / GAID', 'Device advertising identifier', 'Mobile Device ID', 'Advertising ID', 'mobileAdId']
        fields = [field(n, label) for n, label in enumerate(labels)] + [
            field(10, 'Mobile phone number'), field(11, 'Email address or advertising ID'), field(12, 'Describe your request, with your advertising ID if you know it', tag='textarea', type='textarea')]
        others = {10: '555 010 0199', 11: 'avery@example.com', 12: 'the letter'}
        got, left = self.steps(fields, mine)
        self.assertEqual({i: s['value'] for i, s in got.items()}, others)
        got, left = self.both(fields[:-1], dict(mine, uses={'ad_id': {'forms': True}}))
        self.assertEqual({i: s['value'] for i, s in got.items()}, {**dict.fromkeys(range(7), mine['ad_id']), 10: others[10], 11: others[11]})

    def test_fills_only_what_a_letter_gives(self):
        got, left = self.steps([field(0, 'First Name'), field(1, 'Last Name'), field(2, 'Email address', type='email'), field(3, 'City'),
                                field(4, 'State', tag='select', options=['Select...', 'Ohio', 'Oregon']), field(5, 'Country', tag='select', options=['Canada', 'United States'])])
        self.assertEqual((got[0]['value'], got[1]['value'], got[2]['value'], got[3]['value']), ('Avery', 'Example', 'avery@example.com', 'Springfield'))
        self.assertEqual((got[4]['option'], got[5]['option']), (1, 1))
        self.assertEqual(left, [])

    def test_state_and_country_lists_match_by_code_or_by_value(self):
        states = ['Select a state', 'OH', 'OK', 'OR']
        got, left = self.steps([field(0, 'State', tag='select', options=states),
                                field(1, 'Country', tag='select', options=['Choose', 'Canada', 'USA']),
                                field(2, 'Province / State', tag='select', options=['--', 'Oklahoma', 'Ohio'], values=['', 'ok', 'oh'])])
        self.assertEqual((got[0]['option'], got[1]['option'], got[2]['option']), (1, 2, 2))
        self.assertEqual(left, [])
        coded = dict(PROFILE, region='OH', country='US')
        got, _ = self.steps([field(0, 'State', tag='select', options=['Pick', 'Oregon', 'Ohio']),
                             field(1, 'Country', tag='select', options=['Canada', 'United States of America'])], coded)
        self.assertEqual((got[0]['option'], got[1]['option']), (2, 1))

    def test_a_state_list_without_a_label_is_known_by_its_choices(self):
        names = ['Choose one'] + list(formfill.REGIONS)
        got, _ = self.steps([field(0, 'field_17', tag='select', options=names)])
        self.assertEqual(names[got[0]['option']], 'Ohio')
        got, _ = self.steps([field(0, '', tag='select', options=['Hawaii', 'Idaho', 'Iowa', 'Illinois'])])
        self.assertEqual(got, {})  # four states is not plainly a list of them

    def test_a_list_already_showing_your_state_is_left_alone(self):
        got, _ = self.steps([field(0, 'State', tag='select', options=['Select', 'Ohio'], filled=True)])
        self.assertEqual(got, {})

    MONTHS = ['Select', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
    DAYS = ['Select'] + [str(n) for n in range(1, 32)]
    YEARS = ['Select'] + [str(n) for n in range(2026, 1826, -1)]

    def dates(self, *labels, years=YEARS, months=MONTHS):
        return [field(n, label, tag='select', type='select-one', options=options) for n, (label, options) in enumerate(zip(labels, (months, self.DAYS, years)))]

    def both(self, fields, profile):
        """The steps by index, once from here and once from the browser button's own copy, which must agree."""
        got, left = self.steps(fields, profile)
        if shutil.which('node'):
            values, middle = formfill.bookmark_values(profile)
            script = 'const R=' + json.dumps(formfill.bookmark_patterns()) + ';' + formfill.PLAN_JS + ';console.log(JSON.stringify(plan(' + json.dumps(fields) + ',' + json.dumps(values) + ',' + json.dumps(middle) + ')))'
            done = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            steps, notes = json.loads(done.stdout)
            self.assertEqual(({s['i']: s for s in steps}, notes), (got, left))
        return got, left

    def test_a_birthday_split_into_lists_is_filled_in(self):
        born = dict(PROFILE, birthday='1980-04-23')
        for months in (self.MONTHS, ['MM'] + ['%02d' % n for n in range(1, 13)], ['Month', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sept', 'Oct', 'Nov', 'Dec']):
            got, left = self.both(self.dates('Birth month *', 'Day *', 'Year *', months=months), born)
            self.assertEqual([got[n]['option'] for n in range(3)], [4, 23, self.YEARS.index('1980')])
            self.assertEqual(left, [])
        got, _ = self.both(self.dates('Month', 'Day', 'Year'), born)  # no word of birth, but nothing else goes back this far
        self.assertEqual(len(got), 3)

    def test_a_birthday_split_into_boxes_is_filled_in(self):
        born = dict(PROFILE, birthday='1980-04-03', place='us_other')
        got, _ = self.both([field(0, 'Birth month'), field(1, 'Birth day'), field(2, 'Birth year'), field(3, 'Date of birth (month/day/year)'),
                            field(4, 'Month of birth', tag='combo', type='combo', combo=True)], born)
        self.assertEqual([got[n]['value'] for n in range(4)], ['04', '03', '1980', '04/03/1980'])
        self.assertEqual(got[4]['pick'], ['April', 'Apr', '04', '4'])

    def test_a_split_birthday_is_only_filled_in_if_it_is_one_and_you_gave_it(self):
        born = dict(PROFILE, birthday='1980-04-23')
        recent = ['Select'] + [str(n) for n in range(2026, 2000, -1)]
        self.assertEqual(self.both(self.dates('Month of the incident', 'Day', 'Year', years=recent), born)[0], {})
        got, left = self.both(self.dates('Birth month *', 'Day *', 'Year *'), PROFILE)
        self.assertTrue(all(step.get('mark') for step in got.values()))
        self.assertEqual(len(left), 3)

    def test_each_box_for_one_more_email_gets_the_next_address_and_none_twice(self):
        three = dict(PROFILE, email2='aq@example.org, quinn@example.net')
        boxes = [field(0, 'Email *'), field(1, '2nd Email', name='CF9'), field(2, '3rd Email', name='CF12'), field(3, 'Fourth email')]
        got, left = self.both(boxes, three)
        self.assertEqual({n: s['value'] for n, s in got.items()}, {0: 'avery@example.com', 1: 'aq@example.org', 2: 'quinn@example.net'})
        self.assertEqual(left, [])
        self.assertEqual(list(self.both(boxes, dict(PROFILE, email2=''))[0]), [0])
        got, _ = self.both([field(0, 'Email 1'), field(1, 'Email 2'), field(2, 'Confirm email 2'), field(3, 'Email 3')], three)
        self.assertEqual([got[n]['value'] for n in range(4)], ['avery@example.com', 'aq@example.org', 'aq@example.org', 'quinn@example.net'])
        self.assertEqual(self.both([field(0, 'Third-party email')], three)[0][0]['value'], 'avery@example.com')

    def test_a_second_phone_or_address_is_not_the_first_one_again(self):
        whole = dict(PROFILE, street='1 Sample Street', postcode='00000', phone='555-0100', region='Idaho')
        first = [field(0, 'Phone'), field(1, 'Address1'), field(2, 'Address2'), field(3, 'City'), field(4, 'State*'), field(5, 'Zip Code')]
        more = [field(6, '2nd Phone'), field(7, '3rd Phone'), field(8, '2nd Address1'), field(9, '2nd Address2'), field(10, '2nd City'), field(11, '2nd State'),
                field(12, '2nd Zip Code'), field(13, 'Second state', tag='select', options=['Select', 'Idaho', 'Oklahoma']), field(14, '2nd country', combo=True)]
        got, left = self.both(first + more, whole)
        self.assertEqual((sorted(got), left), ([0, 1, 3, 4, 5], []))

    def test_a_box_about_an_agent_is_never_yours(self):
        got, left = self.steps([field(0, 'Email', type='email'), field(1, 'Agent/Representative Email (if not Consumer)', type='email'),
                                field(2, 'Name of authorized agent'), field(3, 'Your email, or your agent\'s', type='email')])
        self.assertEqual(sorted(got), [0, 3])
        self.assertEqual(left, [])

    def test_a_drop_down_built_from_scratch_is_opened_and_picked(self):
        got, left = self.steps([field(0, 'State', tag='combo', type='combo', combo=True),
                                field(1, 'Country', combo=True), field(2, 'How did you hear about us?', tag='combo', type='combo', combo=True, required=True)])
        self.assertEqual(got[0]['pick'][:2], ['Ohio', 'OH'])
        self.assertIn('USA', got[1]['pick'])
        self.assertEqual(got[1]['type'], 'United States')
        self.assertTrue(got[2]['mark'])
        self.assertEqual(len(left), 1)

    def test_a_list_with_a_box_to_type_in_is_opened_for_its_choices(self):
        lists = [field(0, 'I am', combo=True, required=True), field(1, 'Resident of', combo=True, required=True), field(2, 'Type of Request', combo=True, required=True)]
        got, left = self.both(lists, PROFILE)
        self.assertEqual((left, [got[n]['open'] for n in range(3)]), ([], [True] * 3))
        self.assertEqual((got[1]['pick'][:2], 'ohio' in got[1]['states']), (['Ohio', 'OH'], True))
        self.assertIn('Myself', got[0]['pick'])
        self.assertIn('other', got[0])
        self.assertNotIn('other', self.both([field(0, 'I am submitting this request for', combo=True)], PROFILE)[0].get(0, {}))
        first = lambda options: next(o for want, never in got[2]['like'] for o in options if re.search(want, o) and not re.search(never, o))
        self.assertEqual(first(['do not sell or share my data', 'correct or delete my data', 'delete my information']), 'delete my information')
        self.assertEqual(first(['access my data', 'do not track my cookies', 'do not sell or share my data']), 'do not sell or share my data')
        # What you, or an earlier press, picked stays.
        got, left = self.both([dict(f, shows=shows) for f, shows in zip(lists, ('Other', 'Ohio', 'Delete My Information'))], PROFILE)
        self.assertEqual((got, left), ({}, []))
        self.assertEqual(sorted(self.both([dict(f, shows='Select...') for f in lists], PROFILE)[0]), [0, 1, 2])

    def test_an_email_to_remove_is_yours_and_the_one_for_their_answer_is_the_reply_address(self):
        letter = field(3, 'Your request', tag='textarea', type='textarea')
        form = [field(0, 'Full name', name='fullName'), field(1, 'Email address(es) to remove', type='email', name='emails.0.value'),
                field(2, 'Email for the confirmation', type='email', name='confirmationEmail')]
        got, left = self.both(form, REPLY_ONLY)
        self.assertEqual(([got[n]['value'] for n in range(3)], left), ([REPLY_ONLY['name'], 'aq@example.org', REPLY_ONLY['email']], []))
        # "+ Add another email", and the button pressed again: the next address, then nothing more.
        added = [dict(form[1], filled=True, holds='aq@example.org')] + [field(n, 'emails ' + str(n) + ' value', type='email', name='emails.' + str(n) + '.value') for n in (4, 5)]
        got, _ = self.both(added, REPLY_ONLY)
        self.assertEqual({i: s['value'] for i, s in got.items()}, {4: 'avery@example.com'})
        for label, yours in (('Remove this email', True), ('Email to be deleted *', True), ('Email we can use to delete your data', False), ('Email', False)):
            got, _ = self.steps([field(0, label, type='email'), letter], REPLY_ONLY)
            self.assertEqual(got[0]['value'] == 'aq@example.org', yours, label)

    def test_a_big_box_for_a_link_does_not_get_your_request(self):
        big = lambda i, label: field(i, label, tag='textarea', type='textarea')
        got, left = self.both([field(0, 'Email'), big(1, 'LinkedIn_URL'), big(2, 'Your website'), field(3, 'Residency State (If USA)', tag='combo', type='combo', combo=True)], PROFILE)
        self.assertEqual((sorted(got), got[3]['pick'][0], left), ([0, 3], PROFILE['region'], []))
        for label in ('Describe your request, with any URLs', 'Message', 'Links to the pages and any other information', ''):
            self.assertEqual(self.steps([big(0, label)])[0][0]['value'], 'the letter', label)

    def test_a_question_about_living_in_one_place_is_never_opened(self):
        for label in ('Are you a California resident?', 'I am a resident of California', 'Agent name', 'City'):
            got, _ = self.both([field(0, label, combo=True, required=True)], PROFILE)
            self.assertFalse(got.get(0, {}).get('open'), label)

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

    def test_a_yes_or_no_list_about_an_agent_is_answered_for_yourself(self):
        asked = {'Are you acting as an agency on behalf of a consumer?': 'NO', 'Are you an authorized agent? *': 'NO', 'Is this request being made by an authorized agent?': 'NO',
                 'Are you submitting this request on behalf of someone else?': 'NO', 'Are you the consumer\'s representative?': 'NO',
                 'Are you making this request for yourself?': 'YES', 'Are you the consumer?': 'YES', 'Are you submitting on your own behalf?': 'YES', 'Is this request on behalf of yourself?': 'YES'}
        for label, answer in asked.items():
            for options in (['Select', 'YES', 'NO'], ['NO', 'YES']):
                got, left = self.both([field(0, label, tag='select', type='select-one', options=options, required=True)], PROFILE)
                self.assertEqual((got[0].get('option'), left), (options.index(answer), []), label)
            got, _ = self.both([field(0, label, tag='combo', type='combo', combo=True)], PROFILE)
            self.assertEqual((got[0]['pick'], got[0]['exact']), ([answer.capitalize()], True), label)

    def test_a_yes_or_no_list_that_is_not_plainly_that_is_left_to_you(self):
        for label in ('Are you submitting for yourself or on behalf of someone else?', 'Are you a California resident?', 'Are you the consumer and a resident of Oregon?', 'Are you a consumer in Texas?',
                      'If you are an agent, are you authorized to act on behalf of the consumer?', 'Are you authorized to make this request?', 'Are you a consumer reporting agency?',
                      'Are you a current employee or agent of ours?', 'Are you submitting on behalf of a minor?', 'Are you not an agent?', 'Do you have an account with us?'):
            got, left = self.both([field(0, label, tag='select', type='select-one', options=['Select', 'Yes', 'No'], required=True)], PROFILE)
            self.assertEqual((got[0].get('mark'), len(left)), (True, 1), label)

    def test_a_list_of_who_you_are_gets_yourself_or_the_consumer(self):
        for label, options, wanted in (('I am a(n)', ['Select', 'Authorized Agent', 'Consumer'], 2), ('Requestor type', ['Agent', 'Consumer'], 1), ('Relationship to the consumer', ['Parent', 'Self', 'Agent'], 1),
                                       ('Who are you?', ['Someone other than myself', 'The consumer'], 1), ('Submitted by', ['On behalf of another person', 'On my own behalf'], 1),
                                       ('I am', ['Individual', 'Authorized agent of a consumer'], 0), ('Are you the consumer?', ['Yes, as their agent', 'I am the consumer'], 1)):
            got, left = self.both([field(0, label, tag='select', type='select-one', options=options)], PROFILE)
            self.assertEqual((got[0].get('option'), left), (wanted, []), label)
        got, _ = self.both([field(0, 'Requestor type', tag='select', type='select-one', options=['Business', 'Consumer'])], PROFILE)
        self.assertEqual(got, {})  # no agent in it, and nothing that asks who you are
        got, _ = self.both([field(0, 'Request type', tag='select', type='select-one', options=['Access data for me', 'Delete data for me', 'Delete data as an agent'])], PROFILE)
        self.assertEqual(got[0]['option'], 1)
        got, _ = self.both([field(0, 'I am a', tag='combo', type='combo', combo=True)], PROFILE)
        self.assertIn('Consumer', got[0]['pick'])

    def test_a_tick_box_or_button_about_an_agent_is_left_alone(self):
        got, left = self.both([field(0, 'I am an authorized agent', type='checkbox'), field(1, 'Are you an authorized agent?', type='checkbox'),
                               field(2, 'Yes', type='radio', group='Are you an authorized agent?'), field(3, 'No', type='radio', group='Are you an authorized agent?')], PROFILE)
        self.assertEqual((got, left), ({}, []))

    FOUR = ['Delete My Data', 'Opt-Out (Stop Selling or Sharing my Personal Information)', 'Correct My Personal Information Using the Details on This Form',
            'Tell Me What Personal Information You Hold About Me and Where It Has Been Shared']

    def lists(self, *labels, options=('Select', 'Yes', 'No'), **more):
        return [dict(field(n, label, tag='select', type='select-one', options=options, required=True), **more) for n, label in enumerate(labels)]

    def test_one_yes_or_no_list_for_each_request(self):
        for options, yes, no in ((('Select', 'Yes', 'No'), 1, 2), (('NO', 'YES'), 1, 0)):
            got, left = self.both(self.lists(*self.FOUR, options=options), PROFILE)
            self.assertEqual(([got[n]['option'] for n in range(4)], left), ([yes, yes, no, no], []))
        got, left = self.both([field(n, label, tag='combo', type='combo', combo=True) for n, label in enumerate(self.FOUR)], PROFILE)
        self.assertEqual(([got[n]['pick'] for n in range(4)], left), ([['Yes'], ['Yes'], ['No'], ['No']], []))
        radios = [field(2 * n + k, option, type='radio', group=label if k == 0 else 'Yes No', name='q' + str(n), required=True) for n, label in enumerate(self.FOUR) for k, option in enumerate(('Yes', 'No'))]
        got, left = self.both(radios, PROFILE)
        self.assertEqual((sorted(got), left), ([0, 2, 5, 7], []))

    def test_other_wordings_of_the_four(self):
        for kind, labels in {'delete': ['Would you like us to delete your data?', 'Request to delete my personal information *', '1. Data deletion', 'Right to Delete', 'Do you want your personal information removed?'],
                             'opt out': ['Do Not Sell or Share My Personal Information', 'Would you like to opt out?', 'Do you want us to stop selling your data?', 'Opt-out of sale'],
                             'correct': ['Right to Correct', 'Would you like to correct your personal information?', 'Fix mistakes in my data'],
                             'know': ['Right to know', 'Access my personal information', 'Do you want to know what data we have about you?', 'Send me a copy of my data']}.items():
            for label in labels:
                self.assertEqual(formfill.request_kind(label), kind, label)

    def test_a_question_that_only_mentions_a_request_is_left_to_you(self):
        for label in ('Have you asked us to delete your data before?', 'Do you understand that deletion is permanent?', 'Delete my account', 'Delete or correct my data', 'Do you want to keep your data?',
                      'If we cannot delete your data, should we opt you out?', 'Opt out (Oregon residents)', 'Is your information correct?', 'Do not delete my data', 'Can we contact you?'):
            self.assertEqual(formfill.request_kind(label), '', label)
            got, left = self.both(self.lists(label), PROFILE)
            self.assertEqual((got[0].get('mark'), len(left)), (True, 1), label)

    def test_no_is_only_said_beside_a_yes(self):
        got, left = self.both(self.lists(*self.FOUR[2:]), PROFILE)
        self.assertEqual(([got[n].get('mark') for n in range(2)], len(left)), ([True, True], 2))

    def test_an_answer_you_picked_stays(self):
        fields = self.lists(*self.FOUR)
        fields[3].update(shows='Yes', filled=True, chosen=True)
        got, left = self.both(fields, PROFILE)
        self.assertEqual((sorted(got), left), ([0, 1, 2], []))
        fields[0].update(shows='No', filled=True, chosen=True)
        got, left = self.both(fields, PROFILE)
        self.assertTrue(got[0]['mark'])
        self.assertIn('It says No to "Delete My Data"', left[0])
        fields[0]['chosen'] = False  # it came with the page
        self.assertEqual(self.both(fields, PROFILE)[0][0]['option'], 1)
        picked = [dict(field(k, o, type='radio', group='Tell me what data you have', name='t'), filled=k == 1, chosen=k == 1) for k, o in enumerate(('No', 'Yes'))]
        got, _ = self.both(picked + [field(9, 'Delete my data', tag='select', type='select-one', options=['Yes', 'No'])], PROFILE)
        self.assertEqual(sorted(got), [9])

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

    def test_boxes_labelled_only_first_middle_and_last_get_those_parts(self):
        steps, left = formfill.plan([field(0, 'First *'), field(1, 'Middle'), field(2, 'Last:'), field(3, '', name='first')], PROFILE, 'x')
        self.assertEqual([s['value'] for s in steps], ['Avery', 'Quinn', 'Example', 'Avery'])
        self.assertEqual(left, [])
        # A box that only starts with one of those words is not a name.
        self.assertNotEqual(formfill.what_text_field(field(0, 'First time here?')), 'first')

    def test_a_country_or_region_list_gets_the_country_not_the_state(self):
        steps, _ = formfill.plan([field(0, 'Country/Region of residence', tag='select', options=['Select', 'Canada', 'Ohio', 'United States'])], PROFILE, 'x')
        self.assertEqual(steps, [{'i': 0, 'option': 3}])

    def test_no_middle_name_leaves_its_box_empty(self):
        steps, left = formfill.plan([field(0, 'Middle name')], dict(PROFILE, name='Avery Example'), 'x')
        self.assertEqual((steps, left), ([], []))


class AddressTest(FdbCase):
    """Replies to a form go to the mailbox the tool reads; the addresses brokers know you by go in the request text."""

    def plan(self, fields, profile=REPLY_ONLY):
        steps, left = formfill.plan(fields, profile, templates.form_text(profile, 'us_other', 'req-00000000'))
        return {s['i']: s.get('value') for s in steps}

    def test_a_form_with_a_text_box_gets_the_mailbox_the_tool_reads_and_names_the_others(self):
        got = self.plan([field(0, 'Email', type='email'), field(1, 'Notes', tag='textarea'), field(2, 'Anything else?', tag='textarea')])
        self.assertEqual(got[0], 'requests@example.net')
        self.assertIn('aq@example.org, avery@example.com', got[1])
        self.assertIn('Please delete all personal information', got[1])
        self.assertIn('Reply to: requests@example.net (only for privacy requests', got[1])
        self.assertNotIn(2, got, 'the request goes in one box only')

    def test_a_form_with_nowhere_to_name_them_gets_the_address_they_know(self):
        self.assertEqual(self.plan([field(0, 'Email', type='email'), field(1, 'Name')])[0], 'aq@example.org')

    def test_an_other_email_box_gets_another_address_and_confirm_email_the_same_one(self):
        got = self.plan([field(0, 'Email', type='email'), field(1, 'Confirm email', type='email'), field(2, 'Alternate email address')])
        self.assertEqual((got[0], got[1], got[2]), ('aq@example.org', 'aq@example.org', 'avery@example.com'))

    def test_with_your_own_address_as_sender_nothing_changes_but_the_text(self):
        self.assertEqual(self.plan([field(0, 'Email', type='email'), field(1, 'Name')], PROFILE)[0], 'avery@example.com')
        text = templates.form_text(PROFILE, 'us_other', 'req-00000000')
        self.assertIn('My email addresses, please search for each one: avery@example.com, aq@example.org\nReply to: avery@example.com\n', text)
        alone = templates.form_text(dict(PROFILE, email2=''), 'us_other', 'req-00000000')
        self.assertIn('My email address: avery@example.com\n', alone)
        self.assertNotIn('Reply to', alone)

    def test_the_message_is_short_names_your_law_and_leaves_out_what_you_keep_out_of_forms(self):
        for law, name in laws.LAW_NAME.items():
            text = templates.form_text(REPLY_ONLY, law, 'req-00000000')
            self.assertTrue(text.endswith('Reference req-00000000.'), law)
            if templates.US_REQUEST in name:
                self.assertLess(len(text), 600, law)
                self.assertIn('follow your own privacy policy', text, law)
            elif law != 'policy':
                self.assertIn(laws.LAW_TEXT[law], text, 'outside the US the law keeps its own words')
        self.assertIn('policy and the California Consumer Privacy Act, and tell me', templates.form_text(PROFILE, 'ccpa', 'x'))
        self.assertIn('policy and any privacy law that applies, and tell me', templates.form_text(PROFILE, 'us_other', 'x'))
        kept_out = templates.form_text(dict(REPLY_ONLY, uses={'email2': {'forms': False}}), 'us_other', 'x')
        self.assertNotIn('aq@example.org', kept_out)
        self.assertNotIn('My email', kept_out)

    def test_a_form_already_waiting_gets_the_new_message_and_the_record_keeps_what_they_were_given(self):
        self.person()
        request = tracker.prepare(self.state, 1)[0]
        request.update(state='form', via='form', body='An older message. Reference ' + request['ref'] + '.')
        shown = formfill.own_browser_queue(self.state)[0]['body']
        self.assertEqual(shown, templates.form_text(self.state['profile'], request['law'], request['ref']))
        tracker.mark_sent(self.state, [request['ref']])
        self.assertEqual(request['body'], shown)
        self.assertFalse(records.form_waiting(request))
        quoted = replies.without_our_words('We got this:\n> ' + shown.replace('\n', '\n> '), replies.our_letters(self.state, request))
        self.assertNotIn('hold nothing about me', quoted, 'our own words are never read as their answer')

    def test_a_reminder_by_form_keeps_its_words_and_says_who_you_are_once(self):
        self.person()
        request = tracker.prepare(self.state, 1)[0]
        request.update(state='form', via='form', sent_at=1, reminded=1, body='To the privacy contact at X,\n\nPlease act on it now.')
        self.assertIn('Please act on it now.\n\nName: ', formfill.own_browser_queue(self.state)[0]['body'])
        tracker.mark_sent(self.state, [request['ref']])
        self.assertNotIn('Name: ', request['body'])

    def test_a_big_box_with_an_unusual_label_takes_the_request(self):
        for label in ('How can we help?', 'Reason for request', 'Your question', 'Please provide any information', ''):
            self.assertEqual(formfill.what_text_field(field(0, label, tag='textarea')), 'body', label)
        self.assertEqual(formfill.what_text_field(field(0, 'Street address', tag='textarea')), 'street address')

    def test_the_form_opened_from_the_dashboard_is_the_one_the_button_fills(self):
        self.person()
        self.state['brokers']['formonly'] = {'name': 'Form Only Data', 'email': '', 'website': 'https://formonly.example'}
        sheet = tracker.prepare_forms(self.state, 5, 'Form Only')[0]
        formfill.form_opened(self.state, sheet['ref'])
        data = formfill.fill_data(self.state)
        self.assertEqual(data['opened']['ref'], sheet['ref'])
        self.assertIn('D.opened', formfill.PANEL_JS, 'the button falls back on it when the page is on another site')
        with self.assertRaises(formfill.errors.Oops):
            formfill.form_opened(self.state, 'req-00000000')


class BookmarkTest(FdbCase):
    """The bookmark's copy of plan() must read a form the way plan() does. Needs Node.js to run the JavaScript."""

    def test_two_boxes_with_one_id_each_get_the_label_above_them(self):
        source = formfill.COLLECT[formfill.COLLECT.index('  const twinLabel'):formfill.COLLECT.index('  const own =')]
        script = source + """
          global.CSS = {escape: s => s}; global.Node = {DOCUMENT_POSITION_FOLLOWING: 4};
          const page = [['label', 'phone', 'Address'], ['input', 'phone'], ['label', 'phone', 'City'], ['input', 'city'], ['label', 'phone', 'Phone'], ['input', 'phone'], ['label', 'zip', 'ZIP'], ['input', 'zip']];
          const nodes = page.map(([tag, id, innerText], n) => ({tag, id, innerText, n, type: 'text', closest: () => null, getRootNode: () => root, compareDocumentPosition: el => el.n > n ? 4 : 2}));
          const root = {querySelectorAll: what => { const id = what.split('"')[1]; return nodes.filter(e => e.id === id && (e.tag === 'label') === what.startsWith('label')); }};
          console.log(JSON.stringify(nodes.filter(e => e.tag === 'input').map(twinLabel)));"""
        self.assertEqual(json.loads(self.node(script)), ['Address', '', 'Phone', ''])

    def test_a_hidden_name_is_read_as_words(self):
        start = formfill.COLLECT.index('  const spaced =')
        script = ("const txt = s => (s || '').replace(/\\s+/g, ' ').trim();" + formfill.COLLECT[start:formfill.COLLECT.index('\n', start)]
                  + "console.log(JSON.stringify(['streetAddress', 'street_address', 'additionalEmail', 'email2', 'zipCode', 'phone_number', 'user[last_name]', 'userName', 'city'].map(spaced)));")
        names = json.loads(self.node(script))
        self.assertEqual(names[:4], ['street Address', 'street address', 'additional Email', 'email 2'])
        wants = [formfill.what_text_field(field(0, name)) for name in names]
        self.assertEqual(wants, ['street address', 'street address', 'other email', 'other email', 'postal code', 'phone number', 'last', '', 'city'])

    def node(self, code):
        import shutil
        import subprocess
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        done = subprocess.run(['node', '-'], input=code, capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_bookmark_plans_like_the_helper(self):
        import json
        cases = [
            [field(0, 'First Name'), field(1, 'Middle initial'), field(2, 'Last Name'), field(3, 'Email address', type='email'), field(4, 'City'),
             field(5, 'State', tag='select', options=['Select...', 'Ohio', 'Oregon']), field(6, 'Country', tag='select', options=['Canada', 'United States'])],
            [field(0, 'Country/Region of residence', tag='select', options=['Select', 'Canada', 'Ohio Valley', 'United States']), field(1, 'State/Province/Region', tag='select', options=['--', 'Ohio'])],
            [field(0, 'Phone number', required=True), field(1, 'Street address', required=True), field(2, 'Upload your ID', type='file', required=True), field(3, 'Zip code')],
            [field(0, 'Delete my personal information', type='checkbox', group='What would you like to do?'),
             field(1, 'Access my personal information', type='checkbox', group='What would you like to do?'),
             field(2, 'Do not sell or share my personal information', type='checkbox', group='What would you like to do?'),
             field(3, 'Myself', type='radio', group='Who are you submitting for?'), field(4, 'Someone else, as their authorized agent', type='radio', group='Who are you submitting for?'),
             field(5, 'Request type', tag='select', options=['Choose', 'Know what you hold', 'Delete my data']),
             field(6, 'I declare under penalty of perjury that I am the consumer', type='checkbox', required=True)],
            [field(0, 'Additional details', tag='textarea'), field(1, 'Company name', required=True), field(2, 'Full name'), field(3, 'Family name'),
             field(4, 'Email', type='email', filled=True), field(5, 'Middle name'), field(6, 'Please state what you want', required=True)],
            [field(0, 'First'), field(1, 'Middle'), field(2, 'Last *'), field(3, 'x', name='middle')],
            [field(0, 'By checking this box I confirm I am a California resident', type='checkbox', required=True), field(1, 'Yes', type='radio', group='Are you a California resident?'), field(2, 'No', type='radio', group='Are you a California resident?'), field(3, 'Do not sell my personal information', type='checkbox')],
            [field(0, 'State', tag='select', options=['Select a state', 'OH', 'OK']), field(1, 'Country', tag='select', options=['Canada', 'USA']),
             field(2, 'Province', tag='select', options=['--', 'Oklahoma', 'Ohio'], values=['', 'ok', 'oh']), field(3, 'x', tag='select', options=['Choose'] + list(formfill.REGIONS)),
             field(4, 'State', tag='select', options=['Select', 'Ohio'], filled=True), field(5, 'State', tag='combo', type='combo', combo=True),
             field(6, 'Country', combo=True), field(7, 'Heard of us how?', tag='combo', type='combo', combo=True, required=True)],
        ]
        values, middle = formfill.bookmark_values(PROFILE)
        values['body'] = 'the letter'
        script = ('const R=' + json.dumps(formfill.bookmark_patterns()) + ';' + formfill.PLAN_JS
                  + 'const out=' + json.dumps(cases) + '.map(f=>plan(f,' + json.dumps(values) + ',' + json.dumps(middle) + ')[0]);console.log(JSON.stringify(out));')
        got = json.loads(self.node(script))
        self.assertEqual(got, [formfill.plan(case, PROFILE, 'the letter')[0] for case in cases])
        # And with a mailbox made only for these requests: which address goes where.
        cases = [[field(0, 'Email', type='email'), field(1, 'Notes', tag='textarea'), field(2, 'More', tag='textarea')],
                 [field(0, 'Email', type='email'), field(1, 'Name')],
                 [field(0, 'Email', type='email'), field(1, 'Confirm email', type='email'), field(2, 'Alternate email address')],
                 [dict(field(0, 'Email', type='email', filled=True), holds='avery@example.com'), field(1, 'Additional email', type='email'), field(2, 'Notes', tag='textarea')],
                 [dict(field(0, 'Email', filled=True), holds='aq@example.org'), dict(field(1, 'Additional email', filled=True), holds='aq@example.org')],
                 [dict(field(0, 'Email', filled=True), holds='requests@example.net'), field(1, 'Additional email')],
                 PlanTest.NOTED,
                 [field(0, 'Email', type='email'), field(1, 'Additional email', type='email'), field(2, 'Third email')]]
        values, middle = formfill.bookmark_values(REPLY_ONLY)
        values['body'] = 'the letter'
        script = ('const R=' + json.dumps(formfill.bookmark_patterns()) + ';' + formfill.PLAN_JS
                  + 'const out=' + json.dumps(cases) + '.map(f=>plan(f,' + json.dumps(values) + ',' + json.dumps(middle) + ')[0]);console.log(JSON.stringify(out));')
        self.assertEqual(json.loads(self.node(script)), [formfill.plan(case, REPLY_ONLY, 'the letter')[0] for case in cases])

    def test_a_list_that_does_not_say_it_is_one_is_picked_from_and_a_link_is_not(self):
        script = """
          global.window = {}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = global.MouseEvent = global.KeyboardEvent = class { constructor(type) { this.type = type; } };
          global.HTMLInputElement = class {}; global.HTMLSelectElement = class {}; global.HTMLTextAreaElement = class {};
          const clicked = [], items = [];
          const make = (name, link, act) => ({name, tagName: 'DIV', textContent: name, innerText: name, style: {}, getBoundingClientRect: () => ({width: 9, height: 9}), scrollIntoView() {}, focus() {}, getAttribute: () => null, contains() { return false; },
            closest: what => link && what.includes('a[href]') ? {} : null, getRootNode: () => document, dispatchEvent(e) { if (e.type === 'click') { clicked.push(name + (link ? ' link' : '')); if (act) act(); } }});
          global.document = {querySelector: () => null, getElementById: () => null, querySelectorAll: what => what.includes('li') ? items : []};
          items.push(make('Utah', true), make('Utah'));
          const list = make('Select state', false, () => items.push(make('Utah', true), make('Texas'), Object.assign(make('Utah'), {fresh: true})));
          window.__fdb = [list];
          (async () => { const done = await (""" + formfill.APPLY.strip() + """)([{i: 0, pick: ['Utah', 'UT'], type: 'Utah', label: 'State'}]);
            console.log(JSON.stringify([done, clicked, window.__fdbMissed])); })();"""
        self.assertEqual(json.loads(self.node(script)), [1, ['Select state', 'Utah'], []])

    def test_a_tick_stays_on_a_form_that_counts_every_signal_as_a_click(self):
        script = """
          global.window = {}; global.document = {querySelector: () => null}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = class { constructor(type) { this.type = type; } };
          const box = stays => ({checked: false, style: {}, isConnected: true, value: 'Delete', focus() {}, blur() {}, getBoundingClientRect: () => ({width: 9, height: 9}),
            click() { this.checked = stays && !this.checked; }, dispatchEvent(e) { if (e.type === 'input') this.checked = !this.checked; }});
          const good = box(true), bad = box(false);
          window.__fdb = [good, bad];
          (async () => { const done = await (""" + formfill.APPLY.strip() + """)([{i: 0, check: true}, {i: 1, check: true}]);
            console.log(JSON.stringify([done, good.checked, good.style.outline, bad.style.outline, window.__fdbUnticked])); })();"""
        self.assertEqual(json.loads(self.node(script)), [1, True, '3px solid #16a34a', '3px solid #f59e0b', ['Delete']])

    def picked(self, step, lists):
        """For each list: what the step picks from it, and how many notes say it chose "Other" or could not tell."""
        script = """
          global.window = {}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = global.MouseEvent = global.KeyboardEvent = class { constructor(type) { this.type = type; } };
          let clicked = [], items = [];
          const make = name => ({tagName: 'DIV', innerText: name, textContent: name, style: {}, getBoundingClientRect: () => ({width: 200, height: 40}), scrollIntoView() {}, focus() {}, blur() {},
            getAttribute: () => null, closest: () => null, contains: () => false, getRootNode: () => document, dispatchEvent(e) { if (e.type === 'click') clicked.push(name); }});
          global.document = {querySelector: () => null, getElementById: () => null, querySelectorAll: what => what === '[role=option]' ? items : []};
          (async () => { const out = [];
            for (const names of """ + json.dumps(lists) + """) { clicked = []; items = names.map(make); window.__fdb = [make('')];
              await (""" + formfill.APPLY.strip() + """)([""" + json.dumps(step) + """]); out.push([clicked.pop() || '', window.__fdbOther.length, window.__fdbUnsure.length]); }
            console.log(JSON.stringify(out)); })();"""
        return json.loads(self.node(script))

    def test_other_is_picked_only_when_no_choice_may_be_you(self):
        step = formfill.plan([field(0, 'I am *', combo=True)], PROFILE, '')[0][0]
        lists = [['Customer', 'Employee', 'AuthorizedAgent', 'Other'], ['Website visitor', 'Authorized agent', 'Other'], ['Customer', 'Employee', 'Other'],
                 ['Customer', 'Authorized agent'], ['Authorized agent', 'Consumer', 'Other']]
        self.assertEqual(self.picked(step, lists), [['Other', 1, 0], ['', 0, 1], ['', 0, 1], ['', 0, 1], ['Consumer', 0, 0]])

    def test_a_list_that_typing_does_not_open_is_clicked(self):
        script = """
          global.window = {}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = global.MouseEvent = global.KeyboardEvent = class { constructor(type, more) { this.type = type; Object.assign(this, more); } };
          let items = [], open = false, picked = '';
          const choice = name => ({tagName: 'DIV', innerText: name, textContent: name, style: {}, getBoundingClientRect: () => ({width: 200, height: 30}), scrollIntoView() {}, closest: () => null, dispatchEvent(e) { if (e.type === 'click') picked = name; }});
          global.HTMLInputElement = class { set value(v) { this.typed = v; } };
          global.document = {querySelector: () => null, getElementById: () => null, querySelectorAll: what => what === '[role=option]' ? items : []};
          (async () => { const out = [];
            for (const how of ['input', 'click', 'keydown']) { items = [choice('Other')]; open = false; picked = ''; let clicks = 0;
              window.__fdb = [Object.assign(new HTMLInputElement(), {tagName: 'INPUT', innerText: '', style: {}, scrollIntoView() {}, focus() {}, blur() {}, contains: () => false, getRootNode: () => document, getBoundingClientRect: () => ({width: 200, height: 30}),
                getAttribute: name => name === 'aria-expanded' ? String(open) : null, dispatchEvent(e) { if (e.type === 'click') clicks++; if (e.type === how) { open = true; items = [choice('Other'), choice('Utah')]; } }})];
              await (""" + formfill.APPLY.strip() + """)([{i: 0, pick: ['Utah', 'UT'], type: 'Utah', label: 'State'}]); out.push([picked, clicks]); }
            console.log(JSON.stringify(out)); })();"""
        self.assertEqual(json.loads(self.node(script)), [['Utah', 0], ['Utah', 1], ['Utah', 1]])

    def test_the_mouse_and_keys_are_kept_out_only_while_it_fills_in(self):
        code = formfill.PANEL_JS
        cover = code[code.index('const cover = () => {'):code.index('const run = async entry')]
        script = """
          const heard = {}, timers = []; let sheets = 0;
          global.window = {addEventListener(k, f) { heard[k] = f; }, removeEventListener(k, f) { if (heard[k] === f) delete heard[k]; }};
          global.setTimeout = (f, ms) => { timers.push([f, ms]); return timers.length; }; global.clearTimeout = () => {};
          const el = () => ({style: {}, append() {}, remove() { sheets--; }}), root = {append() { sheets++; }};
          """ + cover + """
          const event = more => Object.assign({isTrusted: true, cancelable: true, held: 0, stopImmediatePropagation() { this.held++; }, preventDefault() {}}, more);
          const held = (kind, more) => { const e = event(more); if (heard[kind]) heard[kind](e); return e.held; };
          const off = cover(), during = [held('mousemove'), held('click'), held('keydown', {key: 'a'}), held('click', {isTrusted: false}), held('keydown', {key: 'F5'}), held('keydown', {key: 'w', ctrlKey: true}), sheets];
          off(); const after = [held('mousemove'), held('click'), Object.keys(heard).length, sheets];
          cover(); timers.filter(t => t[1] === 20000).pop()[0](); // never longer than that, even when the page hangs
          console.log(JSON.stringify([during, after, Object.keys(heard).length]));"""
        self.assertEqual(json.loads(self.node(script)), [[1, 1, 1, 0, 0, 0, 1], [0, 0, 0, 0], 0])

    def test_a_date_of_birth_the_page_marks_as_wrong_is_written_another_way(self):
        born = dict(PROFILE, birthday='1980-04-23', uses={'birthday': {'forms': True}})
        step = dict(formfill.plan([field(0, 'Date of birth')], born, '')[0][0], value='04/23/1980')
        self.assertNotIn('dates', formfill.plan([field(0, 'Date of birth', type='date')], born, '')[0][0])
        script = """
          global.window = {}; global.document = {querySelector: () => null}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = class { constructor(type) { this.type = type; } };
          global.HTMLInputElement = class { set value(v) { this.typed = v; } };
          const box = right => Object.assign(new HTMLInputElement(), {right, tagName: 'INPUT', style: {}, focus() {}, blur() {}, dispatchEvent() {}, getAttribute: () => null, getBoundingClientRect: () => ({width: 200, height: 9})});
          const make = right => { const el = box(right); Object.defineProperty(el, 'className', {get() { return 'box' + (this.right && this.right !== this.typed ? ' border-has-error' : ''); }}); return el; };
          (async () => { const out = [];
            for (const right of ['23/04/1980', '1980-04-23', '04/23/1980', '', 'never']) { const el = make(right); window.__fdb = [el]; await (""" + formfill.APPLY.strip() + """)([""" + json.dumps(step) + """]); out.push(el.typed); }
            console.log(JSON.stringify(out)); })();"""
        self.assertEqual(json.loads(self.node(script)), ['23/04/1980', '1980-04-23', '04/23/1980', '04/23/1980', '04/23/1980'])

    def test_a_longer_yes_is_a_yes_when_it_says_nothing_more(self):
        step = formfill.plan([field(0, 'This form is for people writing for themselves. Are you making the request for yourself?', combo=True)], PROFILE, '')[0][0]
        lists = [['Yes, I am submitting this request for myself.'], ['No', 'Yes, as an agent'], ['Yes, and I live in Utah', 'No']]
        self.assertEqual([got[0] for got in self.picked(step, lists)], [lists[0][0], '', ''])

    def test_a_tick_box_drawn_by_the_page_is_ticked_once(self):
        script = """
          global.window = {}; global.document = {querySelector: () => null}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = class { constructor(type) { this.type = type; } };
          const box = on => ({on, clicks: 0, tagName: 'BUTTON', style: {}, isConnected: true, focus() {}, blur() {}, getBoundingClientRect: () => ({width: 9, height: 9}),
            getAttribute(name) { return name === 'aria-checked' ? String(this.on) : null; }, click() { this.clicks++; this.on = !this.on; }});
          const empty = box(false), ticked = box(true);
          window.__fdb = [empty, ticked];
          (async () => { const done = await (""" + formfill.APPLY.strip() + """)([{i: 0, check: true}, {i: 1, check: true}]);
            console.log(JSON.stringify([done, empty.on, empty.clicks, ticked.on, ticked.clicks, window.__fdbUnticked])); })();"""
        self.assertEqual(json.loads(self.node(script)), [2, True, 1, True, 0, []])

    def test_a_drawn_tick_the_page_dropped_is_ticked_again_and_one_that_never_stays_is_told(self):
        script = """
          global.window = {}; global.document = {querySelector: () => null}; global.getComputedStyle = () => ({opacity: '1'});
          global.Event = class { constructor(type) { this.type = type; } };
          const make = click => ({on: false, tagName: 'BUTTON', innerText: 'Delete', style: {}, isConnected: true, focus() {}, blur() {}, getBoundingClientRect: () => ({width: 9, height: 9}),
            getAttribute(name) { return name === 'aria-checked' ? String(this.on) : null; }, click});
          let drops = 1;
          const first = make(function() { this.on = !this.on; }), second = make(function() { this.on = !this.on; if (drops-- > 0) first.on = false; }), never = make(function() {});
          (async () => { const out = [];
            for (const boxes of [[first, second], [never]]) { window.__fdb = boxes; const done = await (""" + formfill.APPLY.strip() + """)(boxes.map((_, i) => ({i, check: true}))); out.push([done, boxes.map(b => b.on), window.__fdbUnticked.length]); }
            console.log(JSON.stringify(out)); })();"""
        self.assertEqual(json.loads(self.node(script)), [[2, [True, True], 0], [0, [False], 1]])

    def test_the_bookmark_is_a_working_script(self):
        import urllib.parse
        self.person()
        self.state['brokers']['formonly'] = {'name': 'Form Only Data', 'email': '', 'website': 'https://formonly.example'}
        tracker.prepare_forms(self.state, 5, 'Form Only')
        link = formfill.bookmarklet(self.state)
        self.assertTrue(link.startswith('javascript:'))
        self.assertNotIn(' ', link)
        code = urllib.parse.unquote(link[len('javascript:'):])
        self.assertIn('Form Only Data', code)
        self.node('new Function(' + __import__('json').dumps(code) + ')')  # it parses
