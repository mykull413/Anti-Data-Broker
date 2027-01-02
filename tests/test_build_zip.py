"""The zip others download: nothing of yours may be in it."""
import importlib.util
import json
from pathlib import Path
from unittest import mock

from tests.support import FdbCase

FILE = Path(__file__).resolve().parent.parent / 'windows' / 'build_zip.py'


class OwnDetailsTests(FdbCase):

    def details(self, profile):
        spec = importlib.util.spec_from_file_location('build_zip_here', FILE)
        build_zip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build_zip)
        home = Path(self.folder.name) / 'copy'
        home.mkdir()
        (home / 'state.json').write_text(json.dumps({'profile': profile}), encoding='utf-8')
        with mock.patch.object(build_zip, 'ROOT', home), mock.patch.object(build_zip, 'installed_data_folders', return_value=[home]), \
                mock.patch.dict('os.environ', {'FDB_HOME': str(home)}):
            return build_zip.own_details()

    def test_only_what_is_yours_is_looked_for(self):
        found = self.details({'name': 'Avery Exampleton', 'email': 'avery@example.com', 'city': 'Sampleville', 'country': 'United States',
                              'servers': {'for': 'avery@example.com', 'imap': 'imap.gmail.com', 'smtp': 'mail.avery-home.example', 'port': 587,
                                          'own': {'imap_security': 'starttls', 'user': 'averyx'}}})
        self.assertEqual(found, {'avery exampleton', 'avery@example.com', 'sampleville', 'mail.avery-home.example', 'averyx'})
