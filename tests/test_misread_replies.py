"""Mail once read as something it does not say: a receipt sent along with a mail to confirm, a log-in asked for, a question
about where you work, a deletion still to come."""

from email.message import EmailMessage

from anti_data_broker import clock, dashboard, errors, formwatch, inbound, keep, person, records, replies, storage, tracker

from .support import FdbCase

SITE = 'https://moment.example'
CONFIRM = 'We received your request to delete your data. Please confirm by clicking the link below within 7 days: ' + SITE + '/privacy-policy/confirm#t=AbC12'
IN_EFFECT = 'We received your email and your opt-out is in effect. We opened a deletion request too.'
LOG_IN = 'We received a request to delete your data. As you have an account, this request must be resubmitted while logged in.'
WORK = 'There are many people of that name in our database. Is there a company you work for?'
ONLY_WORK_MAIL = 'We store no personal email addresses. We do not claim that this data is exempt from deletion. Please let us know if you have a work email address.'
NEEDS_AD_ID = 'We only keep mobile advertising IDs. You must submit the advertising identifier of your phone to us.'
REST_LATER = 'We have successfully processed your request to opt out of the sale of your data. Other parts of it, such as deletion, will be reviewed and processed separately.'
NOTHING = 'We checked our records. As no matching account or personal data was found, no deletion is needed.'

# Mail that once closed a request, or was answered as a refusal, though it asks for something.
AUTO_FORM = ('Automatic reply: To have your data deleted, please use our request form at ' + SITE + '/choices. Mail to this address does not start a request. '
             'If you have never lived in the United States, we do not hold information about you, and nothing more is needed.')
US_FORM = ('United States requests: as our website says, please submit the request here ' + SITE + '/privacy-request, or call us. '
           'Canadian requests: we do not hold any information on individuals outside the US.')
AD_ID_PORTAL = ('Thank you for contacting us. An email address alone does not find a record. That does not mean we hold no information under another ID. '
                'If you want us to search, please submit the mobile advertising ID of each phone through the privacy portal.')
NOT_A_REFUSAL = ('Thank you for contacting us. This is not a refusal of your request. The identifier our data is organized by is the mobile advertising ID. '
                 'If you send us the identifier we can act on your request.')
WORK_IN_BRACKETS = 'Thank you for contacting us. We hold business contacts only. To search our records, we require your corporate (work) email address.'
FILL_IN_HERE = ('Thank you for writing. We received your request. In order to fulfil it, please complete the following information here: '
                'https://moment.example/privacy-form Anything you enter is used only to take you out of our systems.')
WRONG_MANNER = ('Dear Consumer, thank you for contacting us. If you wrote to opt out, your request was not submitted in the manner required by our privacy policy. '
                'Anyone may opt out at any time on our website: https://moment.example/opt-out')
FASTEST_WAY = ('Thank you for contacting us. The fastest and simplest way to make your request is to use our easy, self-service tool at www.moment.example/optout. '
               'After that, look in your inbox and click the confirmation link to complete your request.')
YOU_OR_AN_AGENT = ('Thank you for contacting us. If you write to exercise a privacy right, whether as the individual or as an authorized agent acting for someone, '
                   'these requests must be submitted through our secure portal: https://moment.example/portal Emails to this address are not processed.')
NOTHING_BARE = 'Thank you for your email. The request has been received and processed. No records found. Suppression applied.'

# Demands they never made.
LOOK_AGAIN = ('Thank you for your request. We found no records matching you, so there was nothing to delete. This request is complete. '
              'If you believe we may hold your information under another email address or a phone number, please reply with the details and we will search for it.')
NEVER_GET_IT = ('Thank you for reaching out. To opt out in your browser go to https://moment.example/opt-out. Moment Data never receives information that identifies a person, such as name, '
                'email address, government issued identification numbers or bank details, so this information is never stored by us.')
ONE_MORE = ('We acknowledge your deletion request. We will delete the information attached to both email addresses by 6 January. '
            'If you would like us to delete information attached to another email address or a mobile advertising ID, please reply with it.')
DO_NOT_POSSESS = ('After a thorough search, we have determined that we do not currently possess any personal information associated with you, based on the information in your request. '
                  'We will add your information to our suppression list. On Monday we wrote: we have received your request and will process it.')
NOT_VIA_MAIL = ('Thank you for your request. However, we do not process data requests via email. Please navigate to https://moment.example/data-rights/ to submit your request. '
                'Please do not reply, as this address is not monitored. Thank you, ' + 'support@' + 'moment.example')

NOT_YOUR_STATE = ('We handle deletion requests where state law gives you the right to delete information. Residents of certain states have these rights under their privacy laws: deletion, access and appeal. '
                  'Going by your request, you are a resident of Kansas, which is not one of those states. However, we take opt-outs from every state. We have processed your opt-out request and keep your details on a suppression list.')


class MisreadReplyTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['moment'] = {'name': 'Moment Data', 'email': 'privacy@' + 'moment.example', 'website': 'www.moment.example; www.other.example', 'rights_url': SITE + '/privacy-policy'}
        tracker.prepare(self.state, 5, 'moment')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'moment')
        self.ref = self.request['ref']
        tracker.mark_sent(self.state, [self.ref])
        self.now = clock.now() - 600

    def read(self, text, at=0):
        return replies.read_reply(self.state, self.ref, text, at=at)

    def saved(self, text, kind, ident, at):
        message = EmailMessage()
        message['From'], message['Subject'], message['Date'] = 'privacy@' + 'moment.example', 'Your request', clock.day(at)
        message.set_content(text)
        keep.keep(self.state, self.ref, message.as_bytes(), ident=ident, kind=kind, how='subject')
        self.request['replies'][-1]['at'] = at

    def test_what_they_say(self):
        for kind, texts in {
                'log_in': (LOG_IN, 'To remove it, you must log in to your account to delete your data.'),
                'wants_work': (WORK, ONLY_WORK_MAIL, 'Thank you for contacting us. Which company do you work for?'),
                'no_record': (NOTHING,),
                'received': (REST_LATER, 'We recorded your request to delete your data. We may request additional information to verify your request, and will respond by May 6.',
                             'We have verified your identity and have begun processing your request.',
                             'We received your request. Log in to your account to see its status.',
                             'We received your request. If no matching personal data was found, we will say so.'),
                'done': ('We have deleted your personal data. Your access request will be handled separately.',),
                'refused': ('We decline your request, as this data is exempt from deletion.',)}.items():
            for text in texts:
                self.assertEqual(replies.classify(text), kind, text)

    def test_a_receipt_sent_with_the_mail_to_confirm_keeps_it(self):
        self.read(CONFIRM, self.now)
        self.assertEqual((self.request['state'], self.request['verify_link']), ('verify_email', SITE + '/privacy-policy/confirm#t=AbC12'))
        self.assertIn('still have to confirm', self.read(IN_EFFECT, self.now)['meaning'])
        self.assertEqual(self.request['state'], 'verify_email')
        self.read(IN_EFFECT + ' You will receive a separate email asking you to confirm it.', self.now + 900)
        self.assertEqual(self.request['state'], 'verify_email')
        self.read('Thank you for confirming. We received your request.', self.now + 500)
        self.assertEqual((self.request['state'], self.request.get('verify_link'), self.request.get('verify_at')), ('acknowledged', None, None))

    def test_a_policy_page_is_still_no_link_to_confirm_with(self):
        broker = self.state['brokers']['moment']
        self.assertEqual(replies.verify_link(broker, [(SITE + '/privacy-policy', 'confirm how we work')]), ('', ''))
        self.assertEqual(replies.verify_link(broker, [(SITE + '/privacy-policy?confirm=1', 'here')]), ('', ''))

    def test_log_in_goes_to_the_message_tool(self):
        self.assertIsNone(self.read(LOG_IN)['answer'])
        storage.save(self.state)
        shown = dashboard.snapshot()
        row = next(r for r in shown['requests'] if r['ref'] == self.ref)
        self.assertEqual(row['status'], 'Message to Read (log in to delete)')
        self.assertIn('inside your account', row['note'])
        self.assertEqual([(m['log_in'], m['link']) for m in shown['messages']], [(True, 'https://www.moment.example')])
        tracker.message_read(self.state, self.ref, 'answered')
        self.assertEqual(self.request['state'], 'sent')
        self.read(LOG_IN)
        self.read('A comment has been added to your request. Please click the button below to access your request in the privacy portal.')
        self.assertEqual((self.request['state'], self.request.get('log_in'), self.request['message_link']), ('message', None, ''))

    def test_a_code_with_letters_is_shown_as_they_wrote_it(self):
        text = 'Enter this verification code on our page to confirm your deletion request:\n\nVerification code\n\nKt4XWm\n\nThe code is case-sensitive.'
        self.saved(text, 'click_link', '<code@x>', self.now)
        self.assertEqual(replies.read_reply(self.state, self.ref, text)['kind'], 'click_link')
        self.assertEqual((self.request['state'], self.request['verify_code']), ('verify_email', ['Kt4XWm', '']))
        self.request['verify_code'] = []  # as it was read before
        self.assertIn('Moment Data: their mail has a code to confirm with', ' '.join(formwatch.look_ahead(self.state)))
        self.assertEqual(self.request['verify_code'], ['Kt4XWm', ''])
        self.assertEqual(inbound.find_confirms(self.state), [])

    ZOHO = 'https://crm.zoho.com/crm/doubleoptin?datainfo='

    def test_two_forms_send_a_link_each(self):
        def mail(what, token, at):
            text = 'Please click the link below to confirm your ' + what + '. ' + self.ZOHO + token
            self.saved(text, 'click_link', '<' + token + '@x>', at)
            self.request['replies'][-1]['subject'] = 'Confirm your ' + what
            self.read('Confirm your ' + what + '\n' + text, at)

        def links():
            return self.request['verify_link'], [link for link, _ in self.request['verify_more']]
        one, two, three = (self.ZOHO + token for token in ('aaa1', 'bbb2', 'ccc3'))
        mail('opt-out request', 'aaa1', self.now - 900)
        mail('deletion request', 'bbb2', self.now)
        self.assertEqual(links(), (two, [one]))
        storage.save(self.state)
        shown = next(e for e in dashboard.snapshot()['confirms'] if e['ref'] == self.ref)
        self.assertEqual((shown['link'], shown['more'], shown['more_files']), (two, [one], [self.request['replies'][0]['file']]))
        self.read('Confirm your deletion request\nPlease click the link below to confirm your deletion request. ' + two, self.now)
        self.assertEqual(links(), (two, [one]), 'the same mail twice adds nothing')
        mail('opt-out request', 'ccc3', self.now + 300)
        self.assertEqual(links(), (three, [two]), 'sent again: the new link takes the place of the old one')
        self.read('Hello\nPlease verify your email address by clicking the link below.', self.now + 400)
        self.assertEqual(links(), (three, [two]))
        records.drop_confirm(self.request)
        self.assertFalse({'verify_more', 'verify_about'} & set(self.request))

    def test_waiting_confirmations_get_the_links_missed_before(self):
        for n, what in enumerate(('opt-out', 'deletion')):
            message = EmailMessage()
            message['From'], message['Subject'] = 'privacy@' + 'moment.example', 'Confirm your ' + what
            message.set_content('Please click the link below to confirm your ' + what + ' request. ' + self.ZOHO + what)
            keep.keep(self.state, self.ref, message.as_bytes(), ident='<%d@x>' % n, kind='click_link', how='subject')
            self.request['replies'][-1]['at'] = self.now + n * 27
        self.request.update(state='verify_email', verify_link='')
        self.assertIn('Moment Data: their mail has a link', ' '.join(formwatch.look_ahead(self.state)))
        self.assertEqual((self.request['verify_link'], self.request['verify_more']), (self.ZOHO + 'deletion', [[self.ZOHO + 'opt-out', 'confirm your opt out']]))

    def test_only_the_confirm_page_of_a_customer_system_counts(self):
        broker = self.state['brokers']['moment']
        for url in ('https://crm.zoho.com/crm/verify?x=1', 'https://crm.zoho.com.example.net/crm/doubleoptin?x=1', 'https://forms.zoho.com/crm/doubleoptin?x=1', 'https://evil.example/https://crm.zoho.com/crm/doubleoptin?x=1'):
            self.assertEqual(replies.verify_link(broker, [(url, 'Confirm your email')])[0], '', url)
        self.assertTrue(replies.verify_link(broker, [('https://crm.zoho.eu/crm/doubleoptin?x=1', 'Confirm your email')])[0])

    def shown(self):
        storage.save(self.state)
        return next(m for m in dashboard.snapshot()['messages'] if m['ref'] == self.ref)

    def test_where_you_work_is_for_you_to_decide(self):
        self.assertIsNone(self.read(WORK)['answer'])
        self.assertEqual((self.request['state'], self.state.get('mail', [])), ('message', []))
        self.assertIn('your work details', self.shown()['asks'])
        self.assertTrue(self.shown()['can_say_no'])
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == self.ref)
        self.assertEqual(row['status'], 'Message to Read (wants your work details)')

    def test_your_ad_id_goes_only_where_it_is_asked_for_and_you_press_the_button(self):
        self.read(NEEDS_AD_ID)
        self.assertFalse(self.shown()['send'], 'none is saved')
        self.state['profile']['ad_id'] = '38400000-8cf0-11bd-b23e-10b96e40000d'
        self.assertFalse(self.shown()['send'], 'saved, but not ticked')
        with self.assertRaises(errors.Oops):
            tracker.message_read(self.state, self.ref, 'send')
        self.assertEqual((self.request['state'], self.state.get('mail', [])), ('message', []))
        person.set_use(self.state, 'ad_id', 'letters', True)
        self.assertEqual(self.shown()['send']['label'], 'Send My Ad ID')
        tracker.message_read(self.state, self.ref, 'send')
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-gives_ad_id'])
        self.assertIn('It is 38400000-8cf0-11bd-b23e-10b96e40000d.', self.state['mail'][0]['body'])
        self.assertIn('follow your own privacy policy', self.state['mail'][0]['body'])
        self.assertEqual((self.request['state'], self.request.get('asks')), ('answered', None))
        self.assertNotIn('38400000', str(self.request['log']))
        self.state['mail'] = []  # it went out
        self.read(NEEDS_AD_ID)  # they ask again: not sent twice, and too late to say no
        self.assertEqual((self.shown()['send'], self.shown()['can_say_no']), (None, False))
        self.read(WORK)  # something else they ask for
        self.assertFalse(self.shown()['send'])

    STREET, PHONE = '12 Sample Road, Apt 3', '555 010 0199'
    ASK_STREET = 'To find you in our records, please provide your full mailing address.'
    ASK_PHONE = 'To find you in our records, please send us your phone number.'
    ASK_BOTH = 'We need your full name, address and phone number to find you.'

    def ask(self, text, **ticked):
        """They ask, with these details saved and ticked for letters."""
        self.state['profile'].update(street=self.STREET, phone=self.PHONE, uses={key: {'letters': on} for key, on in ticked.items()})
        self.request.update(state='sent', answers=[])
        self.request.pop('asks', None)
        self.state['mail'] = []
        self.assertEqual(self.read(text)['kind'], 'wants_details', text)
        return self.request.get('asks')

    def test_a_street_address_or_phone_number_waits_for_you_only_when_asked_for_and_ticked(self):
        for text, ticked, asks in ((self.ASK_STREET, {'street': True}, 'wants_street'), (self.ASK_PHONE, {'phone': True}, 'wants_phone'),
                                   (self.ASK_BOTH, {'street': True, 'phone': True}, 'wants_street_phone'), (self.ASK_BOTH, {'phone': True}, 'wants_phone'),
                                   ('We need more information to find you: * full legal name * current postal address (with ZIP code) * phone number: * email', {'street': True, 'phone': True}, 'wants_street_phone'),
                                   (self.ASK_STREET, {'phone': True}, None), (self.ASK_PHONE, {'street': True}, None), (self.ASK_BOTH, {}, None),
                                   ('Please send us your date of birth. Our phone number is 555 010 0100.', {'street': True, 'phone': True}, None)):
            self.assertEqual(self.ask(text, **ticked), asks, (text, ticked))
            if asks:
                self.assertEqual((self.request['state'], self.state['mail']), ('message', []))
            else:  # told no, as before
                self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_details'])
                self.assertNotIn(self.STREET, self.state['mail'][0]['body'])
                self.assertNotIn(self.PHONE, self.state['mail'][0]['body'])

    def test_sending_it_gives_only_what_you_ticked_and_once(self):
        self.ask(self.ASK_BOTH, street=True, phone=True)
        shown = self.shown()['send']
        self.assertEqual(shown['label'], 'Send My Address and Phone')
        self.assertIn(self.STREET, shown['what'])
        tracker.message_read(self.state, self.ref, 'send')
        letter = self.state['mail'][0]
        self.assertEqual((letter['label'], self.request['state']), ('answer-gives_street_phone', 'answered'))
        self.assertIn('My postal address is ' + self.STREET, letter['body'])
        self.assertIn('My phone number is ' + self.PHONE + '.', letter['body'])
        self.assertIn('follow your own privacy policy', letter['body'])
        self.assertNotIn(self.STREET, str(self.request['log']))
        self.state['mail'] = []  # it went out
        self.read('Thank you, we received your request.\n\n> ' + letter['body'].replace('\n', '\n> '))  # our own letter quoted back asks for nothing
        self.assertIsNone(self.request.get('asks'))
        self.read(self.ASK_BOTH)  # they ask again: told that is all, and it is not said that you refuse to give it
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_details'])
        self.assertIn('in my earlier letters', self.state['mail'][0]['body'])
        self.ask(self.ASK_BOTH, phone=True)
        tracker.message_read(self.state, self.ref, 'send')
        self.assertNotIn(self.STREET, self.state['mail'][0]['body'])

    def test_saying_no_to_an_address_or_phone_writes_the_usual_no(self):
        self.ask(self.ASK_STREET, street=True)
        self.read(self.ASK_STREET)  # they ask again before you decided: still yours to decide
        self.assertEqual((self.request['state'], self.state['mail']), ('message', []))
        self.assertTrue(self.shown()['can_say_no'])
        tracker.message_read(self.state, self.ref, 'no')
        self.assertIn('do not agree to give it', self.state['mail'][0]['body'])
        self.ask(self.ASK_STREET, street=True)
        self.state['profile']['uses'] = {}  # unticked since: the button goes, and nothing can be sent
        self.assertIsNone(self.shown()['send'])
        with self.assertRaises(errors.Oops):
            tracker.message_read(self.state, self.ref, 'send')
        self.assertEqual(self.state['mail'], [])

    def test_say_no_once(self):
        for text, kind, words in ((WORK, 'no_work', 'where I work'), (NEEDS_AD_ID, 'no_ad_id', 'advertising ID')):
            self.request.update(state='sent', answers=[], due_at=clock.now() - clock.DAY, reminded=clock.now())
            self.state['mail'] = []
            self.read(text)
            self.assertIn('says no', tracker.message_read(self.state, self.ref, 'no'))
            self.assertEqual([m['label'] for m in self.state['mail']], ['answer-' + kind])
            letter = self.state['mail'][0]['body']
            self.assertIn(words, letter)
            self.assertIn('follow your own privacy policy', letter)
            self.assertEqual((self.request['state'], self.request['answers'], self.request.get('asks'), self.request.get('reminded')), ('answered', [kind], None, None))
            self.assertGreater(self.request['due_at'], clock.now())
            self.state['mail'] = []  # it went out
            self.read(text)  # they ask again
            self.assertEqual((self.request['state'], self.shown()['can_say_no']), ('message', False))
            with self.assertRaises(errors.Oops):
                tracker.message_read(self.state, self.ref, 'no')
            self.assertEqual(self.request['state'], 'message', 'nothing changed')
        tracker.message_read(self.state, self.ref, 'refuses')
        self.assertEqual(self.request['state'], 'wont_delete')

    def test_answered_by_you_waits_with_reminders(self):
        self.request['due_at'] = clock.now() - clock.DAY
        self.read(WORK)
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        tracker.message_read(self.state, self.ref, 'answered')
        self.assertEqual((self.request['state'], self.request.get('asks')), ('sent', None))
        self.request['due_at'] = clock.now() - clock.DAY
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1)

    def test_no_to_nothing_is_refused(self):
        self.read(LOG_IN)
        with self.assertRaises(errors.Oops):
            tracker.message_read(self.state, self.ref, 'no')

    def test_a_message_in_their_portal_takes_its_place(self):
        self.read(WORK)
        self.read('A comment has been added to your request. Please click the button below to access your request in the privacy portal.')
        self.assertEqual((self.request['state'], self.request.get('asks')), ('message', None))

    def test_those_paused_before_are_shown(self):
        for flag, kind in (('ad_id', 'wants_ad_id'), ('work_detail', 'wants_work')):
            self.request.update({'state': 'acknowledged', flag: True})
            self.assertEqual(inbound.show_what_they_ask(self.state), [{'broker': 'Moment Data', 'kind': kind}])
            self.assertEqual((self.request['state'], self.request['asks'], self.request.get(flag)), ('message', kind, None))
            self.assertIn(kind, formwatch.LEFT_ALONE)
            self.assertEqual(inbound.show_what_they_ask(self.state), [])
        self.request.update(state='done', ad_id=True)
        self.assertEqual((inbound.show_what_they_ask(self.state), self.request['state']), ([], 'done'))

    def test_put_right_a_lost_confirmation(self):
        self.saved(CONFIRM, 'click_link', '<c1@x>', self.now)
        self.saved(IN_EFFECT, 'received', '<c2@x>', self.now)
        self.request['state'] = 'acknowledged'
        self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': 'click_link'}])
        self.assertEqual(self.request['state'], 'verify_email')
        self.assertEqual(inbound.put_right(self.state), [], 'once only')

    def test_a_confirmation_you_dealt_with_is_left(self):
        self.saved(CONFIRM, 'click_link', '<c1@x>', self.now)
        self.saved(IN_EFFECT, 'received', '<c2@x>', self.now)
        self.request['state'] = 'acknowledged'
        records.log(self.request, 'You confirmed your email with them.')
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'acknowledged'))
        self.request.pop('put_right')
        self.request['log'].pop()
        self.request['replies'][-1]['at'] = self.now + 300  # a receipt after you clicked
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'acknowledged'))

    def test_put_right_a_deletion_still_to_come(self):
        self.saved(REST_LATER, 'done', '<d1@x>', self.now)
        self.request.update(state='done', set_at=clock.now())
        self.assertEqual(inbound.put_right(self.state), [], 'you set it yourself')
        self.request.pop('put_right')
        self.request.pop('set_at')
        self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': 'received'}])
        self.assertEqual(self.request['state'], 'acknowledged')
        self.assertIn('received', formwatch.LEFT_ALONE)

    def test_put_right_a_refusal_they_never_gave(self):
        self.saved(ONLY_WORK_MAIL, 'refused', '<r1@x>', self.now)
        self.request.update(state='refused', answers=['wants_details', 'refused', 'final_notice'], notice_due=clock.now())
        self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': 'wants_work'}])
        self.assertEqual((self.request['state'], self.request['answers'], self.request.get('notice_due')), ('message', ['wants_details'], None))

    def test_mail_that_asks_for_something_closes_nothing(self):
        for kind, texts in {
                'use_form': (AUTO_FORM, US_FORM),
                'wants_ad_id': (AD_ID_PORTAL, NOT_A_REFUSAL),
                'wants_work': (WORK_IN_BRACKETS,),
                'no_record': ('We do not hold any information about you.', 'We hold no information about you. If you have never used our site, this is expected.'),
                'unclear': ('We do not hold any information on individuals outside the US.',),  # about other people, so it is left for you to read
                'refused': ('This is not a refusal of your request, but we cannot process it.', 'This is not a denial. We decline your request.')}.items():
            for text in texts:
                self.assertEqual(replies.classify(text), kind, text)

    def test_a_deletion_that_is_none_closes_nothing(self):
        done, view = 'We completed your deletion request. ', 'Your privacy-related request (Request ID: ABCD1234EF) has been completed. To view your completed request in the privacy portal, click the following link. '
        for kind, texts in {
                'turned_away': (NOT_YOUR_STATE, 'We do not process deletion requests from your state, as it has no privacy law. Your opt-out request has been processed.'),
                'new_message': (view.replace('completed. To', 'completed and our team left you a comment. To'), view + 'Resolution: Rejected.', 'Status: Denied. ' + view, 'Request type: Access. ' + view,
                                view + 'We could not confirm your identity.', view + 'The deletion will take up to 45 days.', view + 'Then press "Confirm deletion" in the portal.'),
                'unclear': ('We completed your deletion request in part.', done + 'The result: denied.', done + 'Your listing remains online.', done + 'Unfortunately we could not verify your identity.',
                            'Our earlier email said we completed your deletion request. That was sent in error.', 'You state that we completed your deletion request. We will look into it.'),
                'received': (done + 'We will delete your data within 45 days.',)}.items():
            for text in texts:
                self.assertEqual(replies.classify(text), kind, text)

    def test_a_deletion_with_the_usual_small_print_still_closes_it(self):
        for text in ('We completed your deletion request.', 'Your privacy-related request (Request ID: ABCD1234EF) has been completed. To view your completed request in the privacy portal, click the following link.',
                     'We have deleted your data. If you have received this message in error, please notify us. If you believe it was sent in error, write to us.',
                     'We have deleted your personal information. Residents of certain states have the right to deletion. You are a resident of Kansas, which is not one of those states.',
                     'Your data has been deleted. If we could not verify your identity, we would have told you.'):
            self.assertEqual(replies.classify(text), 'done', text)

    def test_put_right_a_refusal_taken_for_a_deletion(self):
        self.saved(NOT_YOUR_STATE, 'done', '<s1@x>', self.now)
        self.request.update(state='done', law='us_other')
        self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': 'turned_away'}])
        self.assertEqual((self.request['state'], self.request['before_refusal'].get('opted_out')), ('wont_delete', True))

    def test_an_opt_out_counts_only_when_they_say_it_is_done(self):
        for said, text in ((True, NOT_YOUR_STATE), (True, 'Your opt-out request has been processed.'), (True, 'You have been opted out.'), (False, 'If you ask by our form, your opt-out request is processed.'),
                           (False, 'Where the law requires it, we have processed your opt-out request.'), (False, 'We have not processed your opt-out.'), (False, 'We cannot process the request.')):
            self.assertEqual(replies.opted_out(text), said, text)

    OPTED = 'Hello, your request to opt out of the sale or sharing of your personal information has been processed. No further action is needed for this request.'

    def under(self, law, text=OPTED, **changes):
        """What one mail does to a fresh request written under this law."""
        for old in ('before_refusal', 'put_right', 'reminded', 'via', 'notice_due'):
            self.request.pop(old, None)
        self.state['mail'] = []
        self.request.update({'state': 'sent', 'law': law, 'replies': [], 'answers': [], 'log': [], 'sent_at': self.now - 60, 'due_at': self.now + 40 * 86400, **changes})
        return replies.read_reply(self.state, self.request['ref'], text, at=self.now)['kind']

    def complained(self):
        return [c['ref'] for c in tracker.complaints(self.state)]

    def test_an_opt_out_alone_is_told_from_a_deletion(self):
        for alone, text in ((True, self.OPTED), (True, 'Your opt-out request was resolved.'), (True, 'We resolved your Do Not Sell or Share request.'), (True, 'The information you gave us is on our suppression list.'),
                            (True, 'Re: State privacy law deletion and opt-out request. We have completed your request. We have added the details to our suppression list.'),
                            (False, 'We have deleted your data and added you to our suppression list.'), (False, 'Your listing was successfully opted out. It has been removed from our website.'),
                            (False, 'We hold no record of you. Your opt-out request has been processed, and we no longer have your data.'), (False, 'We do not maintain a database of individuals. We have added your details to our suppression list.'),
                            (False, 'We received your privacy request and have taken care of it. The addresses you gave were added to our opt-out list.'), (False, 'Your request has been completed.')):
            self.assertEqual(replies.only_opted_out(text), alone, text)

    def test_an_opt_out_alone_ends_it_only_where_no_law_helps(self):
        for law in ('us_other', 'policy'):
            self.assertEqual(self.under(law), 'suppressed')
            self.assertEqual((self.request['state'], self.request['before_refusal']['opted_out'], self.complained(), self.state['mail']), ('wont_delete', True, [], []), law)
        for law in ('ccpa', 'co_cpa', 'gdpr'):
            self.assertEqual(self.under(law), 'suppressed')
            self.assertEqual(self.request['state'], 'acknowledged', law)
        self.request.update(due_at=self.now - 60)
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1, 'the reminder asks for the deletion')
        self.under('ccpa', via='form')
        self.assertEqual(self.request['state'], 'done', 'their opt-out form is settled by it, as in the original')

    def test_a_refusal_for_your_state_is_answered_where_a_law_applies(self):
        self.assertEqual((self.under('us_other', NOT_YOUR_STATE), self.request['state'], self.state['mail'], self.complained()), ('turned_away', 'wont_delete', [], []))
        self.assertEqual((self.under('ccpa', NOT_YOUR_STATE), self.request['state'], [m['label'] for m in self.state['mail']]), ('refused', 'answered', ['answer-refused']))
        self.state['mail'] = []  # the answer went out
        replies.read_reply(self.state, self.request['ref'], NOT_YOUR_STATE, at=self.now + 5)
        self.assertEqual((self.request['state'], [m['label'] for m in self.state['mail']]), ('refused', ['final-notice']))
        self.under('us_other', 'We do not process deletion requests from your state, as it has no privacy law.')
        self.assertEqual((self.request['state'], self.complained()), ('wont_delete', [self.request['ref']]), 'no opt-out either: you can still complain')

    def test_after_an_opt_out_alone_their_later_mail_still_counts(self):
        again = lambda text: replies.read_reply(self.state, self.request['ref'], text, at=self.now + 5) and self.request['state']
        self.under('us_other')
        self.assertFalse(inbound.closed(self.request))
        self.assertEqual(again('We received your request.'), 'wont_delete')
        self.assertEqual(again(self.OPTED), 'wont_delete')
        self.assertEqual(again('We received your request to delete your data. We will delete it from our systems and confirm within 90 days.'), 'acknowledged')
        self.under('us_other')
        self.assertEqual(again('We have deleted your personal information.'), 'done')
        self.under('us_other', NOT_YOUR_STATE)
        self.assertTrue(inbound.closed(self.request), 'they said no')

    def test_put_right_an_opt_out_taken_for_a_deletion(self):
        promise = 'We received your request to delete your data. We will delete it from our systems and confirm within 90 days.'
        for law, mails, state in (('us_other', [(self.OPTED, 'done')], 'wont_delete'), ('ccpa', [(self.OPTED, 'done')], 'acknowledged'),
                                  ('us_other', [(self.OPTED, 'done'), (promise, 'received')], 'acknowledged'), ('us_other', [('We have deleted your data.', 'done')], 'done')):
            self.under(law)
            self.request.pop('before_refusal', None)
            self.request.update(state='done', replies=[])
            for n, (text, kind) in enumerate(mails):
                self.saved(text, kind, '<o%d%s%s@x>' % (n, law, len(mails) + len(text)), self.now + n * 3600 - 7200)
            inbound.put_right(self.state)
            self.assertEqual(self.request['state'], state, (law, mails))

    def test_put_right_a_request_closed_by_mistake(self):
        for text, kind, state in ((AUTO_FORM, 'use_form', 'form'), (US_FORM, 'use_form', 'form'), (AD_ID_PORTAL, 'wants_ad_id', 'message')):
            self.request.pop('put_right', None)
            self.request.update(state='no_record', replies=[])
            self.saved(text, 'no_record', '<n%d@x>' % len(text), self.now)
            self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': kind}], text)
            self.assertEqual(self.request['state'], state)

    def test_polite_words_around_their_form_or_an_empty_search_are_not_a_receipt(self):
        for kind, texts in {
                'use_form': (FILL_IN_HERE, WRONG_MANNER, FASTEST_WAY, YOU_OR_AN_AGENT),
                'no_record': (NOTHING_BARE, 'We received your request. There were no matching records found.'),
                'received': ('We received your request. Requests sent as an authorized agent must be submitted through our portal.', 'We received your request. If no records are found, we will tell you.', 'We received your request. No records found so far, and we are still searching.',
                             'We received your request. The fastest way to reach us is to use our website.',
                             'We received your request. For questions about your account, please visit our help page.')}.items():
            for text in texts:
                self.assertEqual(replies.classify(text), kind, text)

    def test_put_right_what_was_taken_for_a_receipt(self):
        for text, kind, state in ((WRONG_MANNER, 'use_form', 'form'), (NOTHING_BARE, 'no_record', 'no_record')):
            self.request.pop('put_right', None)
            self.request.update(state='acknowledged', replies=[], sent_at=self.now - 60)
            self.saved(text, 'received', '<w%d@x>' % len(text), self.now)
            self.saved('We received your request.', 'received', '<v%d@x>' % len(text), self.now + 60)
            self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': kind}], text)
            self.assertEqual(self.request['state'], state)
        self.request.pop('put_right')
        self.request.update(state='acknowledged', replies=[], log=['2026-12-25 Form submitted.'])
        self.saved(WRONG_MANNER, 'received', '<z@x>', self.now)
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'acknowledged'), 'the form went in already')

    def test_a_demand_they_never_made(self):
        for kind, texts in {
                'no_record': (LOOK_AGAIN, NEVER_GET_IT, DO_NOT_POSSESS),
                'received': (ONE_MORE,),
                'use_form': (NOT_VIA_MAIL,),
                'wants_id': ('We never receive your name. Please send a copy of your government-issued ID.', 'We never collect passport numbers. Please send a copy of your ID.'),
                'wants_details': ('We could not find you. Please reply with the details below: your date of birth.', 'If you believe we hold your data, please provide your date of birth to verify your identity.'),
                'wants_ad_id': (NEEDS_AD_ID,)}.items():
            for text in texts:
                self.assertEqual(replies.classify(text), kind, text)
        self.assertEqual(replies.classify('We received your request. We do not possess any personal information about you in our marketing database.'), 'received')

    def test_put_right_a_demand_they_never_made(self):
        for text, was, state, kind, after in ((LOOK_AGAIN, 'wants_details', 'answered', 'no_record', 'no_record'), (NEVER_GET_IT, 'wants_id', 'refused', 'no_record', 'no_record'),
                                              (ONE_MORE, 'wants_ad_id', 'message', 'received', 'acknowledged')):
            self.request.pop('put_right', None)
            self.request.update(state=state, replies=[], answers=[was, 'final_notice'] if state == 'refused' else [was] if state == 'answered' else [])
            self.state['mail'] = [{'ref': self.ref, 'label': 'final-notice', 'to': 'privacy@' + 'moment.example', 'subject': 'x', 'body': 'x'}] if state == 'refused' else []
            self.saved(text, was, '<d%d@x>' % len(text), self.now)
            self.saved('We received your email.', 'received', '<e%d@x>' % len(text), self.now + 300)
            self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': kind}], text)
            self.assertEqual((self.request['state'], self.request['answers'], self.state['mail']), (after, [], []), text)
            self.assertEqual(inbound.put_right(self.state), [])

    def test_a_real_demand_stays_as_it_is(self):
        self.saved('To find you we need your date of birth. Please reply with your date of birth.', 'wants_details', '<f1@x>', self.now)
        self.request.update(state='answered', answers=['wants_details'])
        self.assertEqual((inbound.put_right(self.state), self.request['state'], self.request['answers']), ([], 'answered', ['wants_details']))

    def test_their_number_is_kept_whole(self):
        self.assertEqual(replies.their_ref('DSAR reference: DSR-2031-004417, please quote it.'), 'DSR-2031-004417')

    def test_one_that_holds_nothing_stays_closed(self):
        self.saved(NOTHING, 'no_record', '<n1@x>', self.now)
        self.request['state'] = 'no_record'
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'no_record'))
        self.request.pop('put_right')
        self.request.update(set_at=clock.now(), replies=[])
        self.saved(AUTO_FORM, 'no_record', '<n2@x>', self.now)
        self.assertEqual((inbound.put_right(self.state), self.request['state']), ([], 'no_record'), 'you closed it yourself')

    def test_put_right_takes_back_the_answer_to_a_refusal(self):
        self.saved(NOT_A_REFUSAL, 'refused', '<r2@x>', self.now)
        self.request.update(state='answered', answers=['refused'], put_right=True)  # looked at under older rules
        self.state.setdefault('mail', []).append({'ref': self.ref, 'label': 'answer-refused', 'to': 'privacy@' + 'moment.example', 'subject': 'x', 'body': 'x'})
        self.assertEqual(inbound.put_right(self.state), [{'broker': 'Moment Data', 'kind': 'wants_ad_id'}])
        self.assertEqual((self.request['state'], self.request['answers']), ('message', []))
        self.assertEqual([m for m in self.state['mail'] if m['ref'] == self.ref], [])


class WordsNotKnownBeforeTests(FdbCase):
    def reads(self, wanted, *texts):
        for text in texts:
            with self.subTest(text[:60]):
                self.assertEqual(replies.classify(text), wanted)

    def test_nothing_held_said_in_other_words(self):
        self.reads('no_record', 'Hello. I cannot locate a matching record.',
                   'We have processed your request and confirmed that we do not hold any personal data concerning this individual.',
                   'We have not been able to locate or verify any personally identifiable information associated with you in our records. There is no data available for deletion.')

    def test_a_search_that_lacks_something_or_goes_on_closes_nothing(self):
        for text in ('Without your address we cannot locate a record for you.', 'I cannot locate a matching record. A specialist will review your request within 45 days.',
                     'I cannot locate a matching record. Please provide your former addresses.', 'I cannot find any records yet.', 'I cannot locate a matching record. Is this your only address?',
                     'If we do not hold any personal data concerning this individual, we will write to you.', 'We do not hold any personal data concerning this individual. We are still searching.',
                     'I cannot locate a matching record. We will continue to search.'):
            with self.subTest(text[:60]):
                self.assertNotIn(replies.classify(text), ('no_record', 'done'))

    def test_a_deletion_request_they_resolved_is_done_and_an_opt_out_alone_is_not(self):
        self.reads('done', 'Delete Request: We have searched our records and resolved this request.')
        self.reads('unclear', 'You have opted out of the sale/sharing of personal data at Example.')

    def test_a_detail_asked_for_by_reply_is_a_demand_and_an_appeal_is_not(self):
        self.reads('wants_details', 'To complete your request, please reply to this email with your date of birth.')
        self.reads('done', 'Your data has been deleted. To appeal, please reply to this email with your full name and case number.')

    def test_whose_requests_they_take_is_neither_a_receipt_nor_a_deletion(self):
        self.reads('unclear', 'We honor verified requests to access and delete personal information received from residents of these states: Oregon, Texas.',
                   'Request types we processed this month include access and deletion for residents of these states.')
        self.reads('received', 'We received your request. We honor privacy requests received from residents of these states: Oregon, Texas.')

    def test_a_german_reply_that_asks_for_more_closes_nothing(self):
        self.reads('unclear', 'Wir haben keine Daten zu Ihrer Person gefunden. Bitte teilen Sie uns Ihre früheren Wohnorte mit.')
        self.reads('no_record', 'Wir haben keine Daten zu Ihrer Person gefunden.')

    def test_a_deletion_said_with_other_verbs_is_done(self):
        self.reads('done', 'Example has received a request to delete your data. We processed and completed the deletion request for all details based on what was given. We will keep a note of it.',
                   'This is to confirm that Example has complied with your request and removed your information within our services. This is our final response.')
        for text in ('Once we completed your deletion request, you will hear from us.', 'We completed the deletion request form for you. Please sign it.',
                     'Example has complied with your request and removed your information from our mailing list.', 'We will write when Example has complied with your request and deleted your data.'):
            self.assertNotEqual(replies.classify(text), 'done', text)

    def test_a_click_that_confirms_or_finishes_the_request_is_no_receipt(self):
        self.reads('click_link', 'We received a privacy request for this address. If you made this request, click below to confirm it. If you did not, ignore this email.',
                   'You asked us to take a page out of our search. To complete the removal process, please click this URL or paste it into your browser:')
        self.assertNotEqual(replies.classify('We received your request. If you made this request, there is nothing to do.'), 'click_link')

    def test_a_message_from_the_company_in_a_privacy_portal(self):
        self.reads('new_message', 'You have a new message from Example Co. To see more, click the button below to return to the Privacy Rights Portal.')
        self.assertNotEqual(replies.classify('You have a new message from Example Co. Our spring sale is on.'), 'new_message')

    def test_a_request_rejected_for_the_state_you_live_in(self):
        self.reads('wants_details', 'A full mailing address is the only thing we can search by. To complete this request, please reply with the complete U.S. mailing address you want us to look for.')
        self.reads('turned_away', 'As you are currently a resident of a non-regulated state, we respectfully reject your request as it is out of scope.')
        self.reads('refused', 'We respectfully reject your request as the form was not complete.')
