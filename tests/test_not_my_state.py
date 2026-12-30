"""A form only for residents of somewhere you do not live: never ticked for you, and the request carries on by email."""

import contextlib
import copy
import io
from unittest import mock

from anti_data_broker import cli, clock, dashboard, errors, formcheck, formfill, history, keep, person, records, replies, storage, templates, tracker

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
        self.assertIn('press "Ignore"', str(said.exception))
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


class SecondTimeTests(FdbCase):
    """You said their form cannot be used, they got a letter about it, and their automatic reply sends you to a form again."""
    REPLY = ('We do not process privacy requests received via email. If you would like to opt out, please use our Opt-Out Form: https://www.broker1.example.com/optout '
             'If you are a resident of a state that has a privacy law and would like to delete your information, please visit our request form: https://www.broker1.example.com/privacy-rights')

    def looped(self, reply=REPLY, kind='not_resident'):
        request = self.sent_request('us_other')
        self.told(request, reply)
        self.assertEqual(request['state'], 'form')
        tracker.form_wall(self.state, request['ref'], kind)
        records.clear_mail(self.state, lambda item: True)
        with mock.patch.object(tracker, 'after_wall', return_value=''):  # as versions up to 1.5.0 left it: back in Forms with the same form
            self.told(request, reply + ' [2]')
        self.assertEqual(request['state'], 'form')
        return request

    def answered(self, reply, kind='not_resident', sent=True):
        request = self.sent_request('us_other')
        self.told(request, reply)
        tracker.form_wall(self.state, request['ref'], kind)
        if sent:
            records.clear_mail(self.state, lambda item: True)
        return request

    ONLY = 'We do not take requests by email. Please use our request form: https://www.broker1.example.com/privacy-rights'

    def test_the_same_form_again_is_a_second_refusal_without_a_press(self):
        request = self.answered(self.ONLY)
        said = self.told(request, self.ONLY + ' [2]')
        self.assertEqual((request['state'], said['answer']['kind'], [m['label'] for m in self.state['mail']]), ('refused', 'final_notice', ['final-notice']))
        self.assertIn('refusing twice', said['meaning'])

    def test_a_form_for_everyone_in_the_same_mail_takes_its_place(self):
        request = self.answered(self.REPLY)
        said = self.told(request, self.REPLY + ' [2]')
        self.assertEqual((request['state'], request['form_url'], said['answer'], self.state['mail']), ('form', 'https://www.broker1.example.com/optout', None, []))

    def test_a_new_form_or_an_answer_not_sent_yet_or_a_broken_form_is_no_refusal(self):
        new = self.answered(self.ONLY)
        self.told(new, 'Please use our request form: https://www.broker1.example.com/request-form')
        self.assertEqual((new['state'], new['form_url']), ('form', 'https://www.broker1.example.com/request-form'))
        self.setUp()
        self.assertEqual((self.told(self.answered(self.ONLY, sent=False), self.ONLY + ' [2]')['answer']), None)
        self.setUp()
        broken = self.answered(self.ONLY, kind='form_broken')
        self.told(broken, self.ONLY + ' [2]')
        self.assertEqual(broken['state'], 'form')

    def test_a_privacy_services_opt_out_form_is_known_by_the_words_before_it(self):
        home = 'https://privacyportal.' + 'onetrust.com/webform/1a2b/'
        broker = {'name': 'B', 'email': 'privacy@' + 'b.example.com', 'website': 'b.example.com'}
        text = ('- Opt-Out Requests: Click here <' + home + '1111> to opt out of the sale of personal information. Authorized agents can use the form here <' + home + '2222> . '
                '- Deletion and Other Requests: To exercise any other right, click here <' + home + '3333>')
        self.assertEqual(formcheck.opt_out_form(text, broker, [home + '3333']), home + '1111')
        self.assertEqual(formcheck.opt_out_form(text, broker, [home + '1111', home + '3333']), '')
        self.assertEqual(formcheck.opt_out_form('To opt out of marketing emails click here ' + home + '4444', broker, []), '')

    def told(self, request, text):
        said = replies.read_reply(self.state, request['ref'], text)
        keep.keep(self.state, request['ref'], text='Subject: Re\n\n' + text, kind=said['kind'], how='pasted')
        return said

    def test_their_form_for_opting_out_is_tried_first(self):
        request = self.looped()
        self.assertTrue(request['form_url'].endswith('/privacy-rights'))
        self.assertEqual(tracker.after_wall(self.state, request, 'not_resident'), 'other')
        result = tracker.form_not_for_me(self.state, request['ref'])
        self.assertEqual((request['state'], request['form_url'], result['answer'], self.state['mail']), ('form', 'https://www.broker1.example.com/optout', None, []))
        self.assertIn('This may be the same form', result['meaning'])
        self.assertIn('This may be the same form', dashboard.warned(self.state, request['ref'])['warnings'][0])
        self.told(request, self.REPLY + ' [3]')  # the same mail once more does not bring the first form back
        self.assertEqual(request['form_url'], 'https://www.broker1.example.com/optout')
        # That one is not for you either: it counts as refusing twice, and never goes round again.
        self.assertEqual(tracker.after_wall(self.state, request, 'not_resident'), 'refused')
        tracker.form_not_for_me(self.state, request['ref'])
        self.assertEqual(request['state'], 'refused')

    def test_only_one_other_form_is_tried_and_then_any_trouble_with_it_is_a_refusal(self):
        ref = self.looped(self.REPLY + ' Or visit https://www.broker1.example.com/do-not-sell .')['ref']
        tracker.form_not_for_me(self.state, ref)
        for kind in ('not_resident', 'form_broken', 'site_blocked', 'wants_id'):
            state = copy.deepcopy(self.state)
            result = tracker.form_demands_id(state, ref) if kind == 'wants_id' else tracker.form_wall(state, ref, kind)
            self.assertEqual((state['requests'][ref]['state'], result['answer']['kind'], len(state['mail'])), ('refused', 'final_notice', 1), kind)

    def test_a_form_that_does_not_work_at_either_address_cannot_be_reached(self):
        request = self.looped(kind='form_broken')
        tracker.form_wall(self.state, request['ref'], 'form_broken')
        self.assertTrue(request['form_url'].endswith('/optout'))
        tracker.form_wall(self.state, request['ref'], 'form_broken')
        self.assertEqual(request['state'], 'unreachable')

    def test_with_no_other_form_it_is_refused_twice_with_a_final_letter(self):
        request = self.looped('We do not take requests by email. Please use our request form: https://www.broker1.example.com/privacy-rights')
        result = tracker.form_not_for_me(self.state, request['ref'])
        self.assertEqual((request['state'], 'via' in request, result['answer']['kind']), ('refused', False, 'final_notice'))
        self.assertIn(templates.FORM_AGAIN, result['answer']['body'])
        self.assertNotIn(templates.DECLINED, result['answer']['body'])
        self.assertEqual([m['label'] for m in self.state['mail']], ['final-notice'])
        for _ in range(2):  # before it goes, and after: their automatic reply changes nothing
            self.told(request, 'We do not take requests by email. Please use our request form: https://www.broker1.example.com/privacy-rights ' + str(_))
            self.assertEqual((request['state'], len(self.state['mail'])), ('refused', 1 - _))
            records.clear_mail(self.state, lambda item: True)
        self.assertEqual(tracker.notices_over(self.state), [])
        request['notice_due'] = clock.now() - 1
        self.assertEqual((tracker.notices_over(self.state), request['state']), (['Example Broker 1'], 'wont_delete'))

    def test_word_that_it_is_deleted_still_closes_it(self):
        request = self.looped('We do not take requests by email. Please use our request form: https://www.broker1.example.com/privacy-rights')
        tracker.form_not_for_me(self.state, request['ref'])
        self.told(request, 'We have deleted your personal information from our systems.')
        self.assertEqual(request['state'], 'done')

    def out_of_reach(self, kind, reply):
        request = self.looped(reply, kind)
        result = tracker.form_wall(self.state, request['ref'], kind)
        self.assertEqual((request['state'], result['answer'], self.state['mail']), ('unreachable', None, []))

    def test_a_form_that_does_not_work_ends_as_cannot_be_reached(self):
        self.out_of_reach('form_broken', 'We do not take requests by email. Please use our request form: https://www.broker1.example.com/privacy-rights')

    def test_a_site_that_blocks_you_ends_as_cannot_be_reached(self):
        self.out_of_reach('site_blocked', self.REPLY)  # the same site, so no use trying its other form

    def test_the_second_time_can_be_undone(self):
        request = self.looped()
        ref, before = request['ref'], request['form_url']
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['notmine', ref]), 0)
            self.assertNotEqual(storage.load()['requests'][ref]['form_url'], before)
            history.undo(state := storage.load(), history.recent(state)[0]['id'])
        self.assertEqual((state['requests'][ref]['state'], state['requests'][ref]['form_url']), ('form', before))

    def test_only_an_opt_out_form_of_theirs_counts(self):
        broker = {'name': 'B', 'website': 'broker1.example.com; sister.example.org'}
        for text, wanted in (('https://www.sister.example.org/removal', 'https://www.sister.example.org/removal'), ('https://elsewhere.example.net/opt-out', ''), ('https://broker1.example.com/optout?id=77', ''),
                             ('https://broker1.example.com/email-optout', ''), ('https://broker1.example.com/agent-opt-out', ''), ('https://broker1.example.com/privacy', ''), ('https://broker1.example.com/tried-opt-out/', ''),
                             ('https://broker1.example.com/do-not-sell or https://broker1.example.com/opt-out', 'https://broker1.example.com/opt-out')):
            self.assertEqual(formcheck.opt_out_form(text, broker, ['https://www.broker1.example.com/tried-opt-out']), wanted, text)
