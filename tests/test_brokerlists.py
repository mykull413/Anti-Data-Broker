"""Broker lists from the project's GitHub repository: checked against their index, put in place whole, and the newest set wins."""

import json
from unittest import mock

from anti_data_broker import brokerlists, errors, registry, roster, storage

from .support import FdbCase

REPO = 'someone/anti-data-broker'
NEWER = '2099-01-01T00:00:00Z'


class GitHub:
    """The repository's list folder, as the program downloads it."""

    def __init__(self, files, version=NEWER, index=None):
        self.files = dict(files)
        self.files['index.json'] = json.dumps(index or {'version': version, 'files': {name: {'kind': brokerlists.DEFAULT_KINDS.get(name, 'reported'), 'sha256': brokerlists.digest(data)}
                                                                                       for name, data in files.items()}}).encode()
        self.asked = []

    def __call__(self, url, accept='', most=0):
        self.asked.append(url)
        assert url.startswith('https://raw.githubusercontent.com/' + REPO + '/main/src/anti_data_broker/data/'), url
        return self.files[url.rsplit('/', 1)[1]]


def shipped():
    return {name: (storage.DATA / name).read_bytes() for name in [*brokerlists.DEFAULT_KINDS, 'our_brokers.json']}


class BrokerListTests(FdbCase):

    def setUp(self):
        super().setUp()
        registry.MORE_LIST, registry.APPS_LIST = self.more, self.platforms  # these tests use the real lists
        source = mock.patch.object(brokerlists.updater, 'repo', return_value=REPO)
        source.start()
        self.addCleanup(source.stop)

    def test_the_shipped_index_matches_the_shipped_lists(self):
        index = brokerlists.read_index(storage.DATA)
        self.assertIsNotNone(index, 'index.json is missing or not valid: run "py anti_data_broker.py index-lists"')
        self.assertTrue(brokerlists.complete(storage.DATA, index), 'a list changed without its index: run "py anti_data_broker.py index-lists"')
        self.assertEqual(set(index['files']), set(brokerlists.DEFAULT_KINDS) | {'our_brokers.json'})

    def test_a_newer_set_on_github_is_downloaded_checked_and_used(self):
        files = shipped()
        files['extra_reported.json'] = json.dumps({'brokers': [{'name': 'Newly Reported Data Co', 'email': 'privacy@' + 'newly.example.org', 'evidence': 'https://newly.example.org/about'}]}).encode()
        github = GitHub(files)
        self.assertIn('updated from GitHub', brokerlists.pull(github, registry.check_lists))
        self.assertEqual(brokerlists.folder(), brokerlists.pulled_dir())
        self.assertEqual(brokerlists.version(), NEWER)
        self.assertIn('more-newly-reported-data', ' '.join(registry.read_more()), 'a list added on GitHub is read with no change to the program')
        asked = len(github.asked)
        self.assertEqual(brokerlists.pull(github, registry.check_lists), '', 'the same version again: only the index is asked for')
        self.assertEqual(len(github.asked), asked + 1)

    def test_a_company_added_on_github_to_the_list_of_non_brokers_shows_up_with_its_links(self):
        files = shipped()
        companies = json.loads(files['platforms.json'])
        companies['platforms'].append({'name': 'Newly Added Example', 'delete_url': 'https://newly.example.org/delete'})
        files['platforms.json'] = json.dumps(companies).encode()
        before = registry.shipped()
        brokerlists.pull(GitHub(files), registry.check_lists)
        self.assertEqual([c['links'] for c in roster.apps('newly added')], [[['Delete your account', 'https://newly.example.org/delete']]])
        self.assertEqual(registry.shipped(), before, 'the broker lists did not change, so no copy needs bringing up to date')

    def test_a_broker_added_by_hand_is_never_changed_or_removed_by_a_list_and_never_written_to_twice(self):
        desk = 'privacy@' + 'handmade.example.net'
        key = roster.add_broker(self.state, 'Handmade Broker', desk, 'www.handmade.example.net')
        before = dict(self.state['brokers'][key])
        self.assertEqual(before['website'], 'https://www.handmade.example.net')
        listed = {'name': 'Handmade Broker LLC', 'email': desk, 'website': '', 'rights_url': '', 'source': 'a list'}
        roster.take(self.state, {key: {**listed, 'email': ''}, 'ca-new': listed})
        roster.take(self.state, {'ca-new': listed})
        roster.forget(self.state, {key: ''})
        self.assertEqual(self.state['brokers'][key], before)
        self.assertEqual(self.state['brokers']['ca-new']['same_as'], key, 'the list has it now too: one letter, not two')
        for again in (('Another Name', desk), ('handmade broker', 'other@' + 'handmade.example.net')):
            with self.assertRaises(errors.Oops):
                roster.add_broker(self.state, *again)
        with self.assertRaises(errors.Oops):
            roster.add_broker(self.state, 'Bad Site', 'privacy@' + 'badsite.example.net', 'not a site')

    def test_a_broker_can_be_added_with_no_email(self):
        roster.add_broker(self.state, 'Form Broker', '', 'form.example.net')
        named = roster.add_broker(self.state, 'Only Named', '')
        roster.add_broker(self.state, 'Also Named', '')
        with self.assertRaises(errors.Oops):
            roster.add_broker(self.state, 'Typo', 'privacy at x')
        with self.assertRaises(errors.Oops):
            roster.add_broker(self.state, 'From An Assistant', '', by_assistant=True)
        self.state['skip'] = [named]
        listed = {'email': 'privacy@' + 'named.example.net', 'website': '', 'rights_url': '', 'source': 'a list'}
        roster.take(self.state, {'ca-1': {**listed, 'name': 'Only Named'}, 'ca-2': {**listed, 'name': 'Also Named'}})
        self.assertIn('ca-1', self.state['skip'], 'ignored by name, so the copy on a list is too')
        self.assertNotIn('ca-2', self.state['skip'])
        self.assertNotIn('same_as', self.state['brokers']['ca-2'], 'the list knows its address: it can be written to')

    def test_a_list_that_does_not_match_its_checksum_changes_nothing(self):
        github = GitHub(shipped())
        github.files['platforms.json'] = b'{"platforms": []}'
        with self.assertRaises(errors.Oops):
            brokerlists.pull(github, registry.check_lists)
        self.assertEqual(brokerlists.folder(), storage.DATA)
        self.assertFalse(brokerlists.pulled_dir().exists())

    def test_a_registry_list_cut_short_is_refused(self):
        files = shipped()
        files['brokers.json'] = json.dumps({'brokers': {'ca-1': {'name': 'Only One'}}, 'sources': {}}).encode()
        with self.assertRaises(errors.Oops) as said:
            brokerlists.pull(GitHub(files), registry.check_lists)
        self.assertIn('under half', str(said.exception))
        self.assertEqual(brokerlists.folder(), storage.DATA)

    def test_an_index_that_is_not_one_is_refused(self):
        github = GitHub(shipped(), index={'version': NEWER, 'files': {'../state.json': {'kind': 'reported', 'sha256': '0' * 64}}})
        with self.assertRaises(errors.Oops):
            brokerlists.pull(github)
        self.assertEqual(github.asked, [brokerlists.raw(REPO, 'index.json')], 'nothing else is fetched')

    def test_lists_shipped_with_a_newer_release_win_over_older_downloads(self):
        brokerlists.pull(GitHub(shipped(), version='2000-01-01T00:00:00Z'))  # older than the shipped set: not taken
        self.assertEqual(brokerlists.folder(), storage.DATA)
        brokerlists.pull(GitHub(shipped()))
        self.assertEqual(brokerlists.folder(), brokerlists.pulled_dir())
        with mock.patch.object(brokerlists, 'read_index', side_effect=lambda where: {'version': '2100-01-01T00:00:00Z', 'files': {}} if where == storage.DATA else brokerlists.valid(json.loads((where / 'index.json').read_text()))):
            self.assertEqual(brokerlists.folder(), storage.DATA)

    def test_no_repository_asks_nobody(self):
        with mock.patch.object(brokerlists.updater, 'repo', return_value=''):
            self.assertEqual(brokerlists.pull(mock.Mock(side_effect=AssertionError)), '')

    def test_index_lists_keeps_the_version_until_a_list_changes(self):
        where = brokerlists.pulled_dir()
        where.mkdir()
        for name, data in shipped().items():
            (where / name).write_bytes(data)
        changed, first = brokerlists.write_index(where)
        self.assertTrue(changed)
        self.assertEqual(brokerlists.write_index(where), (False, first))
        (where / 'more_brokers.json').write_text('{"brokers": []}\n')
        self.assertTrue(brokerlists.write_index(where)[0])
