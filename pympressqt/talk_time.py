# -*- coding: utf-8 -*-
#
#       talk_time.py
#
#       Copyright 2017 Cimbali <me@cimba.li>
#
#       This program is free software; you can redistribute it and/or modify
#       it under the terms of the GNU General Public License as published by
#       the Free Software Foundation; either version 2 of the License, or
#       (at your option) any later version.
#
#       This program is distributed in the hope that it will be useful,
#       but WITHOUT ANY WARRANTY; without even the implied warranty of
#       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#       GNU General Public License for more details.
#
#       You should have received a copy of the GNU General Public License
#       along with this program; if not, write to the Free Software
#       Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#       MA 02110-1301, USA.
"""
:mod:`pympressqt.talk_time` -- Manages the clock of elapsed talk time
-------------------------------------------------------------------
"""

import time


def parse_talk_time(value):
    """Convert a minutes or minutes:seconds command-line value to seconds."""
    minutes, _, seconds = value.partition(':')
    minutes, seconds = minutes.strip(), seconds.strip()
    if not (minutes or seconds) or not (minutes or '0').isdecimal() or not (seconds or '0').isdecimal():
        raise ValueError('Expected mm or mm:ss')
    result = int(minutes or 0) * 60 + int(seconds or 0)
    if result > 2**31 - 1:
        raise ValueError('Talk time exceeds the supported range')
    return result


class Stopwatch:
    """Elapsed presentation time, independent of changes to the wall clock."""

    def __init__(self):
        self.paused = True
        self.reset()

    def reset(self):
        self.elapsed_time = 0
        self.restart_time = time.monotonic()

    def current_time(self):
        if self.paused:
            return self.elapsed_time
        return self.elapsed_time + (time.monotonic() - self.restart_time)

    def pause(self):
        if self.paused:
            return False
        self.elapsed_time = self.current_time()
        self.paused = True
        return True

    def unpause(self):
        if not self.paused:
            return False
        self.restart_time = time.monotonic()
        self.paused = False
        return True


class TimingLog:
    """Accumulate active time by physical page, with bounded storage even for endless loops."""

    def __init__(self):
        self.totals = {}
        self.removed = 0
        self.page = None
        self.since = 0

    @staticmethod
    def _add(totals, key, start, duration, visits):
        if duration <= 0:
            return
        first, spent, count = totals.get(key, (start, 0, 0))
        totals[key] = (min(first, start), spent + duration, count + visits)

    def transition(self, page, elapsed):
        """Use stopwatch time. Paused browsing and duplicate frame notifications cost nothing."""
        if page == self.page:
            return
        if self.page is not None:
            self._add(self.totals, self.page, self.since, elapsed - self.since, 1)
        self.page, self.since = page, elapsed

    def truncate(self, count, elapsed):
        """Do not credit a deleted page's time to a future page at the same index."""
        if self.page is not None and self.page >= count:
            self.transition(None, elapsed)
        for page in list(self.totals):
            if page >= count:
                self.removed += 1
                self._add(self.totals, -1, *self.totals.pop(page))

    def report(self, elapsed, pages, bookmarks=()):
        """Build a snapshot on demand. Each bookmark covers slides until its next sibling."""
        physical = self.totals.copy()
        if self.page is not None:
            self._add(physical, self.page, self.since, elapsed - self.since, 1)
        slides = {}
        for page, values in physical.items():
            slide = pages.logical(page)
            self._add(slides, slide, *values)

        rows, sections = [], []
        outline = sorted(bookmarks, key=lambda entry: entry['slide'])
        index = 0
        for slide in sorted(key for key in slides if key is not None):
            title = ''
            while index < len(outline) and outline[index]['slide'] <= slide:
                entry = outline[index]
                index += 1
                while sections and sections[-1]['level'] >= entry['depth']:
                    sections.pop()
                # A bookmark for one slide belongs on that row. Avoid a duplicate subtotal.
                following = outline[index] if index < len(outline) else dict(slide=len(pages), depth=0)
                if following['depth'] <= entry['depth'] and following['slide'] <= entry['slide'] + 1:
                    if entry['slide'] == slide:
                        title = entry['title']
                    continue
                sections.append(dict(title=entry['title'], level=entry['depth'], depth=len(sections),
                                     duration=0, start=elapsed, visits=0))
            start, duration, visits = slides[slide]
            for section in sections:
                if not section['duration']:
                    rows.append(section)
                section['duration'] += duration
                section['start'] = min(section['start'], start)
            rows.append(dict(slide=slide, label=pages.labels[slide], title=title, depth=len(sections),
                             start=start, duration=duration, visits=visits))
        if None in slides:
            start, duration, visits = slides[None]
            rows.append(dict(slide=-1, label='', depth=0, start=start, duration=duration, visits=visits))
        # The one summary row for deleted pages may represent several distinct slides.
        count = len(slides) + max(0, self.removed - 1)
        return dict(elapsed=elapsed, rows=rows, count=count, visits=sum(row[2] for row in slides.values()))
