"""Recent changes, Undo and Write again: fixing a click you did not mean, or a letter that went to the wrong place."""

import contextlib
import io

from anti_data_broker import cli, dashboard, errors, history, records, replies, storage, templates, tracker

from .support import FdbCase


class FixingThingsTest(FdbCase):

    def form_request(self):
        """A request waiting on its form, saved: the first letter bounced, as Clodura's did."""
        request = self.sent_request()
        request = self.state['requests'][request['ref']]
        request.update(state='form', via='form', body=templates.form_text(self.state['profile'], request['law'], request['ref']))
        storage.save(self.state)
        return request['ref']

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_a_submitted_pressed_by_mistake_is_found_in_recent_changes_and_undone(self):
        ref = self.form_request()
        before = storage.load()['requests'][ref]
        self.assertEqual(self.cli('sent', ref)[0], 0)
        state = storage.load()
        self.assertEqual(state['requests'][ref]['state'], 'sent')
        shown = history.recent(state)
        self.assertEqual(len(shown), 1)
        self.assertEqual((shown[0]['name'], shown[0]['what'], shown[0]['ref'], shown[0]['can_undo']), ('Example Broker 1', 'marked it sent / submitted', ref, True))
        self.assertIn('undo ' + shown[0]['id'], self.cli('changes')[1])
        code, said = self.cli('undo', shown[0]['id'])
        self.assertEqual(code, 0, said)
        state = storage.load()
        after = state['requests'][ref]
        self.assertEqual((after['state'], after['via'], after['due_at']), (before['state'], before['via'], before['due_at']))
        self.assertEqual(after['log'][:-1], before['log'])
        self.assertIn('Undone', after['log'][-1])
        self.assertEqual(history.recent(state)[0]['undone'], True)
        self.assertNotEqual(self.cli('undo', shown[0]['id'])[0], 0, 'once only')

    def test_undo_refuses_when_something_happened_since_and_changes_nothing(self):
        ref = self.form_request()
        self.cli('sent', ref)
        state = storage.load()
        replies.read_reply(state, ref, 'We have deleted your personal information.')
        storage.save(state)
        entry = history.recent(state)[0]
        self.assertFalse(entry['can_undo'])
        with self.assertRaises(errors.Oops):
            history.undo(state, entry['id'])
        self.assertEqual(state['requests'][ref]['state'], 'done')

    def test_ignoring_a_broker_is_undone_with_its_unsent_mail_back(self):
        ref = self.form_request()
        self.cli('notmine', ref)
        state = storage.load()
        self.assertTrue(state['mail'])
        self.cli('ignore', ref)
        state = storage.load()
        self.assertFalse(state['mail'])
        self.assertTrue(state['skip'])
        entry = history.recent(state)[0]
        self.assertEqual(entry['what'], 'ignored the broker')
        self.assertTrue(history.recent(state)[1]['can_undo'] is False, 'the earlier click is buried under the later one')
        self.assertIn('undone', history.undo(state, entry['id']))
        self.assertFalse(state['skip'])
        self.assertEqual([m['ref'] for m in state['mail']], [ref])

    def test_write_again_puts_the_letter_on_the_send_page_to_the_new_address(self):
        ref = self.form_request()
        new = 'privacy@' + 'broker1.example.org'
        code, said = self.cli('again', ref, new)
        self.assertEqual(code, 0, said)
        state = storage.load()
        request, broker = state['requests'][ref], state['brokers'][state['requests'][ref]['broker']]
        self.assertEqual((request['state'], request.get('via'), broker['email']), ('draft', None, new))
        self.assertEqual(request['body'], templates.first_letter(self.state['profile'], broker, request['law'], ref)[1])
        self.assertEqual([(i['ref'], i['to']) for i in records.unsent(state)], [(ref, new)])
        self.assertEqual(history.recent(state)[0]['what'], 'wrote the letter again')
        # Undo puts the old address back too.
        history.undo(state, history.recent(state)[0]['id'])
        self.assertEqual((state['requests'][ref]['state'], broker['email'] != new), ('form', True))
        for bad in ('not an address', self.state['profile']['email']):
            with self.assertRaises(errors.Oops):
                tracker.write_again(state, ref, bad)

    def test_write_again_keeps_why_their_form_was_not_used(self):
        ref = self.form_request()
        self.cli('notmine', ref)
        self.cli('again', ref)
        self.assertIn(templates.NOT_RESIDENT, storage.load()['requests'][ref]['body'])

    def test_the_dashboard_buttons_become_command_lines(self):
        self.assertEqual(dashboard.arguments('again', {'ref': 'req-1a2b3c4d'}), ['again', 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('again', {'ref': 'req-1a2b3c4d', 'address': ' x@y.example '}), ['again', 'req-1a2b3c4d', 'x@y.example'])
        self.assertEqual(dashboard.arguments('undo', {'text': '0a1b2c3d'}), ['undo', '0a1b2c3d'])
        for command, bad in (('undo', {'text': 'x; del'}), ('undo', {}), ('again', {})):
            with self.assertRaises(errors.Oops):
                dashboard.arguments(command, bad)
