"""A request that closed, while the broker still needs something from you: for another of your addresses, or later on."""

import email.utils
from email.message import EmailMessage

from anti_data_broker import clock, dashboard, inbound, replies, storage, tracker

from .support import FdbCase

ONE, TWO = 'one@' + 'mine.example.org', 'two@' + 'mine.example.org'
LOG_IN = 'We received a request to delete your data under %s. As you have an account, this request must be resubmitted while logged in.'
DONE = 'We completed your request to delete data associated with the email address %s. Your data has been deleted.'
CONFIRM = 'We received your deletion request for %s. Please confirm your deletion request by clicking the link: https://moment.example/confirm?t=AbC12'


class ClosedRequestTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile']['email2'] = ONE + ', ' + TWO
        self.state['brokers']['moment'] = {'name': 'Moment Data', 'email': 'privacy@' + 'mail.moment.example', 'website': 'www.moment.example', 'rights_url': ''}
        tracker.prepare(self.state, 5, 'moment')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'moment')
        self.ref, self.now, self.count = self.request['ref'], clock.now(), 0
        tracker.mark_sent(self.state, [self.ref])
        self.request['sent_at'] = self.now - 10 * clock.DAY

    def mail(self, text, to, days, subject='Your privacy request', sender='privacy@' + 'verify.moment.example'):
        self.count += 1
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = sender, to, subject, '<c%d@x>' % self.count
        message['Date'] = email.utils.formatdate(self.now + days * clock.DAY)
        message.set_content(text)
        return inbound.place_message(self.state, message.as_bytes())

    def test_done_for_one_address_leaves_the_other_open(self):
        self.mail(LOG_IN % ONE, ONE, -5)
        self.assertEqual((self.request['state'], self.request['log_in_as']), ('message', ONE))
        tracker.message_read(self.state, self.ref, 'answered')
        self.mail(LOG_IN % TWO, TWO, -4.9)
        self.mail(DONE % TWO, TWO, -4)
        self.assertEqual((self.request['state'], self.request.get('log_in_as')), ('message', ONE), self.request['log'])
        storage.save(self.state)
        self.assertEqual([m['mailbox'] for m in dashboard.snapshot()['messages']], [ONE])
        self.mail(DONE % ONE, ONE, -3)
        self.assertEqual(self.request['state'], 'done', self.request['log'])

    def test_an_older_mail_about_the_other_address_read_later_opens_it_again(self):
        self.mail(DONE % TWO, TWO, -4)
        self.assertEqual(self.request['state'], 'done')
        self.assertIsNone(self.mail(LOG_IN % TWO, TWO, -5))
        self.assertEqual(self.request['state'], 'done')
        self.mail(LOG_IN % ONE, ONE, -5)
        self.assertEqual(self.request['state'], 'message')

    def test_a_closed_request_opens_again_only_when_they_need_you(self):
        self.mail('We have deleted all of your personal data.', ONE, -5)
        self.assertEqual(self.request['state'], 'done')
        for text in ('We received your privacy request and will process it.', 'To opt out, please use our web form: https://moment.example/form', DONE % ONE,
                     'Access code: 482913. Use it to view your privacy request in our portal. It is valid for 15 minutes.',
                     'Please send a copy of your photo ID to process your deletion request.', 'Your order has shipped. Log in to your account to see it.'):
            self.assertIsNone(self.mail(text, ONE, -4), text)
            self.assertEqual(self.request['state'], 'done', text)
        self.assertIsNone(self.mail(LOG_IN % ONE, ONE, -4, sender='privacy@' + 'elsewhere.example'))
        self.assertIsNone(self.mail(LOG_IN % ONE, ONE, -4, subject='Our winter sale'))
        self.assertEqual(self.request['state'], 'done')
        self.assertEqual(self.mail(LOG_IN % ONE, ONE, -3)['kind'], 'log_in')
        self.assertEqual(self.request['state'], 'message')
        self.assertGreater(self.request['due_at'], self.now)
        self.assertIn('Open again', '\n'.join(self.request['log']))

    def test_a_link_to_confirm_opens_it_again(self):
        self.mail('We have deleted all of your personal data.', ONE, -5)
        self.mail(CONFIRM % TWO, TWO, -4)
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', 'https://moment.example/confirm?t=AbC12'))

    def test_a_mail_to_confirm_right_after_their_page_said_deleted_opens_it_again(self):
        self.request.update(state='done', by_page=True)
        self.mail(CONFIRM % ONE, ONE, 0.001)
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', 'https://moment.example/confirm?t=AbC12'))

    def test_what_you_closed_yourself_and_what_closed_long_ago_stays_closed(self):
        self.mail('We have deleted all of your personal data.', ONE, -5)
        self.request['set_at'] = self.now
        self.assertIsNone(self.mail(LOG_IN % ONE, ONE, -4))
        self.request.pop('set_at')
        self.request['replies'][0]['at'] -= 70 * clock.DAY
        self.request['sent_at'] -= 70 * clock.DAY
        self.assertIsNone(self.mail(LOG_IN % ONE, ONE, -4))
        self.assertEqual(self.request['state'], 'done')

    def test_a_reply_pasted_in_still_changes_nothing(self):
        self.mail('We have deleted all of your personal data.', ONE, -5)
        replies.read_reply(self.state, self.ref, LOG_IN % ONE)
        self.assertEqual(self.request['state'], 'done')
