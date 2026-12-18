"""The send page and the forms page are turned off: nothing builds them, and no message sends you to them."""

import contextlib
import io
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from anti_data_broker import clock, commands, dashboard, mcp_server, menu, outbound, pages, person, prompts, records, roster, storage, tracker

from .support import REGISTRY, FdbCase, hand_pages

NAMES = re.compile(r'send page|forms page|send\.html|forms\.html', re.I)


class PagesOffTests(FdbCase):
    def setUp(self):
        super().setUp()
        person.set_profile(self.state, 'Avery Exampleton', 'avery@' + 'gmail.com', '', '', '', 'california')
        roster.import_registry(self.state, REGISTRY)
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker Inc', 'email': '', 'website': 'https://formonly.example.com', 'rights_url': 'https://formonly.example.com/privacy'}
        self.outbox = Path(storage.home(), 'outbox')

    def built(self):
        return [p.name for p in self.outbox.glob('*.html*')]

    def said(self, action):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            action()
        return shown.getvalue()

    def test_they_are_off_in_what_is_shipped(self):
        self.assertFalse(pages.HAND_PAGES)

    def test_no_command_builds_or_names_a_page(self):
        said = self.said(lambda: commands.do_letters(self.state, 3, ''))
        said += self.said(lambda: commands.do_forms(self.state))
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}):
            said += self.said(lambda: commands.do_auto(self.state, 2, True, False))
        form = next(r for r in self.state['requests'].values() if records.form_waiting(r))
        letter = next(r for r in self.state['requests'].values() if r['state'] == 'draft' and not records.form_waiting(r))
        tracker.mark_sent(self.state, [form['ref'], letter['ref']])
        form['due_at'] = letter['due_at'] = clock.now() - 1
        said += self.said(lambda: commands.do_chase(self.state))
        letter['state'] = 'bounced'
        said += self.said(lambda: commands.do_again(self.state, letter['ref']))
        storage.save(self.state)
        self.assertIsNone(NAMES.search(said), said)
        self.assertIn('Form Submission Tool', said)
        self.assertIn('next send', said)
        self.assertEqual(self.built(), [])
        self.assertTrue(list(self.outbox.glob('*.eml')), 'the letters themselves are still kept')
        self.assertIsNone(NAMES.search(json.dumps([r['log'] for r in self.state['requests'].values()])))

    def test_copies_built_before_are_deleted(self):
        tracker.prepare(self.state, 1)
        pages.write_send_page(self.state)
        pages.write_forms_page(self.state)
        letters = sorted(p.name for p in self.outbox.glob('*.eml'))
        storage.save(self.state)
        self.assertEqual(self.built(), [])
        self.assertEqual(sorted(p.name for p in self.outbox.glob('*.eml')), letters)

    def test_a_company_an_assistant_added_is_named_with_its_address(self):
        roster.add_broker(self.state, 'Unseen Example', 'privacy@' + 'unseen.example.net', by_assistant=True)
        tracker.prepare(self.state, 5, 'Unseen')
        with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}), mock.patch.object(outbound, 'smtp_send') as went:
            said = self.said(lambda: commands.do_send(self.state))
        self.assertEqual([call.args[1] for call in went.call_args_list if call.args[1]], [], 'nothing goes to it')
        self.assertIn('Unseen Example <privacy@' + 'unseen.example.net>', said)
        self.assertIn('Add broker', said)
        roster.add_broker(self.state, 'Unseen Example', 'privacy@' + 'unseen.example.net')
        self.assertEqual(tracker.held(self.state), {}, 'adding it yourself, as the message says, lets it go')

    def test_the_menu_sends_without_asking_about_the_pages(self):
        tracker.prepare(self.state, 1)
        with mock.patch.object(commands, 'do_send') as send, mock.patch.object(prompts, 'ask', side_effect=AssertionError('asked')):
            commands.send_menu(self.state)
        send.assert_called_once()
        self.assertTrue(menu.MENU)

    def test_an_assistant_is_not_offered_them(self):
        storage.save(self.state)
        with mock.patch.object(roster, 'keep_current', side_effect=lambda state: state):
            said = json.dumps([mcp_server.run_tool('fdb_write_letters', {'limit': 2}), mcp_server.run_tool('fdb_forms', {}), mcp_server.run_tool('fdb_chase', {})])
        self.assertIsNone(NAMES.search(said), said)
        self.assertNotIn('send_page', said)
        self.assertEqual(self.built(), [])

    def test_the_dashboard_has_no_forms_section_but_keeps_the_form_submission_tool(self):
        self.assertNotIn('<h2>Forms</h2>', dashboard.PAGE)
        self.assertIsNone(NAMES.search(dashboard.PAGE))
        self.assertIn('Form Submission Tool', dashboard.PAGE)
        self.assertIn('forms', dashboard.COMMANDS)

    @hand_pages
    def test_turning_the_switch_on_brings_them_back(self):
        said = self.said(lambda: commands.do_letters(self.state, 1, '')) + self.said(lambda: commands.do_forms(self.state))
        storage.save(self.state)
        self.assertIn('send.html', said)
        self.assertIn('forms.html', said)
        self.assertEqual(sorted(self.built()), ['forms.html', 'send.html'])


if __name__ == '__main__':
    unittest.main()
