"""Which request a mail is about when it does not say: privacy services, shared addresses and outside help desks."""
import time
from email.message import EmailMessage
from unittest import mock

from anti_data_broker import inbound, registry, replies, tracker

from tests.support import FdbCase

DELETED = 'We have deleted your personal information as you requested. Your privacy request is complete.'


class WhichBrokerTests(FdbCase):

    def requests(self, *brokers):
        """One sent request for each (name, letter address, website)."""
        self.person()
        self.state['keeping_since'] = 1
        made = tracker.prepare(self.state, len(brokers))
        for request, (name, address, site) in zip(made, brokers):
            self.state['brokers'][request['broker']].update(name=name, email=address, website=site, rights_url='')
        tracker.mark_sent(self.state, [r['ref'] for r in made])
        return made

    def mail(self, sender, subject, body, ident='<m1@x.example>', **heads):
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = sender, 'avery@example.com', subject, ident
        message['Date'] = time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime())
        for name, value in heads.items():
            message[name.replace('_', '-')] = value
        message.set_content(body)
        return inbound.place_message(self.state, bytes(message))

    def test_a_second_name_in_a_services_mail_does_not_hide_whose_it_is(self):
        first, second = self.requests(('Acme Source Solutions Inc', 'privacy@' + 'acmesource.example.com', 'https://acmesource.example.com'),
                                      ('Field Partners Inc', 'privacy@' + 'fpartners.example.net', 'https://fpartners.example.net'))
        found = self.mail('noreply@' + 'trustsuperset.com', 'Your request has been completed', 'Acme Source Solutions, Inc. took action with its field partners. ' + DELETED)
        self.assertEqual((found['ref'], first['state'], second['state']), (first['ref'], 'done', 'sent'))
        # The subject says whose it is, whatever else is mentioned below.
        found = self.mail('request@' + 'datasubject.com', 'Field Partners - Data Rights Email Verification', 'Click the link to verify your email for your privacy request. Sent with Acme Source Solutions.', '<m2@x.example>')
        self.assertEqual((found['ref'], second['state']), (second['ref'], 'verify_email'))

    def test_a_name_written_as_one_word_or_by_its_three_letters(self):
        whole, short = self.requests(('US Acme Corporation', 'privacy@' + 'usacmecorporation.example.com', ''), ('QZX Worldwide, LLC', 'privacy@' + 'qzx.com', 'https://www.qzx.com'))
        found = self.mail('do-not-reply@' + 'compliance.fmnotify.com', 'Regarding Your Data Request', 'A message from Usacmecorporation. We were unable to find any data matching your request in our records.')
        self.assertEqual((found['ref'], whole['state']), (whole['ref'], 'no_record'))
        short['log'].append(time.strftime('%Y-%m-%d') + '  Form submitted.')
        found = self.mail('Privacy Team at QZX <noreply@' + 'm.onetrust.com>', 'Your Privacy Request', 'Please confirm your email by clicking on the button below.', '<m2@x.example>')
        self.assertEqual((found['ref'], short['state']), (short['ref'], 'verify_email'))

    def test_two_brokers_with_one_address(self):
        one, two = self.requests(('Acme Global', 'privacy@' + 'acmeglobal.example.com', ''), ('Second Example', 'privacy@' + 'acmeglobal.example.com', ''))
        self.assertIsNone(self.mail('privacy@' + 'acmeglobal.example.com', 'Your privacy request', DELETED))  # names neither
        self.assertNotIn('<m1@x.example>', self.state.get('read', []))
        found = self.mail('privacy@' + 'acmeglobal.example.com', 'Your privacy request', 'Thank you for writing to Acme Global. ' + DELETED, '<m2@x.example>')
        self.assertEqual((found['ref'], one['state'], two['state']), (one['ref'], 'done', 'sent'))

    def test_a_help_desk_that_answered_your_letter_is_known_the_next_time(self):
        request, other = self.requests(('Acme Labs LLC', 'support@' + 'acmelabs.example.com', ''), ('Other Example', 'privacy@' + 'other.example.net', ''))
        request['sent_ids'] = ['<letter1@example.com>']
        desk = 'requests@' + 'bigdesk.example.org'
        self.assertIsNone(self.mail(desk, 'Deletion Request Update', 'We were unable to locate any record of you.'))  # not known yet
        self.mail(desk, 'Request received', 'We have received your privacy request.', '<m2@x.example>', In_Reply_To='<letter1@example.com>')
        self.assertEqual(request['replies'][-1]['how'], 'replied')
        found = self.mail(desk, 'Deletion Request Update', 'About your privacy request to Acme Labs: we have no record of you in our systems.', '<m3@x.example>')
        self.assertEqual((found['ref'], request['state'], other['state']), (request['ref'], 'no_record', 'sent'))

    def test_a_help_desk_of_several_brokers_never_settles_the_wrong_one(self):
        one, two = self.requests(('Acme Labs LLC', 'support@' + 'acmelabs.example.com', ''), ('Borealis Data Inc', 'privacy@' + 'borealis.example.net', ''))
        one['sent_ids'], desk = ['<letter1@example.com>'], 'requests@' + 'bigdesk.example.org'
        self.mail(desk, 'Case 0496514 received', 'We have received your privacy request.', In_Reply_To='<letter1@example.com>')
        found = self.mail(desk, 'Your privacy request', 'Borealis Data Inc: ' + DELETED, '<m2@x.example>')
        self.assertEqual((found['kind'], found['ref'], one['state'], two['state']), ('stranger', two['ref'], 'acknowledged', 'sent'))  # listed for the one it names
        found = self.mail(desk, 'Your privacy request', DELETED, '<m3@x.example>')
        self.assertEqual((found['kind'], found['ref'], one['state']), ('stranger', one['ref'], 'acknowledged'))  # names nobody
        inbound.answer_stranger(self.state, next(s['key'] for s in self.state['strangers'] if s['ref'] == two['ref']), True)
        self.assertEqual((one['state'], two['state']), ('acknowledged', 'done'))
        found = self.mail(desk, 'Case 0496514 update', DELETED, '<m4@x.example>')  # their number for the first
        self.assertEqual((found['ref'], one['state']), (one['ref'], 'done'))

    def test_a_sender_you_vouched_for_still_names_another_broker(self):
        one, two = self.requests(('Acme Labs LLC', 'support@' + 'acmelabs.example.com', ''), ('Borealis Data Inc', 'privacy@' + 'borealis.example.net', ''))
        self.state['also_from'] = {one['broker']: ['bigdesk.example.org']}
        found = self.mail('requests@' + 'bigdesk.example.org', 'Your privacy request', 'Borealis Data Inc: ' + DELETED)
        self.assertEqual((found['kind'], found['ref'], one['state'], two['state']), ('stranger', two['ref'], 'sent', 'sent'))
        found = self.mail('requests@' + 'bigdesk.example.org', 'Your privacy request', DELETED, '<m2@x.example>')
        self.assertEqual((found['ref'], one['state']), (one['ref'], 'done'))

    def test_a_help_desk_linked_to_two_brokers_or_to_a_finished_one(self):
        three = self.requests(('Acme Labs LLC', 'support@' + 'acmelabs.example.com', ''), ('Borealis Data Inc', 'privacy@' + 'borealis.example.net', ''), ('Cobalt Lists Inc', 'privacy@' + 'cobalt.example.net', ''))
        one, two, third = three
        desk, numbers = 'requests@' + 'bigdesk.example.org', iter(range(99))

        def told(words, linked, finished=()):
            self.state['also_from'] = {r['broker']: ['bigdesk.example.org'] for r in linked}
            self.state['strangers'] = []
            for request in three:
                request['state'] = 'done' if request in finished else 'sent'
            found = self.mail(desk, 'Your privacy request', words + DELETED, '<d%d@x.example>' % next(numbers))
            return found and (found['kind'], found['ref'])
        both = (one, two)
        self.assertEqual(told('Acme Labs LLC: ', both), ('done', one['ref']))
        self.assertEqual(told('Borealis Data Inc: ', both), ('done', two['ref']))
        self.assertEqual(told('Cobalt Lists Inc: ', both), ('stranger', third['ref']))
        self.assertEqual(told('Cobalt Lists Inc: ', [one], [one]), ('stranger', third['ref']))
        self.assertEqual(told('Borealis Data Inc: ', both, [one]), ('done', two['ref']))
        self.assertIsNone(told('Acme Labs LLC: ', both, [one]), 'about the finished one')
        kind, ref = told('', both)
        self.assertEqual((kind, [r['state'] for r in three]), ('stranger', ['sent'] * 3), 'names none: you are asked')
        inbound.answer_stranger(self.state, self.state['strangers'][0]['key'], True)
        self.assertEqual([r['ref'] for r in three if r['state'] == 'done'], [ref])

    def test_a_web_address_that_is_only_like_their_name_is_listed_and_changes_nothing(self):
        request = self.requests(('Acme Rewards, LLC', 'privacy@' + 'acme.example.com', 'https://acme.example.com'))[0]
        found = self.mail('privacyrequests@' + 'acmerewards.com', 'Privacy Request: update', DELETED)
        self.assertEqual((found['kind'], request['state'], len(self.state['strangers'])), ('stranger', 'sent', 1))
        self.assertIsNone(self.mail('news@' + 'acmerewards.com', 'Big sale', 'Buy now', '<m2@x.example>'))

    def test_details_that_do_not_match_are_a_refusal_not_a_receipt(self):
        said = 'The details you gave during verification do not match the records we have on file for you so we could not process your deletion request. If this is wrong, please submit another privacy request.'
        self.assertEqual(replies.classify('Privacy Request Denied\n' + said), 'refused')

    def test_a_broker_that_answers_from_its_old_name_the_list_knows(self):
        request, other = self.requests(('New Name Inc', 'privacy@' + 'newname.example.com', ''), ('Other Example', 'privacy@' + 'other.example.net', ''))
        said = 'We are writing in response to your request. Your Opt-Out Request was resolved. We also passed it on to third parties.'
        self.assertIsNone(self.mail('privacy@' + 'oldname.example.org', 'Old Name Privacy Request', said))
        with mock.patch.object(registry, 'corrections', return_value={'domains': {request['broker']: {'domains': ['oldname.example.org']}}}):
            self.state['brokers'][request['broker']].update(registry.usable({request['broker']: self.state['brokers'][request['broker']]})[request['broker']])
        found = self.mail('privacy@' + 'oldname.example.org', 'Old Name Privacy Request', said, '<m2@x.example>')
        self.assertEqual((found['ref'], request['state'], other['state']), (request['ref'], 'acknowledged', 'sent'), 'opted out, and a law applies: the deletion is still open')
        self.assertNotEqual(replies.classify('Your opt-out request was resolved. Your deletion request is still being looked at.'), 'done')

    def walled(self):
        request = self.requests(('Acme Strategy', '', 'https://acmestrategy.com'))[0]
        request.update(state='id_wall', via='form', sent_at=0, due_at=0, log=[time.strftime('%Y-%m-%d', time.localtime(time.time() - 5 * 86400)) + '  Form sheet written.'])
        return request

    def test_an_answer_from_a_broker_whose_form_wanted_an_id(self):
        """You wrote through their contact form, which the program knows nothing of; your words come back quoted."""
        request = self.walled()
        self.assertIsNone(self.mail('remove@' + 'another.example.org', 'Re: Website Lead', 'We will process your opt-out request.'))
        found = self.mail('remove@' + 'acmestrategy.com', 'Re: Website Lead', 'Thank you for contacting us. You do not need a notarized form to opt out. We will process your opt-out request with the name you provided.\n\n'
                          'From: Website <noreply@' + 'acmestrategy.com>\nSent: Wednesday, December 16, 2026 1:55 AM\nTo: Orders\nSubject: Website Lead\n\nThe form requires a file upload. I will not send an identity document.', '<m2@x.example>')
        self.assertEqual((found['kind'], request['state']), ('received', 'acknowledged'))
        self.assertGreater(request['due_at'], time.time())

    def test_ordinary_mail_from_such_a_broker_changes_nothing(self):
        request = self.walled()
        self.mail('news@' + 'acmestrategy.com', 'Our winter offers', 'Look at our new mailing lists.')
        self.assertEqual((request['state'], request['sent_at']), ('id_wall', 0))
