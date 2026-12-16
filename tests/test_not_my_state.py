"""A form only for residents of somewhere you do not live: never ticked for you, and the request carries on by email."""

from anti_data_broker import dashboard, errors, formfill, person, records, replies, templates, tracker

from .support import FdbCase
from .test_formfill import PROFILE, field


class NotMyStateTests(FdbCase):
    def test_a_form_for_another_states_residents_is_answered_by_email(self):
        # 1. They had the letter and sent you to a form for California residents only: the answer says it is not yours.
        request = self.sent_request('us_other')
        replies.read_reply(self.state, request['ref'], 'Please submit your request through our privacy portal.')
        self.assertEqual(request['state'], 'form')
        result = tracker.form_not_for_me(self.state, request['ref'])
        self.assertEqual((result['kind'], request['state'], 'via' in request), ('not_resident', 'answered', False))
        self.assertIn('only from residents of certain states, and I am not one of them', result['answer']['body'])
        self.assertNotIn('California', result['answer']['body'])
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-not_resident'])
        self.assertIn('Their form is only for residents of somewhere else.', ' '.join(request['log']))
        with self.assertRaises(errors.Oops):  # not on a form any more, so not twice
            tracker.form_not_for_me(self.state, request['ref'])
        # 2. A form broker that also has an email address, the form never sent: the letter goes by email and says why.
        self.state['brokers']['me-both'] = {'name': 'Both Ways Broker', 'email': 'privacy@both.example.com', 'website': 'both.example.com', 'rights_url': 'both.example.com/privacy', 'source': 'added by you'}
        ref = records.new_ref()
        self.state['requests'][ref] = {'ref': ref, 'broker': 'me-both', 'law': 'us_other', 'state': 'draft', 'via': 'form', 'subject': 'x', 'body': 'x', 'sent_at': 0, 'due_at': 0, 'answers': [], 'log': []}
        result = tracker.form_not_for_me(self.state, ref)
        moved = self.state['requests'][ref]
        self.assertEqual((moved['state'], 'via' in moved), ('draft', False))
        self.assertEqual(moved['body'].count(templates.NOT_RESIDENT), 1)
        self.assertLess(moved['body'].index(templates.NOT_RESIDENT), moved['body'].index('Reference ' + ref + '.'))
        self.assertIn(ref, [item['ref'] for item in records.unsent(self.state)])
        # Rewritten when your details change, it keeps saying why.
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Newtown', 'OH', 'USA', 'us_other')
        tracker.redraft(self.state)
        self.assertEqual(self.state['requests'][ref]['body'].count(templates.NOT_RESIDENT), 1)
        # 3. No email anywhere: nothing can be done, and nothing changes.
        self.state['brokers']['me-wall'] = {'name': 'Form Only Broker', 'email': '', 'website': 'wall.example.com', 'rights_url': '', 'source': 'added by you'}
        wall = tracker.prepare_forms(self.state, 5)[0]
        before = dict(wall)
        with self.assertRaises(errors.Oops) as said:
            tracker.form_not_for_me(self.state, wall['ref'])
        self.assertIn('Ignore this broker', str(said.exception))
        self.assertEqual(wall, before)

    def test_the_dashboard_has_the_command(self):
        self.assertEqual(dashboard.arguments('notmine', {'ref': 'req-1a2b3c4d'})[:1], ['notmine'])
        with self.assertRaises(errors.Oops):
            dashboard.arguments('notmine', {})


class ResidencyBoxTests(FdbCase):
    def test_a_residency_box_is_outlined_and_never_ticked(self):
        steps, left = formfill.plan([field(0, 'By checking this box I confirm I am a California resident', type='checkbox', required=True),
                                     field(1, 'Yes', type='radio', group='Are you a resident of California?', required=True),
                                     field(2, 'No', type='radio', group='Are you a resident of California?', required=True),
                                     field(3, 'Delete my personal information', type='checkbox')], PROFILE, 'x')
        self.assertEqual(steps, [{'i': 0, 'mark': True}, {'i': 1, 'mark': True}, {'i': 2, 'mark': True}, {'i': 3, 'check': True}])
        self.assertEqual(len([note for note in left if 'only for residents' in note]), 2, 'one note per question')
        self.assertTrue(all('"r"' in note for note in left))

    def test_a_form_that_does_not_ask_where_you_live_is_left_as_it_was(self):
        steps, left = formfill.plan([field(0, 'I declare under penalty of perjury that I am the consumer', type='checkbox', required=True)], PROFILE, 'x')
        self.assertEqual(steps, [{'i': 0, 'mark': True}])
        self.assertNotIn('only for residents', ' '.join(left))
