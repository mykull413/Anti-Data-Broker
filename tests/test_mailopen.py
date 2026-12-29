"""Opening saved emails: the default mail program, another one, or the dashboard's own reader."""
import os
from pathlib import Path
from unittest import mock

from anti_data_broker import cli, dashboard, errors, keep, mailopen, storage, winsys

from tests.support import FdbCase

BOTH = ('bird', {'bird': 'Bird Mail', 'other': 'Other Mail'})
NONE = ('', {})
PAGE = (b'From: Privacy Team <privacy' + b'@' + b'broker1.example.com>\r\nTo: me' + b'@' + b'example.com\r\nSubject: Your \xe2\x80\xaerequest\r\nDate: Mon, 05 Jan 2026 10:00:00 +0000\r\nMIME-Version: 1.0\r\n'
        b'Content-Type: multipart/mixed; boundary="b"\r\n\r\n--b\r\nContent-Type: text/html; charset=utf-8\r\n\r\n'
        b'<html><head><style>p{color:red}</style></head><body><p>Please <a href="https://elsewhere.example.net/x?a=1&amp;b=2">confirm here</a>.</p>'
        b'<img src="https://track.example.net/p.gif"><script>alert(1)</script></body></html>\r\n'
        b'--b\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="form.pdf"\r\n\r\nx\r\n--b--\r\n')


class MailOpenTests(FdbCase):

    def setUp(self):
        super().setUp()
        mailopen._seen.clear()
        self.addCleanup(mailopen._seen.clear)
        self.file = storage.home() / 'letter.eml'
        self.file.write_bytes(PAGE)

    def with_programs(self, found):
        found = mock.patch.object(mailopen, 'programs', return_value=found)
        found.start()
        self.addCleanup(found.stop)

    def test_the_default_program_is_used_and_the_reader_when_there_is_none(self):
        with mock.patch.object(mailopen, 'programs', return_value=BOTH), mock.patch.object(mailopen, 'start') as start:
            self.assertNotIn('mail', mailopen.open_file(self.state, self.file))
            start.assert_called_once_with(self.file, 'bird')
        with mock.patch.object(mailopen, 'programs', return_value=NONE), mock.patch.object(mailopen, 'start') as start:
            shown = mailopen.open_file(self.state, self.file)
            start.assert_not_called()
        self.assertEqual((shown['mail']['from'].split(' <')[0], shown['mail']['program']), ('Privacy Team', ''))

    def test_the_setting_picks_another_program_or_the_reader(self):
        self.with_programs(BOTH)
        with mock.patch.object(mailopen, 'start') as start:
            mailopen.choose(self.state, 'other')
            mailopen.open_file(self.state, self.file)
            start.assert_called_once_with(self.file, 'other')
            start.reset_mock()
            mailopen.choose(self.state, 'reader')
            self.assertEqual(mailopen.open_file(self.state, self.file)['mail']['program'], 'Bird Mail')
            start.assert_not_called()
            mailopen.open_file(self.state, self.file, in_program=True)  # the reader's own button
            start.assert_called_once_with(self.file, 'bird')
        self.assertEqual(storage.load()['open_mail'], 'reader')
        self.state['open_mail'] = 'uninstalled since'
        self.assertEqual((mailopen.chosen(self.state), mailopen.program_now(self.state)), ('default', 'bird'))
        with self.assertRaises(errors.Oops):
            mailopen.choose(self.state, 'calc.exe')

    def test_a_program_that_fails_leaves_the_email_to_the_reader(self):
        self.with_programs(BOTH)
        with mock.patch.object(mailopen, 'start', side_effect=OSError('gone')):
            shown = mailopen.open_file(self.state, self.file)
        self.assertIn('Bird Mail could not open it', shown['output'])
        self.assertIn('confirm here', shown['mail']['text'])

    def test_a_pasted_reply_is_shown_in_the_reader(self):
        self.with_programs(BOTH)
        pasted = storage.home() / 'reply.txt'
        pasted.write_text('We deleted it.', encoding='utf-8')
        with mock.patch.object(mailopen, 'start') as start:
            self.assertEqual(mailopen.open_file(self.state, pasted)['mail']['text'], 'We deleted it.')
        start.assert_not_called()

    def test_the_reader_shows_words_and_where_links_go_and_nothing_else(self):
        shown = mailopen.read(self.file)
        self.assertEqual(shown['text'], 'Please confirm here (https://elsewhere.example.net/x?a=1&b=2) .')
        self.assertEqual((shown['subject'], shown['files']), ('Your request', ['form.pdf']))  # with no mark that turns text around
        self.file.write_bytes(b'\xff\xfe nothing like an email')
        self.assertTrue(mailopen.read(self.file)['text'])

    def test_the_dashboard_command_takes_only_what_is_on_the_list(self):
        self.with_programs(BOTH)
        self.assertEqual(dashboard.arguments('openmail', {'program': 'other'}), ['openmail', 'other'])
        for bad in ('', 'calc.exe', '--help'):
            with self.assertRaises(errors.Oops):
                dashboard.arguments('openmail', {'program': bad})
        storage.save(self.state)
        with mock.patch('builtins.print'):
            cli.main(['openmail', 'reader'])
        self.assertEqual(storage.load()['open_mail'], 'reader')

    def test_linux_programs_come_from_their_desktop_files(self):
        storage.windows.return_value = False
        apps = storage.home() / 'share' / 'applications'
        apps.mkdir(parents=True)
        for name, body in (('bird', 'Name=Bird Mail\nName[de]=Vogel\nExec=bird --open %u\nMimeType=text/x;message/rfc822;\n[Desktop Action new]\nExec=bird --new'),
                           ('notes', 'Name=Notes\nExec=notes %f\nMimeType=text/plain;'), ('gone', 'Name=Gone\nHidden=true\nExec=gone\nMimeType=message/rfc822;')):
            (apps / (name + '.desktop')).write_text('[Desktop Entry]\n' + body + '\n', encoding='utf-8')
        with mock.patch.dict(os.environ, {'XDG_DATA_HOME': str(storage.home() / 'share'), 'XDG_DATA_DIRS': str(storage.home() / 'none'), 'DISPLAY': ':0'}), \
                mock.patch.object(mailopen, 'linux_default', return_value='bird.desktop'), mock.patch.object(mailopen.subprocess, 'Popen') as run:
            self.assertEqual(mailopen.programs(), ('bird.desktop', {'bird.desktop': 'Bird Mail'}))
            mailopen.open_file(self.state, self.file)
            self.assertEqual(run.call_args[0][0], ['bird', '--open', self.file.resolve().as_uri()])
        self.assertEqual(mailopen.command_line('"my mail" -x %f', Path('a.eml')), ['my mail', '-x', 'a.eml'])
        self.assertEqual(mailopen.command_line('mail', Path('a.eml')), ['mail', 'a.eml'])
        mailopen._seen.clear()
        with mock.patch.dict(os.environ, {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}):  # no screen
            self.assertEqual(mailopen.programs(), NONE)

    def test_the_program_opens_in_front_of_the_browser(self):
        # The dashboard runs in the background, and Windows leaves what such a program opens behind the browser.
        class Now:  # a thread that runs at once
            def __init__(self, target, daemon):
                self.start = target
        with (mock.patch.object(winsys, 'open_as') as opened, mock.patch.object(winsys, 'opens', return_value='mail.exe'),
              mock.patch.object(winsys, 'windows_of', side_effect=[{1}, {1}, {1, 2}]), mock.patch.object(winsys.threading, 'Thread', Now),
              mock.patch.object(winsys.time, 'sleep'), mock.patch.object(winsys, 'bring_forward') as raised):
            winsys.open_in_front('letter.eml', 'BirdEML')
        opened.assert_called_once_with('letter.eml', 'BirdEML')
        raised.assert_called_once_with(2)  # the new window only, never one that was open already
        with mock.patch.object(winsys, 'open_as') as opened, mock.patch.object(winsys, 'opens', side_effect=OSError):
            winsys.open_in_front('letter.eml', 'BirdEML')
        opened.assert_called_once_with('letter.eml', 'BirdEML')  # it opens all the same

    def test_only_a_requests_own_files_are_read(self):
        with self.assertRaises(errors.Oops):
            keep.open_saved(self.state, 'req-00000000', 'letter.eml')
