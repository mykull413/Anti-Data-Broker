"""The look for mail read wrong or missed: what it opens and what it leaves shut, and that it only reads."""

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import socket
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

from anti_data_broker import clock, keep, mailboxes, records, storage, tbmail, tracker

from .support import FdbCase

TOOL = Path(__file__).resolve().parent.parent / 'tools' / 'check_mail.py'
spec = importlib.util.spec_from_file_location('check_mail', TOOL)
look = importlib.util.module_from_spec(spec)
spec.loader.exec_module(look)

MAIN = 'letters@' + 'mine.example.org'


class Mailbox:
    """Thunderbird, as the tool sees it. It notes what was asked."""

    def __init__(self, mails):
        self.mails, self.asked = mails, []

    def ask(self, what, seconds=120, **more):
        self.asked.append((what, more.get('message')))
        if what == 'read':
            return {'raw': base64.b64encode(self.mails[more['message']].as_bytes()).decode()}
        assert what == 'list', what
        heads = [{'id': n, 'ident': m['Message-ID'].strip('<>'), 'from': str(m['From']), 'subject': str(m['Subject']), 'date': (clock.now() - clock.DAY) * 1000, 'size': 100, 'answers': '', 'quotes': False}
                 for n, m in enumerate(self.mails)]
        return {'folders': ['x'], 'messages': heads if more['folder'] == 'inbox' else []}

    def close(self):
        pass


class CheckMailTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile'].update(email=MAIN)
        self.state['brokers']['moment'] = {'name': 'Moment Data Inc', 'email': 'privacy@' + 'moment.example', 'website': 'www.moment.example', 'rights_url': ''}
        tracker.prepare(self.state, 5, 'moment')
        self.request = next(r for r in self.state['requests'].values() if r['broker'] == 'moment')
        self.ref = self.request['ref']
        tracker.mark_sent(self.state, [self.ref])
        self.request['sent_at'] = clock.now() - 10 * clock.DAY
        self.records = Path(self.folder.name)
        self.private = self.records / 'private'
        self.private.mkdir()
        for name, value in (('WORK', self.private / 'mail-check'), ('LOOKED', self.private / 'mail-checked.json')):
            patch = mock.patch.object(look, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for where, name, value in ((mailboxes, 'via_thunderbird', lambda state: [MAIN]), (socket.socket, 'connect', socket.socket.connect)):
            patch = mock.patch.object(where, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def mail(self, sender, subject, text, ident):
        message = EmailMessage()
        message['From'], message['To'], message['Subject'], message['Message-ID'] = sender, MAIN, subject, '<' + ident + '>'
        message.set_content(text)
        return message

    def run_check(self, mails=(), everything=False):
        box = Mailbox(list(mails))
        storage.save(self.state)
        before = self.prints()
        with mock.patch.object(tbmail, 'connect', return_value=box), contextlib.redirect_stdout(io.StringIO()):
            look.check(self.records, everything)
        self.assertEqual(self.prints(), before, 'the records are only read')
        look.os.environ['FDB_HOME'] = self.folder.name
        return box, (look.WORK / 'report.md').read_text(encoding='utf-8')

    def prints(self):
        return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in self.records.rglob('*') if path.is_file() and self.private not in path.parents}

    def part(self, report, number):
        return report.split('# ' + str(number) + '. ', 1)[1].split('\n# ', 1)[0]

    def test_only_mail_that_may_be_about_a_broker_is_opened(self):
        box, report = self.run_check([self.mail('desk@' + 'unknown.example', 'About your privacy request', 'We found no data at Momentdata.', 'a@x'),
                                      self.mail('shop@' + 'orders.example', 'Order confirmed', 'SECRET', 'b@x'), self.mail('friend@' + 'family.example', 'Dinner', 'SECRET', 'c@x'),
                                      self.mail('news@' + 'moment.example', 'Winter news', 'SECRET', 'd@x')])
        opened = {number for what, number in box.asked if what == 'read'}
        self.assertIn(0, opened)
        self.assertFalse(opened & {1, 2})
        self.assertEqual({what for what, _ in box.asked}, {'list', 'read'})
        self.assertNotIn('SECRET', report)
        self.assertIn('Moment Data Inc (' + self.ref + ', sent)', self.part(report, 3))
        self.assertIn('Winter news', self.part(report, 6))
        self.assertIn('Order confirmed', self.part(report, 6))
        self.assertIn('Dinner', self.part(report, 7))

    def reply(self, kind, text='We have deleted your personal data.'):
        raw = self.mail('privacy@' + 'moment.example', 'Your request', text, 'kept@x').as_bytes()
        keep.keep(self.state, self.ref, raw, ident='<kept@x>', kind=kind, how='domain')

    def test_a_wrong_label_is_listed_until_looked_at_and_again_when_it_changes(self):
        self.reply('received')
        self.assertIn('label **received**, read now as **done**', self.part(self.run_check()[1], 4))
        with contextlib.redirect_stdout(io.StringIO()):
            look.done()
        self.assertFalse(look.WORK.exists(), 'no copy of the mail is left behind')
        self.assertNotIn('@', look.LOOKED.read_text(encoding='utf-8'))
        self.assertNotIn('label **', self.run_check()[1])
        self.assertIn('label **', self.run_check(everything=True)[1])
        self.request['replies'][-1]['kind'] = 'unclear'
        self.assertIn('label **unclear**', self.run_check()[1])

    def test_a_status_that_does_not_fit_is_listed(self):
        self.reply('done')
        records.log(self.request, 'Their reference: QW34ERTY78.')
        other = json.loads(json.dumps(self.request))
        other.update(ref='req-0000beef', replies=[], state='done')
        self.state['requests']['req-0000beef'] = other
        odd = dict(look.odd_requests(self.state))
        self.assertIn('QW34ERTY78', odd[self.ref])
        other['log'] = []
        self.assertIn('still open', dict(look.odd_requests(self.state))[self.ref])
        self.state['skip'] = ['moment']
        self.assertEqual(list(look.odd_requests(self.state)), [], 'one you ignore')

    def test_nothing_reaches_the_internet(self):
        look.stay_home()
        with self.assertRaises(OSError), socket.socket() as line:
            line.connect(('192.0.2.1', 80))

    def test_a_line_that_broke_is_opened_again_but_a_refusal_stands(self):
        class Broken(Mailbox):
            def ask(self, *what, **more):
                raise look.errors.Oops('broke')
        with mock.patch.object(tbmail, 'connect', side_effect=[Broken([]), Mailbox([])]):
            self.assertEqual(look.Line(self.records).ask('list', folder='junk')['messages'], [])
        with mock.patch.object(tbmail, 'connect', return_value=None), self.assertRaises(SystemExit):
            look.Line(self.records)
