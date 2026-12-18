"""The Status report: plain sections, every request counted once, and what is waiting for you."""

from anti_data_broker import clock, report
from .support import FdbCase


class ReportTests(FdbCase):

    def add(self, ref, state, **more):
        self.state['requests'][ref] = dict({'ref': ref, 'broker': 'broker1', 'state': state, 'subject': 's', 'body': 'b', 'sent_at': 1,
                                            'due_at': 0, 'answers': [], 'law': 'us_other'}, **more)

    def test_it_is_plain_text_with_every_request_counted_once(self):
        self.add('req-a', 'done')
        self.add('req-b', 'sent', due_at=clock.now() - 5)
        self.add('req-c', 'form')
        self.add('req-d', 'refused')
        said = report.text(self.state, 'tomorrow 9:00')
        self.assertNotIn('{', said)
        for words in ('REQUESTS (4)', 'Finished', 'Waiting on the broker', 'Past their legal deadline', 'Waiting on you', 'Stuck',
                      'FOR YOU TO DO', 'Late brokers to chase', 'DAILY TASK', 'tomorrow 9:00'):
            self.assertIn(words, said)
        groups = [l for l in said.splitlines() if l.startswith('  ') and not l.startswith('    ')]
        counted = sum(int(l.split(': ')[1].split()[0]) for l in groups if l.lstrip().startswith(('Finished', 'Waiting on', 'Stuck')))
        self.assertEqual(counted, 4)

    def test_nothing_to_do_says_so(self):
        self.add('req-a', 'done')
        self.assertIn('Nothing right now.', report.text(self.state))

    def test_the_emails_to_send_are_broken_down_by_kind(self):
        self.add('req-a', 'draft')
        self.add('req-b', 'refused')
        self.add('req-c', 'answered')
        self.state['mail'] = [{'ref': 'req-b', 'label': 'final-notice', 'subject': 's', 'body': 'b'},
                              {'ref': 'req-c', 'label': 'answer-wants_id', 'subject': 's', 'body': 'b'}]
        self.state['brokers']['broker1'] = {'name': 'Broker One', 'email': 'privacy@' + 'broker1.example.org'}
        said = report.text(self.state)
        for words in ('Emails to send: 3', 'letters: 1', 'replies: 1', 'final notices: 1'):
            self.assertIn(words, said)

    def test_mail_logs_count_the_emails_saved_on_this_computer(self):
        from anti_data_broker import storage
        where = '\nMAIL LOGS\n(saved to "' + str(storage.home()) + '")\n'
        self.assertIn(where + '  Inbox: 0\n  Outbox: 0\n', report.text(self.state))
        for name in ('replies/a.eml', 'replies/b.txt', 'outbox/a.eml', 'outbox/b.eml', 'outbox/c.eml', 'outbox/send.html'):
            file = storage.home() / name
            file.parent.mkdir(exist_ok=True)
            file.write_text('x', encoding='utf-8')
        self.state['thunderbird'] = {'seen_at': 1}
        said = report.text(self.state)
        self.assertIn(where + '  Inbox: 2\n  Outbox: 3\n', said)
        self.assertNotIn('Thunderbird add-on: seen', said)

    def test_update_status_compares_each_part_with_the_newest(self):
        from anti_data_broker import extension, mailboxes, tbridge
        from unittest import mock
        self.state['brokers']['broker1'] = {'name': 'Broker One', 'email': ''}
        self.state['brokers_at'] = int(clock.now())
        self.state['extension_seen'] = {'version': '1.0', 'at': 1}
        self.state['thunderbird'] = {'addon': tbridge.addon_version()}
        with mock.patch.object(report.roster, 'outdated', return_value=False), \
                mock.patch.object(mailboxes, 'via_thunderbird', return_value=['me@' + 'example.org']):
            said = report.text(self.state)
        self.assertIn('UPDATE STATUS', said)
        self.assertIn('Broker list: Up to date!', said)
        self.assertIn('Thunderbird add-on: Up to date!', said)
        self.assertIn('Browser Extension: Out of date! (1.0, newest ' + extension.MANIFEST['version'] + ')', said)
        self.assertNotIn('A sent letter is not a deletion', said)
        self.state['extension_seen'] = {'version': extension.MANIFEST['version'], 'at': 1}
        self.state['brokers_at'] = 1
        said = report.text(self.state)
        self.assertIn('Browser Extension: Up to date!', said)
        self.assertIn('Broker list: Out of date!', said)
        del self.state['brokers_at']  # never refreshed since the date was first recorded: not called out of date
        with mock.patch.object(report.roster, 'outdated', return_value=False):
            self.assertIn('Broker list: Not refreshed yet', report.text(self.state))


class ButtonSeenTests(FdbCase):

    def test_the_dashboard_records_the_button_version_it_saw(self):
        from anti_data_broker import dashboard, storage
        storage.save(self.state)
        self.assertEqual(dashboard.extension_seen('1.2<script>'), '1.2')
        self.assertEqual(storage.load()['extension_seen']['version'], '1.2')
        self.assertEqual(dashboard.extension_seen('nothing'), '')


class UpdateLineTests(FdbCase):

    def test_the_program_line_follows_what_the_last_check_found(self):
        from unittest import mock
        from anti_data_broker import VERSION, updater
        with mock.patch.object(updater, 'repo', return_value=''):
            self.assertIn('Anti Data Broker: ' + VERSION + ', no update source', report.text(self.state))
        self.assertIn('Auto update: Off', report.text(self.state))
        with mock.patch.object(updater, 'repo', return_value='someone/repo'):
            self.assertIn('not checked yet', report.text(self.state))
            self.state['update'] = {'checked_at': 1, 'latest': VERSION, 'problem': ''}
            self.assertIn('Anti Data Broker: Up to Date!', report.text(self.state))
            self.state['update']['latest'] = '99.0.0'
            self.assertIn('Anti Data Broker: Out of date! (' + VERSION + ', newest 99.0.0)', report.text(self.state))
