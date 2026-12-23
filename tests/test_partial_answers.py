"""A "deleted" or "nothing held" that answers for only some of the details a letter gave: one extra letter, never more."""

from unittest import mock

from anti_data_broker import clock, dashboard, keep, person, records, replies, report, roster, storage, tracker
from tests.support import REGISTRY, FdbCase

FIRST, SECOND, THIRD = 'avery.exampleton@' + 'example.com', 'avery@' + 'work.example', 'a.e@' + 'example.org'
WRITING_FROM = 'requests@' + 'privacy.example'
DELETED = 'Your information has been deleted from our systems.'
FIRST_ONLY = DELETED + ' The records held under ' + FIRST + ' were removed on 2 December.'
BY_EMAIL = 'We found no data associated with your email address.'


class PartialAnswerTests(FdbCase):
    def setUp(self):
        super().setUp()
        person.set_profile(self.state, 'Avery Exampleton', WRITING_FROM, 'Sampleville', 'CA', 'USA', 'california', ', '.join([FIRST, SECOND, THIRD]), True)
        roster.import_registry(self.state, REGISTRY)
        self.ref = tracker.prepare(self.state, 1)[0]['ref']
        tracker.mark_sent(self.state, [self.ref])
        self.request = self.state['requests'][self.ref]

    def reads(self, text):
        return replies.read_reply(self.state, self.ref, text)

    def afresh(self):
        records.clear_mail(self.state, lambda item: True, sent=False)
        self.request.update(state='sent', answers=[])

    def goes_out(self):
        tracker.record_send(self.state, tracker.to_send(self.state)[0])

    def test_naming_one_address_asks_about_the_others_once_and_stays_closed(self):
        result = self.reads(FIRST_ONLY)
        self.assertEqual((result['kind'], self.request['state'], result['answer']['kind']), ('done', 'done', 'partial'))
        body = result['answer']['body']
        self.assertIn(SECOND + ' and ' + THIRD, body)
        self.assertNotIn(FIRST, body)
        self.assertNotIn(WRITING_FROM, body)
        self.assertEqual([item['label'] for item in records.unsent(self.state)], ['answer-partial'])
        storage.save(self.state)
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == self.ref)
        self.assertEqual(row['state'], 'answer_waiting')
        self.assertEqual(report.counted(self.state)['answer_waiting'], 1)
        self.goes_out()
        self.assertEqual(report.counted(self.state)['done'], 1)
        self.assertTrue(any('-answer-partial' in name for name in keep.views(self.request)[0]))
        self.assertIsNone(self.reads(FIRST_ONLY)['answer'])
        self.assertEqual((self.request['state'], records.unsent(self.state)), ('done', []))

    def test_a_search_by_one_email_address_is_asked_to_look_further_once(self):
        for text in (BY_EMAIL, 'We searched our database and were unable to locate any personal information associated with the email address ' + WRITING_FROM + '.',
                     'We searched using your e-mail address and did not find any personal information.'):
            self.afresh()
            result = self.reads(text)
            self.assertEqual((result['kind'], self.request['state'], result['answer']['why']), ('no_record', 'no_record', 'one_email'), text)
            for detail in ('Avery Exampleton', FIRST, SECOND, THIRD):
                self.assertIn(detail, result['answer']['body'])
            self.assertNotIn(WRITING_FROM, result['answer']['body'])
            self.goes_out()
            self.assertIsNone(self.reads(text)['answer'], text)
            self.assertEqual(records.unsent(self.state), [])

    def test_nothing_is_asked_when_the_answer_covers_everything_or_does_not_say(self):
        quoted = '\n\nOn Sat, Dec 05, 2026 at 9:14 PM <' + FIRST + '> wrote:\n'
        for text in (DELETED, DELETED + quoted, DELETED + '\n\nThis email was sent to ' + FIRST + '.',
                     DELETED + '\n\nFrom: ' + FIRST + '\nSent: Sunday, December 6, 2026 2:08 PM\nTo: privacy@' + 'broker.example',
                     'We have deleted the records held under ' + ', '.join([FIRST, SECOND]) + ' and ' + THIRD + '.',
                     FIRST_ONLY + ' The same was done for the other email addresses you gave us.',
                     DELETED + ' The email addresses named in your request, such as ' + FIRST + ', are now suppressed.',
                     'We found no records matching your name or email address.', 'We found no data associated with your email address(es).',
                     'We found no data associated with your email address or the other information you provided.',
                     'We do not hold any personal data about you. For questions, contact us using the email address below.'):
            self.afresh()
            result = self.reads(text)
            self.assertEqual((result['answer'], records.unsent(self.state)), (None, []), text)
            self.assertIn(self.request['state'], ('done', 'no_record'), text)

    def test_an_address_the_letter_never_gave_is_not_named(self):
        self.state['profile']['email2'] = FIRST + ', new@' + 'example.org'
        self.assertIsNone(self.reads(FIRST_ONLY)['answer'])

    def test_a_form_or_a_request_closed_before_is_not_asked_about(self):
        self.request['via'] = 'form'
        self.assertIsNone(self.reads(FIRST_ONLY)['answer'])
        self.request.pop('via')
        self.assertIsNone(self.reads(FIRST_ONLY)['answer'])  # it was closed already
        self.assertEqual(records.unsent(self.state), [])

    def test_whatever_follows_the_extra_letter_the_request_stays_closed(self):
        self.reads(FIRST_ONLY)
        self.goes_out()
        for text in ('We do not hold any personal data about you.', 'Please send us a copy of your government ID to verify your identity.',
                     'Your message could not be delivered. 550 5.1.1 user unknown. The email account that you tried to reach does not exist.',
                     'Thank you, we are looking into this.\n> ' + self.request['partial_body'].replace('\n', '\n> ')):
            self.assertIsNone(self.reads(text)['answer'], text)
            self.assertEqual((self.request['state'], records.unsent(self.state)), ('done', []), text)
        later = clock.now() + 200 * clock.DAY
        self.request['due_at'] = clock.now() - clock.DAY
        with mock.patch.object(clock, 'now', lambda: later):
            self.assertEqual(tracker.chase(self.state), {'reminders': [], 'complaints': []})

    def test_a_refused_address_on_the_extra_letter_changes_nothing(self):
        self.reads(BY_EMAIL)
        tracker.record_send(self.state, tracker.to_send(self.state)[0], bounced=True)
        self.assertEqual((self.request['state'], records.unsent(self.state)), ('no_record', []))
        self.assertNotIn('bounced_to', self.request)

    def test_a_plain_answer_before_it_goes_out_takes_it_back(self):
        self.reads(FIRST_ONLY)
        self.reads(DELETED)
        self.assertEqual((self.request['state'], records.unsent(self.state)), ('done', []))
