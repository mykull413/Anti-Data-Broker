"""Mail that was missed or read wrong: a broker with several websites, one that goes by another name, a number that tells two
companies apart, receipts passed over, and receipts taken for something else."""

import email.utils
from email.message import EmailMessage

from anti_data_broker import clock, formcheck, inbound, keep, records, replies, tracker

from .support import FdbCase

MAIN = 'letters@' + 'mine.example.org'
SERVICE = 'noreply@' + 'm.onetrust.com'
CHECKED = ('Request received. Thank you for confirming your email address. We have received your privacy request and will review it under the laws that apply. '
           'We may contact you if additional information or identity verification is necessary. You can expect a response within 45 days.')
PORTAL = ('Data rights request update. We have confirmed your email and your request has been sent to our privacy team. They will review your request as soon as possible. '
          'In some cases, our data privacy team may require additional information from you, which will also be sent through the portal.')
ECHO = ('Your request has been successfully submitted. We may not be able to find your records with just your email address. Providing more information helps us process your request quickly.: '
        'Provide additional information. Zip code: 00000')
UNWATCHED = ('Confirmation of receipt. Your request was received by our team. No further action is required on your part. This email is not monitored. '
             'If you have any questions please contact service@' + 'moment.example.')
SOURCES = ('We have received your request and will process it under the privacy laws. We will leave you out and direct the data sources we work with to do the same. '
           'No further action is needed on your part. From: you@' + 'mine.example.org')
IF_LOCATED = ('We do not receive or store emails with their related information. If your information was submitted with other identifiers and in any way located in our system, '
              'it will be moved out of the active database to our opt-out list.')
OPT_OUT_ONLY = 'Opt-out request completed. Your request to opt out of the sale or sharing of your personal information has been completed. Request type: do not sell (opt-out).'
HONORED = 'Hello, we are writing to confirm that we will honor your requests for deletion. You will get an email from our system that asks you to confirm.'


class WordingTests(FdbCase):
    def test_receipts_are_read_as_receipts(self):
        for text in (CHECKED, PORTAL, ECHO, UNWATCHED, SOURCES, IF_LOCATED, OPT_OUT_ONLY):
            self.assertEqual(replies.classify(text), 'received', text)

    def test_what_asks_or_moves_still_does(self):
        for text, kind in (('We received your request. We need additional information or identity verification. Please provide your date of birth.', 'wants_details'),
                           ('Your request was received. No further action is required on your part here. Requests should be directed to privacy@' + 'other.example.', 'moved'),
                           ('Your request was received. This mailbox is not monitored. Please send your request to privacy@' + 'other.example.', 'moved')):
            self.assertEqual(replies.classify(text), kind, text)


class SitesTests(FdbCase):
    def test_every_website_listed_counts(self):
        broker = {'email': 'a@' + 'one.example', 'website': 'www.one.example; https://www.two.example, three.example'}
        self.assertEqual(formcheck.their_domains(broker), {'one.example', 'two.example', 'three.example'})

    def test_a_name_the_registry_cut_off_does_not(self):
        whole = '; '.join('site%02d.example' % n for n in range(40))[:formcheck.SITES_CUT]
        found = formcheck.their_domains({'website': whole})
        self.assertNotIn(whole.rsplit('; ', 1)[1], found)
        self.assertIn('site05.example', found)
        self.assertEqual(formcheck.their_domains({'website': 'www.one.example; https://www.r'}), {'one.example'})


class MissedMailTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile'].update(email=MAIN)
        self.now, self.count = clock.now(), 0
        self.moment = self.broker('moment', 'Moment Data', 'moment.example', website='www.moment.example; www.momentlift.example')
        self.other = self.broker('harbor', 'Harbor Partners', 'harbor.example')

    def broker(self, key, name, domain, website=''):
        self.state['brokers'][key] = {'name': name, 'email': 'privacy@' + domain, 'website': website or 'www.' + domain, 'rights_url': ''}
        tracker.prepare(self.state, 5, key)
        request = next(r for r in self.state['requests'].values() if r['broker'] == key)
        tracker.mark_sent(self.state, [request['ref']])
        request['sent_at'] = self.now - 10 * clock.DAY
        return request

    def mail(self, text, sender, subject, ago=1, answers=''):
        self.count += 1
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = sender, MAIN, subject, '<m%d@x>' % self.count
        message['Date'] = email.utils.formatdate(self.now - ago * clock.DAY + self.count)
        if answers:
            message['In-Reply-To'] = answers
        message.set_content(text)
        return message

    def read(self, *args, **more):
        return inbound.place_message(self.state, self.mail(*args, **more).as_bytes())

    def submitted(self, request):
        request['via'] = 'form'
        records.log(request, 'Form submitted.')

    def test_mail_from_their_second_website_is_read(self):
        self.submitted(self.moment)
        self.read('We have completed your request. Your personal information has been deleted.', 'privacy@' + 'momentlift.example', 'Details Regarding Your Request')
        self.assertEqual((self.moment['state'], self.other['state']), ('done', 'sent'))

    def sister(self):
        self.read('Please submit your request using our form: https://submit.trustarc.com/a/b', 'desk@' + 'kinfolk.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']')
        self.moment['state'] = 'sent'
        self.submitted(self.moment)

    def test_a_form_service_writing_under_their_other_name(self):
        self.sister()
        text = 'Please confirm your request by clicking the link to verify your email: https://submit.trustarc.com/c/d'
        self.read(text, 'notifications@' + 'trustarc.com', 'Please confirm your request to Kinfolk')
        self.assertEqual((self.moment['state'], self.other['state']), ('verify_email', 'sent'), self.moment['log'])

    def test_another_company_with_a_name_that_starts_the_same_is_not_theirs(self):
        self.sister()
        text = 'Please confirm your request by clicking the link to verify your email: https://submit.trustarc.com/c/d'
        self.read(text, 'notifications@' + 'trustarc.com', 'Please confirm your request to Kinfolkers')
        self.assertEqual(self.moment['state'], 'sent')

    def test_their_number_says_whose_mail_it_is(self):
        records.log(self.other, 'Their reference: QW34ERTY78.')
        self.read('Your personal information has been deleted, as you asked in your privacy request.', 'privacy@' + 'moment.example', 'Privacy Request QW34ERTY78')
        self.assertEqual((self.moment['state'], self.other['state']), ('sent', 'done'))

    def test_a_number_that_only_begins_the_same_says_nothing(self):
        records.log(self.other, 'Their reference: ABC-1000.')
        self.read('Your personal information has been deleted, as you asked in your privacy request.', 'privacy@' + 'moment.example', 'Privacy Request ABC-1000-004')
        self.assertEqual((self.moment['state'], self.other['state']), ('done', 'sent'))

    def test_the_start_of_your_own_address_is_nobodys_number(self):
        self.state['profile']['email2'] = 'somebody77@' + 'mail.example'
        records.log(self.other, 'Their reference: somebody77.')
        self.other['state'] = 'no_record'
        self.read('Your personal information has been deleted, as you asked in your privacy request for somebody77@' + 'mail.example.', 'privacy@' + 'moment.example', 'Your privacy request')
        self.assertEqual(self.moment['state'], 'done', self.moment['log'])

    def test_a_number_noted_by_both_belongs_to_the_first(self):
        self.moment['log'].append('2026-12-16  Their reference: QW34ERTY78.')
        self.other['log'].append('2026-12-20  Their reference: QW34ERTY78.')
        self.assertEqual(inbound.whose_number(self.state, self.state['requests'], 'about qw34erty78.'), self.moment['ref'])

    def test_the_number_of_a_closed_request_keeps_its_mail_from_the_other_company(self):
        records.log(self.other, 'Their reference: QW34ERTY78.')
        self.other['state'] = 'done'
        self.read('Your personal information has been deleted, as you asked in your privacy request.', 'privacy@' + 'moment.example', 'Privacy Request QW34ERTY78')
        self.assertEqual((self.moment['state'], self.other['state']), ('sent', 'done'))

    def confirmed_one(self):
        self.submitted(self.moment)
        records.log(self.moment, 'Their reference: QW34ERTY78.')
        records.log(self.moment, 'You confirmed your email with them.')

    def second_confirm(self, number):
        text = 'Your Privacy Request. One more step is required before we can start working on your request. Please confirm your email by clicking on the button below. Your Request ID is %s.'
        message = self.mail(text % number, '"Moment Data Privacy" <' + SERVICE + '>', 'Your Privacy Request', ago=0.1)
        inbound.reading_context(self.state)
        self.state['read'] = [message['Message-ID']]
        inbound.place_message(self.state, message.as_bytes())
        return self.moment['state']

    def test_a_second_mail_to_confirm_with_a_number_of_its_own_is_shown(self):
        self.confirmed_one()
        self.assertEqual(self.second_confirm('ZX12CVBN34'), 'verify_email')

    def test_the_one_you_confirmed_is_not_shown_again(self):
        self.confirmed_one()
        self.assertEqual(self.second_confirm('QW34ERTY78'), 'sent')

    def test_the_company_whose_form_sent_it_counts_before_the_desk_that_signed(self):
        for company, states in (('Harbor Partners', ('sent', 'verify_email')), ('Moment Data', ('verify_email', 'sent'))):
            self.moment['state'] = self.other['state'] = 'sent'
            self.read('Please confirm your email by clicking on the button below. Contact the privacy team of Moment Data. This email was sent from ' + company,
                      '"Moment Data Privacy Team" <' + SERVICE + '>', 'Your Privacy Request')
            self.assertEqual((self.moment['state'], self.other['state']), states, company)

    def test_a_forged_mail_with_the_number_changes_nothing(self):
        records.log(self.other, 'Their reference: QW34ERTY78.')
        message = self.mail('Your personal information has been deleted.', 'privacy@' + 'moment.example', 'Privacy Request QW34ERTY78')
        message['Authentication-Results'] = 'mx; dmarc=fail'
        inbound.place_message(self.state, message.as_bytes())
        self.assertEqual((self.moment['state'], self.other['state']), ('sent', 'sent'))

    def passed_over(self, text, ago=5):
        message = self.mail(text, '"Moment Data Privacy" <' + SERVICE + '>', 'Request logged successfully', ago=ago)
        inbound.reading_context(self.state)
        self.state['read'] = [message['Message-ID']]
        return message

    def test_a_receipt_passed_over_is_read_once_more(self):
        self.submitted(self.moment)
        message = self.passed_over('Your privacy request has been successfully submitted. Request ID: ZX12CVBN34.')
        inbound.place_message(self.state, message.as_bytes())
        self.assertEqual(self.moment['state'], 'acknowledged')

    def test_not_one_from_before_the_letter_or_already_noted(self):
        for ago, noted in ((12, ''), (5, 'Their reference: ZX12CVBN34.')):
            self.moment.update(state='sent')
            self.state['second_look'] = []
            if noted:
                records.log(self.moment, noted)
            inbound.place_message(self.state, self.passed_over('Your privacy request has been successfully submitted. Request ID: ZX12CVBN34.', ago=ago).as_bytes())
            self.assertEqual(self.moment['state'], 'sent', (ago, noted))

    def kept(self, text, kind, **about):
        self.read(text, 'privacy@' + 'moment.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']')
        self.moment['replies'][-1]['kind'] = kind
        self.moment.pop('left_read_again', None)
        self.moment.pop('put_right', None)
        self.moment.update(state='sent', **about)

    def test_a_receipt_kept_as_something_else_is_put_right(self):
        for text, kind in ((CHECKED, 'unconfirmed'), (UNWATCHED, 'moved'), (IF_LOCATED, 'unclear'), (CHECKED, 'wants_details')):
            self.kept(text, kind)
            self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(self.state)], ['received'], kind)
            self.assertEqual((self.moment['state'], self.moment['replies'][-1]['kind']), ('acknowledged', 'received'))

    def test_a_demand_that_is_one_stays(self):
        self.kept('We need more details. Please provide your home address.', 'wants_details')
        self.assertEqual((inbound.read_left_alone_again(self.state), self.moment['state']), ([], 'sent'))

    def asked(self):
        self.read('As a company that sells to businesses, we ask you for a business email address to search our records. Please let us know if you have a work email address.', 'privacy@' + 'moment.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']', ago=3)
        self.assertEqual((self.moment['state'], self.moment.get('asks')), ('message', 'wants_work'), self.moment['log'])

    def test_they_ask_and_then_do_it_without(self):
        self.asked()
        self.read(HONORED, 'privacy@' + 'moment.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']')
        self.assertEqual((self.moment['state'], 'asks' in self.moment), ('acknowledged', False))

    def test_a_plain_receipt_does_not_answer_what_they_asked(self):
        self.asked()
        self.read('We have received your request and will get back to you.', 'privacy@' + 'moment.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']')
        self.assertEqual(self.moment['state'], 'message')

    def test_one_left_waiting_after_they_agreed_is_put_right(self):
        self.asked()
        asks = self.moment['asks']
        self.read(HONORED, 'privacy@' + 'moment.example', 'Re: ' + self.moment['subject'] + ' [' + self.moment['ref'] + ']')
        self.moment.update(state='message', asks=asks, before_message='sent')
        self.moment.pop('put_right', None)
        self.assertEqual([f['kind'] for f in inbound.put_right(self.state)], ['received'])
        self.assertEqual((self.moment['state'], inbound.put_right(self.state)), ('acknowledged', []))
        self.assertTrue(keep.kept_keys(self.state))
