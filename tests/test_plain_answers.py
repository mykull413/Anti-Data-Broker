"""Mail that opens like a receipt and says something plainer further on: nothing held, only by form, your phone's ID."""

from email.message import EmailMessage

from anti_data_broker import clock, dashboard, formcheck, formwatch, inbound, keep, manage, replies, storage, tracker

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

    def test_these_details_are_not_in_their_system(self):
        self.means('no_record', 'We received your request, but do not have these details in our system. They will not be shared or sold.')
        self.means('received', 'We received your request, but do not have these details in our system yet.',
                   'We received your request, but do not have these details in our system so we cannot say more.')

    def test_an_opt_out_they_call_finished(self):
        opt_out = THANKS + 'Your request to opt out of the sale or sharing of your personal information has been processed.'
        self.means('done', opt_out + ' No further action is needed for this request.', opt_out + ' No further action is required.')
        self.means('received', opt_out, opt_out + ' No further action is needed. We will delete your data within 45 days.',
                   opt_out + ' No further action is needed until we write again.',
                   THANKS + 'Your request to opt out has been received. No further action is needed.')

    def test_mail_must_come_from_the_address_you_log_in_with(self):
        self.means('log_in', THANKS + "I do not see an account under your address. We'll need an email directly from the address you use to log in to our product.")
        self.means('received', THANKS + 'We never share the address you use to log in.')

    def test_only_links_to_ask_through(self):
        links = THANKS + 'If you wish to exercise any rights that you may have to your data, you can contact us via one of the below methods: '
        europe, here, agent = (SITE + '/requests/new?form=' + str(n) for n in (1, 2, 3))
        text = (links + '* For EU and UK GDPR requests, click here <' + europe + '>. * For California CCPA requests, click here <' + here + '>. '
                '* For authorized agents: submit your request on behalf of others via our Authorized Agent Portal: ' + agent)
        self.means('use_form', text)
        self.means('received', links + '* write to privacy@' + 'plain.example. * For California requests, click here <' + here + '>.')
        broker = self.state['brokers']['plain']
        for country, form in (('United States', here), ('USA', here), ('Germany', europe)):
            self.assertEqual(formcheck.form_link(text, broker, {'country': country}), form, country)

    def test_a_help_desk_is_shared_by_many_companies(self):
        broker = {'name': 'Desk Data', 'email': 'privacy@' + 'desk-data.zendesk.com', 'website': SITE}
        self.assertEqual(formcheck.their_domains(broker), {'desk-data.zendesk.com', 'plain.example'})
        self.assertTrue(formcheck.form_host_allowed('https://desk-data.zendesk.com/hc/requests/new', broker))
        self.assertFalse(formcheck.form_host_allowed('https://other-company.zendesk.com/hc/requests/new', broker))

    def test_the_advertising_id_of_your_phone(self):
        self.means('wants_ad_id', AD_ID, THANKS + 'We closed your request because it did not include the mobile advertising ID of your device.',
                   THANKS + 'We need the technical identifier of your browser to find what we hold.')
        self.means('received', THANKS + 'We only keep mobile advertising IDs and cookies.',
                   THANKS + 'We have opted out your email address. For the rest, you must submit your advertising ID on our page.')

    def test_the_ad_id_is_for_you_to_decide(self):
        self.assertIsNone(replies.read_reply(self.state, self.ref, AD_ID)['answer'])
        self.assertEqual((self.request['state'], self.request['asks'], self.state.get('mail', [])), ('message', 'wants_ad_id', []))
        self.request['due_at'] = clock.now() - clock.DAY
        storage.save(self.state)
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == self.ref)
        self.assertEqual((row['overdue'], row['status']), (False, 'Message to Read (wants your ad ID)'))
        self.assertIn('advertising ID', row['note'])
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        replies.read_reply(self.state, self.ref, THANKS)
        self.assertEqual(self.request['state'], 'message', 'a receipt changes nothing')
        manage.set_status(self.state, self.ref, 'sent')
        self.assertNotIn('asks', self.request)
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
        for text, kind, state in ((NOTHING, 'no_record', 'no_record'), (BY_FORM, 'use_form', 'form'), (AD_ID, 'wants_ad_id', 'message'), (CONFIRM, 'click_link', 'verify_email')):
            self.request.update(replies=[])
            self.request.pop('left_read_again', None)
            self.saved(text, ident='<' + kind + '@x>')
            self.assertEqual(inbound.read_left_alone_again(self.state), [{'broker': 'Plainly Data', 'kind': kind}])
            self.assertEqual(self.request['state'], state)
            self.assertIn(kind, formwatch.LEFT_ALONE)
            self.assertEqual(inbound.read_left_alone_again(self.state), [])

    def failing(self, link=SITE + '/my-choices/', sender='plain.example', answers='<letter@example.com>', words='Please submit your request through our privacy portal: '):
        message = EmailMessage()
        message['Authentication-Results'] = 'mx.example.com; dkim=pass; spf=pass; dmarc=fail'
        message['From'], message['Subject'], message['In-Reply-To'] = 'privacy@' + sender, 'Re: ' + self.request['subject'], answers
        message.set_content('Hello, thank you for reaching out. ' + words + link)
        return message

    def test_their_form_is_believed_though_a_mailing_list_broke_the_check(self):
        self.request['sent_ids'] = ['<letter@example.com>']
        broker = self.state['brokers']['plain']
        for mail, believed in ((self.failing(), True), (self.failing(link='https://stranger.example/form'), False), (self.failing(link='https://plain.example.stranger.example/form'), False),
                               (self.failing(sender='stranger.example'), False), (self.failing(answers='<other@example.com>'), False)):
            self.assertTrue(inbound.fails_sender_checks(mail))
            self.assertEqual(inbound.sends_to_own_form(self.request, broker, mail, 'use_form'), believed, str(mail))
        self.assertFalse(inbound.sends_to_own_form(self.request, broker, self.failing(), 'done'), 'nothing is closed by it')
        for words, kind, state in (('Please submit your request through our privacy portal: ', 'use_form', 'form'), ('We have deleted your data. ', 'unconfirmed', 'sent')):
            keep.keep(self.state, self.ref, self.failing(words=words).as_bytes(), ident='<' + kind + '@x>', kind='unconfirmed', how='subject')
            self.request['replies'][-1]['at'] = clock.now() - 60
            inbound.read_left_alone_again(self.state)
            self.assertEqual((self.request['replies'][-1]['kind'], self.request['state']), (kind, state))
            self.request.update(state='sent', replies=[])
            for key in ('left_read_again', 'via', 'form_url'):
                self.request.pop(key, None)

    def test_a_receipt_that_did_not_name_your_letter_counts_later(self):
        for text, how, state in ((THANKS + 'We will process your privacy request.', 'domain', 'acknowledged'), (THANKS + 'Your invoice is attached.', 'domain', 'sent'),
                                 (THANKS + 'We will process your privacy request.', 'text', 'sent')):
            self.request.update(replies=[])
            self.request.pop('left_read_again', None)
            self.saved(text, kind='unconfirmed', ident='<' + how + str(len(text)) + '@x>')
            self.request['replies'][-1]['how'], self.request['state'] = how, 'sent'
            inbound.read_left_alone_again(self.state)
            self.assertEqual(self.request['state'], state, (text, how))

    def test_what_came_later_or_you_said_is_kept(self):
        self.saved(NOTHING)
        self.saved(THANKS, kind='wants_details', ident='<p2@x>')
        self.assertEqual(inbound.read_left_alone_again(self.state), [], 'a later mail asks for something')
        self.request['replies'].pop()
        self.request.pop('left_read_again')
        self.request['set_at'] = clock.now()
        self.assertEqual((inbound.read_left_alone_again(self.state), self.request['state']), ([], 'acknowledged'))
