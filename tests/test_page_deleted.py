"""Their page says your data is deleted, and no email ever does. And a form that nobody answers is looked at once more."""

from anti_data_broker import cli, clock, dashboard, errors, history, replies, storage, tracker

from .support import FdbCase

CONFIRM = 'Please click the link below to confirm your email: https://moment.example/confirm?t=abc1'


class PageDeletedTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['moment'] = {'name': 'Moment Data', 'email': '', 'website': 'www.moment.example', 'rights_url': 'https://moment.example/opt-out-form'}
        tracker.prepare_forms(self.state, 5, 'moment')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'moment')
        self.ref = self.request['ref']

    def lines(self):
        return [line[12:] for line in self.request['log']]

    def shown(self):
        storage.save(self.state)
        return next(e for e in dashboard.snapshot()['queue'] if e['ref'] == self.ref)

    def test_from_the_form(self):
        self.assertIn('closed', tracker.page_deleted(self.state, self.ref))
        self.assertEqual(self.request['state'], 'done')
        self.assertTrue(self.request['sent_at'])
        self.assertEqual(self.lines()[-2:], ['Form submitted.', 'Data deleted: their page said so.'])
        with self.assertRaises(errors.Oops):
            tracker.page_deleted(self.state, self.ref)

    def test_from_the_confirmation(self):
        tracker.mark_sent(self.state, [self.ref])
        replies.read_reply(self.state, self.ref, CONFIRM)
        self.assertEqual(self.request['state'], 'verify_email')
        tracker.page_deleted(self.state, self.ref)
        self.assertEqual((self.request['state'], self.request.get('verify_link')), ('done', None))
        self.assertEqual(self.lines()[-2:], ['You confirmed your email with them.', 'Data deleted: their page said so.'])

    def test_a_confirm_mail_before_the_form_was_marked_counts_the_form_too(self):
        self.request.update(state='form')  # put back on the list, so their mail comes while it waits there
        replies.read_reply(self.state, self.ref, CONFIRM)
        self.assertEqual(self.request['before_verify'], 'form')
        tracker.page_deleted(self.state, self.ref)
        self.assertEqual(self.lines()[-3:], ['Form submitted (they asked you to confirm your email).', 'You confirmed your email with them.', 'Data deleted: their page said so.'])
        self.assertEqual(self.request['via'], 'form')

    def test_only_while_a_form_or_confirmation_waits(self):
        tracker.mark_sent(self.state, [self.ref])
        with self.assertRaises(errors.Oops):
            tracker.page_deleted(self.state, self.ref)
        self.assertEqual(self.request['state'], 'sent')

    def test_a_mail_to_confirm_opens_it_again_and_a_receipt_does_not(self):
        tracker.page_deleted(self.state, self.ref)
        replies.read_reply(self.state, self.ref, 'Thank you. We have received your request.')
        self.assertEqual(self.request['state'], 'done')
        self.assertTrue(self.request['by_page'], 'a receipt in between changes nothing')
        replies.read_reply(self.state, self.ref, CONFIRM)
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', 'https://moment.example/confirm?t=abc1'))

    def test_with_a_form_for_each_address_only_that_one_closes(self):
        self.state['profile']['email2'] = 'other@example.org'
        tracker.each_email(self.state, self.ref)
        self.assertIn('1 of 2', tracker.page_deleted(self.state, self.ref))
        self.assertEqual(self.request['state'], 'form')
        self.assertIn('Data deleted: their page said so for email 1 of 2.', self.lines())
        self.assertIn('All 2', tracker.page_deleted(self.state, self.ref))
        self.assertEqual(self.request['state'], 'done')

    def test_a_silent_form_broker_comes_back_to_forms_even_with_an_email_address(self):
        self.state['brokers']['moment']['email'] = 'privacy@' + 'moment.example'
        self.assertEqual(self.shown()['again'], '')
        tracker.mark_sent(self.state, [self.ref])
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        self.request['due_at'] = clock.now() - 1
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1)
        self.assertEqual((self.request['state'], self.state.get('mail', [])), ('form', []))
        self.assertEqual(self.shown()['again'], clock.day(clock.now()))
        tracker.page_deleted(self.state, self.ref)
        self.assertEqual(self.lines()[-2:], ['Reminder form submitted.', 'Data deleted: their page said so.'])

    def test_one_that_answered_by_email_or_whose_form_does_not_work_is_written_to(self):
        self.state['brokers']['moment']['email'] = 'privacy@' + 'moment.example'
        tracker.mark_sent(self.state, [self.ref])
        for change in ({'state': 'acknowledged'}, {'state': 'sent', 'form_walls': ['form_broken']}):
            self.state['mail'] = []
            self.request.pop('reminded', None)
            self.request.update(due_at=clock.now() - 1, **change)
            tracker.chase(self.state)
            self.assertEqual([m['label'] for m in self.state['mail']], ['reminder'])

    def test_the_command_and_undo(self):
        storage.save(self.state)
        self.assertEqual(dashboard.arguments('pagedeleted', {'ref': self.ref}), ['pagedeleted', self.ref])
        self.assertEqual(cli.main(['pagedeleted', self.ref]), 0)
        self.assertEqual(storage.load()['requests'][self.ref]['state'], 'done')
        self.assertEqual(cli.main(['undo', history.recent(storage.load())[0]['id']]), 0)
        self.assertEqual(storage.load()['requests'][self.ref]['state'], 'draft')
