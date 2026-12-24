"""Mail that opens like a receipt and says something plainer further on: nothing held, only by form, your phone's ID."""

from email.message import EmailMessage

from anti_data_broker import clock, dashboard, formwatch, inbound, keep, manage, records, replies, storage, tracker

from .support import FdbCase

SITE = 'https://plain.example'
THANKS = 'Thank you for contacting us. '
NOTHING = THANKS + 'We searched our systems and located no records associated with the details you gave.'
BY_FORM = THANKS + 'Privacy requests must be submitted through our privacy request form (' + SITE + '/my-data).'
AD_ID = THANKS + 'We only keep mobile advertising IDs, so names do not find anyone. You must submit the advertising identifier of your phone to us.'
CONFIRM = 'We received a privacy request from this address. If you made it, confirm it here: ' + SITE + '/privacy-request/AbC-12'


class PlainAnswerTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['plain'] = {'name': 'Plainly Data', 'email': 'privacy@' + 'plain.example', 'website': SITE, 'rights_url': SITE + '/privacy'}
        tracker.prepare(self.state, 5, 'plainly')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'plain')
        self.ref = self.request['ref']
        tracker.mark_sent(self.state, [self.ref])

    def means(self, kind, *texts):
        for text in texts:
            self.assertEqual(replies.classify(text), kind, text)

    def test_nothing_held(self):
        self.means('no_record', NOTHING, THANKS + "We're unable to locate any data connected to the email address provided.",
                   'We have received your request. We searched and did not identify any personal data associated with you.',
                   THANKS + 'We have checked that a@' + 'x.example and b@' + 'x.example are not stored in our database.')
        self.means('received', THANKS + 'So far we have located no records associated with you.',
                   THANKS + 'We have located no records associated with you yet.',
                   THANKS + 'If we have found no records associated with you, we will say so.',
                   THANKS + "We're unable to locate any records connected to you, but we continue to search.",
                   THANKS + 'We located records associated with you.')

    def test_only_by_form(self):
        self.means('use_form', BY_FORM, THANKS + 'These requests cannot be made through privacy@' + 'plain.example.',
                   THANKS + 'If you wish to submit a consumer privacy request, please follow the directions in our privacy policy.',
                   'We require that individuals submit such requests through our online privacy portal. This inbox is not monitored. For other questions please email help@' + 'plain.example.')
        self.means('received', THANKS + 'For future requests, privacy requests must be submitted through our portal.')
        self.means('moved', 'This inbox is not monitored. Please send your request to privacy@' + 'plain.example.')

    def test_the_advertising_id_of_your_phone(self):
        self.means('wants_ad_id', AD_ID, THANKS + 'We closed your request because it did not include the mobile advertising ID of your device.',
                   THANKS + 'We need the technical identifier of your browser to find what we hold.')
        self.means('received', THANKS + 'We only keep mobile advertising IDs and cookies.',
                   THANKS + 'We have opted out your email address. For the rest, you must submit your advertising ID on our page.')

    def test_no_reminder_goes_to_one_that_wants_the_ad_id(self):
        self.assertIsNone(replies.read_reply(self.state, self.ref, AD_ID)['answer'])
        self.assertEqual((self.request['state'], self.state.get('mail', [])), ('acknowledged', []))
        self.request['due_at'] = clock.now() - clock.DAY
        storage.save(self.state)
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == self.ref)
        self.assertEqual((row['overdue'], row['status']), (False, 'Answered; "Received" (wants your ad ID)'))
        self.assertIn('advertising ID', row['note'])
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        replies.read_reply(self.state, self.ref, THANKS)
        self.assertTrue(records.wants_ad_id(self.request), 'a receipt changes nothing')
        manage.set_status(self.state, self.ref, 'sent')
        self.assertFalse(records.wants_ad_id(self.request))
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1)

    def test_a_link_to_confirm_with_no_word_on_it(self):
        self.assertEqual(replies.read_reply(self.state, self.ref, CONFIRM)['kind'], 'click_link')
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', SITE + '/privacy-request/AbC-12'))
        self.assertEqual(replies.confirm_here_link(self.state['brokers']['plain'], CONFIRM.replace('plain.example', 'stranger.example')), '')

    def saved(self, text, kind='received', ident='<p1@x>'):
        message = EmailMessage()
        message['From'], message['Subject'] = 'privacy@' + 'plain.example', 'Your request'
        message.set_content(text)
        keep.keep(self.state, self.ref, message.as_bytes(), ident=ident, kind=kind, how='subject')
        self.request['replies'][-1]['at'] = clock.now() - 60
        self.request['state'] = 'acknowledged'

    def test_misfiled_mail_is_read_again_once(self):
        for text, kind, state in ((NOTHING, 'no_record', 'no_record'), (BY_FORM, 'use_form', 'form'), (AD_ID, 'wants_ad_id', 'acknowledged'), (CONFIRM, 'click_link', 'verify_email')):
            self.request.update(replies=[])
            self.request.pop('left_read_again', None)
            self.saved(text, ident='<' + kind + '@x>')
            self.assertEqual(inbound.read_left_alone_again(self.state), [{'broker': 'Plainly Data', 'kind': kind}])
            self.assertEqual(self.request['state'], state)
            self.assertIn(kind, formwatch.LEFT_ALONE)
            self.assertEqual(inbound.read_left_alone_again(self.state), [])

    def test_what_came_later_or_you_said_is_kept(self):
        self.saved(NOTHING)
        self.saved(THANKS, kind='wants_details', ident='<p2@x>')
        self.assertEqual(inbound.read_left_alone_again(self.state), [], 'a later mail asks for something')
        self.request['replies'].pop()
        self.request.pop('left_read_again')
        self.request['set_at'] = clock.now()
        self.assertEqual((inbound.read_left_alone_again(self.state), self.request['state']), ([], 'acknowledged'))
