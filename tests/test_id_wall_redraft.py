"""When your details change, a letter that goes by email because a form demanded ID keeps saying why."""

from anti_data_broker import person, records, templates, tracker

from .support import FdbCase


class IdWallRedraftTests(FdbCase):
    def test_a_letter_sent_by_email_because_a_form_wanted_id_keeps_saying_so_when_rewritten(self):
        self.person()
        self.state['brokers']['me-both'] = {'name': 'Both Ways Broker', 'email': 'privacy@both.example.com', 'website': 'both.example.com', 'rights_url': 'both.example.com/privacy', 'source': 'added by you'}
        ref = records.new_ref()
        self.state['requests'][ref] = {'ref': ref, 'broker': 'me-both', 'law': 'ccpa', 'state': 'draft', 'via': 'form', 'subject': 'x', 'body': 'x', 'sent_at': 0, 'due_at': 0, 'answers': []}
        tracker.form_demands_id(self.state, ref)
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Newtown', 'CA', 'USA', 'california')
        self.assertIn(ref, tracker.redraft(self.state))
        body = self.state['requests'][ref]['body']
        self.assertIn('Newtown', body)
        self.assertEqual(body.count(templates.ID_WALL), 1, 'the reason it came by email is kept, once')
        self.assertLess(body.index(templates.ID_WALL), body.index('Reference ' + ref + '.'))
