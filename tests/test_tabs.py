"""The dashboard stops by itself once its last tab is closed."""

import http.server
import socket
import threading
import time
import unittest
from unittest import mock

from anti_data_broker import dashboard
from tests.support import FdbCase


class TabsTest(FdbCase):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), dashboard.Handler)
        self.port = self.server.server_address[1]
        dashboard.Handler.key, dashboard.Handler.origin = 'secret-key', 'http://127.0.0.1:' + str(self.port)
        dashboard.TABS.update(open=0, since=None)
        self.addCleanup(dashboard.TABS.update, open=0, since=None)
        gone = mock.patch.object(dashboard, 'TAB_GONE', 0.4)
        gone.start()
        self.addCleanup(gone.stop)
        self.serving = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.serving.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.watching = threading.Thread(target=dashboard.stop_when_left, args=(self.server, 0.02), daemon=True)
        self.watching.start()

    def tab(self, key='secret-key', origin=None):
        """Open a tab's connection as a browser does, with the example key from the WebSocket standard."""
        held = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        self.addCleanup(held.close)
        held.sendall(('GET /api/tab?t=' + key + ' HTTP/1.1\r\nHost: 127.0.0.1:' + str(self.port) + '\r\nOrigin: ' + (origin or dashboard.Handler.origin)
                      + '\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n').encode())
        return held, held.recv(1000).decode()

    def stopped(self, within):
        self.serving.join(within)
        return not self.serving.is_alive()

    def test_closing_the_tab_stops_it(self):
        held, said = self.tab()
        self.assertTrue(said.startswith('HTTP/1.1 101 '), said)
        self.assertIn('Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=', said)
        self.assertFalse(self.stopped(1), 'stopped with its tab open')
        held.close()
        self.assertTrue(self.stopped(5))

    def test_a_goodbye_counts_as_closing(self):
        held, _ = self.tab()
        held.sendall(b'\x88\x80\x00\x00\x00\x00')
        self.assertTrue(self.stopped(5))

    def test_one_of_two_tabs_closing_changes_nothing(self):
        (first, _), (second, _) = self.tab(), self.tab()
        first.close()
        self.assertFalse(self.stopped(1))
        second.close()
        self.assertTrue(self.stopped(5))

    def test_a_reload_does_not_stop_it(self):
        held, _ = self.tab()
        held.close()
        time.sleep(0.1)
        self.tab()
        self.assertFalse(self.stopped(1))

    def test_it_waits_for_the_first_tab_and_for_work_to_finish(self):
        self.assertFalse(self.stopped(0.8), 'stopped before a browser came')
        with dashboard.running:
            held, _ = self.tab()
            held.close()
            self.assertFalse(self.stopped(1), 'stopped in the middle of a run')
        self.assertTrue(self.stopped(5))

    def test_a_website_cannot_hold_it_open(self):
        for given in ({'key': 'wrong'}, {'origin': 'https://site.example'}):
            self.assertIn(' 403 ', self.tab(**given)[1].split('\r\n')[0])
        self.assertEqual((dashboard.TABS['open'], dashboard.TABS['since']), (0, None))


if __name__ == '__main__':
    unittest.main()
