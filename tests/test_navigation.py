"""Regression coverage for international keyboard input and menu selection."""

import contextlib
import ctypes
import io
import os
import sys
import unittest
from unittest.mock import patch

from anti_data_broker import commands, laws, menu, prompts, storage


class Terminal(io.StringIO):
    def isatty(self):
        return True


class NavigationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'native Windows console')
    def test_windows_console_preserves_unicode_and_quit_cancel(self):
        import msvcrt
        prefix = 'Città \U00020bb7\u200c\u200d\u202f'
        reads = iter([prefix + '\x11', prefix + 'ABC\r\n'])

        def read(handle, buffer, size, count, control):
            self.assertEqual(control._obj.wakeup_mask, 1 << 17)
            text = next(reads)
            if text.endswith('\r\n'):
                self.assertEqual(control._obj.initial_chars, len(prefix.encode('utf-16-le')) // 2)
            data = text.encode('utf-16-le')
            ctypes.memmove(buffer, data, len(data))
            count._obj.value = len(data) // 2
            return 1

        terminal = Terminal()
        with patch.object(ctypes, 'WinDLL') as get_library, patch.object(msvcrt, 'get_osfhandle', return_value=0), \
                patch.object(terminal, 'fileno', return_value=0), \
                patch.object(sys, 'stdin', terminal), contextlib.redirect_stdout(terminal), \
                patch.object(prompts, 'confirm_quit', return_value=False):
            get_library.return_value.ReadConsoleW.side_effect = read
            self.assertEqual(prompts.read_prompt('Secret: ', secret=True), prefix + 'ABC')
        self.assertNotIn(prefix, terminal.getvalue())

    def test_jurisdiction_reprompts_then_accepts_local_digits(self):
        with patch.object(prompts, 'ask', side_effect=['²', '9' * 5000, '٠١']), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(commands.pick_place(''), next(iter(laws.PLACES)))

    def test_menu_rejects_malformed_numbers_without_running_an_action(self):
        out = io.StringIO()
        with patch.object(storage, 'load') as load, \
                patch.object(prompts, 'read_prompt', side_effect=['²', '9' * 5000, EOFError]), \
                contextlib.redirect_stdout(out):
            menu.menu()
        load.assert_not_called()
        self.assertEqual(out.getvalue().count('Choose a listed number'), 2)

    def test_local_zero_offers_the_same_quit_confirmation(self):
        with patch.object(prompts, 'read_prompt', return_value='٠'), \
                patch.object(prompts, 'confirm_quit', return_value=True) as confirmation, \
                contextlib.redirect_stdout(io.StringIO()):
            menu.menu()
        confirmation.assert_called_once_with()

    def test_each_page_shows_only_the_ways_it_can_turn(self):
        out = io.StringIO()
        with patch.object(prompts, 'read_prompt', side_effect=['f', 'f', EOFError]), contextlib.redirect_stdout(out):
            menu.menu()
        first, rest = out.getvalue().split('Get started')[1].split('Manage requests')
        middle, last = rest.split('More tools')
        self.assertIn('F. Forward', first, 'a new person must see that more options exist')
        self.assertNotIn('B. Back', first)
        self.assertIn('B. Back', middle)
        self.assertIn('F. Forward', middle)
        self.assertIn('B. Back', last)
        self.assertNotIn('F. Forward', last)

    @unittest.skipUnless(os.name == 'posix', 'a real terminal on Linux or macOS')
    def test_arrow_keys_on_a_real_terminal_leave_nothing_in_the_answer(self):
        import pty
        import threading
        master, slave = pty.openpty()
        stdin = io.open(slave, 'r', encoding='utf-8', closefd=False)
        # Everything arrives at once, the way a fast typist or a terminal sends it: Left, Right, Up, Home (both forms).
        typing = threading.Timer(0.3, os.write, (master, 'Zoë Examplx\x7feton\x1b[D\x1b[C\x1b[A\x1bOH\x1b[1;5D\r'.encode('utf-8')))
        typing.start()
        try:
            with patch.object(sys, 'stdin', stdin), contextlib.redirect_stdout(Terminal()):
                self.assertEqual(prompts.read_prompt('Name: '), 'Zoë Exampleton')
        finally:
            typing.join()
            stdin.close()
            os.close(master)
            os.close(slave)
