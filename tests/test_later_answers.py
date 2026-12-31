"""Answers read wrong at first: one that invites a next request, one that found nothing, one mail for each address, and a
confirm link behind a mail service."""

import base64
import email.utils
from email.message import EmailMessage

from anti_data_broker import clock, formcheck, inbound, records, replies, tracker

from .support import FdbCase

MAIN, ONE, TWO = 'letters@' + 'mine.example.org', 'one@' + 'mine.example.org', 'two@' + 'mine.example.org'
TAKEN_CARE_OF = ('We got your recent consumer privacy request and have taken care of it. We keep a record of it, as the law asks. Any email addresses you gave have been added to our opt-out list. '
                 'In addition, you may submit a new request with any new or additional information for us to look at, at any time.')
NOTHING = ("In response to your opt-out request, we've queried our systems for records associated with your email address and did not discover any personal information in our control. "
           'In addition, we have added your email address to our global suppression list.')
PER_ADDRESS = 'We processed your request to delete data associated with email address "%s". We were unable to find a record associated with this email so there was no information to delete.'


def mailjet(url):
    return 'https://x1.mjt.lu/lnk/AAA/1/BBB/' + base64.urlsafe_b64encode(url.encode()).decode().rstrip('=')


class LaterAnswerTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile'].update(email=MAIN, email2=ONE + ', ' + TWO, reply_only=True)
        self.state['brokers']['moment'] = {'name': 'Moment Data', 'email': 'privacy@' + 'moment.example', 'website': 'www.moment.example', 'rights_url': ''}
        tracker.prepare(self.state, 5, 'moment')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'moment')
        self.ref, self.now, self.count = self.request['ref'], clock.now(), 0
        tracker.mark_sent(self.state, [self.ref])
        self.request['sent_at'] = self.now - 10 * clock.DAY

    def mail(self, text, to=MAIN, subject='Your privacy request', html=''):
        self.count += 1
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = 'privacy@' + 'moment.example', to, subject, '<l%d@x>' % self.count
        message['Date'] = email.utils.formatdate(self.now - clock.DAY + self.count)
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype='html')
        return inbound.place_message(self.state, message.as_bytes())

    def waiting(self):
        return [item['label'] for item in records.unsent(self.state)]

    def test_an_invitation_to_ask_again_asks_for_nothing(self):
        self.assertEqual(replies.classify(TAKEN_CARE_OF), 'done')
        self.assertEqual(replies.classify('We need more details. Please provide your home address.'), 'wants_details')
        self.mail(TAKEN_CARE_OF)
        self.assertEqual(self.request['state'], 'done', self.request['log'])

    def test_nothing_found_is_no_data_even_when_they_put_you_on_a_list(self):
        self.assertEqual(replies.classify(NOTHING), 'no_record')

    def test_one_that_was_taken_for_a_deletion_is_put_right(self):
        self.mail(NOTHING)
        self.request['state'], self.request['replies'][-1]['kind'] = 'done', 'done'
        self.assertEqual([f['kind'] for f in inbound.put_right(self.state)], ['no_record'])
        self.assertEqual(self.request['state'], 'no_record')

    def test_a_real_deletion_stays_done(self):
        self.mail('We have deleted all of your personal data and added your email address to our suppression list.')
        self.request.pop('put_right', None)
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'done'))

    def test_one_left_alone_is_read_again(self):
        self.mail(TAKEN_CARE_OF)
        self.request['state'], self.request['replies'][-1]['kind'] = 'sent', 'unconfirmed'
        self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(self.state)], ['done'])

    def test_a_mail_for_each_address_takes_back_the_question_about_the_others(self):
        self.mail(PER_ADDRESS % MAIN)
        self.assertEqual((self.request['state'], self.waiting()), ('no_record', ['answer-partial']))
        self.mail('We found no records about you. ' + '\n\n> ' + self.request['body'].replace('\n', '\n> '))
        self.assertEqual(self.waiting(), ['answer-partial'], 'the letter they quote names every address')
        self.mail(PER_ADDRESS % ONE, ONE)
        self.assertEqual(self.waiting(), ['answer-partial'], 'one is still open')
        self.mail(PER_ADDRESS % TWO, TWO)
        self.assertEqual((self.request['state'], self.waiting()), ('no_record', []), self.request['log'])

    def test_a_confirm_link_behind_a_mail_service_is_found_when_it_goes_to_their_site(self):
        theirs = 'https://moment.example/privacy/verify?token=AbC12'
        self.assertEqual(formcheck.unwrapped(mailjet(theirs)), theirs)
        for odd in ('https://x1.mjt.lu/lnk/AAA/1/BBB/%%%', 'https://x1.mjt.lu/lnk/', mailjet('javascript:alert(1)'), 'https://x1.mjt.lu.evil.example/lnk/a/' + mailjet(theirs)[-20:]):
            self.assertEqual(formcheck.unwrapped(odd), odd)
        ask = 'We received your deletion request. To protect your privacy, please confirm your deletion request by clicking the button.'
        page = '<p>' + ask + '</p><a href="%s">Yes, confirm this request</a>'
        self.mail(ask, html=page % mailjet('https://elsewhere.example/verify?token=1'))
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', ''))
        self.mail(ask, html=page % mailjet(theirs))
        self.assertEqual(self.request['verify_link'], theirs)
