"""A broker that sends you to its form and mentions details too: the form comes first."""

from email.message import EmailMessage

from anti_data_broker import clock, formcheck, inbound, keep, records, replies, tracker

from .support import FdbCase

SITE = 'https://formfirst.example'
SENDS = ('We do not take privacy requests over email. Please submit yours through our official web form. Note that we need the specific email address you shop with to find you. '
         'The form is here: ' + SITE + '/dsr-form')


class FormFirstTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['brokers']['first'] = {'name': 'Formfirst Data', 'email': 'privacy@' + 'formfirst.example', 'website': SITE, 'rights_url': SITE}
        tracker.prepare(self.state, 5, 'formfirst')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'first')
        self.ref = self.request['ref']
        tracker.mark_sent(self.state, [self.ref])

    def test_which_mail_sends_you_to_a_form(self):
        for text in (SENDS, 'Please use our secure privacy request form at the link below. To help us match you, please provide your email address, full name and postal address.',
                     'Please submit your request through our privacy request portal. To proceed, we require your phone number.'):
            self.assertEqual(replies.classify(text), 'use_form', text)
        for text in ('To proceed, we require your phone number.',
                     'You need not use our privacy portal. We need your postal address and phone number to find you.',
                     'We need your phone number. Please complete the attached form and return it to us.',
                     'We need your phone number. Please reply with it, or use our web form.',
                     'We need your phone number. If you prefer, please use our web form.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)
        self.assertEqual(replies.classify('Please use our web form. We also need a copy of your passport.'), 'wants_id')

    def test_the_reply_puts_their_form_in_forms(self):
        self.assertEqual(replies.read_reply(self.state, self.ref, SENDS)['kind'], 'use_form')
        self.assertTrue(records.form_waiting(self.request))
        self.assertEqual((self.request['form_url'], self.request['answers'], self.state.get('mail', [])), (SITE + '/dsr-form', [], []))

    def misread(self, text=SENDS):
        """As an older version left it: answered twice by email, with a final notice waiting to go."""
        message = EmailMessage()
        message['From'], message['Subject'] = 'privacy@' + 'formfirst.example', 'Your request'
        message.set_content(text)
        keep.keep(self.state, self.ref, message.as_bytes(), ident='<f1@x>', kind='wants_details', how='subject')
        self.request['replies'][-1]['at'] = clock.now()
        self.request.update(state='refused', answers=['wants_details', 'final_notice'], notice_due=clock.now() + clock.DAY)
        self.state['mail'] = [{'ref': self.ref, 'label': 'final-notice', 'subject': 's', 'body': 'b'}]

    def test_one_answered_by_email_before_goes_to_its_form_once(self):
        self.misread()
        self.assertEqual(inbound.read_details_again(self.state), [{'broker': 'Formfirst Data', 'form': SITE + '/dsr-form'}])
        self.assertTrue(records.form_waiting(self.request))
        self.assertEqual((self.request['answers'], self.state['mail'], self.request['replies'][-1]['kind']), ([], [], 'use_form'))
        self.assertNotIn('notice_due', self.request)
        self.assertEqual(inbound.read_details_again(self.state), [])

    def test_what_stays_as_it_is(self):
        self.misread('To proceed, we require your phone number.')
        self.assertEqual((inbound.read_details_again(self.state), self.request['state'], len(self.state['mail'])), ([], 'refused', 1))
        self.request['replies'] = []
        self.misread()
        self.request.pop('details_read_again', None)
        self.request['set_at'] = clock.now() + 1
        self.assertEqual((inbound.read_details_again(self.state), self.request['state']), ([], 'refused'), 'you set its status since')

    def test_a_link_wrapped_by_google_is_read(self):
        broker, wrapped = self.state['brokers']['first'], 'https://www.google.com/url?q=%s&source=gmail&ust=1'
        words = 'Please submit your request through our privacy request portal: '
        self.assertEqual(formcheck.form_link(words + wrapped % (SITE + '/opt-out'), broker, self.state['profile']), SITE + '/opt-out')
        for other in ('https://stranger.example/opt-out', 'javascript:alert(1)', 'http://formfirst.example/opt-out'):
            self.assertEqual(formcheck.form_link(words + wrapped % other, broker, self.state['profile']), '', other)
