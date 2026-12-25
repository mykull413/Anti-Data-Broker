"""One request, several forms: a broker that wants its form filled in once for each of your email addresses."""

import json
from email.message import EmailMessage

from anti_data_broker import clock, dashboard, errors, formfill, formwatch, inbound, keep, laws, replies, rounds, storage, tracker

from .support import FdbCase

MAIN, ONE, TWO = 'requests@mine.example', 'avery.one@mine.example', 'avery.two@mine.example'
LINK = 'https://privacyportal.' + 'onetrust.com/verify/%s'
EACH = 'Thank you for your request. Please file a separate request for each email address you would like removed.'


class RoundTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile'].update(email=MAIN, email2=ONE + ', ' + TWO, reply_only=True)
        self.state['brokers']['each'] = {'name': 'Eachmail Data', 'email': '', 'website': 'https://eachmail.example', 'rights_url': 'https://eachmail.example/privacy-request'}
        tracker.prepare(self.state, 5, 'eachmail', forms=True)
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'each')
        self.ref = self.request['ref']
        self.request.update(via='form', state='form')

    def sent(self):
        tracker.mark_sent(self.state, [self.ref])

    def reply(self, text, to, links=()):
        return replies.read_reply(self.state, self.ref, text, links=[(u, 'Confirm your email') for u in links], to=to)

    def confirm(self, to, number):
        return self.reply('Please confirm your email by clicking the button below. Your request ID is ' + number + '.', to, [LINK % number])

    def split(self):
        self.sent()
        self.assertEqual(self.reply(EACH, MAIN)['kind'], 'each_email')

    def test_the_wording(self):
        for text in (EACH, 'We need an individual privacy request for every email address linked to you.', 'Only one email address per request is accepted.',
                     'To check the emails you listed, send a separate request for each address through our portal.', 'Each email address needs its own request.'):
            self.assertEqual(replies.classify(text), 'each_email', text)
        for text in ('You do not need to send a separate request for each email address.', 'If you have several, use a separate request for each email address. We have received your request.',
                     'We received your request for your email address.', 'Your data has been deleted. Next time, send a separate request for each email address.',
                     'Please confirm your email by clicking the link below. We need a separate request for each email address.'):
            self.assertNotEqual(replies.classify(text), 'each_email', text)

    def test_their_reply_puts_the_form_back_once_for_each_address(self):
        self.split()
        self.assertEqual([(r['email'], r['state']) for r in self.request['rounds']], [(ONE, 'form'), (TWO, 'form')])
        entry = formfill.own_browser_queue(self.state)[0]
        self.assertEqual((entry['email'], entry['place']), (ONE, 'email 1 of 2'))
        self.assertIn(ONE, entry['body'])
        for other in (TWO, MAIN):
            self.assertNotIn(other, entry['body'])
        self.sent()
        entry = formfill.own_browser_queue(self.state)[0]
        self.assertEqual((entry['email'], entry['place']), (TWO, 'email 2 of 2'))
        self.assertNotIn(ONE, entry['body'])
        self.sent()
        self.assertEqual((self.request['state'], formfill.own_browser_queue(self.state)), ('sent', []))
        self.assertGreater(self.request['due_at'], 0)
        self.assertIn('nothing', self.reply(EACH, ONE)['meaning'].lower())
        self.assertEqual(self.request['state'], 'sent', 'asked again, nothing starts over')

    def test_each_link_belongs_to_the_address_it_came_to(self):
        self.split()
        self.sent()
        self.confirm(ONE, 'AAA111')
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('verify_email', ONE))
        self.confirm(TWO, 'BBB222')  # its form went in, but Form Submitted was not pressed
        self.assertEqual(self.request['verify_link'], LINK % 'AAA111', 'the first is not lost')
        self.assertIn('Eachmail', tracker.email_confirmed(self.state, self.ref))
        self.assertEqual((self.request['state'], self.request['verify_link'], self.request['their_ref']), ('verify_email', LINK % 'BBB222', 'BBB222'))
        tracker.email_confirmed(self.state, self.ref)
        self.assertEqual([r['state'] for r in self.request['rounds']], ['sent', 'sent'])
        self.assertEqual(formfill.own_browser_queue(self.state), [])

    def test_confirming_one_brings_up_the_form_for_the_next(self):
        self.split()
        self.confirm(ONE, 'AAA111')
        self.assertIn('email 2 of 2', tracker.email_confirmed(self.state, self.ref))
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('form', TWO))

    def test_confirming_before_form_submitted_still_starts_their_time(self):
        self.split()
        for to, number in ((ONE, 'AAA111'), (TWO, 'BBB222')):
            self.confirm(to, number)
            tracker.email_confirmed(self.state, self.ref)
        due = clock.now() + laws.DEADLINE_DAYS[self.request['law']] * clock.DAY
        self.assertEqual([r['state'] for r in self.request['rounds']], ['sent', 'sent'])
        for due_at in (self.request['due_at'], *(r['due_at'] for r in self.request['rounds'])):
            self.assertAlmostEqual(due_at, due, delta=60)
        self.assertEqual(tracker.missing_dates(self.state), [])

    def test_a_request_left_without_a_date_gets_one(self):
        self.split()
        self.sent()
        self.sent()
        went = clock.now() - 5 * clock.DAY
        self.request['log'] = [clock.day(went) + '  Form submitted for email 2 of 2.', clock.day(clock.now()) + '  Reply: received.']
        for wait in (self.request, *self.request['rounds']):
            wait.update(state='acknowledged', due_at=0)
        self.request['rounds'].append({'email': MAIN, 'extra': True, 'state': 'sent', 'due_at': 0})
        self.assertEqual(tracker.missing_dates(self.state), ['Eachmail Data'])
        due = clock.day(went + laws.DEADLINE_DAYS[self.request['law']] * clock.DAY)
        self.assertEqual([clock.day(r['due_at']) for r in (self.request, *self.request['rounds'][:2])], [due] * 3)
        self.assertEqual(self.request['rounds'][2]['due_at'], 0, 'an address with no form is owed no answer')
        self.assertEqual((tracker.missing_dates(self.state), self.request['log'][-1].count(due)), ([], 1))
        for wait in (self.request, *self.request['rounds']):
            wait['due_at'] = wait['due_at'] and clock.now() - 60
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1, 'and so its reminder')

    def test_a_code_for_their_portal_before_form_submitted_starts_their_time(self):
        self.request.update(state='verify_email', verify_access=True, before_verify='form', due_at=0, sent_at=0)
        tracker.email_confirmed(self.state, self.ref)
        self.assertEqual(self.request['state'], 'sent')
        self.assertGreater(self.request['due_at'], clock.now())
        self.assertGreater(self.request['sent_at'], 0)

    def test_a_link_that_ran_out_asks_for_that_address_only(self):
        self.split()
        self.sent()
        self.sent()
        self.confirm(TWO, 'BBB222')
        tracker.link_expired(self.state, self.ref)
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('form', TWO))
        self.assertEqual(self.request['rounds'][0]['state'], 'sent')

    def test_it_closes_only_when_every_address_has_its_answer(self):
        self.split()
        self.sent()
        self.sent()
        self.reply('We have deleted your personal data.', ONE)
        self.assertEqual((self.request['state'], rounds.closed(self.request)), ('sent', (1, 2)))
        self.reply('We have deleted your personal data.', MAIN)
        self.assertEqual((self.request['state'], rounds.closed(self.request)), ('sent', (1, 2)), 'about the address you write from')
        self.reply('We could not find any personal data about you in our systems.', TWO)
        self.assertEqual((self.request['state'], rounds.closed(self.request)), ('done', (2, 2)))
        self.assertEqual(self.state.get('mail', []), [], 'no letter asks about the rest')

    def test_a_message_in_their_portal_is_said_for_one_address(self):
        self.split()
        self.sent()
        self.sent()
        note = 'A comment has been added to your request. Please click the button below to view your request in the portal.'
        self.reply(note, TWO)
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('message', TWO))
        self.assertIn('1 of 2', tracker.message_read(self.state, self.ref, 'done'))
        self.assertEqual(self.request['state'], 'sent')
        self.reply(note, ONE)
        self.assertIn('closed', tracker.message_read(self.state, self.ref, 'no_record'))
        self.assertEqual(self.request['state'], 'done')

    def test_you_can_say_so_yourself(self):
        self.assertIn('each', dashboard.can_do(self.state, self.request, None), 'the form itself has room for one address')
        self.sent()
        self.request.update(state='message', before_message='sent')
        self.assertIn('2 times', tracker.message_read(self.state, self.ref, 'each'))
        self.assertNotIn('message_link', self.request)
        self.assertNotIn('each', dashboard.can_do(self.state, self.request, None))
        with self.assertRaises(errors.Oops):
            tracker.each_email(self.state, self.ref)

    def test_an_address_whose_form_went_in_is_not_asked_for_again(self):
        self.state['profile'].update(email=ONE, email2=TWO, reply_only=False)
        self.split()
        self.assertEqual([(r['email'], r['state']) for r in self.request['rounds']], [(ONE, 'sent'), (TWO, 'form')])
        self.assertEqual(rounds.address(self.request), TWO)

    def test_with_one_address_there_is_nothing_more_to_fill_in(self):
        self.state['profile'].update(email=ONE, email2='', reply_only=False)
        self.sent()
        self.assertIn('Nothing was changed', self.reply(EACH, ONE)['meaning'])
        self.assertEqual((self.request['state'], self.request.get('rounds')), ('sent', None))

    def test_a_letter_or_a_refusal_is_about_every_address(self):
        self.split()
        tracker.refuses(self.state, self.ref)
        self.reply('We have received your request.', TWO)
        self.assertEqual(self.request['state'], 'wont_delete')
        tracker.refuses(self.state, self.ref, undo=True)
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('form', ONE))
        tracker.write_again(self.state, self.ref, 'privacy@' + 'eachmail.example')
        self.assertNotIn('rounds', self.request)

    def test_the_dashboard_shows_which_address(self):
        self.split()
        storage.save(self.state)
        shown = dashboard.snapshot()
        row = next(r for r in shown['requests'] if r['ref'] == self.ref)
        self.assertEqual(row['status'], 'Form (email 1 of 2)')
        self.assertEqual([mail for mail, _ in row['emails']], [ONE, TWO])
        self.assertEqual(next(e for e in shown['queue'] if e['ref'] == self.ref)['email'], ONE)
        self.assertEqual([f['email'] for f in formfill.fill_data(self.state)['forms'] if f['ref'] == self.ref], [ONE])
        self.sent()
        self.sent()
        self.reply('We have deleted your personal data.', ONE)
        storage.save(self.state)
        self.assertEqual(next(r for r in dashboard.snapshot()['requests'] if r['ref'] == self.ref)['status'], 'Sent; Waiting (1 of 2 emails done)')
        json.dumps(self.state)

    def test_mail_left_alone_before_is_read_again_even_with_a_message_waiting(self):
        self.sent()
        self.request.update(state='message', before_message='sent')
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = 'Privacy <no-reply@eachmail.example>', MAIN, 'About your privacy request', '<e1@x>'
        message.set_content(EACH)
        self.request['log'] = [line.replace(line[:10], '2020-01-01') for line in self.request['log']]
        keep.keep(self.state, self.ref, bytes(message), ident='<e1@x>', kind='unconfirmed', how='domain')
        self.assertEqual([f['kind'] for f in inbound.read_left_alone_again(self.state)], ['each_email'])
        self.assertEqual((self.request['state'], rounds.address(self.request)), ('form', ONE))
        self.assertIn('each_email', formwatch.LEFT_ALONE)
        self.assertEqual(inbound.came_to(self.state, message), MAIN)
