"""The data folder sits in the install folder, and an earlier version's records come over only checked and asked for."""

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from anti_data_broker import cli, errors, moving, storage

from .support import FdbCase


class DataFolderTests(FdbCase):
    def test_the_data_folder_is_beside_setup_in_the_install_folder(self):
        top = Path(self.folder.name, 'AntiDataBroker')
        code = top / 'app' / 'src' / 'anti_data_broker' / 'storage.py'
        code.parent.mkdir(parents=True)
        (top / 'Setup.cmd').write_text('')
        self.assertEqual(storage.install_folder(code), top.resolve())
        with mock.patch.object(storage, 'install_folder', return_value=top):
            self.assertEqual(storage.default_home(), top / 'data')
        with mock.patch.object(storage, 'install_folder', return_value=None):
            self.assertEqual(storage.default_home(), Path.home() / '.anti_data_broker')

    def test_this_repository_keeps_its_data_beside_setup(self):
        root = Path(storage.__file__).resolve().parent.parent.parent
        self.assertEqual(storage.default_home(), root / 'data')

    def test_fdb_home_still_wins(self):
        self.assertEqual(storage.home(), Path(self.folder.name))


class BringOverTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.old = Path(self.folder.name, 'old')
        (self.old / 'outbox').mkdir(parents=True)
        (self.old / 'state.json').write_text(json.dumps({'profile': {'name': 'Avery'}, 'brokers': {}, 'requests': {'req-1': {}}}))
        (self.old / 'outbox' / 'req-1.eml').write_text('letter')
        (self.old / 'state.lock').write_text('')
        self.secret = Path(self.folder.name, 'secret', 'app-password.dpapi')
        self.secret.parent.mkdir()
        self.secret.write_text('encrypted')
        self.new = Path(self.folder.name, 'install', 'data')

    def test_everything_comes_over_checked_and_the_old_folder_stays(self):
        said = moving.bring_over(self.old, self.secret, self.new)
        self.assertIn('Copied 3 files', said)
        self.assertEqual(json.loads((self.new / 'state.json').read_text())['requests'], {'req-1': {}})
        self.assertEqual((self.new / 'outbox' / 'req-1.eml').read_text(), 'letter')
        self.assertEqual((self.new / storage.SECRET_NAME).read_text(), 'encrypted')
        self.assertFalse((self.new / 'state.lock').exists())
        self.assertFalse(self.new.with_name('data.incoming').exists())
        self.assertTrue((self.old / 'state.json').exists() and self.secret.exists(), 'the old copy is a backup')
        self.assertTrue((self.old / moving.NOTE).exists())

    def test_the_moved_note_stays_in_the_old_folder(self):
        moving.bring_over(self.old, self.secret, self.new)
        self.assertFalse((self.new / moving.NOTE).exists())
        again = Path(self.folder.name, 'second', 'data')  # copying from that old folder once more: the note stays behind
        moving.bring_over(self.old, self.secret, again)
        self.assertFalse((again / moving.NOTE).exists())

    def test_folder_with_records_of_its_own_is_left_alone(self):
        self.new.mkdir(parents=True)
        (self.new / 'state.json').write_text('{"mine": 1}')
        with self.assertRaises(errors.Oops):
            moving.bring_over(self.old, self.secret, self.new)
        self.assertEqual((self.new / 'state.json').read_text(), '{"mine": 1}')

    def test_a_copy_that_does_not_match_puts_nothing_in_place(self):
        with mock.patch.object(moving, 'fingerprint', side_effect=lambda file: str(file)):
            with self.assertRaises(errors.Oops):
                moving.bring_over(self.old, self.secret, self.new)
        self.assertFalse((self.new / 'state.json').exists())
        self.assertFalse(self.new.with_name('data.incoming').exists())

    def test_nothing_to_bring(self):
        with self.assertRaises(errors.Oops):
            moving.bring_over(Path(self.folder.name, 'nowhere'), self.secret, self.new)

    def test_the_command_does_not_write_an_empty_state_over_the_copy(self):
        with mock.patch.dict(os.environ, {'FDB_HOME': str(self.new)}), mock.patch.object(storage, 'LEGACY_SECRET', self.secret), \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            code = cli.main(['bring-over', '--from', str(self.old)])
        self.assertEqual(code, 0, shown.getvalue())
        self.assertEqual(json.loads((self.new / 'state.json').read_text())['profile'], {'name': 'Avery'})
