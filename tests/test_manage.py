"""Fixing mistakes by hand under Manage: the status, the form and the address."""

from anti_data_broker import clock, dashboard, errors, formcheck, history, manage, records, replies, rounds, tracker

from .support import FdbCase

FORM = 'https://somebroker.example/privacy-request'
RIGHT = 'https://forms.example.org/delete-me'
ONE, TWO = 'avery.one@mine.example', 'avery.two@mine.example'


class ManageTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['some'] = {'name': 'Some Broker Data', 'email': 'privacy@' + 'somebroker.example', 'website': 'https://somebroker.example', 'rights_url': FORM}
        tracker.prepare(self.state, 5, 'some broker')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'some')
        self.ref = self.request['ref']

    def sent(self):
        tracker.mark_sent(self.state, [self.ref])

    def click(self, what, change):
        """As the command line does it: a copy is kept first, so that it can be undone."""
        kept = history.before(self.state, [self.ref])
        said = change()
        history.record(self.state, what, kept)
        return said

    def queue(self):
        self.state.setdefault('mail', []).append({'ref': self.ref, 'label': 'reminder', 'subject': 's', 'body': 'b'})

    def test_a_closed_request_can_be_opened_again_and_undone(self):
        self.sent()
        due = self.request['due_at']
        replies.read_reply(self.state, self.ref, 'Your data has been deleted from our systems.')
        self.assertEqual(self.request['state'], 'done')
        said = self.click('setstatus', lambda: manage.set_status(self.state, self.ref, 'sent'))
        self.assertEqual((self.request['state'], self.request['due_at']), ('sent', due))
        self.assertIn('Nothing was sent', said)
        self.assertIn('You changed the status to Sent; Waiting (it was: they say deleted).', self.request['log'][-1])
        history.undo(self.state, history.recent(self.state)[0]['id'])
        self.assertEqual(self.state['requests'][self.ref]['state'], 'done')

    def test_every_status_can_follow_every_other(self):
        self.sent()
        for one in manage.STATUSES:
            for other in manage.STATUSES:
                if one != other:
                    if self.request['state'] != one:
                        manage.set_status(self.state, self.ref, one)
                    manage.set_status(self.state, self.ref, other)
                    self.assertEqual(self.request['state'], other)
                    self.assertEqual(bool(self.request['due_at']), other not in manage.SET_ASIDE, (one, other))
                    self.assertEqual([k for k in manage.SET_ASIDE.values() if k in self.request], [manage.SET_ASIDE[other]] if other in manage.SET_ASIDE else [])
        with self.assertRaises(errors.Oops):
            manage.set_status(self.state, self.ref, self.request['state'])
        with self.assertRaises(errors.Oops):
            manage.set_status(self.state, self.ref, 'form')

    def test_try_them_again_goes_back_to_where_it_was(self):
        self.sent()
        manage.set_status(self.state, self.ref, 'acknowledged')
        manage.set_status(self.state, self.ref, 'wont_delete')
        manage.set_status(self.state, self.ref, 'unreachable')
        tracker.unreachable(self.state, self.ref, undo=True)
        self.assertEqual(self.request['state'], 'acknowledged')

    def test_the_deadline_stays_or_starts_again(self):
        self.sent()
        self.request.update(state='done', due_at=clock.now() - clock.DAY)
        self.assertIn('reminder', manage.set_status(self.state, self.ref, 'sent'))
        self.request['reminded'] = 5
        manage.set_status(self.state, self.ref, 'sent', fresh=True)
        self.assertGreater(self.request['due_at'], clock.now() + 20 * clock.DAY)
        self.assertNotIn('reminded', self.request)

    def test_what_waits_to_go_is_set_aside_unless_you_keep_it(self):
        self.sent()
        self.queue()
        self.assertNotIn('set aside', manage.set_status(self.state, self.ref, 'acknowledged', keep=True))
        self.assertEqual(len(self.state['mail']), 1)
        self.assertIn('set aside', manage.set_status(self.state, self.ref, 'done'))
        self.assertEqual(self.state['mail'], [])
        self.queue()
        manage.set_status(self.state, self.ref, 'wont_delete', keep=True)
        self.assertEqual(self.state['mail'], [], 'nothing more goes to one that refuses')

    def test_a_letter_that_never_went_does_not_wait_for_an_answer(self):
        with self.assertRaises(errors.Oops):
            manage.set_status(self.state, self.ref, 'sent')
        self.assertEqual(self.request['state'], 'draft')
        manage.set_status(self.state, self.ref, 'no_record')
        self.assertFalse(records.unsent(self.state))

    def test_a_status_leaves_no_old_link_behind(self):
        self.sent()
        self.request.update(state='verify_email', verify_link='https://somebroker.example/c', before_verify='sent')
        manage.set_status(self.state, self.ref, 'acknowledged')
        self.assertFalse([k for k in self.request if k.startswith(('verify_', 'before_'))])

    def test_a_later_reply_still_counts(self):
        self.sent()
        manage.set_status(self.state, self.ref, 'done')
        manage.set_status(self.state, self.ref, 'sent')
        replies.read_reply(self.state, self.ref, 'Your data has been deleted from our systems.')
        self.assertEqual(self.request['state'], 'done')

    def test_the_form_comes_back_whatever_the_status(self):
        self.sent()
        self.request.update(state='done', answers=['form_broken', 'wants_id', 'partial'], form_walls=['site_blocked'], their_ref='A-1')
        self.queue()
        self.assertIn('toform', dashboard.can_do(self.state, self.request, []))
        manage.back_to_form(self.state, self.ref)
        self.assertTrue(records.form_waiting(self.request))
        self.assertFalse(formcheck.unusable_form(self.request))
        self.assertEqual((self.state['mail'], self.request['answers']), ([], ['partial']))
        self.assertNotIn('toform', dashboard.can_do(self.state, self.request, []))
        with self.assertRaises(errors.Oops):
            manage.back_to_form(self.state, self.ref)
        manage.set_status(self.state, self.ref, 'sent')
        self.assertTrue(tracker.form_went_in(self.request))

    def test_the_form_link_you_give_stays(self):
        self.sent()
        for bad in ('', 'somewhere', 'javascript:alert(1)', 'https://user@site.example/x', 'ftp://site.example/'):
            with self.assertRaises(errors.Oops, msg=bad):
                manage.form_link(self.state, self.ref, bad)
        manage.form_link(self.state, self.ref, RIGHT.replace('https', 'http'))
        self.assertEqual(self.request['form_url'], RIGHT)
        manage.back_to_form(self.state, self.ref)
        replies.read_reply(self.state, self.ref, 'Please submit your deletion request through our web form at https://somebroker.example/other-form')
        self.assertEqual(formcheck.known_form(self.state, self.request), RIGHT)
        formcheck.find_forms_in_policies(self.state, read=lambda *a: self.fail('their page was read for another form'))

    def test_the_address_is_corrected_without_writing(self):
        self.sent()
        right = 'dpo@' + 'somebroker.example'
        self.click('newemail', lambda: manage.new_email(self.state, self.ref, right))
        self.assertEqual((self.state['brokers']['some']['email'], self.request['state']), (right, 'sent'))
        for bad in ('', 'not an address', right):
            with self.assertRaises(errors.Oops):
                manage.new_email(self.state, self.ref, bad)
        history.undo(self.state, history.recent(self.state)[0]['id'])
        self.assertNotEqual(self.state['brokers']['some']['email'], right)

    def test_an_address_added_where_there_was_none_can_be_undone(self):
        self.sent()
        self.state['brokers']['some']['email'] = ''
        self.click('newemail', lambda: manage.new_email(self.state, self.ref, 'dpo@' + 'somebroker.example'))
        history.undo(self.state, history.recent(self.state)[0]['id'])
        self.assertEqual(self.state['brokers']['some']['email'], '')

    def test_one_address_of_several(self):
        self.sent()
        rounds.start(self.request, [ONE, TWO])
        states = lambda: {r['email']: r['state'] for r in (rounds.put_away(self.request), self.request['rounds'])[1]}
        manage.set_status(self.state, self.ref, 'done', address=TWO)
        self.assertEqual(states(), {ONE: 'form', TWO: 'done'})
        self.assertEqual(rounds.address(self.request), ONE)
        manage.set_status(self.state, self.ref, 'done')
        self.assertEqual(states(), {ONE: 'done', TWO: 'done'})
        manage.back_to_form(self.state, self.ref, TWO)
        self.assertEqual((states(), rounds.address(self.request)), ({ONE: 'done', TWO: 'form'}, TWO))
        self.assertIn(TWO, self.request['body'])
        self.assertNotIn(ONE, self.request['body'])
        manage.set_status(self.state, self.ref, 'wont_delete')
        with self.assertRaises(errors.Oops):
            manage.set_status(self.state, self.ref, 'unreachable', address=ONE)
        manage.set_status(self.state, self.ref, 'sent', address=TWO)
        self.assertEqual(states(), {ONE: 'done', TWO: 'sent'})
        with self.assertRaises(errors.Oops):
            manage.set_status(self.state, self.ref, 'done', address='someone@else.example')

    def test_an_ignored_broker_is_left_alone(self):
        self.sent()
        self.state['skip'] = ['some']
        for change in (lambda: manage.set_status(self.state, self.ref, 'done'), lambda: manage.back_to_form(self.state, self.ref),
                       lambda: manage.form_link(self.state, self.ref, RIGHT), lambda: manage.new_email(self.state, self.ref, 'dpo@' + 'somebroker.example')):
            with self.assertRaises(errors.Oops):
                change()

    def test_what_the_page_may_ask_for(self):
        ref = 'req-00000001'
        self.assertEqual(dashboard.arguments('setstatus', {'ref': ref, 'status': 'done', 'email': ONE, 'keep': True}), ['setstatus', ref, 'done', '--email', ONE, '--keep'])
        self.assertEqual(dashboard.arguments('toform', {'ref': ref}), ['toform', ref])
        self.assertEqual(dashboard.arguments('formlink', {'ref': ref, 'url': RIGHT}), ['formlink', ref, RIGHT])
        for command, given in (('setstatus', {'ref': ref, 'status': 'draft'}), ('setstatus', {'status': 'done'}), ('toform', {}), ('formlink', {'ref': ref, 'url': '--x'}),
                               ('newemail', {'ref': ref}), ('setstatus', {'ref': ref, 'status': 'done', 'email': '--fresh'})):
            with self.assertRaises(errors.Oops):
                dashboard.arguments(command, given)
        self.assertNotIn('%SETTABLE%', dashboard.PAGE)
