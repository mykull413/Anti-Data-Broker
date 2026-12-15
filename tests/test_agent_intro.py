import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fuck_data_brokers import intro, menu, prompts


class AgentIntroTests(unittest.TestCase):
    def test_logo_is_shown_only_on_first_interactive_launch(self):
        class Terminal(io.StringIO):
            encoding = "utf-8"

            def isatty(self):
                return True

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"FDB_HOME": directory, "NO_COLOR": "1"}):
            output = Terminal()
            with patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(output):
                intro.show_first_run_agent()
            self.assertEqual(list(Path(directory).iterdir()), [])
            with patch.object(sys, "stdin", Terminal()), contextlib.redirect_stdout(output):
                intro.show_first_run_agent()
                first = output.getvalue()
                self.assertIn("\u25cf", first)
                intro.show_first_run_agent()
                self.assertEqual(output.getvalue(), first)

    def test_the_menu_starts_without_the_animated_intro(self):
        class Terminal(io.StringIO):
            encoding = "utf-8"

            def isatty(self):
                return True

        environment = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "TERM")}
        with tempfile.TemporaryDirectory() as directory:
            environment.update(FDB_HOME=directory, WT_SESSION="test")
            output = Terminal()
            with patch.dict(os.environ, environment, clear=True), patch.object(sys, "stdin", Terminal()), \
                    patch.object(time, "sleep", side_effect=KeyboardInterrupt), patch.object(prompts, "read_prompt", side_effect=EOFError), \
                    contextlib.redirect_stdout(output):
                menu.menu()
            # Anti Data Broker leaves the animated intro out of the menu: it goes straight to the options.
            self.assertNotIn("\033[?25l", output.getvalue(), "no animation")
            self.assertIn("Get started (1/3)", output.getvalue())
