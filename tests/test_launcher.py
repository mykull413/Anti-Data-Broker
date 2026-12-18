"""The ways the tool is started from outside the package keep working: the launcher in the repository folder, which
README commands, MCP settings and schedules name, and `anti_data_broker:main`, the entry point the launcher calls."""

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import anti_data_broker

from .support import FdbCase

LAUNCHER = Path(__file__).resolve().parent.parent / 'anti_data_broker.py'


def launch(*args, flags=('-I',), **options):
    """Run a fresh Python. -I: it sees nothing of this test run. Without it, it starts the way a person types
    `python anti_data_broker.py`, the script's own folder searched first; -S leaves out whatever is installed."""
    done = subprocess.run([sys.executable, *flags, *map(str, args)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120, **options)
    return done.returncode, done.stdout + done.stderr


class LauncherTests(FdbCase):
    def test_the_launcher_in_the_repository_folder_runs_the_tool(self):
        code, said = launch(LAUNCHER, '--help')
        self.assertEqual(code, 0, said)
        self.assertIn('usage: anti_data_broker', said)
        code, said = launch(LAUNCHER, 'status')
        self.assertEqual(code, 0, said)
        self.assertIn('BROKERS', said)

    def test_the_old_entry_point_still_runs_the_command_line(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(anti_data_broker.main(['status']), 0)
        self.assertIn('BROKERS', shown.getvalue())

    def test_importing_it_in_the_repository_folder_gives_the_package(self):
        code, said = launch('-c', 'import anti_data_broker as f; from anti_data_broker import registry; print(f.VERSION, registry.BUNDLED_LIST.exists())', flags=(), cwd=LAUNCHER.parent)
        self.assertEqual((code, said.strip()), (0, anti_data_broker.VERSION + ' True'))

    def launcher_alone(self):
        folder = Path(tempfile.mkdtemp(dir=self.folder.name))
        return Path(shutil.copy(LAUNCHER, folder / 'anti_data_broker.py'))

    def test_the_launcher_alone_says_what_is_missing_instead_of_a_traceback(self):
        code, said = launch(self.launcher_alone(), '--help', flags=('-S', '-E'))
        self.assertNotIn('Traceback', said, 'a person who downloaded one file gets a plain answer')
        self.assertNotEqual(code, 0)
        self.assertIn('Download the whole repository', said)
