"""Problems found ahead of you, and the "Something's wrong" choices: a bounced letter's better address, warnings
from a form's page, a form that does not work, a site that blocks you, and a broker that has nothing on you."""

import contextlib
import io
import urllib.error

from anti_data_broker import cli, dashboard, errors, formwatch, history, records, replies, storage, templates, tracker

from .support import FdbCase


class ProblemsTest(FdbCase):

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def bounced(self):
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], 'Mail delivery failed: user unknown. The address could not be found.')
        return self.state['requests'][request['ref']]

    def test_after_a_bounce_their_website_is_read_for_a_privacy_address(self):
        request = self.bounced()
        broker = self.state['brokers'][request['broker']]
        self.assertEqual(request['bounced_to'], broker['email'])
        page = ('<p>Questions? <a href="mailto:sales@broker1.example.com">sales@broker1.example.com</a>, '
                + broker['email'] + ', privacy@' + 'elsewhere.example.net, <a href="mailto:dsr@broker1.example.com">dsr@broker1.example.com</a>, '
                'info@broker1.example.com</p>')
        read = []
        found = formwatch.find_better_addresses(self.state, read=lambda url, whose: read.append(url) or page)
        self.assertEqual([f['address'] for f in found], ['dsr@broker1.example.com'], 'a privacy one, on their own domain, never the dead one')
        self.assertEqual(request['better_address'], 'dsr@broker1.example.com')
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [], 'looked at once')
        # Write again to it: the letter goes there, and the offer is gone.
        tracker.write_again(self.state, request['ref'], request['better_address'])
        self.assertEqual([i['to'] for i in records.unsent(self.state)], ['dsr@broker1.example.com'])
        self.assertNotIn('better_address', request)
        self.assertEqual(dashboard.warned(self.state, request['ref'])['better'], '')

    def test_no_address_is_looked_for_once_the_form_went_in_or_you_changed_it(self):
        page = '<p>dsr@broker1.example.com</p>'
        request = self.bounced()
        self.state['brokers'][request['broker']]['email'] = 'dpo@' + 'broker1.example.com'  # you already fixed it
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [])
        other = request
        self.state['brokers'][other['broker']]['email'] = other['bounced_to']
        tracker.mark_sent(self.state, [other['ref']])  # their form went in
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [])

    def test_a_page_that_cannot_be_read_finds_nothing_and_changes_nothing(self):
        request = self.bounced()
        def fail(url, whose):
            raise urllib.error.URLError('timed out')
        self.assertEqual(formwatch.find_better_addresses(self.state, read=fail), [])
        self.assertNotIn('better_address', request)

    def test_a_form_page_is_read_once_for_what_would_stop_you(self):
        request = self.bounced()  # its form is now waiting
        request['form_url'] = 'https://www.broker1.example.com/privacy-request'
        page = ('<h1>Privacy request</h1><p>This form is only available to California residents.</p>'
                '<label>Upload a copy of your ID</label><label>Mobile advertising ID</label>')
        found = formwatch.warn_forms(self.state, read=lambda url, whose: page)
        self.assertEqual(found[0]['kinds'], ['residents_only', 'wants_id', 'wants_device'])
        self.assertEqual(len(dashboard.warned(self.state, request['ref'])['warnings']), 3)
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: page), [], 'read once')
        # A new link is read again; a page that is gone says so.
        request['form_url'] = 'https://www.broker1.example.com/gone'
        def gone(url, whose):
            raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
        self.assertEqual(formwatch.warn_forms(self.state, read=gone)[0]['kinds'], ['gone'])
        # An ordinary form says nothing; a privacy policy, which talks of everyone, is never read for warnings.
        request['form_url'] = 'https://www.broker1.example.com/opt-out'
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: '<p>Your name</p><p>Your email</p>'), [])
        request['form_url'] = 'https://www.broker1.example.com/privacy-policy/'
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: page), [])

    def test_a_form_that_does_not_work_goes_on_by_email_and_says_so(self):
        request = self.bounced()
        ref = request['ref']
        storage.save(self.state)
        code, said = self.cli('broken', ref)
        self.assertEqual(code, 0, said)
        state = storage.load()
        request = state['requests'][ref]
        self.assertEqual((request['state'], request.get('via')), ('draft', None))
        self.assertIn(templates.FORM_BROKEN, request['body'])
        self.assertEqual(history.recent(state)[0]['what'], "said their form doesn't work")
        with self.assertRaises(errors.Oops):
            tracker.form_wall(state, ref, 'form_broken')

    def test_a_site_that_blocks_you_is_answered_when_they_sent_you_to_their_form(self):
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], 'Please submit your request through our web form at https://www.broker1.example.com/privacy-request')
        result = tracker.form_wall(self.state, request['ref'], 'site_blocked')
        self.assertEqual(result['answer']['kind'], 'site_blocked')
        self.assertEqual(result['answer']['body'].count('blocks me'), 1)
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-site_blocked'])

    def test_not_listed_closes_the_request_and_can_be_undone(self):
        request = self.bounced()
        ref = request['ref']
        storage.save(self.state)
        self.assertEqual(self.cli('notlisted', ref)[0], 0)
        state = storage.load()
        self.assertEqual(state['requests'][ref]['state'], 'no_record')
        self.assertNotIn(ref, [i['ref'] for i in records.unsent(state)])
        history.undo(state, history.recent(state)[0]['id'])
        self.assertEqual(state['requests'][ref]['state'], 'form')

    def test_the_menu_choices_become_command_lines(self):
        self.assertEqual(dashboard.arguments('broken', {'ref': 'req-1a2b3c4d'}), ['broken', 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('broken', {'ref': 'req-1a2b3c4d', 'blocked': True}), ['broken', 'req-1a2b3c4d', '--blocked'])
        self.assertEqual(dashboard.arguments('notlisted', {'ref': 'req-1a2b3c4d'}), ['notlisted', 'req-1a2b3c4d'])
        for command in ('broken', 'notlisted'):
            with self.assertRaises(errors.Oops):
                dashboard.arguments(command, {})
