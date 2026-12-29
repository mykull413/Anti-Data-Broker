"""A copy of every broker reply read: saved whole in the replies folder, listed on its request, kept once. Replies
read before copies were kept are fetched again once and saved, and not acted on a second time."""

import contextlib
import io
from email.message import EmailMessage
from unittest import mock

from anti_data_broker import commands, errors, inbound, keep, storage, tracker, winsys

from .support import FdbCase


def raw_mail(sender, subject, body, ident):
    message = EmailMessage()
    message['From'], message['Subject'], message['Message-ID'] = sender, subject, ident
    message['Date'] = 'Tue, 15 Dec 2026 10:00:00 +0000'
    message.set_content(body)
    return bytes(message)


class KeepTest(FdbCase):

    def reply(self, ref, ident='<r1@broker1.example.com>', body='We have deleted your personal information as requested.'):
        sender = 'privacy@' + 'broker1.example.com'
        return raw_mail(sender, 'Re: ' + ref, body, ident)

    def test_each_reply_read_is_saved_whole_and_listed_once(self):
        request = self.sent_request()
        self.state['keeping_since'] = 1  # copies kept from the start: nothing earlier to fetch
        raw = self.reply(request['ref'])
        self.assertEqual(inbound.place_message(self.state, raw)['kind'], 'done')
        listed = request['replies']
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0]['kind'], listed[0]['subject'], listed[0]['from']), ('done', 'Re: ' + request['ref'], 'privacy@' + 'broker1.example.com'))
        self.assertTrue(listed[0]['file'].startswith(request['ref'] + '-2026-12-15-') and listed[0]['file'].endswith('.eml'))
        self.assertEqual((storage.home() / 'replies' / listed[0]['file']).read_bytes(), raw)
        self.assertIsNone(inbound.place_message(self.state, raw), 'read once')
        self.assertEqual(len(request['replies']), 1, 'kept once')

    def test_a_pasted_reply_is_kept_as_text(self):
        request = self.sent_request()
        storage.save(self.state)
        with mock.patch('sys.stdin', io.StringIO('We have no record of you.\n.\n')), contextlib.redirect_stdout(io.StringIO()):
            state = storage.load()
            commands.do_reply(state, request['ref'])
        listed = state['requests'][request['ref']]['replies']
        self.assertEqual((listed[0]['how'], listed[0]['file'][-4:]), ('pasted', '.txt'))
        self.assertIn('no record', (storage.home() / 'replies' / listed[0]['file']).read_text(encoding='utf-8'))

    def test_replies_read_before_are_saved_once_and_not_acted_on_again(self):
        request = self.sent_request()
        raw = self.reply(request['ref'], body='We received your request and will respond within 45 days.')
        self.state['keeping_since'] = 1
        inbound.place_message(self.state, raw)
        request['replies'] = []  # as if it was read before copies were kept
        log = list(request['log'])
        keep.ask_for_earlier(self.state)
        self.assertIsNone(inbound.place_message(self.state, raw), 'not acted on again')
        self.assertEqual(request['log'], log)
        self.assertEqual([(r['kind'], r.get('earlier')) for r in request['replies']], [('received', True)])
        self.assertIsNone(inbound.place_message(self.state, raw))
        self.assertEqual(len(request['replies']), 1)
        # Mail never about a request is looked at once and left alone.
        other = raw_mail('news@' + 'elsewhere.example.net', 'Sale', 'Buy now', '<n1@elsewhere.example.net>')
        self.state['read'].append('<n1@elsewhere.example.net>')
        self.assertIsNone(inbound.place_message(self.state, other))
        self.assertEqual(len(request['replies']), 1)

    def test_the_first_inbox_check_asks_for_the_earlier_replies_and_the_ask_runs_out(self):
        self.sent_request()
        self.state['read'] = ['<old@broker1.example.com>']
        inbound.reading_context(self.state)
        self.assertIn('keep_earlier', self.state)
        self.state['keep_earlier']['until'] = 0
        self.assertIsNone(keep.earlier(self.state))
        self.assertNotIn('keep_earlier', self.state)
        inbound.reading_context(self.state)
        self.assertNotIn('keep_earlier', self.state, 'asked once')

    def test_view_buttons_open_only_this_requests_own_letters_and_replies(self):
        request = self.sent_request()
        self.state['keeping_since'] = 1
        inbound.place_message(self.state, self.reply(request['ref']))
        views, extra = keep.views(request)
        lines = dict(zip(request['log'], views))
        letter = next(name for line, name in lines.items() if 'Sent.' in line)
        self.assertEqual(letter, request['ref'] + '-request.eml')
        self.assertEqual(next(name for line, name in lines.items() if 'Reply: done.' in line), request['replies'][0]['file'])
        self.assertEqual(extra, [])
        with mock.patch('os.startfile', create=True) as opened, mock.patch.object(winsys, 'program_for', return_value=''):
            keep.open_saved(self.state, request['ref'], letter)
            keep.open_saved(self.state, request['ref'], request['replies'][0]['file'])
        self.assertEqual([call.args[0].split('\\')[-1].split('/')[-1] for call in opened.call_args_list], [letter, request['replies'][0]['file']])
        other = tracker.prepare(self.state, 1)[0]  # another broker's request
        self.assertNotEqual(other['ref'], request['ref'])
        for ref, name in ((other['ref'], letter), (request['ref'], '..\\state.json'), (request['ref'], request['ref'] + '-../../state.json'),
                          (request['ref'], request['ref'] + '-request.exe'), ('req-00000000', letter)):
            with self.subTest(name=name), mock.patch('os.startfile', create=True) as opened:
                with self.assertRaises(errors.Oops):
                    keep.open_saved(self.state, ref, name)
                opened.assert_not_called()

    def test_a_letter_opens_in_front_of_the_browser(self):
        # The dashboard runs in the background, and Windows leaves what such a program opens behind the browser.
        class Now:  # a thread that runs at once
            def __init__(self, target, daemon):
                self.start = target
        with (mock.patch('os.startfile', create=True) as opened, mock.patch.object(winsys, 'program_for', return_value='mail.exe'),
              mock.patch.object(winsys, 'windows_of', side_effect=[{1}, {1}, {1, 2}]), mock.patch.object(winsys.threading, 'Thread', Now),
              mock.patch.object(winsys.time, 'sleep'), mock.patch.object(winsys, 'bring_forward') as raised):
            winsys.open_in_front('letter.eml')
        opened.assert_called_once_with('letter.eml')
        raised.assert_called_once_with(2)  # the new window only, never one that was open already
        with mock.patch('os.startfile', create=True) as opened, mock.patch.object(winsys, 'program_for', side_effect=OSError):
            winsys.open_in_front('letter.eml')
        opened.assert_called_once_with('letter.eml')  # it opens all the same

    def test_a_saved_reply_no_history_line_names_is_still_listed(self):
        request = self.sent_request()
        keep.keep(self.state, request['ref'], self.reply(request['ref']), ident='<r9@broker1.example.com>', kind='done', how='saved file')
        views, extra = keep.views(request)
        self.assertEqual([name for _, name, _ in extra], [request['replies'][0]['file']])
