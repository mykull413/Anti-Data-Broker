"""update and --version: say which copy this is, never ask the internet, and never change the tool's own files."""

import contextlib
import io
from pathlib import Path
from unittest import mock

from anti_data_broker import VERSION, cli, commands, menu, prompts

from .support import FdbCase


class UpdateTests(FdbCase):
    def run_update(self):
        with mock.patch('urllib.request.urlopen') as asked, contextlib.redirect_stdout(io.StringIO()) as shown:
            code = cli.main(['update'])
        return code, shown.getvalue(), asked

    def test_update_names_the_edition_and_asks_nobody(self):
        code, shown, asked = self.run_update()
        self.assertEqual(code, 0)
        asked.assert_not_called()
        self.assertIn('Anti Data Broker ' + VERSION, shown)
        self.assertIn('does not check online for updates', shown)
        self.assertIn(str(commands.storage.home()), shown)

    def test_update_never_writes_anything(self):
        before = sorted(Path(self.folder.name).rglob('*'))
        self.run_update()
        self.assertEqual(sorted(Path(self.folder.name).rglob('*')), before, 'no state file, no folder, nothing')

    def test_version_flag_and_menu_item(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit) as ended:
            cli.main(['--version'])
        self.assertEqual(ended.exception.code, 0)
        self.assertEqual(shown.getvalue().strip(), 'Anti Data Broker ' + VERSION)
        number = str([key for key, _, _ in menu.MENU].index('update') + 1)
        with mock.patch.object(prompts, 'read_prompt', side_effect=[number, EOFError]), \
                mock.patch.object(commands.storage, 'load') as load, contextlib.redirect_stdout(io.StringIO()) as shown:
            menu.menu()
        load.assert_not_called()
        self.assertIn('does not check online for updates', shown.getvalue())
