"""The presentation clock and duration parser work without a GUI."""

import unittest
from unittest.mock import patch

from pympressqt.pages import PageMap, PdfPage
from pympressqt.talk_time import Stopwatch, TimingLog, parse_talk_time


class TalkTimeTests(unittest.TestCase):
    def test_cli_duration(self):
        for value, seconds in [('25', 1500), ('10:06', 606), ('0', 0), (':45', 45), (' 15 : 00 ', 900)]:
            self.assertEqual(parse_talk_time(value), seconds)
        for value in ('', '1:02:03', '-1', '5:abc', 'x', '9999999999'):
            with self.assertRaises(ValueError):
                parse_talk_time(value)

    @patch('pympressqt.talk_time.time.monotonic')
    def test_elapsed_pause_resume_reset(self, clock):
        clock.return_value = 5
        stopwatch = Stopwatch()
        self.assertFalse(stopwatch.pause())
        self.assertTrue(stopwatch.unpause())
        clock.return_value = 10.5
        self.assertFalse(stopwatch.unpause())
        self.assertEqual(stopwatch.current_time(), 5.5)
        self.assertTrue(stopwatch.pause())
        clock.return_value = 50
        self.assertEqual(stopwatch.current_time(), 5.5)
        stopwatch.unpause()
        clock.return_value = 51
        self.assertEqual(stopwatch.current_time(), 6.5)
        stopwatch.reset()
        self.assertFalse(stopwatch.paused)
        clock.return_value = 53
        self.assertEqual(stopwatch.current_time(), 2)
        stopwatch.pause()
        stopwatch.reset()
        self.assertTrue(stopwatch.paused)
        self.assertEqual(stopwatch.current_time(), 0)


class TimingLogTests(unittest.TestCase):
    def setUp(self):
        self.pages = PageMap(['A', 'B', 'C', 'D', 'E'], [(160, 90)] * 5)
        self.log = TimingLog()

    def test_revisits_and_section_subtotals(self):
        log = self.log
        outline = [('Opening', 0, 0), ('Chapter', 1, 0), ('Part', 2, 1), ('Credits', 4, 0)]
        for page, elapsed in [(3, 0), (2, 2.5), (2, 4), (1, 6), (3, 8), (4, 10), (0, 10)]:
            log.transition(page, elapsed)
        report = log.report(13, self.pages, self.pages.bookmarks(outline))
        self.assertEqual((report['elapsed'], report['count'], report['visits']), (13, 4, 5))
        self.assertEqual([(r['title'], r['depth'], r['start'], r['duration'], r['visits']) for r in report['rows']], [
            ('Opening', 0, 10, 3, 1), ('Chapter', 0, 0, 10, 0), ('', 1, 6, 2, 1),
            ('Part', 1, 0, 8, 0), ('', 2, 2.5, 3.5, 1), ('', 2, 0, 4.5, 2)])
        self.assertEqual(log.report(14, self.pages)['rows'][0]['duration'], 4)
        self.assertEqual(report['rows'][0]['duration'], 3)

    def test_relabel_pair_truncate_and_reinsert(self):
        log = self.log
        log.transition(1, 0)
        log.transition(0, 1.25)
        log.transition(4, 3)
        rows = log.report(6, self.pages.with_mode(PdfPage.ODD))['rows']
        self.assertEqual([(r['label'], r['duration']) for r in rows], [('A', 3), ('E', 3)])
        log.truncate(3, 6)
        log.transition(4, 6)
        rows = log.report(8, self.pages)['rows']
        self.assertEqual([(r['slide'], r['duration']) for r in rows], [(0, 1.75), (1, 1.25), (4, 2), (-1, 3)])

    def test_removed_pages_do_not_count_as_revisits(self):
        self.log.transition(3, 0)
        self.log.transition(4, 1)
        self.log.truncate(3, 2)
        self.log.truncate(2, 2)
        report = self.log.report(2, self.pages)
        self.assertEqual((report['count'], report['visits']), (2, 2))
        self.assertEqual(len(report['rows']), 1)
        self.assertEqual(report['rows'][0]['duration'], 2)

    def test_no_cross_talk_or_growth_over_many_loops(self):
        for i in range(10000):
            self.log.transition(i % 2, i / 10)
        self.assertEqual(len(self.log.totals), 2)
        report = self.log.report(1000, self.pages)
        self.assertAlmostEqual(sum(r['duration'] for r in report['rows']), 1000)
        self.assertEqual(report['visits'], 10000)
        self.assertFalse(TimingLog().report(0, self.pages)['rows'])
