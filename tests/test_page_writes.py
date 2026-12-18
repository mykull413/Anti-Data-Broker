"""A page that Windows holds for a moment (a virus scanner, the search indexer) must not stop a run that is sending."""

import os
from unittest import mock

from anti_data_broker import pages, storage, tracker

from .support import FdbCase, hand_pages


class PageWriteTest(FdbCase):
    @hand_pages
    def test_a_page_held_for_a_moment_is_written_on_another_try(self):
        self.person()
        real, refusals = os.replace, []

        def held_once(source, target):
            if not refusals:
                refusals.append(target)
                raise PermissionError(13, 'Permission denied')
            return real(source, target)

        with mock.patch('anti_data_broker.pages.os.replace', held_once), mock.patch('anti_data_broker.pages.time.sleep'):
            written = pages.write_forms_page(self.state)
        self.assertTrue(refusals)
        self.assertIn('<h1>', open(written, encoding='utf-8').read())

    @hand_pages
    def test_saving_goes_on_when_a_page_stays_held(self):
        self.person()
        tracker.prepare(self.state, 2)
        pages.write_send_page(self.state)
        with mock.patch('anti_data_broker.pages.write_send_page', side_effect=PermissionError(13, 'Permission denied')):
            storage.save(self.state)  # no exception: the state is saved, the page catches up at the next save
        self.assertEqual(len(storage.load()['requests']), 2)
