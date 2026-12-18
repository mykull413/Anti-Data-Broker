import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from anti_data_broker import menu, prompts


class MenuStartTests(unittest.TestCase):
    def test_the_menu_starts_without_an_animation(self):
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
            self.assertNotIn("\033[?25l", output.getvalue(), "no animation")
            self.assertIn("Get started (1/3)", output.getvalue())
