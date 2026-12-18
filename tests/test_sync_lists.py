"""The weekly look at the original project's list: what can only stop a letter goes in by itself, the rest waits for a person."""

import copy
import importlib.util
import json
from pathlib import Path

from anti_data_broker import brokerlists, registry, storage

from .support import FdbCase

TOOL = Path(__file__).resolve().parent.parent / 'tools' / 'sync_lists.py'
spec = importlib.util.spec_from_file_location('sync_lists', TOOL)
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


def broker(name, **more):
    site = name.split()[0].lower() + '.example.com'
    return {'name': name, 'email': 'privacy@' + site, 'website': 'https://' + site, 'evidence': 'https://' + site + '/sell', 'checked': '2026-12-01', **more}


class SyncListsTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.where = Path(self.folder.name, 'shipped')
        self.where.mkdir()
        self.mine = {'about': 'ours', 'brokers': [broker('Alpha Data'), broker('Beta Data'), broker('Gamma Data')], 'looked_at': [], 'dead': {},
                     'found': {}, 'same': {}, 'left_out': {'more-delta': {'name': 'Delta', 'checked': '2026-12-01', 'why': 'closed'}}}
        self.own = {'brokers': [broker('Gamma Data', email='own@' + 'gamma.example.com')], 'not_taken': {'Unwanted Data': 'asked us'}}
        self.save()
        registry.MORE_LIST = self.where / 'more_brokers.json'  # put back by tearDown
        self.addCleanup(setattr, registry, 'BUNDLED_LIST', registry.BUNDLED_LIST)
        registry.BUNDLED_LIST = self.where / 'brokers.json'
        self.addCleanup(setattr, storage, 'DATA', storage.DATA)
        storage.DATA = self.where
        sync.rebuild(self.where)
        self.theirs = copy.deepcopy(self.mine)

    def save(self):
        registered = {'ca-1': {'name': 'Registered Co', 'email': 'desk@' + 'registered.example.com', 'website': '', 'rights_url': '', 'source': ''}}
        for name, data in (('more_brokers.json', self.mine), ('our_brokers.json', self.own), ('brokers.json', {'brokers': registered, 'sources': {}})):
            (self.where / name).write_text(json.dumps(data), encoding='utf-8')
        (self.where / 'index.json').write_text(json.dumps({'version': '', 'files': {'our_brokers.json': {'kind': 'reported', 'sha256': '0' * 64}}}), encoding='utf-8')

    def now(self):
        return json.loads((self.where / 'more_brokers.json').read_text(encoding='utf-8'))

    def names(self):
        return [b['name'] for b in self.now()['brokers']]

    def change_everything(self):
        self.theirs['brokers'] = [broker('Alpha Data', email='new@' + 'elsewhere.example.org'), broker('Gamma Data'), broker('Epsilon Data')]
        self.theirs['dead'] = {'desk@' + 'registered.example.com': 'bounces'}
        self.theirs['found'] = {'ca-1': {'name': 'Registered Co', 'email': 'found@' + 'registered.example.com', 'checked': '2026-12-02', 'why': 'read'}}
        self.theirs['left_out'] = {'more-zeta': {'name': 'Zeta', 'checked': '2026-12-02', 'why': 'asked'}}

    def test_only_what_stops_a_letter_goes_in_by_itself(self):
        self.change_everything()
        changed, said, _ = sync.run('safe', self.theirs, self.where)
        got = self.now()
        self.assertTrue(changed)
        self.assertEqual(self.names(), ['Alpha Data', 'Gamma Data'], 'Beta left, Epsilon waits')
        self.assertEqual(got['brokers'][0]['email'], 'privacy@' + 'alpha.example.com', 'a changed address waits')
        self.assertEqual(set(got['left_out']), {'more-zeta', 'more-delta'}, 'one left out again by us stays so until a person agrees')
        self.assertEqual((len(got['dead']), got['found']), (1, {}))
        self.assertNotIn('Epsilon', said)
        self.assertEqual(sync.run('safe', self.theirs, self.where)[0], False, 'a second look changes nothing')
        self.assertTrue(brokerlists.complete(self.where, brokerlists.read_index(self.where)), 'the index goes with it')
        self.assertNotIn('more-beta-data', json.loads((self.where / 'brokers.json').read_text(encoding='utf-8'))['brokers'])

    def test_a_found_address_withdrawn_waits_because_the_letter_would_go_elsewhere(self):
        self.mine['found'] = {'ca-1': {'name': 'Registered Co', 'email': 'found@' + 'registered.example.com', 'checked': '2026-12-02', 'why': 'read'}}
        self.save()
        self.assertFalse(sync.run('safe', self.theirs, self.where)[0])
        self.assertIn('Found addresses withdrawn', sync.run('all', self.theirs, self.where)[1])

    def test_the_rest_is_proposed_with_what_to_look_at_twice(self):
        self.change_everything()
        sync.run('safe', self.theirs, self.where)
        changed, said, mark = sync.run('all', self.theirs, self.where)
        self.assertTrue(changed and mark)
        self.assertEqual(self.names(), ['Alpha Data', 'Gamma Data', 'Epsilon Data'])
        for words in ('New brokers (1)', 'Epsilon Data', 'EMAIL CHANGED from privacy', 'not at its website', 'No longer left out', 'Addresses found'):
            self.assertIn(words, said)
        self.assertEqual(sync.run('all', self.theirs, self.where), (False, '', ''))

    def test_our_own_list_wins_and_is_never_changed(self):
        before = (self.where / 'our_brokers.json').read_bytes()
        self.theirs['brokers'].append(broker('Unwanted Data'))
        self.theirs['left_out']['more-gamma-data'] = {'name': 'Gamma Data', 'checked': '2026-12-02', 'why': 'asked'}
        sync.run('all', self.theirs, self.where)
        self.assertNotIn('Unwanted Data', self.names())
        self.assertEqual((self.where / 'our_brokers.json').read_bytes(), before)
        self.assertEqual(registry.read_more()['more-gamma-data']['email'], 'own@' + 'gamma.example.com')
        self.assertNotIn('more-gamma-data', registry.corrections()['left_out'], 'a broker of our own is left out only by us')

    def test_a_bad_entry_is_not_taken(self):
        self.theirs['brokers'] += [broker('Nowhere Data', only=['atlantis']), broker('Odd Data', evidence='javascript:alert(1)'), broker('Wrong Data', email='not an address'),
                                   broker('Half Data', only=['eu', 'atlantis'], surprise='x'), 'nonsense']
        _, said, _ = sync.run('all', self.theirs, self.where)
        self.assertEqual(self.names()[3:], ['Half Data'])
        self.assertEqual(self.now()['brokers'][3]['only'], ['eu'])
        self.assertNotIn('surprise', self.now()['brokers'][3])
        self.assertIn('no letter for yet', said)

    def test_a_list_cut_short_or_a_flood_of_removals_changes_nothing(self):
        before = self.now()
        with self.assertRaises(SystemExit):
            sync.run('safe', {'brokers': []}, self.where)
        self.theirs['dead'] = {'x' + str(n) + '@' + 'gone.example.com': 'bounces' for n in range(sync.MOST_AT_ONCE + 1)}
        changed, said, _ = sync.run('safe', self.theirs, self.where)
        self.assertFalse(changed)
        self.assertIn('waits for a person', said)
        self.assertEqual(self.now(), before)

    def test_their_words_cannot_add_links_or_mentions_to_the_proposal(self):
        self.theirs['brokers'].append(broker('Sly [x](https://evil.example.com) @someone | <b>'))
        said = sync.run('all', self.theirs, self.where)[1]
        self.assertNotIn('](https://evil', said)
        self.assertNotIn('@someone', said)
        self.assertNotIn('<b>', said)
